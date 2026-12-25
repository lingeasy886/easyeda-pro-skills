#!/usr/bin/env python3
"""Check an unloaded RC divider against analytic DC, AC and step responses."""

import argparse
import itertools
import json
import math
import shutil
import subprocess
from pathlib import Path


def cases(spec):
    values = [spec[k] for k in ('vin_v', 'rup_ohm', 'rdown_ohm', 'cap_f')]
    tolerances = spec['tolerances_pct']
    if (not isinstance(tolerances, list) or len(tolerances) != 3 or
            any(type(x) not in (float, int) or not math.isfinite(x) for x in values + tolerances)
            or min(values) <= 0 or min(tolerances) < 0 or max(tolerances) >= 100):
        raise ValueError('Need positive V/R/R/C and three tolerances in [0, 100) percent')
    yield 'nominal', values
    for signs in itertools.product((-1, 1), repeat=3):
        name = ''.join('l' if sign < 0 else 'h' for sign in signs)
        yield name, [values[0]] + [x * (1 + s * tol / 100)
                                   for x, s, tol in zip(values[1:], signs, tolerances)]


def samples(path):
    rows = [list(map(float, line.split())) for line in path.read_text().splitlines() if line.strip()]
    if (len(rows) < 2 or any(len(row) != 2 or not all(map(math.isfinite, row)) for row in rows)
            or any(a[0] >= b[0] for a, b in zip(rows, rows[1:]))):
        raise ValueError(f'Invalid two-column sweep: {path}')
    return rows


def crossing(rows, level, rising):
    for (x, y), (x2, y2) in zip(rows, rows[1:]):
        if (rising and y < level <= y2) or (not rising and y > level >= y2):
            return x + (level - y) * (x2 - x) / (y2 - y)
    raise ValueError('No threshold crossing')


def measure(work, vin, ratio, tau, fc):
    dc, ac, tran = [samples(work / (name + '.dat')) for name in ('dc', 'ac', 'tran')]
    if (len(dc) != 101 or dc[0][0] != 0 or not math.isclose(dc[-1][0], vin, rel_tol=1e-7)
            or tran[0][0] != 0 or tran[-1][0] < 7.99 * tau
            or not 0 < ac[0][0] <= fc / 49 or ac[-1][0] < fc * 49):
        raise ValueError('Incomplete sweep')
    gain = dc[-1][1] / vin
    expected = {'ratio': ratio, 'dc_v': vin * ratio, 'fc_hz': fc, 'tau_s': tau}
    simulated = {'ratio': gain, 'dc_v': dc[-1][1],
                 'fc_hz': crossing(ac, gain / math.sqrt(2), False),
                 'tau_s': crossing(tran, dc[-1][1] * (1 - math.exp(-1)), True)}
    errors = {k: 100 * abs(simulated[k] / target - 1) for k, target in expected.items()}
    errors['dc_sweep'] = 100 * max(abs(y - x * ratio) for x, y in dc) / (vin * ratio)
    return dict(expected=expected, simulated=simulated, error_pct=errors,
                status='PASS' if all(e <= 1 for e in errors.values()) else 'FAIL')


def run_case(exe, work, vin, rup, rdown, cap):
    work.mkdir()
    ratio = rdown / (rup + rdown)
    tau = rup * ratio * cap
    fc = 1 / (2 * math.pi * tau)
    (work / 'divider.cir').write_text(f'''* Unloaded divider, ideal voltage source
Vsrc src 0 DC 0 AC 1 PULSE(0 {vin} 0 {tau*1e-5} {tau*1e-5} {tau*10} {tau*20})
Rup src out {rup}
Rdown out 0 {rdown}
Cfilter out 0 {cap}
.control
set noaskquit
set wr_singlescale
set numdgt=14
dc Vsrc 0 {vin} {vin/100}
wrdata dc.dat v(out)
ac dec 1000 {fc/50} {fc*50}
wrdata ac.dat vm(out)
tran {tau/200} {tau*8}
wrdata tran.dat v(out)
quit
.endc
.end
''', encoding='ascii')
    with (work / 'ngspice.log').open('wb') as log:
        subprocess.run([exe, '-n', '-b', 'divider.cir'], cwd=work, check=True,
                       stdout=log, stderr=subprocess.STDOUT, timeout=60)
    return measure(work, vin, ratio, tau, fc)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ngspice', default='ngspice')
    parser.add_argument('--output', type=Path, required=True, help='new evidence directory')
    parser.add_argument('--spec', type=Path, help='JSON divider values and tolerances')
    args = parser.parse_args()
    exe = shutil.which(args.ngspice)
    if not exe:
        parser.error('ngspice was not found; pass --ngspice')
    try:
        spec = json.loads(args.spec.read_text(encoding='utf-8-sig')) if args.spec else dict(
            vin_v=1, rup_ohm=2000, rdown_ohm=3000, cap_f=1e-6, tolerances_pct=[1, 1, 5])
        inputs = dict(cases(spec))
        if not all(0 < x < math.inf for values in inputs.values() for x in values):
            raise ValueError('RC input outside numeric range')
        args.output.mkdir(parents=True)
    except (KeyError, TypeError, ValueError, OSError, OverflowError) as exc:
        parser.error(str(exc))
    results = {}
    for name, values in inputs.items():
        try:
            results[name] = run_case(str(Path(exe).resolve()), args.output / name, *values)
        except (ValueError, ArithmeticError, OSError, subprocess.SubprocessError) as exc:
            results[name] = dict(status='UNVERIFIED', reason=str(exc))
    states = {r['status'] for r in results.values()}
    status = 'FAIL' if 'FAIL' in states else 'UNVERIFIED' if 'UNVERIFIED' in states else 'PASS'
    report = dict(scope='ideal unloaded divider', spec=spec, inputs=inputs, cases=results, status=status)
    output = args.output / 'spice_baseline_results.json'
    output.write_text(json.dumps(report, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    print(status, output)
    return {'PASS': 0, 'FAIL': 1, 'UNVERIFIED': 2}[status]


if __name__ == '__main__':
    raise SystemExit(main())
