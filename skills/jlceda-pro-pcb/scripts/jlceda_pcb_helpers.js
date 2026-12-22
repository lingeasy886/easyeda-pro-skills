/**
 * Generic JLCEDA Pro (V4.1.x) PCB Layout Builder Helpers
 *
 * All public functions accept coordinates and dimensions in MILLIMETERS (mm)
 * and convert accurately to JLCEDA Pro's internal Cartesian Y-up mil units
 * (1 mm = 39.37007874 mil).
 *
 * Project-agnostic: suitable for any 2-layer or multilayer PCB design.
 */

const MM = 1 / 0.0254;
const mm = (v) => Number((v * MM).toFixed(3));
const toMm = (v) => Number((v / MM).toFixed(3));

const LAYERS = {
  TOP: 1,
  BOT: 2,
  TOP_SILK: 3,
  BOT_SILK: 4,
  TOP_MASK: 5,
  BOT_MASK: 6,
  TOP_PASTE: 7,
  BOT_PASTE: 8,
  TOP_ASSY: 9,
  BOT_ASSY: 10,
  OUTLINE: 11,
  MULTI: 12,
  DOC: 13,
  MECH: 14,
  HOLE: 47,
};

const REGION_RULES = {
  NO_COMPONENTS: 2,
  NO_WIRES: 5,
  NO_FILLS: 6,
  NO_POURS: 7,
  NO_INNER_PLANES: 8,
  FOLLOW_RULE: 9,
};

// Preliminary mounting examples in mm; a drawing or hardware spec takes precedence.
const MOUNTING_SPECS = {
  M3: { drill: 3.2, pad: 5.6, keepout: 7.0, minInset: 5.0 },
  M2_5: { drill: 2.7, pad: 4.8, keepout: 5.5, minInset: 4.0 },
  M2: { drill: 2.2, pad: 4.0, keepout: 4.5, minInset: 3.5 },
};

/** Group a single edit on an explicitly identified board; never clear the canvas. */
async function editBoard(projectUuid, pcbUuid, name, edit) {
  const doc = await eda.dmt_SelectControl.getCurrentDocumentInfo();
  if (!projectUuid || !pcbUuid || doc?.documentType !== 3 ||
      doc.parentProjectUuid !== projectUuid || doc.uuid !== pcbUuid) {
    throw new Error('Active document is not the expected PCB');
  }
  const api = eda.pcb_Document;
  const { groupId } = await api.beginCommandGroup(name);
  if (!groupId) throw new Error('Could not open a PCB command group');
  try {
    const result = await edit();
    if (!await api.commitCommandGroup(groupId)) throw new Error('PCB commit failed');
    return result;
  } catch (error) {
    if (!await api.rollbackCommandGroup(groupId)) {
      throw new Error(`Rollback failed; inspect the active board before retrying: ${error}`);
    }
    throw error;
  }
}

/**
 * Draw a closed rectangular board outline with rounded corners on Board Outline Layer (11).
 * Uses Cartesian Y-up rect polygon ['R', xLeft, yTop, width, height, rot, cornerR].
 * Locked by default once the board outline is confirmed.
 */
async function drawBoardOutline(widthMm, heightMm, cornerRMm = 2.0, originXMm = 0, originYMm = 0, lineWidthMm = 0.2, lock = true) {
  if (!(widthMm > 0 && heightMm > 0 && cornerRMm >= 0 && 2 * cornerRMm <= Math.min(widthMm, heightMm))) throw new Error('Invalid outline size or radius');
  const poly = eda.pcb_MathPolygon.createPolygon([
    'R',
    mm(originXMm),
    mm(originYMm + heightMm),
    mm(widthMm),
    mm(heightMm),
    0,
    mm(cornerRMm),
  ]);
  return eda.pcb_PrimitivePolyline.create('', LAYERS.OUTLINE, poly, mm(lineWidthMm), lock);
}

/**
 * Draw a stadium-shaped (CNC router pill) milled through-slot as a true Board Cutout Region
 * using pcb_PrimitiveFill on Multi-Layer (LAYERS.MULTI = 12).
 * Supports horizontal (y1 === y2) or vertical (x1 === x2) slots.
 * (x1, y1) and (x2, y2) are the OUTER end bounds of the slot.
 * Locked by default once confirmed.
 */
async function drawMilledSlot(x1Mm, y1Mm, x2Mm, y2Mm, widthMm = 1.5, lineWidthMm = 0.15, lock = true) {
  if (!(widthMm > 0 && Math.hypot(x2Mm - x1Mm, y2Mm - y1Mm) >= widthMm)) throw new Error('Invalid slot size');
  let xLeft, yTop, w, h, r;
  if (Math.abs(y1Mm - y2Mm) < 1e-6) {
    xLeft = Math.min(x1Mm, x2Mm);
    w = Math.abs(x2Mm - x1Mm);
    h = widthMm;
    yTop = y1Mm + widthMm / 2;
    r = widthMm / 2;
  } else if (Math.abs(x1Mm - x2Mm) < 1e-6) {
    xLeft = x1Mm - widthMm / 2;
    w = widthMm;
    h = Math.abs(y2Mm - y1Mm);
    yTop = Math.max(y1Mm, y2Mm);
    r = widthMm / 2;
  } else {
    throw new Error('drawMilledSlot supports horizontal or vertical slots');
  }
  const poly = eda.pcb_MathPolygon.createPolygon(['R', mm(xLeft), mm(yTop), mm(w), mm(h), 0, mm(r)]);
  // Multi-Layer (12) on pcb_PrimitiveFill represents a Board Cutout Region (挖槽区域)
  return eda.pcb_PrimitiveFill.create(LAYERS.MULTI, poly, '', 0, mm(lineWidthMm), lock);
}

/**
 * Draw a non-manufacturing reference rectangle (and optional centered label) on Document Layer (13)
 * for functional zones, keepout/guard references, or connector placement guides.
 */
async function addDocRect(x1Mm, y1Mm, x2Mm, y2Mm, label = '', lineWidthMm = 0.15, heightMm = 1.2, lock = false) {
  const xL = Math.min(x1Mm, x2Mm);
  const yB = Math.min(y1Mm, y2Mm);
  const w = Math.abs(x2Mm - x1Mm);
  const h = Math.abs(y2Mm - y1Mm);
  const poly = eda.pcb_MathPolygon.createPolygon(['R', mm(xL), mm(yB + h), mm(w), mm(h), 0, 0]);
  const rect = await eda.pcb_PrimitivePolyline.create('', LAYERS.DOC, poly, mm(lineWidthMm), lock);
  let textObj = null;
  if (label) {
    textObj = await eda.pcb_PrimitiveString.create(
      LAYERS.DOC,
      mm(xL + w / 2),
      mm(yB + h / 2),
      label,
      'default',
      mm(heightMm),
      mm(0.15),
      5,
      0,
      false,
      0,
      false,
      lock
    );
  }
  return { rect, text: textObj };
}

/**
 * Place a reference text note on Document Layer (13).
 */
async function addDocText(xMm, yMm, text, heightMm = 1.2, strokeMm = 0.15, alignMode = 5, rot = 0, lock = false) {
  return eda.pcb_PrimitiveString.create(
    LAYERS.DOC,
    mm(xMm),
    mm(yMm),
    text,
    'default',
    mm(heightMm),
    mm(strokeMm),
    alignMode,
    rot,
    false,
    0,
    false,
    lock
  );
}

/**
 * Place a standard mounting hole (M3 / M2_5 / M2) with optional silkscreen screw-head keepout ring.
 */
async function placeMountingHole(padNumber, xMm, yMm, specName = 'M2_5', net = '', plated = false, drawKeepoutSilk = false) {
  const spec = typeof specName === 'object' ? specName : MOUNTING_SPECS[specName];
  if (!(spec?.drill > 0 && spec.pad > spec.drill && spec.keepout >= spec.pad)) throw new Error('Invalid mounting specification');
  if (!plated && net) throw new Error('NPTH cannot carry a net');
  const padDia = plated ? spec.pad : spec.drill;
  const pad = await eda.pcb_PrimitivePad.create(
    LAYERS.MULTI,
    String(padNumber),
    mm(xMm),
    mm(yMm),
    0,
    ['ELLIPSE', mm(padDia), mm(padDia)],
    plated ? net : '',
    ['ROUND', mm(spec.drill)],
    0,
    0,
    0,
    plated,
    0,
    undefined,
    null,
    null,
    true
  );
  if (drawKeepoutSilk) {
    const circlePoly = eda.pcb_MathPolygon.createPolygon(['CIRCLE', mm(xMm), mm(yMm), mm(spec.keepout / 2)]);
    await eda.pcb_PrimitivePolyline.create('', LAYERS.TOP_SILK, circlePoly, mm(0.15), false);
  }
  return pad;
}

/**
 * Build a lookup map of all components on the PCB keyed by Designator.
 */
async function getCompMap() {
  const comps = await eda.pcb_PrimitiveComponent.getAll();
  const map = Object.create(null);
  for (const c of comps) {
    const key = c.getState_Designator();
    if (!key || map[key]) throw new Error(`Missing or duplicate designator: ${key}`);
    map[key] = c;
  }
  return map;
}

/**
 * Position and rotate a component by designator, then return its live measured pins in mm.
 */
async function placeComp(compMap, desig, xMm, yMm, rot = 0, layer, lock) {
  const c = compMap[desig];
  if (!c) throw new Error(`Component not found on PCB: ${desig}`);
  const id = c.getState_PrimitiveId();
  const live = await eda.pcb_PrimitiveComponent.get(id);
  if (!live || live.getState_PrimitiveLock()) throw new Error(`Locked component: ${desig}`);
  await eda.pcb_PrimitiveComponent.modify(id, {
    x: mm(xMm),
    y: mm(yMm),
    rotation: rot,
    layer: layer ?? live.getState_Layer(),
    primitiveLock: lock ?? false,
  });
  const pins = await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(id);
  const pinMap = Object.create(null);
  for (const p of pins) {
    if (pinMap[p.getState_PadNumber()]) throw new Error(`Repeated pad number on ${desig}; read the full pad array`);
    pinMap[String(p.getState_PadNumber())] = {
      num: String(p.getState_PadNumber()),
      net: p.getState_Net() || '',
      x: toMm(p.getState_X()),
      y: toMm(p.getState_Y()),
    };
  }
  return { id, desig, pins: pinMap };
}

/**
 * Route a multi-point track on a copper layer from an array of [xMm, yMm] vertices.
 */
async function routeTrack(net, layer, ptsMm, widthMm = 0.25, lock = false) {
  const segs = [];
  for (let i = 0; i < ptsMm.length - 1; i++) {
    const [x1, y1] = ptsMm[i];
    const [x2, y2] = ptsMm[i + 1];
    if (Math.hypot(x2 - x1, y2 - y1) < 0.005) continue;
    const line = await eda.pcb_PrimitiveLine.create(
      net,
      layer,
      mm(x1),
      mm(y1),
      mm(x2),
      mm(y2),
      mm(widthMm),
      lock
    );
    segs.push(line);
  }
  return segs;
}

/**
 * Place a single through-hole via (default JLCPCB 2L target: 0.30mm drill / 0.60mm pad).
 */
async function placeVia(net, xMm, yMm, drillMm = 0.30, diaMm = 0.60, lock = false) {
  return eda.pcb_PrimitiveVia.create(net, mm(xMm), mm(yMm), mm(drillMm), mm(diaMm), 0, null, null, lock);
}

/**
 * Place an evenly spaced fence of stitching vias along a polyline of [xMm, yMm] vertices.
 */
async function placeViaFence(net, ptsMm, pitchMm = 2.5, drillMm = 0.30, diaMm = 0.60, includeEndpoints = true) {
  if (!(pitchMm > 0 && Number.isFinite(pitchMm))) throw new Error('Invalid via pitch');
  const placed = [];
  const nearExisting = (x, y) => placed.some((p) => Math.hypot(p.x - x, p.y - y) < pitchMm * 0.45);
  for (let i = 0; i < ptsMm.length - 1; i++) {
    const [x1, y1] = ptsMm[i];
    const [x2, y2] = ptsMm[i + 1];
    const len = Math.hypot(x2 - x1, y2 - y1);
    if (len < 0.05) continue;
    const steps = Math.max(1, Math.round(len / pitchMm));
    const startIdx = includeEndpoints ? 0 : 1;
    const endIdx = includeEndpoints ? steps : steps - 1;
    for (let k = startIdx; k <= endIdx; k++) {
      const t = k / steps;
      const vx = Number((x1 + (x2 - x1) * t).toFixed(3));
      const vy = Number((y1 + (y2 - y1) * t).toFixed(3));
      if (nearExisting(vx, vy)) continue;
      await placeVia(net, vx, vy, drillMm, diaMm);
      placed.push({ x: vx, y: vy });
    }
  }
  return placed;
}

/**
 * Create a rectangular copper pour outline (call rebuildAllCopperRegions() after all pours/keepouts).
 */
async function createPourRect(net, layer, x1Mm, y1Mm, x2Mm, y2Mm, name = 'POUR', priority = 1, fillMethod = 'solid') {
  const xL = Math.min(x1Mm, x2Mm);
  const yB = Math.min(y1Mm, y2Mm);
  const w = Math.abs(x2Mm - x1Mm);
  const h = Math.abs(y2Mm - y1Mm);
  const poly = eda.pcb_MathPolygon.createPolygon(['R', mm(xL), mm(yB + h), mm(w), mm(h), 0, 0]);
  return eda.pcb_PrimitivePour.create(net, layer, poly, fillMethod, false, name, priority, mm(0.20), false);
}

/**
 * Create a rectangular keepout region (e.g., NO_POURS + NO_WIRES).
 */
async function createKeepoutRect(layer, x1Mm, y1Mm, x2Mm, y2Mm, rules = [REGION_RULES.NO_POURS], name = 'KEEPOUT') {
  const xL = Math.min(x1Mm, x2Mm);
  const yB = Math.min(y1Mm, y2Mm);
  const w = Math.abs(x2Mm - x1Mm);
  const h = Math.abs(y2Mm - y1Mm);
  const poly = eda.pcb_MathPolygon.createPolygon(['R', mm(xL), mm(yB + h), mm(w), mm(h), 0, 0]);
  return eda.pcb_PrimitiveRegion.create(layer, poly, rules, name, mm(0.15), false);
}

/**
 * Create a rectangular Solder Mask Opening (fill on Top/Bottom Solder Mask Layer 5 or 6).
 */
async function createMaskOpeningRect(layer, x1Mm, y1Mm, x2Mm, y2Mm) {
  const xL = Math.min(x1Mm, x2Mm);
  const yB = Math.min(y1Mm, y2Mm);
  const w = Math.abs(x2Mm - x1Mm);
  const h = Math.abs(y2Mm - y1Mm);
  const poly = eda.pcb_MathPolygon.createPolygon(['R', mm(xL), mm(yB + h), mm(w), mm(h), 0, 0]);
  return eda.pcb_PrimitiveFill.create(layer, poly, '', 0, mm(0.15), false);
}

/**
 * Create silkscreen text with consistent typography (2-direction rule: rot 0 or 90 only).
 * alignMode: 3 = LEFT_BOTTOM (default), 5 = CENTER, 9 = RIGHT_BOTTOM.
 */
async function addSilkText(layer, xMm, yMm, text, heightMm = 1.0, strokeMm = 0.15, alignMode = 3, rot = 0, mirror = false) {
  return eda.pcb_PrimitiveString.create(
    layer,
    mm(xMm),
    mm(yMm),
    text,
    'default',
    mm(heightMm),
    mm(strokeMm),
    alignMode,
    rot,
    false,
    0,
    mirror,
    false
  );
}

/**
 * Draw a solid or dashed line on silkscreen (e.g., domain divider).
 */
async function addSilkLine(layer, x1Mm, y1Mm, x2Mm, y2Mm, widthMm = 0.15) {
  const segment = eda.pcb_MathPolygon.createPolygon([mm(x1Mm), mm(y1Mm), 'L', mm(x2Mm), mm(y2Mm)]);
  return eda.pcb_PrimitivePolyline.create('', layer, segment, mm(widthMm), false);
}

async function addSilkDashedLine(layer, x1Mm, y1Mm, x2Mm, y2Mm, dashMm = 1.2, gapMm = 0.8, widthMm = 0.15) {
  if (!(dashMm > 0 && gapMm >= 0)) throw new Error('Invalid dash spacing');
  const dx = x2Mm - x1Mm;
  const dy = y2Mm - y1Mm;
  const len = Math.hypot(dx, dy);
  if (len < 0.1) return;
  const ux = dx / len;
  const uy = dy / len;
  let pos = 0;
  while (pos < len) {
    const end = Math.min(len, pos + dashMm);
    await addSilkLine(layer, x1Mm + ux * pos, y1Mm + uy * pos, x1Mm + ux * end, y1Mm + uy * end, widthMm);
    pos += dashMm + gapMm;
  }
}

/**
 * Batch show or hide all component designators (and optionally hide Name/Footprint/Device/Value).
 * Recommended: call with visible=false before layout/routing so silkscreen doesn't clutter or inflate bboxes,
 * then restore and arrange silkscreen uniformly after routing and copper pours finish.
 */
async function setAllDesignatorsVisible(visible = false, hideMetaAttrs = true) {
  const comps = await eda.pcb_PrimitiveComponent.getAll();
  let modified = 0;
  for (const c of comps) {
    const cid = c.getState_PrimitiveId();
    const attrs = await eda.pcb_PrimitiveAttribute.getAll(cid);
    for (const a of attrs) {
      const key = a.getState_Key();
      const aid = a.getState_PrimitiveId();
      if (key === 'Designator') {
        await eda.pcb_PrimitiveAttribute.modify(aid, { valueVisible: visible, keyVisible: false });
        modified++;
      } else if (hideMetaAttrs && ['Name', 'Footprint', 'Device', 'Value'].includes(key)) {
        await eda.pcb_PrimitiveAttribute.modify(aid, { valueVisible: false, keyVisible: false });
        modified++;
      }
    }
  }
  return modified;
}

/**
 * Draw a thin silkscreen leader line pointing from a displaced designator (in nearby blank area)
 * to its dense component body. Avoid pads and solder-mask openings.
 */
async function addDesignatorLeader(layer, fromXMm, fromYMm, toXMm, toYMm, widthMm = 0.15) {
  return addSilkLine(layer, fromXMm, fromYMm, toXMm, toYMm, widthMm);
}

/**
 * Cleanly position a component's Designator attribute on silkscreen (and optionally hide Name/Footprint).
 */
async function positionDesignator(compId, xMm, yMm, rot = 0, heightMm = 1.0, strokeMm = 0.15, alignMode = 5, hideOthers = false) {
  const attrs = await eda.pcb_PrimitiveAttribute.getAll(compId);
  if (!attrs.some(a => a.getState_Key() === 'Designator')) throw new Error('Designator attribute missing');
  for (const a of attrs) {
    const key = a.getState_Key();
    const aid = a.getState_PrimitiveId();
    if (key === 'Designator') {
      await eda.pcb_PrimitiveAttribute.modify(aid, {
        x: mm(xMm),
        y: mm(yMm),
        rotation: rot,
        fontSize: mm(heightMm),
        lineWidth: mm(strokeMm),
        alignMode,
        valueVisible: true,
        keyVisible: false,
      });
    } else if (hideOthers && (key === 'Name' || key === 'Footprint' || key === 'Device')) {
      await eda.pcb_PrimitiveAttribute.modify(aid, {
        valueVisible: false,
        keyVisible: false,
      });
    }
  }
}
