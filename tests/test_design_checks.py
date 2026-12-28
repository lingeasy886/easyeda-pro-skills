"""Offline integration checks across the schematic and PCB skills."""
import base64
import copy
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile
import zlib

SKILLS = Path(__file__).resolve().parents[1] / 'skills'
SCH = SKILLS / 'easyeda-pro-schematic' / 'scripts'
PCB = SKILLS / 'easyeda-pro-pcb' / 'scripts'
sys.path[:0] = [str(SCH), str(PCB)]
import audit_schematic as sch
import compare_pcb_nets as pcb
import compare_drills as drills

NET = 'PROTEL NETLIST 2.0\n[\nDESIGNATOR\nU1\nFOOTPRINT\nSOIC\n]\n(\nSIG_A\nU1-1 A\nU1-2 B\n)\n'


def png():
    def chunk(kind, data):
        return len(data).to_bytes(4, 'big') + kind + data + zlib.crc32(kind + data).to_bytes(4, 'big')
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', bytes.fromhex('00000001000000010800000000'))
            + chunk(b'IDAT', zlib.compress(b'\0\xff')) + chunk(b'IEND', b''))


def schematic():
    page = dict(name='Circuit', uuid='sheet', parts=1, wires=1, boxes=[], geometryGaps=[],
                compOverlaps=[], labelBodyHits=[], orthBodyHits=[], flagInterference=[],
                microJogs=[], centerNetLabels=[], tightParallel=[])
    part = dict(page=page['name'], pageUuid=page['uuid'], primitiveId='part', desig='U1',
                name='IC', lcsc='', mfrPart='', addIntoBom=False, addIntoPcb=True,
                attributes=[['Value', 'IC']], pins=[['1', False], ['2', False], ['3', True]])
    return dict(projectUuid='project', schematicUuid='schematic', exportedAt='2026-01-01T00:00:00Z',
                pageStats=[page], bomRows=[part], bomCount=1, netlist=NET, drc=[],
                pngZipBase64=base64.b64encode(png()).decode())


def routing():
    meta = dict(projectUuid='project', pcbUuid='pcb', copperLayers=[{'id': 1}, {'id': 2}],
                trackSegmentCount=1, viaCount=0, padCount=0, componentCount=0, pourCount=0,
                pouredCount=0, copperFillCount=0, ratlineTotal=0,
                ratlines=dict(calculation='active', hasMore=False, sampleCount=0))
    track = dict(id='track', net='SIG_A', layer=1, x1=0, y1=0, x2=5, y2=0, widthMm=0.2)
    rule = dict(isDefault=True, minMm=0.15, maxMm=0.5)
    return dict(meta=meta, rules={'trackRules': {'default': rule}, 'evidenceGaps': []}, tracks=[track],
                pads=[], vias=[], components=[], pours=[], cutouts=[], copperFills=[])


class DesignChecks(unittest.TestCase):
    def test_probe_isolation_requires_unique_positions_and_disjoint_nets(self):
        identity = dict(projectUuid='project', pcbUuid='pcb')
        pads = [dict(desig='J1', pad='', x=x, y=0, net='', plated=False, holeMm=1) for x in (0, 2.54)]
        pads.append(dict(desig='J1', pad='1', x=5.08, y=0, net='SIG_A'))
        rows = [['J1_999', 'a', 0, 0], ['J1_999', 'b', 100, 0], ['J1_1', 'c', 200, 0]]
        doc = dict(lengthUnit='mil', pins=dict(fields=['PIN_NAME', 'NET_NAME', 'PIN_X', 'PIN_Y'], rows=rows))
        def check():
            return pcb.probe_connections(doc, {'J1_1': 'SIG_A'}, dict(identity, padCount=3), dict(meta=identity, pads=pads))
        self.assertEqual(check(), {'J1_1': 'c'})
        for alias, x in [('a', 100), ('c', 100), ('b', 101), ('b', 0)]:
            rows[1][1:3] = [alias, x]
            with self.assertRaises(ValueError):
                check()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def write(self, name, obj):
        path = self.root / name
        path.write_text(json.dumps(obj), encoding='utf-8')
        return path

    def run_cli(self, code, *args):
        result = subprocess.run([sys.executable, *args], text=True, capture_output=True)
        self.assertNotIn('Traceback', result.stderr)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)

    def test_netlist_readers_agree(self):
        path = self.root / 'circuit.net'
        path.write_bytes(NET.replace('\n', '\r\r\n').encode())
        self.assertEqual(len(pcb.schematic(path)[1]), 2)
        self.assertEqual(sch.parse_protel2(path.read_bytes().decode())[1]['SIG_A'], ['U1-1', 'U1-2'])
        for bad in [NET[:-2], NET + '(\nSIG_A\nU1-3\n)', NET + '(\nSIG_B\n)',
                    NET.replace('U1-2', 'U1-1'), NET + 'unexpected']:
            path.write_text(bad, encoding='utf-8')
            with self.subTest(bad=bad):
                self.assertRaises(ValueError, pcb.schematic, path)
                self.assertRaises(ValueError, sch.parse_protel2, bad)

    def test_baseline_identity_order_and_components(self):
        before = schematic()
        after = copy.deepcopy(before)
        self.assertRaises(ValueError, sch.compare_snapshots, before, after)
        after.update(projectUuid='other', exportedAt='2026-01-02T00:00:00Z')
        after['bomRows'][0]['pins'][-1][1] = False
        after['bomRows'][0]['attributes'][0][1] = 'changed'
        result = sch.compare_snapshots(before, after)
        for key in ['identity_match', 'pin_nc_match', 'bom_exact_match']:
            self.assertFalse(result[key])
        self.assertRaises(ValueError, sch.compare_snapshots, after, before)

    def test_visual_cli(self):
        before = schematic()
        baseline = self.write('before.json', dict(ok=True, value=before))
        after = dict(before, exportedAt='2026-01-02T00:00:00Z')
        for case, text, code in [('ok', NET, 0), ('renamed', NET.replace('SIG_A', 'SIG_B'), 1),
                                 ('rewired', NET.replace('U1-2', 'U1-3'), 1), ('missing', NET, 1)]:
            after['netlist'] = text
            if case == 'missing':
                del after['pageStats'][0]['geometryGaps']
            capture = self.write('after.json', dict(ok=True, value=after))
            out = self.root / case
            self.run_cli(code, SCH / 'audit_schematic.py', capture, '--out-dir', out,
                         '--baseline', baseline, '--check-lcsc')
            evidence = out / 'review-input.json'
            self.assertEqual(evidence.exists(), code == 0)
            if not code:
                self.assertTrue(json.loads(evidence.read_text())['parity']['pin_nc_match'])

    def test_non_circuit_sheet(self):
        v = schematic()
        v.update(bomRows=[], bomCount=0, netlist=NET.split('[')[0])
        v['pageStats'][0].update(parts=0, wires=0)
        self.run_cli(0, SCH / 'audit_schematic.py', self.write('page.json', dict(ok=True, value=v)),
                     '--out-dir', self.root / 'overview')

    def test_png_evidence(self):
        for case, data, code in [('valid', png(), 0), ('signature', png()[:8], 1),
                                 ('truncated', png()[:-1], 1), ('crc', png()[:-1] + b'\0', 1)]:
            archive = io.BytesIO()
            with zipfile.ZipFile(archive, 'w') as zf:
                zf.writestr('sheet.png', data)
            for kind, payload in [('raw', data), ('zip', archive.getvalue())]:
                v = dict(schematic(), pngZipBase64=base64.b64encode(payload).decode())
                self.run_cli(code, SCH / 'audit_schematic.py', self.write('page.json', dict(ok=True, value=v)),
                             '--out-dir', self.root / (kind + case))

    def test_incomplete_pin_or_attribute_evidence(self):
        for update in [dict(pins=[]), dict(pins=[['1', True], ['2', False]]), dict(attributes=[['Value']])]:
            v = schematic()
            v['bomRows'][0].update(update)
            self.assertRaises(ValueError, sch.parity_inputs, v)

    def audit(self, snap, spec=None, code=0):
        report = self.root / 'report.json'
        report.unlink(missing_ok=True)
        args = [] if spec is None else ['--spec', self.write('spec.json', spec)]
        self.run_cli(code, PCB / 'audit_routing_quality.py', self.write('pcb.json', snap),
                     '--out', report, *args)
        return json.loads(report.read_text(encoding='utf-8'))

    def test_independent_repeat_capture(self):
        snap = routing()
        snap['meta']['exportedAt'] = '2025-01-01T00:00:00.000Z'
        first = self.write('first.json', snap)
        for stamp, width, code in [('00', 0.2, 1), ('01', 0.2, 0), ('02', 0.25, 1)]:
            snap['meta']['exportedAt'] = f'2025-01-01T00:00:{stamp}.000Z'
            snap['tracks'][0]['widthMm'] = width
            self.run_cli(code, PCB / 'audit_routing_quality.py', self.write('second.json', snap), '--repeat-of', first)

    def test_routing_without_layer_assumptions(self):
        snap = routing()
        snap['meta']['copperLayers'].append({'id': 16})
        report = self.audit(snap)
        self.assertIsNone(report['craftsmanship']['referenceSplitCandidatesCount'])
        self.assertEqual(report['details']['powerRoutingSummary']['powerLayerIds'], [])
        snap['poured'] = []
        for i, net in enumerate(['GND', 'AGND']):
            snap['pours'].append(dict(id=net, net=net, layer=2, bbox=dict(minX=i*2, maxX=i*2+2, minY=-1, maxY=1)))
            region = dict(fill=True, lineWidth=0, paths=[['R', i*2, 1, 2, 2, 0, 0]])
            snap['poured'].append(dict(pourId=net, layer=2, fills=[region]))
        snap['meta'].update(pourCount=2, pouredCount=2)
        pair = dict(signal=1, reference=2, mmPerUnit=1, yAxis='up')
        report = self.audit(snap, dict(powerLayerIds=[16], referenceLayerPairs=[pair]))
        self.assertEqual(report['details']['referenceSplitCandidates'][0]['refsCrossed'], ['AGND', 'GND'])
        self.assertEqual(report['craftsmanship']['referenceSplitCandidatesCount'], 1)
        self.assertEqual(report['details']['powerRoutingSummary']['powerLayerIds'], [16])

    def test_actual_pour_holes_and_missing_evidence(self):
        snap = routing()
        snap['meta'].update(pourCount=1, pouredCount=1)
        snap['pours'] = [dict(id='parent', layer=2, net='GND', bbox=None)]
        fills = [dict(fill=True, lineWidth=0, paths=[[0, -2, 'L', 12, -2, 12, 2, 0, 2]])]
        snap['poured'] = [dict(layer=2, pourId='parent', fills=fills)]
        pair = dict(signal=1, reference=2, mmPerUnit=0.5, yAxis='down')
        spec = dict(referenceLayerPairs=[pair])
        self.assertEqual(self.audit(snap, spec)['details']['referenceSplitCandidates'], [])
        hole = ['R', 2.2, -1, 0.1, 2, 0, 0]
        fills.append(dict(fill=False, lineWidth=0, paths=[hole]))
        hit = self.audit(snap, spec)['details']['referenceSplitCandidates'][0]
        self.assertAlmostEqual(hit['uncoveredFractions'][0][0], 0.22)
        self.assertAlmostEqual(hit['uncoveredFractions'][0][1], 0.23)
        hole[1:4] = [-1, -1, 20]
        self.assertEqual(self.audit(snap, spec)['details']['referenceSplitCandidates'][0]['refsCrossed'], [])
        hole[0] = 'ARC'
        self.assertIsNone(self.audit(snap, spec, 1)['craftsmanship']['referenceSplitCandidatesCount'])
        del snap['poured']
        self.assertTrue(self.audit(snap, spec, 1)['ruleCompliance']['evidenceGaps'])

    def test_reference_margin_and_wrong_single_net(self):
        snap = routing()
        snap['meta'].update(pourCount=1, pouredCount=1)
        snap['pours'] = [dict(id='parent', layer=2, net='GND', bbox=None)]
        fills = [dict(fill=True, lineWidth=0, paths=[['R', -1, 1, 7, 2, 0, 0]]),
                 dict(fill=False, lineWidth=0, paths=[['R', 2, 0.35, 0.05, 0.2, 0, 0]])]
        snap['poured'] = [dict(layer=2, pourId='parent', fills=fills)]
        pair = dict(signal=1, reference=2, mmPerUnit=1, yAxis='up', allowedNets=['AGND'])
        spec = dict(referenceLayerPairs=[pair])
        result = self.audit(snap, spec)['details']
        self.assertEqual(result['referenceSplitCandidates'][0]['unexpectedNets'], ['GND'])
        self.assertFalse(result['referenceEdgeCandidates'])
        pair.update(allowedNets=['GND'], edgeMarginMm=0.06)
        result = self.audit(snap, spec)['details']
        self.assertFalse(result['referenceSplitCandidates'])
        self.assertAlmostEqual(result['referenceEdgeCandidates'][0]['edgeClearanceMm'], 0.05)
        pair['edgeMarginMm'] = 0
        fills[1]['paths'][0][2] = 0.25
        self.assertLess(self.audit(snap, spec)['details']['referenceEdgeCandidates'][0]['edgeClearanceMm'], 0)
        for bad in [dict(edgeMarginMm=-1), dict(edgeMarginMm=0, allowedNets=[])]:
            pair.update(bad)
            self.assertIsNone(self.audit(snap, spec, 1)['craftsmanship']['referenceEdgeCandidatesCount'])

    def test_native_drill_files(self):
        snap = routing()
        snap['meta'].update(padCount=1, viaCount=1)
        snap['rules']['otherSpacing'] = dict(hole2HoleMm=0.2)
        snap['pads'] = [dict(id='pad', x=0, y=0, holeType='SLOT', holeMm=0.4, slotLengthMm=2.4,
                             holeAngleDeg=90, holeOffsetMil=[0, 0], plated=True, isTh=True)]
        snap['vias'] = [dict(id='via', x=0, y=1.6, drillMm=0.4)]
        header = ';TYPE=PLATED\nM48\nMETRIC,LZ,0000.00000\nT01C0.40000\n%\nG05\nG90\nT01\n'
        slot, via = 'X0.0Y1.0G85X0.0Y-1.0\n', 'X0.0Y1.6\n'
        archive = self.root / 'drills.zip'
        def check(data, subset=via):
            with zipfile.ZipFile(archive, 'w') as z:
                z.writestr('Drill_PTH_Through.DRL', header+data+'M30')
                z.writestr('Drill_PTH_Through_Via.DRL', header+subset+'M30')
            return drills.compare(snap, archive, 0.001)
        result = check(slot+via)
        self.assertTrue(result['complete'])
        self.assertAlmostEqual(result['minGapMm'], 0.2)
        self.assertFalse(result['violations'])
        self.assertFalse(check(slot+via, slot)['complete'])
        self.assertTrue(check(slot+via+via)['ambiguous'])
        self.assertTrue(check(slot)['missing'])
        self.assertTrue(check(slot+via+'X0.0Y2.1\n')['violations'])
        for bad in ['G91\n', 'X0Y1\n', 'T02\n']:
            with self.assertRaises(ValueError):
                check(slot+bad)

    def test_named_net_limits(self):
        snap = routing()
        snap['vias'] = [dict(id='via', net='SIG_A', x=6, y=6, drillMm=0.3, diaMm=0.6)]
        snap['meta']['viaCount'] = 1
        snap['rules']['trackRules']['wide'] = dict(minMm=0.3, maxMm=0.5)
        snap['rules']['netRules'] = {'SIG_A': {'Track': 'wide', 'Via Size': 'small'}}
        snap['rules']['viaRules'] = {'small': dict(drillMinMm=0.2, drillMaxMm=0.4, diaMinMm=0.4, diaMaxMm=0.5)}
        result = self.audit(snap, code=1)['ruleCompliance']
        self.assertEqual((result['trackWidthViolations'], result['viaSizeViolations']), (1, 1))
        self.assertEqual(result['evidenceGaps'], [])

    def test_zero_ratline_evidence(self):
        for change in [None, {'hasMore': True}, {'sampleCount': 1}, {'calculation': 'inactive'}]:
            snap = routing()
            if change:
                snap['meta']['ratlines'].update(change)
            else:
                del snap['meta']['ratlines']
            self.assertFalse(self.audit(snap, code=1)['ruleCompliance']['ratlinesZero'])

    def test_missing_rules_and_unknown_constraints(self):
        for spec in [dict(powerLayerIds=[3]), dict(zeroViaNets=['SIG_B']),
                     dict(referenceLayerPairs=[dict(signal=1, reference=2)])]:
            self.assertTrue(self.audit(routing(), spec, 1)['ruleCompliance']['evidenceGaps'])
        snap = routing()
        snap['rules'] = {}
        snap['meta']['trackSegmentCount'] = 0
        gaps = self.audit(snap, code=1)['ruleCompliance']['evidenceGaps']
        self.assertIn('Missing or invalid rules.evidenceGaps', gaps)
        self.assertIn('Missing or inconsistent trackSegmentCount', gaps)
        self.assertTrue(any('width limits' in gap for gap in gaps))

    def test_rule_resolution_record_required(self):
        for value in (None, False, {}, '', [' '], [None], [{}]):
            snap = routing()
            if value is None:
                del snap['rules']['evidenceGaps']
            else:
                snap['rules']['evidenceGaps'] = value
            gaps = self.audit(snap, code=1)['ruleCompliance']['evidenceGaps']
            self.assertIn('Missing or invalid rules.evidenceGaps', gaps)

    def test_invalid_routing_config_blocks_with_report(self):
        for spec in [[], dict(zeroViaNet=[]), dict(zeroViaNets=''), dict(gndNets=[{}]),
                     dict(powerLayerIds=[True]), dict(primaryRoutingLayer=False),
                     dict(referenceLayerPairs=[{}]), dict(referenceLayerPairs=[dict(signal=True, reference=2)]),
                     dict(domainClearances=[None]), dict(domainClearances=[dict(name='gap', netsA='SIG_A')]),
                     dict(stitchingZones={}), dict(differentialPairs=None),
                     dict(differentialPairs=[dict(positive='TX', negative='RX', maxSkew=1)])]:
            with self.subTest(spec=spec):
                self.assertTrue(self.audit(routing(), spec, 1)['ruleCompliance']['evidenceGaps'])

    def test_clearance_requires_measurable_geometry(self):
        snap = routing()
        snap['tracks'].append(dict(snap['tracks'][0], id='other', net='SIG_B', layer=2, y1=1, y2=1))
        snap['meta']['trackSegmentCount'] = 2
        spec = dict(domainClearances=[dict(name='isolation', netsA=['SIG_A'], netsB=['SIG_B'], minClearanceMm=0.5)])
        self.assertFalse(self.audit(snap, spec, 1)['ruleCompliance']['domainClearances'][0]['passed'])
        snap['tracks'][1]['layer'] = 1
        self.assertTrue(self.audit(snap, spec)['ruleCompliance']['domainClearances'][0]['passed'])
        for limit in (0, -1, '0.1', True, None):
            spec['domainClearances'][0]['minClearanceMm'] = limit
            self.assertTrue(self.audit(snap, spec, 1)['ruleCompliance']['evidenceGaps'])

    def test_pair_requires_two_routed_nets(self):
        for a, b in [('TX', 'RX'), ('SIG_A', 'SIG_B'), ('SIG_A', 'SIG_A')]:
            report = self.audit(routing(), dict(differentialPairs=[dict(positive=a, negative=b)]), 1)
            self.assertFalse(report['details']['differentialPairChecks'][0]['passed'])

    def test_pair_segment_union_and_limits(self):
        snap = routing()
        track = snap['tracks'][0]
        for i, (x1, x2) in enumerate([(0, 2), (5, 2)]):
            snap['tracks'].append(dict(track, id=str(i), net='SIG_B', x1=x1, x2=x2, y1=0.4, y2=0.4))
        snap['meta']['trackSegmentCount'] = 3
        pair = dict(positive='SIG_A', negative='SIG_B', minParallelPct=100, maxSkewMm=0, maxPairGapMm=0.5)
        spec = dict(differentialPairs=[pair])
        check = self.audit(snap, spec)['details']['differentialPairChecks'][0]
        self.assertEqual(check['pairedParallelPct'], 100)
        self.assertFalse(check['reviewReasons'])
        incomplete = dict(differentialPairs=[dict(positive='SIG_A', negative='SIG_B', maxSkewMm=0)])
        self.assertTrue(self.audit(snap, incomplete)['details']['differentialPairChecks'][0]['reviewReasons'])
        for change in [dict(minParallelPct=101), dict(maxSkewMm=-1), dict(maxViaCountDiff=0.5),
                       dict(maxPairGapMm=0), dict(maxPairGapMm='1'), dict(maxUnpairedMm=-1),
                       dict(maxViasPerNet=1.5)]:
            bad = dict(differentialPairs=[dict(pair, **change)])
            self.assertTrue(self.audit(snap, bad, 1)['ruleCompliance']['evidenceGaps'])
        snap['tracks'][1]['layer'] = 2
        pair['minParallelPct'] = 0
        self.assertFalse(self.audit(snap, spec, 1)['details']['differentialPairChecks'][0]['sameLayers'])

    def test_pair_checks_both_sides_and_locates_unmatched_tail(self):
        snap = routing()
        snap['tracks'].append(dict(snap['tracks'][0], id='other', net='SIG_B', x2=6, y1=0.4, y2=0.4))
        snap['meta']['trackSegmentCount'] = 2
        for positive, negative, side in [('SIG_A', 'SIG_B', 'negative'), ('SIG_B', 'SIG_A', 'positive')]:
            pair = dict(positive=positive, negative=negative, maxPairGapMm=0.4)
            for limit in [dict(maxUnpairedMm=0.9), dict(minParallelPct=90)]:
                spec = dict(differentialPairs=[dict(pair, **limit)])
                check = self.audit(snap, spec, 1)['details']['differentialPairChecks'][0]
                self.assertFalse(check['passed'])
                self.assertAlmostEqual(check['pairedParallelPct'], 83.3333)
                self.assertEqual(check[side + 'UnpairedMm'], 1)
                self.assertEqual(check[side + 'UnpairedSegments'], [
                    dict(layer=1, start=[5, 0.4], end=[6, 0.4], lengthMm=1)])

    def test_primary_layer_and_rule_evidence(self):
        snap = routing()
        field = 'longSecondaryBridgesCount'
        self.assertIsNone(self.audit(snap)['craftsmanship'][field])
        self.assertEqual(self.audit(snap, dict(primaryRoutingLayer=2))['craftsmanship'][field], 0)
        self.assertTrue(self.audit(snap, dict(primaryRoutingLayer=3), 1)['ruleCompliance']['evidenceGaps'])
        snap['rules']['evidenceGaps'] = ['ambiguous class']
        self.assertIn('ambiguous class', self.audit(snap, code=1)['ruleCompliance']['evidenceGaps'])

    def test_stitching_zone_requires_ground_and_valid_geometry(self):
        snap = routing()
        snap['vias'] = [dict(id='via', net='GND', x=6, y=6, drillMm=0.3, diaMm=0.6)]
        snap['meta']['viaCount'] = 1
        snap['rules'].update(viaSize=dict(drillMinMm=0.2, diaMinMm=0.4), otherSpacing=dict(hole2HoleMm=0.2))
        zone = dict(center=[6, 6], radiusMm=1, minViaCount=1)
        for bad in [zone, dict(zone, net='SIG_A'), dict(zone, net='GND', minViaCount=0.5),
                    dict(zone, net='GND', minX=0), dict(zone, net='GND', radiusMm=-1)]:
            self.assertTrue(self.audit(snap, dict(stitchingZones=[bad]), 1)['ruleCompliance']['evidenceGaps'])
        for valid in [dict(zone, net='GND'), dict(net='GND', minX=5, maxX=7, minY=5, maxY=7, minViaCount=1)]:
            result = self.audit(snap, dict(stitchingZones=[valid]))['craftsmanship']['stitchingZoneChecks'][0]
            self.assertEqual((result['matchedAllNetVias'], result['matchedPureStitchingVias']), (1, 0))

    def test_drill_evidence(self):
        snap = routing()
        snap['pads'] = [dict(isTh=True, net='GND', desig='J1', pad='1', x=8, y=8, layer=12,
                             minX=7, minY=7, maxX=9, maxY=9)]
        snap['meta']['padCount'] = 1
        self.assertTrue(self.audit(snap, code=1)['ruleCompliance']['evidenceGaps'])
        snap['pads'][0].update(holeMm=0.8, holeType='ROUND', holeOffsetMil=[0, 0])
        snap['vias'] = [dict(id='via', net='GND', x=6, y=6, drillMm=0.3, diaMm=0.6)]
        snap['meta']['viaCount'] = 1
        self.assertEqual(len(self.audit(snap, code=1)['ruleCompliance']['evidenceGaps']), 2)
        snap['rules'].update(viaSize=dict(drillMinMm=0.2, diaMinMm=0.4), otherSpacing=dict(hole2HoleMm=0.2))
        self.assertFalse(self.audit(snap)['ruleCompliance']['evidenceGaps'])
        pad = snap['pads'][0]
        pad.update(holeType='SLOT', slotLengthMm=5.2, holeAngleDeg=45)
        self.assertEqual(self.audit(snap, code=1)['ruleCompliance']['hole2HoleViolations'], 1)
        pad['holeAngleDeg'] = 135
        self.assertEqual(self.audit(snap)['ruleCompliance']['hole2HoleViolations'], 0)
        for change in [dict(holeAngleDeg=None), dict(holeAngleDeg=0, holeType='RECT'),
                       dict(holeType='ROUND', holeOffsetMil=[1, 1])]:
            pad.update(change)
            self.assertTrue(self.audit(snap, code=1)['ruleCompliance']['evidenceGaps'])

    def test_via_in_smd_pad_layer_policy(self):
        snap = routing()
        snap['pads'] = [dict(isTh=False, net='SIG_A', desig='U1', pad='1', x=6, y=6, layer=1,
                             minX=5.5, minY=5.5, maxX=6.5, maxY=6.5)]
        snap['vias'] = [dict(id='via', net='SIG_A', x=6, y=6, drillMm=0.2, diaMm=0.4)]
        snap['meta'].update(padCount=1, viaCount=1)
        snap['rules'].update(viaSize=dict(drillMinMm=0.2, diaMinMm=0.4), otherSpacing=dict(hole2HoleMm=0.2))
        # 2-layer board: default disallows via-in-SMD-pad
        res_2l = self.audit(snap, code=1)['ruleCompliance']
        self.assertFalse(res_2l['viaInSmdPadAllowedPolicy'])
        self.assertEqual((res_2l['viaInSmdPad'], res_2l['viaInSmdPadAllowed']), (1, 0))
        # 2-layer board with explicit operator confirmation (allowViaInPad=True): allows same-net
        res_2l_ok = self.audit(snap, dict(allowViaInPad=True))['ruleCompliance']
        self.assertTrue(res_2l_ok['viaInSmdPadAllowedPolicy'])
        self.assertEqual((res_2l_ok['viaInSmdPad'], res_2l_ok['viaInSmdPadAllowed']), (0, 1))
        # 6-layer board: default allows same-net via-in-SMD-pad
        snap6 = copy.deepcopy(snap)
        snap6['meta']['copperLayers'] = [{'id': i} for i in (1, 15, 16, 17, 18, 2)]
        res_6l = self.audit(snap6)['ruleCompliance']
        self.assertTrue(res_6l['viaInSmdPadAllowedPolicy'])
        self.assertEqual((res_6l['viaInSmdPad'], res_6l['viaInSmdPadAllowed']), (0, 1))
        # 6-layer board with explicit allowViaInPad=False: disallows same-net
        res_6l_no = self.audit(snap6, dict(allowViaInPad=False), code=1)['ruleCompliance']
        self.assertFalse(res_6l_no['viaInSmdPadAllowedPolicy'])
        self.assertEqual((res_6l_no['viaInSmdPad'], res_6l_no['viaInSmdPadAllowed']), (1, 0))
        # Cross-net via-in-SMD-pad ALWAYS fails even on 6-layer board
        snap6['vias'][0]['net'] = 'GND'
        res_6l_cross = self.audit(snap6, code=1)['ruleCompliance']
        self.assertEqual((res_6l_cross['viaInSmdPad'], res_6l_cross['viaInSmdPadAllowed']), (1, 0))
        # Invalid allowViaInPad type produces an evidence gap
        self.assertTrue(self.audit(snap, dict(allowViaInPad='yes'), code=1)['ruleCompliance']['evidenceGaps'])
