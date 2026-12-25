#!/usr/bin/env python3
"""Independent vacuum TEM calibration for openEMS. No PCB input or device models."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

C = 299792458.0
DISTANCE = 0.1  # metres between voltage probes


def solve(directory, step, end):
    import numpy as np
    from CSXCAD import ContinuousStructure
    from openEMS import openEMS

    directory.mkdir()
    model = ContinuousStructure()
    fdtd = openEMS(NrTS=100000, EndCriteria=1e-8, OverSampling=50)
    fdtd.SetCSX(model)
    fdtd.SetGaussExcite(300e6, 300e6)
    fdtd.SetBoundaryCond(['PMC', 'PMC', 'PEC', 'PEC', 'PML_8', end])
    mesh = model.GetGrid()
    mesh.SetDeltaUnit(1)
    for axis, start, stop in [('x', -0.04, 0.04), ('y', -0.02, 0.02), ('z', -0.3, 0.7)]:
        mesh.SetLines(axis, np.linspace(start, stop, round((stop - start) / step) + 1))
    source = model.AddExcitation('source', exc_type=0, exc_val=[0, 1, 0])
    source.AddBox([-0.04, -0.02, 0], [0.04, 0.02, 0])
    for name, z in [('a', DISTANCE), ('b', 2 * DISTANCE)]:
        model.AddProbe(name, p_type=0).AddBox([0, -0.02, z], [0, 0.02, z])
    fdtd.Write2XML(str(directory / 'model.xml'))
    fdtd.Run(str(directory), cleanup=False, numThreads=2)


def simulate(folder, step, end):
    """Capture the native solver log, including errors that don't set the exit code."""
    import numpy as np

    log = folder.parent / (folder.name + '.log')
    with log.open('wb') as stream:
        subprocess.run([sys.executable, str(Path(__file__).resolve()), '--output', str(folder),
                        '--solve', str(step), end], stdout=stream, stderr=subprocess.STDOUT,
                       timeout=180, check=True)
    text = log.read_text(errors='replace')
    if 'end-criteria of' not in text or 'reached after' not in text or 'Max. number of timesteps was reached' in text:
        raise ValueError(f'Unverified solver convergence: {log}')
    return [np.loadtxt(folder / name, comments='%') for name in ('a', 'b')]


def analyze(probes, output):
    import numpy as np

    if not np.array_equal(probes[0][:, 0], probes[1][:, 0]):
        raise ValueError('Probe time grids differ')
    frequencies = np.linspace(200e6, 400e6, 101)
    spectra = []
    for data in probes:
        time, volts = data.T
        if (not np.isfinite(data).all() or len(data) < 3 or not np.all(np.diff(time) > 0)
                or np.max(abs(volts)) == 0 or np.max(abs(volts[-len(volts)//20:])) > 0.001 * np.max(abs(volts))):
            raise ValueError('Invalid or unsettled probe waveform')
        spectra.append(np.array([np.exp(-2j * np.pi * f * time) @ volts for f in frequencies]))
    a, b = spectra
    # a = forward + reverse; b = q * forward + reverse / q.
    q = np.exp(-2j * np.pi * frequencies * DISTANCE / C)
    forward = (b - a / q) / (q - 1 / q)
    if np.min(abs(forward)) < 1e-3 * np.max(abs(forward)) or np.max(abs(forward)) == 0:
        raise ValueError('Insufficient incident wave')
    gamma = abs((a - forward) / forward)
    if not np.isfinite(gamma).all():
        raise ValueError('Invalid reflection')
    np.savetxt(output, np.column_stack((frequencies, gamma)), header='Hz abs_gamma')
    return gamma, a, b


def check(rows):
    errors = [abs(r['delay_s'] * C / DISTANCE - 1) for r in rows]
    return (len(rows) == 2 and 0 < rows[1]['step_m'] < rows[0]['step_m'] and all(e <= 0.01 for e in errors)
            and abs(rows[0]['delay_s'] - rows[1]['delay_s']) <= 0.01 * DISTANCE / C
            and abs(rows[0]['max_reflection'] - rows[1]['max_reflection']) <= 0.01
            and all(0 <= r['max_reflection'] <= 0.01 and 0 <= r['short_magnitude_error'] <= 0.01
                    for r in rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='new results directory')
    parser.add_argument('--solve', nargs=2, help=argparse.SUPPRESS)
    args = parser.parse_args()
    import numpy as np

    root = args.output.resolve()
    if args.solve:
        solve(root, float(args.solve[0]), args.solve[1])
        return 0
    root.mkdir(parents=True)
    rows = []
    for step in (0.01, 0.005):
        row = dict(step_m=step)
        for end in ('PML_8', 'PEC'):
            folder = root / f'{step}_{end}'
            gamma, a, b = analyze(simulate(folder, step, end), folder / 'reflection.dat')
            if end == 'PEC':
                row['short_magnitude_error'] = float(max(abs(gamma - 1)))
            else:
                row['max_reflection'] = float(max(gamma))
                phase = np.unwrap(np.angle(b / a))
                row['delay_s'] = float(-(phase[-1] - phase[0]) / (2 * np.pi * 200e6))
        rows.append(row)
    passed = check(rows)
    report = dict(scope='vacuum TEM; PML termination and PEC control', expected_delay_s=DISTANCE / C,
                  meshes=rows, status='PASS' if passed else 'FAIL')
    (root / 'tem.json').write_text(json.dumps(report, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    print(report)
    return 0 if passed else 1


if __name__ == '__main__':
    raise SystemExit(main())
