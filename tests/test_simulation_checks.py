"""Offline checks. No simulator, Python binding or project is required."""

import json
import math
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SKILLS = Path(__file__).resolve().parents[1] / 'skills'
sys.path[:0] = [str(SKILLS / f'easyeda-pro-{name}' / 'scripts') for name in ('schematic', 'pcb')]
import run_spice_baseline as spice
import run_tem_baseline as tem


class DividerChecks(unittest.TestCase):
    def test_independent_corners(self):
        spec = dict(vin_v=1, rup_ohm=100, rdown_ohm=100, cap_f=1, tolerances_pct=[1, 2, 5])
        rows = dict(spice.cases(spec))
        self.assertEqual(len(set(map(tuple, rows.values()))), 9)
        self.assertEqual(rows['lhh'], [1, 99, 102, 1.05])
        for invalid in [dict(cap_f=0), dict(rup_ohm=True), dict(rdown_ohm=math.nan),
                        dict(tolerances_pct=[0, 1]), dict(tolerances_pct=[1, 100, 1])]:
            with self.assertRaises(ValueError):
                list(spice.cases({**spec, **invalid}))

    def test_interpolation_and_missing_crossing(self):
        self.assertEqual(spice.crossing([(1, 4), (3, 0)], 1, False), 2.5)
        self.assertEqual(spice.crossing([(0, 0), (1, 4)], 1, True), 0.25)
        with self.assertRaises(ValueError):
            spice.crossing([(0, 0), (1, 0)], 1, True)

    def test_reject_bad_wrdata(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'sweep.dat'
            for row in ('', '1 nan', '1 2 3', '0 1'):
                path.write_text('0 0\n' + row)
                with self.assertRaises(ValueError):
                    spice.samples(path)

    def test_sweep_error_even_with_correct_endpoint(self):
        dc = [(i / 100, i / 200) for i in range(101)]
        ac = [(0.02, 0.5), (1, 0.5 / math.sqrt(2)), (50, 0.01)]
        tran = [(0, 0), (1, 0.5 * (1 - math.exp(-1))), (8, 0.5)]
        for status in ['PASS', 'FAIL']:
            with patch.object(spice, 'samples', side_effect=[dc, ac, tran]):
                self.assertEqual(spice.measure(Path(), 1, 0.5, 1, 1)['status'], status)
            dc[50] = (0.5, 0.3)

    def test_corner_failure_and_missing_output_block_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            for last, status, code in [({'status': 'FAIL'}, 'FAIL', 1), (OSError(), 'UNVERIFIED', 2)]:
                out = Path(tmp) / status
                with patch.object(sys, 'argv', ['test', '--ngspice', sys.executable, '--output', str(out)]), \
                     patch.object(spice, 'run_case', side_effect=[{'status': 'PASS'}] * 8 + [last]):
                    self.assertEqual(spice.main(), code)
                    result = json.loads((out / 'spice_baseline_results.json').read_text())
                    self.assertEqual(result['status'], status)


class TemChecks(unittest.TestCase):
    def test_mesh_and_control_required(self):
        row = dict(step_m=0.01, delay_s=tem.DISTANCE / tem.C, max_reflection=0, short_magnitude_error=0)
        fine = dict(row, step_m=0.005)
        self.assertTrue(tem.check([row, fine]))
        self.assertFalse(tem.check([row]))
        for invalid in [row, dict(delay_s=0), dict(short_magnitude_error=1), dict(max_reflection=0.02)]:
            self.assertFalse(tem.check([row, {**fine, **invalid}]))
        self.assertFalse(tem.check([dict(row, delay_s=row['delay_s'] * 0.992),
                                    dict(fine, delay_s=row['delay_s'] * 1.008)]))
