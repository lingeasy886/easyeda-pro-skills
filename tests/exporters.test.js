// Run the actual LCEDA invoke scripts in an async function with read-only API doubles.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const AsyncFunction = (async () => {}).constructor;

function exporter(skill, script) {
  const file = path.join(__dirname, '..', 'skills', `easyeda-pro-${skill}`, 'scripts', script);
  return new AsyncFunction('eda', fs.readFileSync(file, 'utf8'));
}

const manufacturing = exporter('bom-dfm', 'export_manufacturing.js');
const routing = exporter('pcb', 'export_pcb_routing_snapshot.js');
const schematic = exporter('schematic', 'verify_and_export.js');
const empty = { getAll: () => [] };
const file = () => new Blob(['sample']);

function pcb() {
  const layers = [1, 2];
  return {
    dmt_SelectControl: { getCurrentDocumentInfo: () => ({ uuid: 'pcb', parentProjectUuid: 'project', documentType: 3 }) },
    dmt_Board: { getCurrentBoardInfo: () => ({ uuid: 'board', pcb: { uuid: 'pcb' } }) },
    pcb_Layer: {
      getAllLayers: () => layers.map(id => ({ id })),
      getStackup: () => ({ layers: layers.map(layerId => ({ kind: 'copper', layerId })) }),
    },
    pcb_Document: { getCalculatingRatlineStatus: () => 'active', getRatlines: () => ({ items: [], hasMore: false }) },
    pcb_Drc: {
      checkDetailed: () => ({ state: 'passed', failedItems: 0, totalCount: 0, violations: [] }),
      getCurrentRuleConfiguration: () => ({}), getAllNetClasses: () => [], getNetRules: () => [],
    },
    pcb_ManufactureData: { getBomFile: file, getPickAndPlaceFile: file, getGerberFile: file },
    pcb_PrimitiveComponent: empty, pcb_PrimitiveLine: empty, pcb_PrimitiveVia: empty, pcb_PrimitivePad: empty,
    pcb_PrimitivePolyline: empty, pcb_PrimitiveFill: empty, pcb_PrimitivePour: empty,
    pcb_PrimitivePoured: empty, pcb_PrimitiveRegion: empty,
  };
}

test('native BOM uses default inclusion settings', async () => {
  const eda = pcb();
  let args;
  eda.pcb_ManufactureData.getBomFile = (...values) => { args = values; return file(); };
  await manufacturing(eda);
  assert.deepEqual(args, ['BOM', 'csv']);
});

test('routing reads component drill dimensions in mil and combines slot rotations', async () => {
  const eda = pcb();
  const pad = { getState_PrimitiveId: () => 'pad', getState_Designator: () => 'J1',
    getState_Layer: () => 12, getState_X: () => 0, getState_Y: () => 0, getState_Net: () => '',
    getState_PadNumber: () => '1', getState_Rotation: () => 30, getState_HoleRotation: () => 90,
    getState_Hole: () => ['SLOT', 20, 50] };
  eda.pcb_PrimitiveComponent = { getAll: () => [pad], getAllPinsByPrimitiveId: () => [pad] };
  eda.pcb_Primitive = { getPrimitivesBBox: () => ({ minX: -50, minY: -50, maxX: 50, maxY: 50 }) };
  const [p] = (await routing(eda)).pads;
  assert.deepEqual([p.holeType, p.holeMm, p.slotLengthMm, p.holeAngleDeg], ['SLOT', 0.508, 1.27, 120]);
});

test('manufacturing distinguishes SMT, THT and mixed pads without guessing malformed holes', async () => {
  const eda = pcb();
  const part = { getState_PrimitiveId: () => 'part', getState_AddIntoBom: () => true, getState_Layer: () => 1 };
  const capture = (...holes) => {
    eda.pcb_PrimitiveComponent = {
      getAll: () => [part], getAllPinsByPrimitiveId: () => holes.map(h => ({ getState_Hole: () => h })),
    };
    return manufacturing(eda);
  };
  for (const [holes, kind] of [[[null, 0], 'SMT'], [[['round', 1], { diameter: 2 }], 'THT'], [[0, 1], 'MIXED']]) {
    const { components: [component] } = await capture(...holes);
    assert.equal(component.mountType, kind);
    assert.equal(component.rotation, null);
    assert.equal(component.xMm, null);
  }
  for (const value of [[], {}, -1, NaN, false, '']) await assert.rejects(capture(value), /hole format/);
  part.getState_AddIntoBom = () => 'false';
  await assert.rejects(capture(null), /BOM membership/);
});

test('drill waiver evidence includes vias and standalone holes and preserves scan failure', async () => {
  const eda = pcb();
  eda.pcb_PrimitiveVia = { getAll: () => [{}] };
  eda.pcb_PrimitivePad = { getAll: () => [null, ['round', 1]].map(h => ({ getState_Hole: () => h })) };
  assert.deepEqual((await manufacturing(eda)).drillEvidence, { viaCount: 1, standaloneHolePadCount: 1 });
  delete eda.pcb_PrimitivePad;
  assert.equal((await manufacturing(eda)).drillEvidence, null);
});

test('both PCB exporters preserve incomplete ratline evidence and reject an active document switch', async () => {
  const eda = pcb();
  assert.equal((await manufacturing(eda)).electricalChecks.ratlines.zero, true);
  eda.pcb_Document.getRatlines = () => ({ total: 0, hasMore: true, items: [] });
  assert.equal((await manufacturing(eda)).electricalChecks.ratlines.zero, false);
  assert.equal((await routing(eda)).meta.ratlines.hasMore, true);
  for (const run of [routing, manufacturing]) {
    const api = pcb();
    api.pcb_Document.getRatlines = () => { api.dmt_SelectControl.getCurrentDocumentInfo = () => null; };
    await assert.rejects(run(api), /PCB changed/);
  }
});

test('routing exposes ambiguous rules and fails on unknown stackup layers', async () => {
  const eda = pcb();
  eda.pcb_Drc.getAllNetClasses = () => ['a', 'b'].map(name => ({ name, nets: ['SIG_A'] }));
  eda.pcb_Drc.getNetRules = () => [{ type: 'net', name: 'SIG_A' }];
  assert.equal((await routing(eda)).rules.evidenceGaps.length, 2);
  eda.pcb_Layer.getAllLayers = () => [];
  await assert.rejects(routing(eda), /stackup/);
});

test('routing resolves individual and nested rules and retains native poured paths', async () => {
  const eda = pcb();
  const member = { type: 'net', name: 'SIG_A', Track: null };
  const group = { type: 'netClass', name: 'signals', sub: [member], Track: 'wide' };
  eda.pcb_Drc.getAllNetClasses = () => [{ name: group.name, nets: [member.name] }];
  eda.pcb_Drc.getNetRules = () => [group, { type: 'net', name: 'SIG_B', 'Via Size': 'small' }];
  eda.pcb_Drc.getCurrentRuleConfiguration = () => ({ config: { Physics: {
    Track: { wide: { unit: 'mm', form: { status: 1, data: { 1: { minValue: 0.2 } } } } },
    'Via Size': { small: { unit: 'mil', form: { viaOuterdiameterMax: 20 } } },
  } } });
  const paths = [['R', 0, 1, 2, 3, 0, 0]];
  eda.pcb_PrimitivePoured = { getAll: () => [{
    getState_PrimitiveId: () => 'result', getState_PourPrimitiveId: () => 'parent', getState_Layer: () => 2,
    getState_PourFills: () => [{ fill: false, lineWidth: 0, path: { getSourceStrictComplex: () => paths } }],
  }] };
  const { rules, poured } = await routing(eda);
  assert.deepEqual(rules.evidenceGaps, []);
  assert.equal(rules.netRules.SIG_A.Track, 'wide');
  assert.equal(rules.netRules.SIG_B['Via Size'], 'small');
  assert.equal(rules.viaRules.small.diaMaxMm, 0.508);
  assert.equal(poured[0].pourId, 'parent');
  assert.deepEqual(poured[0].fills, [{ fill: false, lineWidth: 0, paths }]);
  member.Track = 'missing';
  assert.match((await routing(eda)).rules.evidenceGaps.join(' '), /Conflicting Track.*Unknown Track/);
});

test('schematic visits only its own sheets, restores the initial page and never saves or zooms', async () => {
  const visited = [];
  let active = 'first';
  const pages = ['first', 'second', 'other'].map(uuid => ({ uuid, parentSchematicUuid: uuid === 'other' ? 'b' : 'a' }));
  const result = await schematic({
    dmt_Schematic: { getAllSchematicPagesInfo: () => pages },
    dmt_SelectControl: { getCurrentDocumentInfo: () => ({ uuid: active, parentProjectUuid: 'project' }) },
    dmt_EditorControl: {
      openDocument: uuid => uuid, activateDocument: uuid => { active = uuid; visited.push(uuid); },
      waitForDocumentReady: () => true, save: () => visited.push('save'), zoomToAll: () => visited.push('zoom'),
    },
    sch_PrimitiveComponent: empty, sch_PrimitiveWire: empty, sch_PrimitiveRectangle: empty,
    sch_Drc: { check: () => [] }, sch_Netlist: { getNetlist: () => 'sample' }, sch_ManufactureData: { getPngFile: file },
  });
  assert.deepEqual(visited, ['first', 'second', 'first']);
  assert.deepEqual(result.pageStats.map(p => p.uuid), ['first', 'second']);
});
