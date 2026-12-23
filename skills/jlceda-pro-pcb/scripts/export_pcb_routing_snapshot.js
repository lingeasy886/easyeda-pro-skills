/**
 * Read-only JLCEDA Pro (V4.1.x) PCB Routing & Craftsmanship Snapshot Exporter.
 *
 * Exports all copper tracks, vias, component/mounting pads, pours, poured regions,
 * board cutouts, mask openings, keepouts, live DRC rule parameters, and ratline/DRC
 * status in MILLIMETERS (mm) for offline auditing by `audit_routing_quality.py`.
 *
 * Does NOT modify, rebuild, or save the active PCB.
 */
const MIL_TO_MM = 0.0254;
const r3 = (v) => Number((v * MIL_TO_MM).toFixed(3));
const r3mm = (v) => (typeof v === 'number' && Number.isFinite(v) ? Number(v.toFixed(3)) : null);

function polyBBoxMm(polyObj) {
  const src = polyObj?.getSource?.();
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
if (doc?.documentType !== 3) {
  throw new Error('Activate the target PCB before exporting routing snapshot');
}

const layersRaw = await eda.pcb_Layer.getAllLayers();
const copperLayers = layersRaw
  .filter((l) => l.type === 'SIGNAL' || l.type === 'PLANE' || [1, 2, 15, 16, 17, 18, 19, 20].includes(l.id))
  .filter((l) => l.layerStatus === 1 || [1, 2].includes(l.id))
  .map((l) => ({ id: l.id, name: l.name, type: l.type, status: l.layerStatus }));
const copperLayerIds = new Set(copperLayers.map((l) => l.id));

// 1. Live DRC rules & net classes
const ruleCfg = await eda.pcb_Drc.getCurrentRuleConfiguration();
const netClassesRaw = await eda.pcb_Drc.getAllNetClasses?.() || [];
const trackRules = {};
for (const [name, r] of Object.entries(ruleCfg?.config?.Physics?.Track || {})) {
  const d = r?.form?.data?.['1'] || {};
  trackRules[name] = {
    isDefault: Boolean(r?.isSetDefault),
    minMm: r3mm(d.minValue),
    defaultMm: r3mm(d.defaultValue),
    maxMm: r3mm(d.maxValue),
  };
}
const spacingRules = {};
for (const [name, r] of Object.entries(ruleCfg?.config?.Spacing?.['Safe Spacing'] || {})) {
  const t = r?.tables?.['1']?.content;
  // Lower-triangular matrix: t[row][col] with row >= col
  const cell = (a, b) => r3mm(t?.[Math.max(a, b)]?.[Math.min(a, b)]);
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
const viaRuleForm = ruleCfg?.config?.Physics?.['Via Size']?.viaSize?.form || {};
const otherSpacingForm = ruleCfg?.config?.Spacing?.['Other Spacing']?.otherClearance?.form || {};

// Map net -> rule names from eda.pcb_Drc.getNetRules() (handles netClass & sub entries)
const netClassRuleMap = {};
const netToClass = {};
const netClassMembers = {};
for (const nc of netClassesRaw) {
  const cname = nc.name || nc.netClassName;
  const nets = nc.nets || [];
  if (cname) {
    netClassMembers[cname] = nets;
    for (const n of nets) netToClass[n] = cname;
  }
}
const liveNetRules = (await eda.pcb_Drc.getNetRules?.()) || [];
for (const nr of liveNetRules) {
  if (nr?.type === 'netClass' && nr?.name) {
    netClassRuleMap[nr.name] = {
      Track: nr.Track || 'default',
      'Safe Spacing': nr['Safe Spacing'] || 'default',
      'Via Size': nr['Via Size'] || 'default',
    };
  }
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
    const px = r3(p.getState_X());
    const py = r3(p.getState_Y());
    const minX = bbox ? r3(bbox.minX) : Number((px - 0.4).toFixed(3));
    const maxX = bbox ? r3(bbox.maxX) : Number((px + 0.4).toFixed(3));
    const minY = bbox ? r3(bbox.minY) : Number((py - 0.4).toFixed(3));
    const maxY = bbox ? r3(bbox.maxY) : Number((py + 0.4).toFixed(3));
    const hole = p.getState_Hole?.();
    // getAllPinsByPrimitiveId returns hole[1] in 10-mil units (unlike standalone pcb_PrimitivePad.getAll() which returns 1-mil units)
    const holeMm = Array.isArray(hole) && typeof hole[1] === 'number' ? r3(hole[1] * 10) : 0;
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
      holeMm,
      compRot,
    });
  }
}
const standalonePadsRaw = await eda.pcb_PrimitivePad.getAll();
for (const p of standalonePadsRaw) {
  const pid = p.getState_PrimitiveId();
  if (compPadIds.has(pid)) continue;
  const bbox = await eda.pcb_Primitive.getPrimitivesBBox([pid]);
  const px = r3(p.getState_X());
  const py = r3(p.getState_Y());
  const hole = p.getState_Hole?.();
  const holeMm = Array.isArray(hole) && typeof hole[1] === 'number' ? r3(hole[1]) : 0;
  pads.push({
    id: pid,
    desig: 'STANDALONE',
    pad: String(p.getState_PadNumber() || ''),
    net: p.getState_Net() || '',
    layer: p.getState_Layer(),
    isTh: p.getState_Layer() === 12,
    x: px,
    y: py,
    minX: bbox ? r3(bbox.minX) : px,
    maxX: bbox ? r3(bbox.maxX) : px,
    minY: bbox ? r3(bbox.minY) : py,
    maxY: bbox ? r3(bbox.maxY) : py,
    holeMm,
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
  .map((f) => ({
    id: f.getState_PrimitiveId(),
    net: f.getState_Net() || '',
    layer: f.getState_Layer(),
    fillMode: f.getState_FillMode?.() ?? 0,
    bbox: polyBBoxMm(f.getState_ComplexPolygon?.() || f.getState_Polygon?.()),
  }));

const poursRaw = await eda.pcb_PrimitivePour.getAll();
const pours = [];
for (const p of poursRaw) {
  const pid = p.getState_PrimitiveId();
  let bbox = polyBBoxMm(p.getState_ComplexPolygon?.() || p.getState_Polygon?.());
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
  });
}
const pouredRaw = await eda.pcb_PrimitivePoured.getAll();
const pouredCount = pouredRaw.length;

const regionsRaw = await eda.pcb_PrimitiveRegion.getAll();
const keepouts = regionsRaw.map((rg) => ({
  id: rg.getState_PrimitiveId(),
  layer: rg.getState_Layer(),
  name: rg.getState_RegionName?.() || '',
  rules: rg.getState_RuleType?.() || [],
  bbox: polyBBoxMm(rg.getState_ComplexPolygon?.() || rg.getState_Polygon?.()),
}));

// 6. Ratlines summary
const rl = await eda.pcb_Document.getRatlines({ limit: 200 });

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
    ratlineTotal: rl?.total ?? (rl?.items?.length || 0),
  },
  rules: {
    trackRules,
    spacingRules,
    viaSize: {
      drillMinMm: r3mm(viaRuleForm.viaInnerdiameterMin),
      drillDefaultMm: r3mm(viaRuleForm.viaInnerdiameterDefault),
      diaMinMm: r3mm(viaRuleForm.viaOuterdiameterMin),
      diaDefaultMm: r3mm(viaRuleForm.viaOuterdiameterDefault),
    },
    otherSpacing: {
      hole2HoleMm: r3mm(otherSpacingForm.hole2Hole),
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
  keepouts,
  components,
  pads,
  vias,
  tracks,
};
