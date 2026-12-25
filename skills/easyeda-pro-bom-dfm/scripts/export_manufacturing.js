/**
 * easyeda-pro-bom-dfm — read-only PCB manufacturing snapshot exporter.
 *
 * Run against the user's active, saved PCB:
 *   env -u ELECTRON_RUN_AS_NODE "<LCEDA-Pro>" invoke --session <ID> \
 *     --code-file <SKILL_DIR>/scripts/export_manufacturing.js > export.json
 *
 * The script never switches tabs, imports, edits, rebuilds pours or saves.
 * It returns structured PCB component data plus the official native BOM,
 * CPL (pick-and-place) and Gerber ZIP payloads as base64 for local decoding.
 */

const doc = await eda.dmt_SelectControl.getCurrentDocumentInfo();
if (doc?.documentType !== 3 || !doc.uuid) {
  throw new Error('Activate and save the intended PCB before exporting manufacturing data.');
}

const safe = async (fn, fallback = null) => {
  try {
    const v = await fn();
    return v === undefined ? fallback : v;
  } catch (e) {
    return fallback;
  }
};
const safeSync = (fn, fallback = null) => {
  try {
    const v = fn();
    return v === undefined ? fallback : v;
  } catch (e) {
    return fallback;
  }
};
const plain = (value, fallback) => {
  try {
    return value == null ? fallback : JSON.parse(JSON.stringify(value));
  } catch (e) {
    return fallback;
  }
};

async function filePayload(file) {
  if (!(file instanceof Blob)) {
    return { ok: false, error: 'API did not return a Blob/File.' };
  }
  const bytes = new Uint8Array(await file.arrayBuffer());
  const chunks = [];
  const CHUNK = 0x8000;
  for (let i = 0; i < bytes.length; i += CHUNK) {
    chunks.push(String.fromCharCode.apply(null, bytes.subarray(i, i + CHUNK)));
  }
  return {
    ok: bytes.length > 0,
    name: file.name || '',
    size: bytes.length,
    type: file.type || '',
    base64: chunks.length ? btoa(chunks.join('')) : '',
  };
}

function layerNumber(layer) {
  if (typeof layer !== 'number' && (typeof layer !== 'string' || !layer.trim())) return null;
  const n = Number(layer);
  return Number.isInteger(n) ? n : null;
}
function layerName(layerId) {
  if (layerId === 1) return 'top';
  if (layerId === 2) return 'bottom';
  return layerId == null ? 'unknown' : `layer-${layerId}`;
}
function holeSize(pad) {
  const h = pad.getState_Hole();
  if (h == null) return 0;
  // Native units: only the presence of a hole is used for assembly classification.
  const raw = Array.isArray(h) ? h[1] : typeof h === 'object'
    ? h.diameter ?? h.size ?? h.hole ?? h.width ?? h.value : h;
  if ((typeof raw !== 'number' && typeof raw !== 'string') || !String(raw).trim() ||
      !Number.isFinite(Number(raw)) || Number(raw) < 0) throw new Error('Unknown pad hole format');
  return Number(raw);
}

const current = await eda.dmt_SelectControl.getCurrentDocumentInfo();
if (current?.documentType !== 3 || current.uuid !== doc.uuid) {
  throw new Error('The active PCB changed before export started; activate the intended PCB and retry.');
}

const project = await safe(() => eda.dmt_Project.getCurrentProjectInfo(), null);
const board = await safe(() => eda.dmt_Board.getCurrentBoardInfo(), null);
const stackup = await safe(() => eda.pcb_Layer.getStackup(), null);

// ---- Structured PCB components (the BOM/CPL verification reference) ----
const components = [];
for (const c of await eda.pcb_PrimitiveComponent.getAll()) {
  if ((await eda.dmt_SelectControl.getCurrentDocumentInfo())?.uuid !== doc.uuid) {
    throw new Error('The active PCB changed during export; discard these results and retry.');
  }
  const pads = await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(c.getState_PrimitiveId());
  if (!Array.isArray(pads)) throw new Error('Cannot read PCB component pads');
  let holePads = 0;
  let smdPads = 0;
  const padRecords = [];
  for (const p of pads || []) {
    const hole = holeSize(p);
    if (hole > 0) holePads += 1;
    else smdPads += 1;
    padRecords.push({
      number: safeSync(() => p.getState_PadNumber(), ''),
      net: safeSync(() => p.getState_Net(), ''),
      layer: layerNumber(safeSync(() => p.getState_Layer(), null)),
      hole,
      metallization: safeSync(() => p.getState_Metallization(), null),
      x: safeSync(() => p.getState_X(), null),
      y: safeSync(() => p.getState_Y(), null),
    });
  }
  let mountType = 'UNKNOWN';
  if (pads && pads.length > 0) {
    if (holePads > 0 && smdPads > 0) mountType = 'MIXED';
    else if (holePads > 0) mountType = 'THT';
    else mountType = 'SMT';
  }
  const layerId = layerNumber(safeSync(() => c.getState_Layer(), null));
  const xRaw = safeSync(() => c.getState_X());
  const yRaw = safeSync(() => c.getState_Y());
  const addIntoBom = c.getState_AddIntoBom();
  if (typeof addIntoBom !== 'boolean') throw new Error('Cannot determine BOM membership');
  components.push({
    ref: safeSync(() => c.getState_Designator(), ''),
    name: safeSync(() => c.getState_Name(), ''),
    footprint: safeSync(() => c.getState_Footprint()?.name, '') || '',
    layerId,
    layer: layerName(layerId),
    xMm: Number.isFinite(xRaw) ? xRaw * 0.0254 : null,
    yMm: Number.isFinite(yRaw) ? yRaw * 0.0254 : null,
    rotation: safeSync(() => c.getState_Rotation()),
    supplier: safeSync(() => c.getState_Supplier(), '') || '',
    supplierId: safeSync(() => c.getState_SupplierId(), '') || '',
    manufacturer: safeSync(() => c.getState_Manufacturer(), '') || '',
    manufacturerId: safeSync(() => c.getState_ManufacturerId(), '') || '',
    addIntoBom,
    uniqueId: safeSync(() => c.getState_UniqueId(), '') || '',
    primitiveId: safeSync(() => c.getState_PrimitiveId(), '') || '',
    mountType,
    padCount: pads ? pads.length : 0,
    holePadCount: holePads,
    smdPadCount: smdPads,
    pads: padRecords,
    otherProperty: plain(safeSync(() => c.getState_OtherProperty(), {}), {}),
  });
}

// Missing API evidence must never enable a drill-file waiver.
const drillEvidence = await safe(async () => {
  const vias = await eda.pcb_PrimitiveVia.getAll();
  const pads = await eda.pcb_PrimitivePad.getAll();
  if (!Array.isArray(vias) || !Array.isArray(pads)) return null;
  return { viaCount: vias.length, standaloneHolePadCount: pads.filter(p => holeSize(p) > 0).length };
});

// ---- DRC and ratlines (release preconditions) ----
const ruleConfiguration = await safe(() => eda.pcb_Drc.getCurrentRuleConfigurationName(), null);
const drc = await safe(() => eda.pcb_Drc.checkDetailed({ includeGroups: true }), null);
const ratlineCalculation = await safe(() => eda.pcb_Document.getCalculatingRatlineStatus(), null);
const ratlinePage = await safe(() => eda.pcb_Document.getRatlines({ limit: 20 }), null);
const ratlineItems = ratlinePage?.items;
const ratlineCount = ratlinePage?.total ?? (ratlinePage?.hasMore === false && Array.isArray(ratlineItems) ? ratlineItems.length : null);
const noRatlines = ratlineCalculation === 'active' && ratlineCount === 0 && ratlinePage?.hasMore === false &&
  Array.isArray(ratlineItems) && ratlineItems.length === 0;
const drcPassed = Boolean(
  drc && drc.state === 'passed' && drc.failedItems === 0 && drc.totalCount === 0 &&
  Array.isArray(drc.violations) && drc.violations.length === 0
);

// ---- Official native manufacturing exports ----
const exportErrors = [];
let nativeBom = null;
try {
  // Explicit 'yes' can exclude the checked parts. Verify default output against the snapshot.
  const file = await eda.pcb_ManufactureData.getBomFile('BOM', 'csv');
  nativeBom = await filePayload(file);
  if (!nativeBom.ok) exportErrors.push(`Native BOM export failed: ${nativeBom.error || 'empty file'}`);
} catch (e) {
  exportErrors.push(`Native BOM export threw: ${String(e)}`);
  nativeBom = { ok: false, error: String(e) };
}

let nativeCpl = null;
try {
  const file = await eda.pcb_ManufactureData.getPickAndPlaceFile('CPL', 'csv', 'mm');
  nativeCpl = await filePayload(file);
  if (!nativeCpl.ok) exportErrors.push(`Native CPL export failed: ${nativeCpl.error || 'empty file'}`);
} catch (e) {
  exportErrors.push(`Native CPL export threw: ${String(e)}`);
  nativeCpl = { ok: false, error: String(e) };
}

let gerber = null;
try {
  const file = await eda.pcb_ManufactureData.getGerberFile(
    'Gerber',
    false,
    'mm',
    { integerNumber: 4, decimalNumber: 5 },
    {
      metallicDrillingInformation: true,
      nonMetallicDrillingInformation: true,
      drillTable: true,
      flyingProbeTestingFile: true,
    }
  );
  gerber = await filePayload(file);
  if (!gerber.ok) exportErrors.push(`Native Gerber export failed: ${gerber.error || 'empty file'}`);
} catch (e) {
  exportErrors.push(`Native Gerber export threw: ${String(e)}`);
  gerber = { ok: false, error: String(e) };
}

const after = await eda.dmt_SelectControl.getCurrentDocumentInfo();
if (after?.uuid !== doc.uuid || after?.parentProjectUuid !== doc.parentProjectUuid) {
  throw new Error('The active PCB changed during export; discard these results and retry.');
}

return {
  schemaVersion: 1,
  exportedAt: new Date().toISOString(),
  source: 'easyeda-pro-cli',
  project: {
    uuid: project?.uuid || doc.parentProjectUuid || '',
    title: project?.friendlyName || project?.name || '',
  },
  board: {
    uuid: board?.uuid || '',
    name: board?.name || '',
    schematicUuid: board?.schematic?.uuid || '',
    pcbUuid: board?.pcb?.uuid || '',
  },
  pcb: {
    uuid: doc.uuid,
    parentProjectUuid: doc.parentProjectUuid || '',
    name: doc.name || doc.title || '',
  },
  ruleConfiguration,
  electricalChecks: {
    drcPassed,
    drc,
    ratlines: {
      calculation: ratlineCalculation,
      count: ratlineCount,
      hasMore: ratlinePage?.hasMore ?? null,
      sample: Array.isArray(ratlineItems) ? ratlineItems.slice(0, 20) : [],
      zero: noRatlines,
    },
  },
  stackup: plain(stackup, null),
  drillEvidence,
  components,
  nativeBom,
  nativeCpl,
  gerber,
  exportErrors,
};
