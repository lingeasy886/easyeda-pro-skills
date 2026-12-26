/**
 * Project-Agnostic JLCEDA Pro Schematic Verification & Official Export Script
 *
 * Reads all pages of the active schematic without saving or changing zoom,
 * audits box geometry + orthogonal body crossings + tight parallel wires,
 * runs full DRC, exports Protel2 netlist + BOM rows + official vector PNG ZIP,
 * and restores the starting page after a successful export.
 */

// Page discovery spans the project, but DRC, Protel2 and PNG use the active schematic.
const rawPages = (await eda.dmt_Schematic.getAllSchematicPagesInfo()) || [];
const active = await eda.dmt_SelectControl.getCurrentDocumentInfo();
const currentPage = rawPages.find((p) => p.uuid === active?.uuid);
if (!active?.parentProjectUuid || !currentPage?.parentSchematicUuid || rawPages.some((p) => !p.parentSchematicUuid)) {
  throw new Error('Open a schematic page with an identifiable parent before verifying.');
}
const schematicUuid = currentPage.parentSchematicUuid;
const pages = rawPages.filter((p) => p.parentSchematicUuid === schematicUuid).map((p) => ({
  uuid: p.uuid,
  name: p.name || p.title || p.uuid,
}));

const pageStats = [];
const bomRows = [];
const projectUuid = active.parentProjectUuid;
async function ensurePage(uuid) {
  const doc = await eda.dmt_SelectControl.getCurrentDocumentInfo();
  if (doc?.uuid !== uuid || doc.parentProjectUuid !== projectUuid) {
    throw new Error('Active project or sheet changed during verification. Discard this export.');
  }
}

for (const p of pages) {
  const tabId = await eda.dmt_EditorControl.openDocument(p.uuid);
  if (tabId) {
    try { await eda.dmt_EditorControl.activateDocument(tabId); } catch (e) {}
    try { await eda.dmt_EditorControl.waitForDocumentReady(tabId); } catch (e) {}
  }
  await new Promise((r) => setTimeout(r, 400));
  await ensurePage(p.uuid);

  const comps = await eda.sch_PrimitiveComponent.getAll();
  const wires = await eda.sch_PrimitiveWire.getAll();
  const rects = await eda.sch_PrimitiveRectangle.getAll();
  const parts = comps.filter((c) => c.getState_ComponentType() === 'part');
  const flags = comps.filter((c) => c.getState_ComponentType() === 'netflag');

  // Helper: fetch exact symbol PART BBOX (Y-up local coords) cached by symbol UUID
  const symBboxCache = {};
  async function getLocalPartBbox(comp) {
    const sym = comp.getState_Symbol?.();
    const symUuid = sym && sym.uuid;
    if (!symUuid) return null;
    if (!symBboxCache[symUuid]) {
      const map = {};
      try {
        const src = await eda.lib_Symbol.getDocumentSource(symUuid, 'project');
        if (typeof src === 'string') {
          for (const ln of src.split('\n')) {
            if (!ln.includes('"type":"PART"')) continue;
            const sep = ln.indexOf('||');
            if (sep < 0) continue;
            const head = JSON.parse(ln.slice(0, sep));
            let bodyStr = ln.slice(sep + 2).trim();
            if (bodyStr.endsWith('|')) bodyStr = bodyStr.slice(0, -1);
            const body = JSON.parse(bodyStr);
            if (Array.isArray(body.BBOX) && body.BBOX.length === 4) {
              if (!map.__default) map.__default = body.BBOX;
              if (head.id) map[head.id] = body.BBOX;
              if (body.title) map[body.title] = body.BBOX;
            }
          }
        }
      } catch (e) {}
      symBboxCache[symUuid] = map;
    }
    const map = symBboxCache[symUuid];
    const sub = comp.getState_SubPartName?.();
    return (sub && map[sub]) || map.__default || null;
  }

  function transformBbox(bbox, cx, cy, rotDeg, mirror) {
    const [lx1, ly1, lx2, ly2] = bbox;
    const rad = ((rotDeg || 0) * Math.PI) / 180;
    const cs = Math.cos(rad), sn = Math.sin(rad);
    const corners = [
      [lx1, ly1], [lx2, ly1], [lx2, ly2], [lx1, ly2],
    ];
    let minX = 1e9, maxX = -1e9, minY = 1e9, maxY = -1e9;
    for (const [lx, ly] of corners) {
      const mx = mirror ? -lx : lx;
      const wx = cx + mx * cs - ly * sn;
      const wy = cy + mx * sn + ly * cs;
      if (wx < minX) minX = wx;
      if (wx > maxX) maxX = wx;
      if (wy < minY) minY = wy;
      if (wy > maxY) maxY = wy;
    }
    return { minX, maxX, minY, maxY };
  }

  // Use symbol bounds where available, with a two-pin fallback estimate.
  const bodyBoxes = [];
  const geometryGaps = [];
  for (const c of parts) {
    const des = c.getState_Designator();
    const pins = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(c.getState_PrimitiveId());
    const pinPts = pins.map((pin) => [pin.getState_X(), pin.getState_Y()]);
    const localBbox = await getLocalPartBbox(c);
    let wb = null;
    if (localBbox) {
      wb = transformBbox(localBbox, c.getState_X(), c.getState_Y(), c.getState_Rotation(), c.getState_Mirror());
    } else if (pins.length === 2) {
      const p1 = pins[0], p2 = pins[1];
      const cx = (p1.getState_X() + p2.getState_X()) / 2;
      const cy = (p1.getState_Y() + p2.getState_Y()) / 2;
      const isV = Math.abs(p1.getState_X() - p2.getState_X()) < 1;
      const hw = isV ? 6 : Math.abs(p1.getState_X() - p2.getState_X()) / 2 - 4;
      const hh = isV ? Math.abs(p1.getState_Y() - p2.getState_Y()) / 2 - 4 : 6;
      if (hw > 0 && hh > 0) wb = { minX: cx - hw, maxX: cx + hw, minY: cy - hh, maxY: cy + hh };
    }
    if (wb) {
      bodyBoxes.push({ des, minX: wb.minX, maxX: wb.maxX, minY: wb.minY, maxY: wb.maxY, pinPts, pinCount: pins.length });
    } else {
      geometryGaps.push({ part: des, reason: 'missing body bounds' });
    }
    const attrs = await eda.sch_PrimitiveAttribute.getAll(c.getState_PrimitiveId());
    bomRows.push({
      page: p.name,
      pageUuid: p.uuid,
      primitiveId: c.getState_PrimitiveId(),
      addIntoBom: c.getState_AddIntoBom?.(),
      addIntoPcb: c.getState_AddIntoPcb?.(),
      attributes: attrs.map(a => [a.getState_Key(), a.getState_Value()]).sort(),
      pins: pins.map(pin => [pin.getState_PinNumber(), pin.getState_NoConnected?.()]).sort(),
      desig: des,
      name: c.getState_Name(),
      lcsc: c.getState_SupplierId?.() ?? '',
      mfrPart: c.getState_ManufacturerId?.() ?? '',
    });
  }

  // Build exact bounding boxes for Power/Ground NetFlags
  const flagBoxes = [];
  for (const f of flags) {
    const net = f.getState_Net?.() || '';
    const pins = (await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(f.getState_PrimitiveId())) || [];
    const pinPt = pins.length ? [pins[0].getState_X(), pins[0].getState_Y()] : [f.getState_X(), f.getState_Y()];
    const localBbox = await getLocalPartBbox(f);
    if (localBbox) {
      const wb = transformBbox(localBbox, f.getState_X(), f.getState_Y(), f.getState_Rotation(), f.getState_Mirror());
      flagBoxes.push({ net, pinPt, minX: wb.minX, maxX: wb.maxX, minY: wb.minY, maxY: wb.maxY });
    } else {
      geometryGaps.push({ flag: net, reason: 'missing flag bounds' });
    }
  }

  // 1. Detect component-to-component overlaps (including passives/switches/flags placed inside IC bodies!)
  const compOverlaps = [];
  for (let i = 0; i < bodyBoxes.length; i++) {
    for (let j = i + 1; j < bodyBoxes.length; j++) {
      const a = bodyBoxes[i], b = bodyBoxes[j];
      const ox = Math.min(a.maxX, b.maxX) - Math.max(a.minX, b.minX);
      const oy = Math.min(a.maxY, b.maxY) - Math.max(a.minY, b.minY);
      if (ox > 1.5 && oy > 1.5) {
        compOverlaps.push({ a: a.des, b: b.des, ox: Math.round(ox * 10) / 10, oy: Math.round(oy * 10) / 10 });
      }
    }
  }
  for (const fb of flagBoxes) {
    for (const pb of bodyBoxes) {
      const ox = Math.min(fb.maxX, pb.maxX) - Math.max(fb.minX, pb.minX);
      const oy = Math.min(fb.maxY, pb.maxY) - Math.max(fb.minY, pb.minY);
      if (ox > 2.0 && oy > 2.0) {
        compOverlaps.push({ a: `Flag(${fb.net})`, b: pb.des, ox: Math.round(ox * 10) / 10, oy: Math.round(oy * 10) / 10 });
      }
    }
  }

  // 2. Scan all orthogonal wire segments for component-body crossings, flag interference, label-body overlap, micro-jogs, tight parallels & center NetLabels
  const orthBodyHits = [];
  const flagInterference = [];
  const centerNetLabels = [];
  const labelBodyHits = [];
  const microJogs = [];
  const segs = [];
  const wireLabels = [];
  let wireBends = 0;
  let gndTextLabels = 0;
  for (const w of wires) {
    const wid = w.getState_PrimitiveId();
    // Check named NetLabels on this wire for forbidden center alignment AND component-body text overlap
    try {
      const kids = await eda.sch_PrimitiveAttribute.getAll(wid);
      for (const k of kids) {
        if (k.getState_Key() === 'Name' && k.getState_Value()) {
          const val = k.getState_Value();
          const isVisible = k.getState_ValueVisible?.() !== false;
          if (isVisible && /GND/i.test(val)) {
            gndTextLabels++;
          }
          const lx = k.getState_X(), ly = k.getState_Y();
          const am = k.getState_AlignMode();
          if (am === 4 || am === 5 || am === 6) {
            centerNetLabels.push({ net: val, x: lx, y: ly, alignMode: am });
          }
          // Estimate NetLabel rendered text bounding box (horizontal text sits ~10u above anchor y)
          const rot = Math.round(k.getState_Rotation() || 0) % 180;
          if (rot === 0) {
            if (isVisible) wireLabels.push({ wid, net: val, x: lx, y: ly });
            const estW = Math.max(12, val.length * 5.8);
            const estH = 10;
            let tMinX = lx, tMaxX = lx + estW;
            if (am === 7 || am === 8 || am === 9) { tMinX = lx - estW; tMaxX = lx; }
            else if (am === 4 || am === 5 || am === 6) { tMinX = lx - estW / 2; tMaxX = lx + estW / 2; }
            const tMinY = ly + 1.5, tMaxY = ly + estH;
            for (const b of bodyBoxes) {
              if (b.pinCount < 3) continue; // Check multi-pin IC / connector / relay / switch bodies
              const ox = Math.min(tMaxX, b.maxX) - Math.max(tMinX, b.minX);
              const oy = Math.min(tMaxY, b.maxY) - Math.max(tMinY, b.minY);
              if (ox > 3 && oy > 2) {
                labelBodyHits.push({ net: val, des: b.des, x: lx, y: ly, ox: Math.round(ox), oy: Math.round(oy) });
              }
            }
          }
        }
      }
    } catch (e) {
      geometryGaps.push({ wire: w.getState_PrimitiveId(), reason: String(e) });
    }

    const line = w.getState_Line();
    if (!Array.isArray(line) || !line.length) {
      geometryGaps.push({ wire: w.getState_PrimitiveId(), reason: 'missing wire geometry' });
      continue;
    }
    const partsArr = Array.isArray(line[0]) ? line : [line];
    const wireSegs = [];
    for (const seg of partsArr) {
      if (!Array.isArray(seg) || seg.length < 4 || seg.length % 2 || !seg.every(Number.isFinite)) {
        geometryGaps.push({ wire: w.getState_PrimitiveId(), reason: 'invalid wire geometry' });
        continue;
      }
      // JLCEDA Pro stores merged multi-segment wires as flat 4-number segment tuples [x1,y1,x2,y2, x3,y3,x4,y4,...]
      // Step by 4 when length % 4 === 0 so consecutive independent segments never create phantom jumps!
      const step = seg.length % 4 === 0 ? 4 : 2;
      for (let i = 0; i + 3 < seg.length; i += step) {
        const x1 = seg[i], y1 = seg[i + 1], x2 = seg[i + 2], y2 = seg[i + 3];
        const isH = Math.abs(y1 - y2) < 0.5;
        const isV = Math.abs(x1 - x2) < 0.5;
        if (!isH && !isV) {
          geometryGaps.push({ wire: w.getState_PrimitiveId(), reason: 'non-orthogonal segment', x1, y1, x2, y2 });
          continue;
        }
        const segLen = Math.hypot(x2 - x1, y2 - y1);
        if (segLen < 0.5) continue;
        const sObj = { x1, y1, x2, y2, isH, isV, len: segLen };
        segs.push(sObj);
        wireSegs.push(sObj);
        const loX = Math.min(x1, x2), hiX = Math.max(x1, x2);
        const loY = Math.min(y1, y2), hiY = Math.max(y1, y2);
        for (const b of bodyBoxes) {
          // Inset interior by 2u so wires terminating at outer perimeter pins don't false-positive
          const inMinX = b.minX + 2, inMaxX = b.maxX - 2;
          const inMinY = b.minY + 2, inMaxY = b.maxY - 2;
          if (inMinX >= inMaxX || inMinY >= inMaxY) continue;
          if (hiX > inMinX && loX < inMaxX && hiY > inMinY && loY < inMaxY) {
            orthBodyHits.push({ des: b.des, seg: [x1, y1, x2, y2] });
          }
        }
        for (const fb of flagBoxes) {
          const fMinX = fb.minX + 1.5, fMaxX = fb.maxX - 1.5;
          const fMinY = fb.minY + 1.5, fMaxY = fb.maxY - 1.5;
          if (fMinX >= fMaxX || fMinY >= fMaxY) continue;
          const hitsPin1 = Math.hypot(x1 - fb.pinPt[0], y1 - fb.pinPt[1]) < 1;
          const hitsPin2 = Math.hypot(x2 - fb.pinPt[0], y2 - fb.pinPt[1]) < 1;
          if (hitsPin1 || hitsPin2) continue;
          if (hiX > fMinX && loX < fMaxX && hiY > fMinY && loY < fMaxY) {
            flagInterference.push({ flag: fb.net, pin: fb.pinPt, seg: [x1, y1, x2, y2] });
          }
        }
      }
    }
    // Detect two joined perpendicular legs, each <=6.5u, on non-flag wires.
    const touchesFlag = wireSegs.some((s) =>
      flagBoxes.some(
        (fb) =>
          Math.hypot(s.x1 - fb.pinPt[0], s.y1 - fb.pinPt[1]) < 1 ||
          Math.hypot(s.x2 - fb.pinPt[0], s.y2 - fb.pinPt[1]) < 1
      )
    );
    if (!touchesFlag && wireSegs.length === 2) {
      const [a, b] = wireSegs;
      const joined = [[a.x1, a.y1], [a.x2, a.y2]].some(([x, y]) =>
        Math.hypot(x - b.x1, y - b.y1) < 0.5 || Math.hypot(x - b.x2, y - b.y2) < 0.5);
      if (joined && a.isH !== b.isH && a.len <= 6.5 && b.len <= 6.5) {
        microJogs.push({ a: [a.x1, a.y1, a.x2, a.y2], b: [b.x1, b.y1, b.x2, b.y2] });
      }
    }
    const bendDirs = new Map();
    const bendDeg = new Map();
    for (const s of wireSegs) {
      for (const [px, py] of [[Math.round(s.x1), Math.round(s.y1)], [Math.round(s.x2), Math.round(s.y2)]]) {
        const key = `${px},${py}`;
        if (!bendDirs.has(key)) bendDirs.set(key, new Set());
        bendDirs.get(key).add(s.isV);
        bendDeg.set(key, (bendDeg.get(key) || 0) + 1);
      }
    }
    for (const [key, dirs] of bendDirs.entries()) {
      if (dirs.size === 2 && bendDeg.get(key) === 2) wireBends++;
    }
  }

  const tightParallel = [];
  for (let i = 0; i < segs.length; i++) {
    for (let j = i + 1; j < segs.length; j++) {
      const a = segs[i], b = segs[j];
      if (a.isH && b.isH) {
        const dy = Math.abs(a.y1 - b.y1);
        const ov = Math.min(Math.max(a.x1, a.x2), Math.max(b.x1, b.x2)) - Math.max(Math.min(a.x1, a.x2), Math.min(b.x1, b.x2));
        if (dy > 0.5 && dy <= 5.5 && ov >= 25) {
          tightParallel.push({ dir: 'H', dy, ov, a: [a.x1, a.y1, a.x2, a.y2], b: [b.x1, b.y1, b.x2, b.y2] });
        }
      } else if (a.isV && b.isV) {
        const dx = Math.abs(a.x1 - b.x1);
        const ov = Math.min(Math.max(a.y1, a.y2), Math.max(b.y1, b.y2)) - Math.max(Math.min(a.y1, a.y2), Math.min(b.y1, b.y2));
        if (dx > 0.5 && dx <= 5.5 && ov >= 25) {
          tightParallel.push({ dir: 'V', dx, ov, a: [a.x1, a.y1, a.x2, a.y2], b: [b.x1, b.y1, b.x2, b.y2] });
        }
      }
    }
  }

  // Only audit outer module boxes on circuit pages (skip nested tables/diagram nodes on non-electrical overview pages)
  const boxes = parts.length > 0
    ? rects.map((r) => ({
        x: r.getState_TopLeftX(),
        yTop: r.getState_TopLeftY(),
        w: r.getState_Width(),
        h: r.getState_Height(),
        x2: r.getState_TopLeftX() + r.getState_Width(),
        yBot: r.getState_TopLeftY() - r.getState_Height(),
      }))
    : [];

  let closeCollinearLabels = 0;
  for (let i = 0; i < wireLabels.length; i++) {
    for (let j = i + 1; j < wireLabels.length; j++) {
      const a = wireLabels[i], b = wireLabels[j];
      if (a.wid === b.wid) continue;
      const dx = Math.abs(a.x - b.x);
      const dy = Math.abs(a.y - b.y);
      if (dy <= 1.0 && dx > 0.5 && dx <= 15.0) {
        closeCollinearLabels++;
      }
    }
  }

  let gndFlagsDown = 0;
  let gndFlagsSide = 0;
  for (const f of flags) {
    const net = f.getState_Net?.() || '';
    if (/GND/i.test(net)) {
      const rot = ((Math.round(f.getState_Rotation?.() || 0) % 360) + 360) % 360;
      if (rot === 0) gndFlagsDown++;
      else gndFlagsSide++;
    }
  }

  await ensurePage(p.uuid);
  pageStats.push({
    uuid: p.uuid,
    name: p.name,
    parts: parts.length,
    totalComps: comps.length,
    wires: wires.length,
    geometryGaps,
    compOverlaps,
    labelBodyHits,
    orthBodyHits,
    flagInterference,
    microJogs,
    centerNetLabels,
    tightParallel,
    boxes,
    visualMetrics: { wireBends, gndFlagsDown, gndFlagsSide, gndTextLabels, closeCollinearLabels },
  });
}

const lastPage = pages[pages.length - 1].uuid;
let drc = null;
try { drc = await eda.sch_Drc.check(true, false, true); }
catch (e) { drc = [{ type: 'error', rule: 'DRC_CALL_FAIL', message: String(e) }]; }
await ensurePage(lastPage);

let netlist = '';
try { netlist = await eda.sch_Netlist.getNetlist('Protel2'); }
catch (e) { netlist = 'ERR:' + String(e); }
await ensurePage(lastPage);

let pngZipBase64 = '';
let pngZipName = '';
try {
  const f = await eda.sch_ManufactureData.getPngFile();
  if (f instanceof Blob) {
    pngZipName = f.name || 'schematic_pngs.zip';
    const bytes = new Uint8Array(await f.arrayBuffer());
    const chunks = [];
    const CHUNK = 0x8000;
    for (let i = 0; i < bytes.length; i += CHUNK) {
      chunks.push(String.fromCharCode.apply(null, bytes.subarray(i, i + CHUNK)));
    }
    pngZipBase64 = btoa(chunks.join(''));
  }
} catch (e) {
  pngZipBase64 = 'ERR:' + String(e);
}

await ensurePage(lastPage);
if (active.uuid !== lastPage) {
  const original = await eda.dmt_EditorControl.openDocument(active.uuid);
  if (original) await eda.dmt_EditorControl.activateDocument(original);
  await ensurePage(active.uuid);
}

return { exportedAt: new Date().toISOString(), projectUuid, schematicUuid, pageStats, drc, netlist, bomCount: bomRows.length, bomRows, pngZipName, pngZipBase64 };
