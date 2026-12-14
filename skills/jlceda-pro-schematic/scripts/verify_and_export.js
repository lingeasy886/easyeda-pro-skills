/**
 * Project-Agnostic JLCEDA Pro Schematic Verification & Official Export Script
 *
 * Dynamically discovers all schematic pages in the active project, saves them,
 * audits box geometry + orthogonal body crossings + tight parallel wires,
 * runs full DRC, exports Protel2 netlist + BOM rows + official vector PNG ZIP,
 * and leaves Sheet 1 focused and zoomed-to-fit.
 */

const rawPages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
const pages = (rawPages || []).map((p) => ({
  uuid: p.uuid,
  name: p.name || p.title || p.uuid,
}));

const pageStats = [];
const bomRows = [];

for (const p of pages) {
  const tabId = await eda.dmt_EditorControl.openDocument(p.uuid);
  if (tabId) {
    try { await eda.dmt_EditorControl.activateDocument(tabId); } catch (e) {}
    try { await eda.dmt_EditorControl.waitForDocumentReady(tabId); } catch (e) {}
  }
  await new Promise((r) => setTimeout(r, 400));
  await eda.sch_Document.save();
  try {
    if (tabId) await eda.dmt_EditorControl.zoomToAllPrimitives(tabId);
    else await eda.dmt_EditorControl.zoomToAllPrimitives();
  } catch (e) {}
  await new Promise((r) => setTimeout(r, 250));

  const comps = await eda.sch_PrimitiveComponent.getAll();
  const wires = await eda.sch_PrimitiveWire.getAll();
  const rects = await eda.sch_PrimitiveRectangle.getAll();
  const parts = comps.filter((c) => c.getState_ComponentType() === 'part');

  // Build interior bounding boxes for 2-pin passives to detect orthogonal body crossings
  const bodyBoxes = [];
  for (const c of parts) {
    const des = c.getState_Designator();
    const pins = (await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(c.getState_PrimitiveId())) || [];
    if (pins.length === 2) {
      const p1 = pins[0], p2 = pins[1];
      const cx = (p1.getState_X() + p2.getState_X()) / 2;
      const cy = (p1.getState_Y() + p2.getState_Y()) / 2;
      const isV = Math.abs(p1.getState_X() - p2.getState_X()) < 1;
      const hw = isV ? 6 : Math.abs(p1.getState_X() - p2.getState_X()) / 2 - 4;
      const hh = isV ? Math.abs(p1.getState_Y() - p2.getState_Y()) / 2 - 4 : 6;
      if (hw > 0 && hh > 0) {
        bodyBoxes.push({ des, minX: cx - hw, maxX: cx + hw, minY: cy - hh, maxY: cy + hh });
      }
    }
    bomRows.push({
      page: p.name,
      desig: des,
      name: c.getState_Name(),
      lcsc: c.getState_SupplierId ? c.getState_SupplierId() : '',
      mfrPart: c.getState_ManufacturerId ? c.getState_ManufacturerId() : '',
    });
  }

  // Scan all orthogonal wire segments for component-body crossings & <=5u cramped parallel wires
  const orthBodyHits = [];
  const segs = [];
  for (const w of wires) {
    const line = w.getState_Line();
    if (!line || !line.length) continue;
    const partsArr = Array.isArray(line[0]) ? line : [line];
    for (const seg of partsArr) {
      for (let i = 0; i + 2 < seg.length; i += 2) {
        const x1 = seg[i], y1 = seg[i + 1], x2 = seg[i + 2], y2 = seg[i + 3];
        const isH = Math.abs(y1 - y2) < 0.5;
        const isV = Math.abs(x1 - x2) < 0.5;
        if (!isH && !isV) continue;
        segs.push({ x1, y1, x2, y2, isH, isV });
        const loX = Math.min(x1, x2), hiX = Math.max(x1, x2);
        const loY = Math.min(y1, y2), hiY = Math.max(y1, y2);
        for (const b of bodyBoxes) {
          if (hiX > b.minX && loX < b.maxX && hiY > b.minY && loY < b.maxY) {
            orthBodyHits.push({ des: b.des, seg: [x1, y1, x2, y2] });
          }
        }
      }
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

  pageStats.push({
    name: p.name,
    parts: parts.length,
    totalComps: comps.length,
    wires: wires.length,
    orthBodyHits,
    tightParallel,
    boxes,
  });
}

let drc = null;
try { drc = await eda.sch_Drc.check(true, false, true); }
catch (e) { drc = [{ type: 'error', rule: 'DRC_CALL_FAIL', message: String(e) }]; }

let netlist = '';
try { netlist = await eda.sch_Netlist.getNetlist('Protel2'); }
catch (e) { netlist = 'ERR:' + String(e); }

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

// Leave Sheet 1 focused and zoomed-to-fit for immediate human review
if (pages.length) {
  const tab1 = await eda.dmt_EditorControl.openDocument(pages[0].uuid);
  if (tab1) {
    try { await eda.dmt_EditorControl.activateDocument(tab1); } catch (e) {}
    try { await eda.dmt_EditorControl.zoomToAllPrimitives(tab1); } catch (e) {}
  }
}

return { pageStats, drc, netlist, bomCount: bomRows.length, bomRows, pngZipName, pngZipBase64 };
