/**
 * Read-only JLCEDA Pro (V4.1.x) PCB Routing & Craftsmanship Snapshot Exporter.
 *
 * Exports straight copper tracks, vias, component/mounting pads, pour bounds, native poured paths,
 * board cutouts, mask openings, keepouts, live DRC rule parameters and ratlines
 * in mm except native poured paths and strokes. Run verify_pcb.js separately for DRC.
 *
 * Does NOT modify, rebuild, or save the active PCB.
 */
const MIL_TO_MM = 0.0254;
const r3 = (v) => {
  if (!Number.isFinite(v)) throw new Error('Missing PCB coordinate or dimension');
  return Number((v * MIL_TO_MM).toFixed(3));
};
const r3mm = (v) => (typeof v === 'number' && Number.isFinite(v) ? Number(v.toFixed(3)) : null);

function polyVerticesMm(polyObj) {
  const raw = polyObj?.getSource?.();
  if (!Array.isArray(raw) || !raw.length) return null;
  const src = Array.isArray(raw[0]) ? raw[0] : raw;
  if (!Array.isArray(src) || !src.length) return null;
  if (src[0] === 'R' && src.length >= 5) {
    const xL = Number((src[1] * MIL_TO_MM).toFixed(3));
    const yT = Number((src[2] * MIL_TO_MM).toFixed(3));
    const xR = Number(((src[1] + src[3]) * MIL_TO_MM).toFixed(3));
    const yB = Number(((src[2] - src[4]) * MIL_TO_MM).toFixed(3));
    return [[xL, yB], [xL, yT], [xR, yT], [xR, yB]];
  }
  if (src[0] === 'CIRCLE') return null;
  const pts = [];
  let i = 0;
  while (i < src.length) {
    if (typeof src[i] === 'number' && typeof src[i + 1] === 'number') {
      pts.push([Number((src[i] * MIL_TO_MM).toFixed(3)), Number((src[i + 1] * MIL_TO_MM).toFixed(3))]);
      i += 2;
    } else {
      i += 1;
    }
  }
  if (pts.length > 1 && pts[0][0] === pts[pts.length - 1][0] && pts[0][1] === pts[pts.length - 1][1]) {
    pts.pop();
  }
  return pts.length >= 3 ? pts : null;
}

function polyBBoxMm(polyObj) {
  const raw = polyObj?.getSource?.();
  if (!Array.isArray(raw) || !raw.length) return null;
  const src = Array.isArray(raw[0]) ? raw[0] : raw;
  if (!Array.isArray(src) || !src.length) return null;
  if (src[0] === 'R' && src.length >= 5) {
    const xL = src[1] * MIL_TO_MM;
    const yT = src[2] * MIL_TO_MM;
    const w = src[3] * MIL_TO_MM;
    const h = src[4] * MIL_TO_MM;
    return {
      type: 'R',
      minX: Number(xL.toFixed(3)),
      maxX: Number((xL + w).toFixed(3)),
      minY: Number((yT - h).toFixed(3)),
      maxY: Number(yT.toFixed(3)),
    };
  }
  if (src[0] === 'CIRCLE' && src.length >= 4) {
    const cx = src[1] * MIL_TO_MM;
    const cy = src[2] * MIL_TO_MM;
    const rad = src[3] * MIL_TO_MM;
    return {
      type: 'CIRCLE',
      minX: Number((cx - rad).toFixed(3)),
      maxX: Number((cx + rad).toFixed(3)),
      minY: Number((cy - rad).toFixed(3)),
      maxY: Number((cy + rad).toFixed(3)),
    };
  }
  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  let i = 0;
  while (i < src.length) {
    if (typeof src[i] === 'number' && typeof src[i + 1] === 'number') {
      const x = src[i] * MIL_TO_MM;
      const y = src[i + 1] * MIL_TO_MM;
      if (x < minX) minX = x;
      if (x > maxX) maxX = x;
      if (y < minY) minY = y;
      if (y > maxY) maxY = y;
      i += 2;
    } else {
      i += 1;
    }
  }
  if (!Number.isFinite(minX)) return null;
  return {
    type: 'POLY',
    minX: Number(minX.toFixed(3)),
    maxX: Number(maxX.toFixed(3)),
    minY: Number(minY.toFixed(3)),
    maxY: Number(maxY.toFixed(3)),
  };
}

const doc = await eda.dmt_SelectControl.getCurrentDocumentInfo();
if (doc?.documentType !== 3 || !doc.uuid || !doc.parentProjectUuid) {
  throw new Error('Activate the target PCB before exporting routing snapshot');
}

const layersRaw = await eda.pcb_Layer.getAllLayers();
const stackup = await eda.pcb_Layer.getStackup();
const copperLayers = stackup?.layers?.filter(l => String(l.kind).toLowerCase() === 'copper').map(l => {
  const layer = layersRaw.find(item => item.id === l.layerId);
  if (!Number.isInteger(l.layerId) || !layer) throw new Error('Cannot match stackup copper layer to PCB layer');
  return { id: layer.id, name: layer.name, type: layer.type, status: layer.layerStatus };
});
if (!copperLayers?.length) throw new Error('Cannot determine copper layers from the active PCB stackup');
const copperLayerIds = new Set(copperLayers.map((l) => l.id));
if (copperLayerIds.size !== copperLayers.length) throw new Error('Duplicate copper layer in PCB stackup');

// 1. Live DRC rules & net classes
const ruleCfg = await eda.pcb_Drc.getCurrentRuleConfiguration();
const netClassesRaw = await eda.pcb_Drc.getAllNetClasses();
const evidenceGaps = new Set();
const trackRules = Object.create(null);
function dimension(rule, value) {
  if (!Number.isFinite(value)) return null;
  return rule.unit === 'mm' ? r3mm(value) : rule.unit === 'mil' ? r3(value) : null;
}
for (const [name, r] of Object.entries(ruleCfg?.config?.Physics?.Track || {})) {
  const data = r?.form?.data || {};
  const d = r?.form?.status === 1 && Object.keys(data).length === 1 ? data['1'] || {} : {};
  trackRules[name] = {
    isDefault: Boolean(r?.isSetDefault),
    minMm: dimension(r, d.minValue),
    defaultMm: dimension(r, d.defaultValue),
    maxMm: dimension(r, d.maxValue),
  };
}
const spacingRules = Object.create(null);
for (const [name, r] of Object.entries(ruleCfg?.config?.Spacing?.['Safe Spacing'] || {})) {
  const t = r?.tables?.['1']?.content;
  // Lower-triangular matrix: t[row][col] with row >= col
  const cell = (a, b) => dimension(r, t?.[Math.max(a, b)]?.[Math.min(a, b)]);
  spacingRules[name] = {
    isDefault: Boolean(r?.isSetDefault),
    trackTrackMm: cell(0, 0),
    trackViaMm: cell(1, 0),
    trackSmdMm: cell(2, 0),
    trackThMm: cell(3, 0),
    trackCopperMm: cell(4, 0),
    trackHoleMm: cell(5, 0),
    trackOutlineMm: cell(8, 0),
    viaViaMm: cell(1, 1),
  };
}
const viaRules = Object.create(null);
for (const [name, rule] of Object.entries(ruleCfg?.config?.Physics?.['Via Size'] || {})) {
  const limits = { isDefault: rule.isSetDefault === true };
  for (const [key, field] of [['drill', 'viaInnerdiameter'], ['dia', 'viaOuterdiameter']]) {
    for (const bound of ['Min', 'Default', 'Max']) {
      limits[key + bound + 'Mm'] = dimension(rule, rule.form?.[field + bound]);
    }
  }
  viaRules[name] = limits;
}
const otherSpacing = ruleCfg?.config?.Spacing?.['Other Spacing']?.otherClearance;

// Resolve unambiguous class assignments only. Leave override precedence to native DRC.
const netClassRuleMap = Object.create(null);
const netToClass = Object.create(null);
const netClassMembers = Object.create(null);
const netRules = Object.create(null);
for (const nc of netClassesRaw) {
  const cname = nc.name || nc.netClassName;
  const nets = nc.nets;
  if (!cname || !Array.isArray(nets)) {
    evidenceGaps.add('Invalid net class name or membership list');
    continue;
  }
  if (cname) {
    if (netClassMembers[cname]) evidenceGaps.add(`Duplicate class ${cname}`);
    netClassMembers[cname] = nets;
    for (const n of nets) {
      if (typeof n !== 'string' || !n) { evidenceGaps.add(`Invalid member of class ${cname}`); continue; }
      if (netToClass[n]) evidenceGaps.add(`Duplicate membership for ${n}`);
      netToClass[n] = cname;
    }
  }
}
const categories = { Track: trackRules, 'Via Size': viaRules, 'Safe Spacing': spacingRules };
function assignments(row, parent = {}) {
  const result = {};
  for (const [key, catalog] of Object.entries(categories)) {
    const value = row[key] ?? parent[key] ?? 'default';
    const conflict = parent[key] != null && parent[key] !== value;
    if (conflict) evidenceGaps.add(`Conflicting ${key} for ${row.name}: ${parent[key]} / ${value}`);
    if (typeof value !== 'string' || (value !== 'default' && !catalog[value])) evidenceGaps.add(`Unknown ${key} for ${row.name}: ${value}`);
    result[key] = conflict ? null : value;
  }
  return result;
}
function addNet(row, parent) {
  if (row?.type !== 'net' || typeof row.name !== 'string' || !row.name.trim() || row.sub != null) {
    evidenceGaps.add('Invalid net rule entry');
    return;
  }
  if (netRules[row.name] || netToClass[row.name] !== parent?.name) evidenceGaps.add(`Inconsistent rule membership for ${row.name}`);
  netRules[row.name] = { ...assignments(row, parent), source: parent ? 'sub' : 'net' };
}
for (const row of await eda.pcb_Drc.getNetRules()) {
  if (row?.type !== 'netClass') { addNet(row); continue; }
  if (!netClassMembers[row.name] || netClassRuleMap[row.name] || !Array.isArray(row.sub)) {
    evidenceGaps.add(`Invalid or duplicate class rule: ${row.name}`);
    continue;
  }
  netClassRuleMap[row.name] = assignments(row);
  for (const child of row.sub) addNet(child, row);
}
for (const net of Object.keys(netToClass)) {
  if (!netRules[net]) evidenceGaps.add(`Missing class member rule for ${net}`);
}

// 2. Copper tracks
const allLines = await eda.pcb_PrimitiveLine.getAll();
const tracks = [];
for (const l of allLines) {
  const layer = l.getState_Layer();
  if (!copperLayerIds.has(layer)) continue;
  tracks.push({
    id: l.getState_PrimitiveId(),
    net: l.getState_Net() || '',
    layer,
    x1: r3(l.getState_StartX()),
    y1: r3(l.getState_StartY()),
    x2: r3(l.getState_EndX()),
    y2: r3(l.getState_EndY()),
    widthMm: r3(l.getState_LineWidth()),
  });
}

// 3. Vias
const allVias = await eda.pcb_PrimitiveVia.getAll();
const vias = allVias.map((v) => ({
  id: v.getState_PrimitiveId(),
  net: v.getState_Net() || '',
  x: r3(v.getState_X()),
  y: r3(v.getState_Y()),
  drillMm: r3(v.getState_HoleDiameter()),
  diaMm: r3(v.getState_Diameter()),
  type: v.getState_ViaType(),
}));

// 4. Component pads & standalone pads
const comps = await eda.pcb_PrimitiveComponent.getAll();
function drillFields(p) {
  const hole = p.getState_Hole?.();
  if (!hole) return { holeMm: 0 };
  const angle = p.getState_Rotation?.(), local = p.getState_HoleRotation?.();
  return {
    holeRawMil: hole, holeType: hole[0] || 'UNKNOWN',
    holeMm: Number.isFinite(hole[1]) ? r3(hole[1]) : null,
    slotLengthMm: hole[0] === 'SLOT' && Number.isFinite(hole[2]) ? r3(hole[2]) : null,
    holeAngleDeg: [angle, local].every(Number.isFinite) ? angle + local : null,
    holeOffsetMil: [p.getState_HoleOffsetX?.(), p.getState_HoleOffsetY?.()],
    plated: p.getState_Metallization?.(),
  };
}
const pads = [];
const components = [];
const compPadIds = new Set();
for (const c of comps) {
  const cid = c.getState_PrimitiveId();
  const desig = c.getState_Designator();
  const compRot = c.getState_Rotation();
  components.push({
    id: cid,
    desig,
    footprint: c.getState_Footprint?.()?.name || '',
    layer: c.getState_Layer(),
    x: r3(c.getState_X()),
    y: r3(c.getState_Y()),
    rotation: compRot,
  });
  const pins = await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(cid);
  for (const p of pins) {
    const pid = p.getState_PrimitiveId();
    compPadIds.add(pid);
    const bbox = await eda.pcb_Primitive.getPrimitivesBBox([pid]);
    if (!bbox) throw new Error('Cannot measure component pad bounds');
    const px = r3(p.getState_X());
    const py = r3(p.getState_Y());
    const minX = r3(bbox.minX), maxX = r3(bbox.maxX);
    const minY = r3(bbox.minY), maxY = r3(bbox.maxY);
    pads.push({
      id: pid,
      desig,
      pad: String(p.getState_PadNumber()),
      net: p.getState_Net() || '',
      layer: p.getState_Layer(),
      isTh: p.getState_Layer() === 12,
      x: px,
      y: py,
      minX,
      maxX,
      minY,
      maxY,
      ...drillFields(p),
      compRot,
    });
  }
}
const standalonePadsRaw = await eda.pcb_PrimitivePad.getAll();
for (const p of standalonePadsRaw) {
  const pid = p.getState_PrimitiveId();
  if (compPadIds.has(pid)) continue;
  const bbox = await eda.pcb_Primitive.getPrimitivesBBox([pid]);
  if (!bbox) throw new Error('Cannot measure standalone pad bounds');
  const px = r3(p.getState_X());
  const py = r3(p.getState_Y());
  pads.push({
    id: pid,
    desig: 'STANDALONE',
    pad: String(p.getState_PadNumber() || ''),
    net: p.getState_Net() || '',
    layer: p.getState_Layer(),
    isTh: p.getState_Layer() === 12,
    x: px,
    y: py,
    minX: r3(bbox.minX), maxX: r3(bbox.maxX),
    minY: r3(bbox.minY), maxY: r3(bbox.maxY),
    ...drillFields(p),
    compRot: 0,
  });
}

// 5. Board outline, cutouts (Layer 12 Fill), mask openings (Layer 5/6 Fill), pours & keepouts
const allPolys = await eda.pcb_PrimitivePolyline.getAll();
const outlines = allPolys
  .filter((p) => p.getState_Layer() === 11)
  .map((p) => ({ id: p.getState_PrimitiveId(), bbox: polyBBoxMm(p.getState_Polygon?.()) }));

const allFills = await eda.pcb_PrimitiveFill.getAll();
const cutouts = allFills
  .filter((f) => f.getState_Layer() === 12)
  .map((f) => ({ id: f.getState_PrimitiveId(), bbox: polyBBoxMm(f.getState_ComplexPolygon?.() || f.getState_Polygon?.()) }));
const maskOpenings = allFills
  .filter((f) => f.getState_Layer() === 5 || f.getState_Layer() === 6)
  .map((f) => ({ id: f.getState_PrimitiveId(), layer: f.getState_Layer(), bbox: polyBBoxMm(f.getState_ComplexPolygon?.() || f.getState_Polygon?.()) }));
const copperFills = allFills
  .filter((f) => copperLayerIds.has(f.getState_Layer()))
  .map((f) => {
    const poly = f.getState_ComplexPolygon?.() || f.getState_Polygon?.();
    return {
      id: f.getState_PrimitiveId(),
      net: f.getState_Net() || '',
      layer: f.getState_Layer(),
      fillMode: f.getState_FillMode?.() ?? 0,
      bbox: polyBBoxMm(poly),
      outlineMm: polyVerticesMm(poly),
    };
  });

const poursRaw = await eda.pcb_PrimitivePour.getAll();
const pours = [];
for (const p of poursRaw) {
  const pid = p.getState_PrimitiveId();
  const poly = p.getState_ComplexPolygon?.() || p.getState_Polygon?.();
  let bbox = polyBBoxMm(poly);
  const outlineMm = polyVerticesMm(poly);
  if (!bbox) {
    const bb = await eda.pcb_Primitive.getPrimitivesBBox([pid]);
    if (bb) {
      bbox = { type: 'BBOX', minX: r3(bb.minX), maxX: r3(bb.maxX), minY: r3(bb.minY), maxY: r3(bb.maxY) };
    }
  }
  pours.push({
    id: pid,
    net: p.getState_Net() || '',
    layer: p.getState_Layer(),
    name: p.getState_PourName?.() || '',
    priority: p.getState_PourPriority?.() ?? null,
    bbox,
    outlineMm,
  });
}
const pouredRaw = await eda.pcb_PrimitivePoured.getAll();
const pouredCount = pouredRaw.length;
// Preserve native coordinates; their scale and axis must be calibrated independently.
const poured = pouredRaw.map(p => ({
  id: p.getState_PrimitiveId(), pourId: p.getState_PourPrimitiveId(), layer: p.getState_Layer(),
  fills: p.getState_PourFills?.()?.map(f => ({
    fill: f.fill, lineWidth: f.lineWidth, paths: f.path?.getSourceStrictComplex?.() ?? null,
  })) ?? null,
}));

const regionsRaw = await eda.pcb_PrimitiveRegion.getAll();
const keepouts = regionsRaw.map((rg) => ({
  id: rg.getState_PrimitiveId(),
  layer: rg.getState_Layer(),
  name: rg.getState_RegionName?.() || '',
  rules: rg.getState_RuleType?.() || [],
  bbox: polyBBoxMm(rg.getState_ComplexPolygon?.() || rg.getState_Polygon?.()),
}));

// 6. Ratlines summary
const calculation = await eda.pcb_Document.getCalculatingRatlineStatus();
const rl = await eda.pcb_Document.getRatlines({ limit: 200 });
const sampleCount = Array.isArray(rl?.items) ? rl.items.length : null;
const count = rl?.total ?? (rl?.hasMore === false ? sampleCount : null);
const after = await eda.dmt_SelectControl.getCurrentDocumentInfo();
if (after?.uuid !== doc.uuid || after.parentProjectUuid !== doc.parentProjectUuid) {
  throw new Error('Active PCB changed during snapshot; discard results');
}

return {
  meta: {
    projectUuid: doc.parentProjectUuid,
    pcbUuid: doc.uuid,
    copperLayers,
    componentCount: comps.length,
    padCount: pads.length,
    trackSegmentCount: tracks.length,
    viaCount: vias.length,
    pourCount: pours.length,
    pouredCount,
    copperFillCount: copperFills.length,
    exportedAt: new Date().toISOString(),
    ratlineTotal: count,
    ratlines: { calculation, hasMore: rl?.hasMore ?? null, sampleCount },
  },
  rules: {
    evidenceGaps: [...evidenceGaps],
    trackRules,
    spacingRules,
    viaRules,
    netRules,
    otherSpacing: {
      hole2HoleMm: dimension(otherSpacing, otherSpacing?.form?.hole2Hole),
    },
    netClassMembers,
    netToClass,
    netClassRuleMap,
  },
  outlines,
  cutouts,
  maskOpenings,
  copperFills,
  pours,
  poured,
  keepouts,
  components,
  pads,
  vias,
  tracks,
};
