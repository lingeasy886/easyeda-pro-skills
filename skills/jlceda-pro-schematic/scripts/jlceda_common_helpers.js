/**
 * Reusable JLCEDA Pro (嘉立创 EDA 专业版) Schematic Builder Helper Library
 *
 * Usage in your generator (Python/Node):
 *   Prepend:
 *     const PROJECT_ID = '<projectUuid>';
 *     const SCHEMATIC_NAME = '<schematicName>';
 *     const CAT = { R_10K: { uuid: '...', libraryUuid: '...', lcsc: 'C...' }, ... };
 *   Then include this file, followed by your sheet placement & wiring code.
 */

const P = {};
const COMPS = {};
const ALL_PINS = [];
const ERRORS = [];
const COLLISIONS = [];
const WIRE_SEGS = [];
const BOXES = [];

const snap10 = (v) => Math.round(v / 10) * 10;
const snap5 = (v) => Math.round(v / 5) * 5;
// Secondary spacing target between the aligned signal NetLabel (text/label extent) and its
// component electrical connection point: about 20u (four 5u snap steps).
// Alignment across the whole component-side group takes priority over exact spacing.
const NET_LABEL_TARGET_CLEARANCE = 20;

/**
 * Resolve schematic drawer/author name:
 *   1. Active JLCEDA Pro account (nickname || username) via eda.sys_Environment.getUserInfo()
 *   2. Fallback to host computer name (pass fallbackComputerName or define global HOST_COMPUTER_NAME)
 */
function getDrawerName(fallbackComputerName = '') {
  try {
    const u = eda.sys_Environment?.getUserInfo?.();
    const name = (u?.nickname || u?.username || '').trim();
    if (name) return name;
  } catch (e) {}
  return (
    (fallbackComputerName || (typeof HOST_COMPUTER_NAME !== 'undefined' ? HOST_COMPUTER_NAME : '') || '').trim() ||
    'Unknown'
  );
}

/**
 * Resolve active JLCEDA Pro UI language (e.g. 'zh-Hans', 'en'), falling back to host OS locale.
 */
async function getUiLanguage(fallbackLocale = '') {
  try {
    const lang = await eda.sys_I18n?.getCurrentLanguage?.();
    if (lang) return lang;
  } catch (e) {}
  return fallbackLocale || (typeof HOST_LOCALE !== 'undefined' ? HOST_LOCALE : 'zh-Hans');
}

/**
 * DESTRUCTIVE full-page rebuild: removes every non-sheet primitive on this page.
 * Use only for a new page or a page explicitly included in an overall design rebuild.
 * Never call during a local 改图 (drawing revision) or on an unaffected sheet.
 */
async function initPage(pageUuid, pageName) {
  const tabId = await eda.dmt_EditorControl.openDocument(pageUuid);
  if (tabId) {
    try { await eda.dmt_EditorControl.activateDocument(tabId); } catch (e) {}
    try { await eda.dmt_EditorControl.waitForDocumentReady(tabId); } catch (e) {}
  }
  await new Promise((r) => setTimeout(r, 800));

  async function wipeAll() {
    const oldComps = await eda.sch_PrimitiveComponent.getAll();
    const delCompIds = oldComps
      .filter((c) => c.getState_ComponentType() !== 'sheet')
      .map((c) => c.getState_PrimitiveId());
    if (delCompIds.length) await eda.sch_PrimitiveComponent.delete(delCompIds);
    const oldWires = await eda.sch_PrimitiveWire.getAll();
    if (oldWires.length) await eda.sch_PrimitiveWire.delete(oldWires.map((w) => w.getState_PrimitiveId()));
    const oldTexts = await eda.sch_PrimitiveText.getAll();
    if (oldTexts.length) await eda.sch_PrimitiveText.delete(oldTexts.map((t) => t.getState_PrimitiveId()));
    const oldRects = await eda.sch_PrimitiveRectangle.getAll();
    if (oldRects.length) await eda.sch_PrimitiveRectangle.delete(oldRects.map((r) => r.getState_PrimitiveId()));
    const oldPolys = await eda.sch_PrimitivePolygon.getAll();
    if (oldPolys.length) await eda.sch_PrimitivePolygon.delete(oldPolys.map((p) => p.getState_PrimitiveId()));
    const oldObjs = await eda.sch_PrimitiveObject.getAll();
    if (oldObjs.length) await eda.sch_PrimitiveObject.delete(oldObjs.map((o) => o.getState_PrimitiveId()));
    await eda.sch_Document.save();
    await new Promise((r) => setTimeout(r, 1200));
  }

  await wipeAll();

  // Remove orphaned standalone NetLabels via Source API, then verify no cached objects resurrected
  try {
    if (typeof PROJECT_ID !== 'undefined' && typeof SCHEMATIC_NAME !== 'undefined') {
      const nlRes = await eda.sch_Document.getElementsInRegion({
        projectId: PROJECT_ID,
        schematicName: SCHEMATIC_NAME,
        pageName,
        region: { minX: -1000, minY: -1000, maxX: 3000, maxY: 3000 },
        types: ['NetLabel'],
      });
      if (nlRes?.ok && nlRes.value?.length) {
        for (const nl of nlRes.value) {
          await eda.sch_SourcePrimitiveAttribute.removeNetLabel({
            projectId: PROJECT_ID,
            schematicName: SCHEMATIC_NAME,
            pageName,
            primitiveId: nl.primitiveId,
          });
        }
        await new Promise((r) => setTimeout(r, 1500));
        const rem = (await eda.sch_PrimitiveComponent.getAll()).filter(
          (c) => c.getState_ComponentType() !== 'sheet'
        );
        if (rem.length > 0) await wipeAll();
      }
    }
  } catch (e) {}
}

let CUR_BLK = null;
function trackPt(x, y, padL = 0, padR = 0, padB = 0, padT = 0) {
  if (!CUR_BLK) return;
  CUR_BLK.minX = Math.min(CUR_BLK.minX, x - padL);
  CUR_BLK.maxX = Math.max(CUR_BLK.maxX, x + padR);
  CUR_BLK.minY = Math.min(CUR_BLK.minY, y - padB);
  CUR_BLK.maxY = Math.max(CUR_BLK.maxY, y + padT);
}

function beginBlock(title) {
  CUR_BLK = { title, minX: 1e9, maxX: -1e9, minY: 1e9, maxY: -1e9 };
}

// Grid-aligned or auto-fit module box using JLCEDA Pro default theme-adaptive colors (null)
async function endBlock(padX = 20, padBot = 20, padTop = 34, fixedBox = null) {
  if (!CUR_BLK) return null;
  let x, y, w, h;
  if (fixedBox) {
    x = fixedBox.x1;
    y = fixedBox.yBot;
    w = fixedBox.x2 - fixedBox.x1;
    h = fixedBox.yTop - fixedBox.yBot;
    if (
      CUR_BLK.minX < x + 2 ||
      CUR_BLK.maxX > fixedBox.x2 - 2 ||
      CUR_BLK.minY < y + 2 ||
      CUR_BLK.maxY > fixedBox.yTop - 20
    ) {
      ERRORS.push(
        `Box overflow "${CUR_BLK.title}": content=[${CUR_BLK.minX},${CUR_BLK.maxX},${CUR_BLK.minY},${CUR_BLK.maxY}] vs box=[${x},${fixedBox.x2},${y},${fixedBox.yTop}]`
      );
    }
  } else {
    x = snap10(CUR_BLK.minX - padX);
    y = snap10(CUR_BLK.minY - padBot);
    w = snap10(CUR_BLK.maxX + padX) - x;
    h = snap10(CUR_BLK.maxY + padTop) - y;
  }
  await eda.sch_PrimitiveRectangle.create(x, y + h, w, h, 0, 0, null, 'none', 1, 0, 'None');
  await eda.sch_PrimitiveText.create(x + 10, y + h - 20, CUR_BLK.title, 0, null, null, 13, true, false, false);
  const res = { title: CUR_BLK.title, x, y, w, h };
  CUR_BLK = null;
  return res;
}

async function place(key, desig, x, y, rot = 0, mirror = false, subPart = undefined) {
  const info = CAT[key];
  if (!info) throw new Error('Unknown part key: ' + key);
  const px = snap5(x);
  const py = snap5(y);
  const comp = await eda.sch_PrimitiveComponent.create(
    { libraryType: '3', libraryUuid: info.libraryUuid, uuid: info.uuid },
    px, py, subPart, rot, mirror, true, true
  );
  const id = comp.getState_PrimitiveId();
  await eda.sch_PrimitiveComponent.modify(id, { designator: desig });
  const pins = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(id);
  const pmap = {};
  for (const pin of pins || []) {
    const obj = {
      desig,
      id: pin.primitiveId || pin.id || pin.getState_PrimitiveId?.(),
      x: pin.x ?? pin.getState_X?.(),
      y: pin.y ?? pin.getState_Y?.(),
      name: pin.pinName ?? pin.getState_PinName?.(),
      num: String(pin.pinNumber ?? pin.getState_PinNumber?.()),
    };
    pmap[obj.num] = obj;
    ALL_PINS.push(obj);
    trackPt(obj.x, obj.y, 12, 12, 12, 12);
  }
  trackPt(px, py, 18, 18, 16, 16);
  if (!P[desig]) P[desig] = {};
  Object.assign(P[desig], pmap);
  COMPS[desig + (subPart ? '_' + subPart : '')] = id;
  return pmap;
}

async function orientPin(desig, pinA, pinB, mode) {
  const m = P[desig];
  const needFlip =
    (mode === 'A_UP' && m[pinA].y < m[pinB].y) ||
    (mode === 'A_RIGHT' && m[pinA].x < m[pinB].x) ||
    (mode === 'A_LEFT' && m[pinA].x > m[pinB].x);
  if (!needFlip) return m;
  const id = COMPS[desig];
  const comp = await eda.sch_PrimitiveComponent.get(id);
  const curRot = comp.getState_Rotation();
  await eda.sch_PrimitiveComponent.modify(id, { rotation: (curRot + 180) % 360 });
  const pins = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(id);
  for (let i = ALL_PINS.length - 1; i >= 0; i--) {
    if (ALL_PINS[i].desig === desig) ALL_PINS.splice(i, 1);
  }
  for (const pin of pins || []) {
    const obj = {
      desig,
      id: pin.primitiveId || pin.id || pin.getState_PrimitiveId?.(),
      x: pin.x ?? pin.getState_X?.(),
      y: pin.y ?? pin.getState_Y?.(),
      name: pin.pinName ?? pin.getState_PinName?.(),
      num: String(pin.pinNumber ?? pin.getState_PinNumber?.()),
    };
    P[desig][obj.num] = obj;
    ALL_PINS.push(obj);
  }
  return P[desig];
}

const topPin = (m) => (m['1'].y >= m['2'].y ? m['1'] : m['2']);
const botPin = (m) => (m['1'].y < m['2'].y ? m['1'] : m['2']);
const leftPin = (m) => (m['1'].x <= m['2'].x ? m['1'] : m['2']);
const rightPin = (m) => (m['1'].x > m['2'].x ? m['1'] : m['2']);

function segHitsPin(x1, y1, x2, y2, ignorePts) {
  const minX = Math.min(x1, x2) - 0.5, maxX = Math.max(x1, x2) + 0.5;
  const minY = Math.min(y1, y2) - 0.5, maxY = Math.max(y1, y2) + 0.5;
  for (const p of ALL_PINS) {
    let ig = false;
    for (const [ix, iy] of ignorePts) {
      if (Math.abs(p.x - ix) < 0.5 && Math.abs(p.y - iy) < 0.5) { ig = true; break; }
    }
    if (ig) continue;
    if (p.x >= minX && p.x <= maxX && p.y >= minY && p.y <= maxY) return p;
  }
  return null;
}

function pathHitsPin(pts, ignorePts) {
  for (let i = 0; i + 2 < pts.length; i += 2) {
    const hit = segHitsPin(pts[i], pts[i + 1], pts[i + 2], pts[i + 3], ignorePts);
    if (hit) return hit;
  }
  return null;
}

async function wire(pts, ignoreExtra = []) {
  const clean = [pts[0], pts[1]];
  for (let i = 2; i < pts.length; i += 2) {
    const px = clean[clean.length - 2], py = clean[clean.length - 1];
    const nx = pts[i], ny = pts[i + 1];
    if (Math.abs(px - nx) < 1e-4 && Math.abs(py - ny) < 1e-4) continue;
    if (Math.abs(px - nx) > 1e-4 && Math.abs(py - ny) > 1e-4) clean.push(nx, py);
    clean.push(nx, ny);
  }
  if (clean.length < 4) return null;
  for (let i = 0; i < clean.length; i += 2) trackPt(clean[i], clean[i + 1], 4, 4, 4, 4);
  const ignores = [[clean[0], clean[1]], [clean[clean.length - 2], clean[clean.length - 1]], ...ignoreExtra];
  const hit = pathHitsPin(clean, ignores);
  if (hit) COLLISIONS.push(`Wire ${JSON.stringify(clean)} hit ${hit.desig}.${hit.num} (${hit.x},${hit.y})`);
  for (let i = 0; i + 2 < clean.length; i += 2) {
    const x1 = clean[i], y1 = clean[i + 1], x2 = clean[i + 2], y2 = clean[i + 3];
    const isH = Math.abs(y1 - y2) < 0.2, isV = Math.abs(x1 - x2) < 0.2;
    for (const s of WIRE_SEGS) {
      if (isH && s.isV) {
        const loX = Math.min(x1, x2), hiX = Math.max(x1, x2);
        const loY = Math.min(s.y1, s.y2), hiY = Math.max(s.y1, s.y2);
        if (s.x1 > loX + 0.5 && s.x1 < hiX - 0.5 && y1 > loY + 0.5 && y1 < hiY - 0.5) {
          COLLISIONS.push(`X-Cross H[${loX}..${hiX},y=${y1}] x V[x=${s.x1},${loY}..${hiY}]`);
        }
      } else if (isV && s.isH) {
        const loX = Math.min(s.x1, s.x2), hiX = Math.max(s.x1, s.x2);
        const loY = Math.min(y1, y2), hiY = Math.max(y1, y2);
        if (x1 > loX + 0.5 && x1 < hiX - 0.5 && s.y1 > loY + 0.5 && s.y1 < hiY - 0.5) {
          COLLISIONS.push(`X-Cross V[x=${x1},${loY}..${hiY}] x H[${loX}..${hiX},y=${s.y1}]`);
        }
      }
    }
    if (isH || isV) WIRE_SEGS.push({ x1, y1, x2, y2, isH, isV });
  }
  try { return await eda.sch_PrimitiveWire.create(clean); }
  catch (e) { ERRORS.push('wire fail ' + JSON.stringify(clean) + ': ' + e); return null; }
}

async function link(a, b, preferHFirst = true) {
  const ig = [[a.x, a.y], [b.x, b.y]];
  if (Math.abs(a.x - b.x) < 1e-4 || Math.abs(a.y - b.y) < 1e-4) {
    const direct = [a.x, a.y, b.x, b.y];
    if (!pathHitsPin(direct, ig)) return await wire(direct);
  }
  const pH = [a.x, a.y, b.x, a.y, b.x, b.y];
  const pV = [a.x, a.y, a.x, b.y, b.x, b.y];
  const first = preferHFirst ? pH : pV;
  const second = preferHFirst ? pV : pH;
  if (!pathHitsPin(first, ig)) return await wire(first);
  if (!pathHitsPin(second, ig)) return await wire(second);
  return await wire(first);
}

async function linkViaX(a, b, mx) { return await wire([a.x, a.y, mx, a.y, mx, b.y, b.x, b.y]); }
async function linkViaY(a, b, my) { return await wire([a.x, a.y, a.x, my, b.x, my, b.x, b.y]); }

// Native Power/Ground NetFlags are the conventional way to draw supply rails and ground domains.
// Never replace +3.3V_DIG / DGND / other power-ground rails with ordinary netLbl() text tags.
async function pwr(net, pin, dx = 0, dy = 0, forceRot = null) {
  const tx = snap5(pin.x + dx), ty = snap5(pin.y + dy);
  if (Math.abs(pin.x - tx) > 0.1 || Math.abs(pin.y - ty) > 0.1) {
    await wire([pin.x, pin.y, tx, pin.y, tx, ty]);
  }
  const rot = forceRot !== null ? forceRot : (dy < 0 ? 180 : 0);
  await eda.sch_PrimitiveComponent.createNetFlag('Power', net, tx, ty, rot, false);
  if (rot === 180) trackPt(tx, ty, 18, 18, 24, 4);
  else trackPt(tx, ty, 18, 18, 4, 24);
}

async function gnd(net, pin, dx = 0, dy = 0, kind = 'Ground') {
  const safeDy = dy > 0 ? 0 : dy;
  const tx = snap5(pin.x + dx), ty = snap5(pin.y + safeDy);
  if (Math.abs(pin.x - tx) > 0.1 || Math.abs(pin.y - ty) > 0.1) {
    await wire([pin.x, pin.y, tx, pin.y, tx, ty]);
  }
  await eda.sch_PrimitiveComponent.createNetFlag(kind, net, tx, ty, 0, false);
  trackPt(tx, ty, 15, 15, 24, 4);
}

// Sideways rotated GND (verified in JLCEDA Pro: rot=270 RIGHT ►, rot=90 LEFT ◄)
// Keep stub compact (default dx = 10u); use gndSideDirect() (dx = 0) whenever unobstructed.
async function gndSide(net, pin, dx = 10, kind = 'Ground') {
  const tx = snap5(pin.x + dx), ty = pin.y;
  if (Math.abs(pin.x - tx) > 0.1) await wire([pin.x, pin.y, tx, ty]);
  const rot = dx >= 0 ? 270 : 90;
  await eda.sch_PrimitiveComponent.createNetFlag(kind, net, tx, ty, rot, false);
  trackPt(tx, ty, dx >= 0 ? 4 : 28, dx >= 0 ? 28 : 4, 16, 16);
}

// Direct zero-wire sideways GND flag docked directly onto pin tip (use whenever clearance permits)
async function gndSideDirect(net, pin, side = 'right', kind = 'Ground') {
  const goRight = side === 'right';
  const rot = goRight ? 270 : 90;
  await eda.sch_PrimitiveComponent.createNetFlag(kind, net, pin.x, pin.y, rot, false);
  trackPt(pin.x, pin.y, goRight ? 4 : 28, goRight ? 28 : 4, 16, 16);
}

// Zero-wire standalone bypass cap (direct Power top & Ground bottom)
async function bypassCap(key, desig, x, y, pwrNet, gndNet, gndKind = 'AnalogGround') {
  const c = await place(key, desig, x, y, 90);
  await pwr(pwrNet, topPin(c), 0, 0, 0);
  await gnd(gndNet, botPin(c), 0, 0, gndKind);
  return c;
}

async function setNetLabelAlign(wireObj, net, alignMode) {
  if (!wireObj) return;
  try {
    const kids = await eda.sch_PrimitiveAttribute.getAll(wireObj.getState_PrimitiveId());
    const nl = (kids || []).find((k) => k.getState_Key() === 'Name' && k.getState_Value() === net);
    if (nl) await eda.sch_PrimitiveAttribute.modify(nl.getState_PrimitiveId(), { alignMode });
  } catch (e) {}
}

// Endpoint-anchored isolated signal NetLabel: target about 20u clear gap to the pin/connection point.
// Total lead ≈ label width + 20u (rounded to grid); not a fixed 20u lead.
// Default LEFT_BOTTOM=3 for left exit, RIGHT_BOTTOM=9 for right exit; NEVER center.
async function netLbl(net, pin, dx = NET_LABEL_TARGET_CLEARANCE) {
  const textW = Math.max(20, Math.ceil((net.length * 6.5) / 5) * 5);
  const minLead = textW + NET_LABEL_TARGET_CLEARANCE;
  const stub = Math.max(Math.abs(dx), minLead);
  const goRight = dx >= 0;
  const tx = snap5(pin.x + (goRight ? stub : -stub));
  const ty = pin.y;
  const wObj = await wire([pin.x, pin.y, tx, ty]);
  await eda.sch_PrimitiveAttribute.createNetLabel(tx, ty, net);
  await setNetLabelAlign(wObj, net, goRight ? 9 : 3);
  if (goRight) trackPt(tx, ty, stub, 4, 6, 14);
  else trackPt(tx, ty, 4, stub, 6, 14);
}

// Aligned-column endpoint-anchored NetLabel: extends from pin to an exact shared outer X line.
// Alignment is primary. Group by component side, choose one shared X for the whole group, then aim
// for about 20u clear space between rendered label text and pin. Longer/shorter gaps are secondary;
// do not reject an aligned target or move one label off-column to force exact 20u.
async function netLblToX(net, pin, targetX) {
  const tx = snap5(targetX);
  const ty = pin.y;
  const goRight = tx > pin.x;
  const wObj = await wire([pin.x, pin.y, tx, ty]);
  await eda.sch_PrimitiveAttribute.createNetLabel(tx, ty, net);
  await setNetLabelAlign(wObj, net, goRight ? 9 : 3);
  const span = Math.abs(tx - pin.x);
  if (goRight) trackPt(tx, ty, span, 4, 6, 14);
  else trackPt(tx, ty, 4, span, 6, 14);
}

// Internal-wire NetLabel: keeps JLCEDA Pro default LEFT_BOTTOM=3 (NEVER sets CENTER_BOTTOM=6)
// Inside a column group prefer netLblToX() with one shared X; netLbl() is for isolated labels.
async function netLblMid(net, x, y, wireObj) {
  const lx = snap5(x), ly = snap5(y);
  await eda.sch_PrimitiveAttribute.createNetLabel(lx, ly, net);
  await setNetLabelAlign(wireObj, net, 3);
  const textW = Math.ceil(net.length * 6.5);
  trackPt(lx, ly, 4, textW, 6, 14);
}

async function port(net, dir, pin, dx = -20) {
  const tx = snap5(pin.x + dx), ty = pin.y;
  await wire([pin.x, pin.y, tx, ty]);
  const rot = dir === 'IN' ? (dx < 0 ? 0 : 180) : (dx < 0 ? 180 : 0);
  await eda.sch_PrimitiveComponent.createNetPort(dir, net, tx, ty, rot, false);
  const portW = Math.max(45, net.length * 6 + 22);
  if (dx < 0) trackPt(tx, ty, portW, 4, 10, 10);
  else trackPt(tx, ty, 4, portW, 10, 10);
}

async function portDown(net, dir, pin, dropY, goRight = false, stubLen = 20) {
  const sy = snap5(pin.y - dropY);
  const tx = snap5(pin.x + (goRight ? stubLen : -stubLen));
  await wire([pin.x, pin.y, pin.x, sy, tx, sy]);
  const rot = dir === 'IN' ? (goRight ? 180 : 0) : (goRight ? 0 : 180);
  await eda.sch_PrimitiveComponent.createNetPort(dir, net, tx, sy, rot, false);
  const portW = Math.max(45, net.length * 6 + 22);
  if (goRight) trackPt(tx, sy, 4, portW, 10, 10);
  else trackPt(tx, sy, portW, 4, 10, 10);
}

async function netLblDown(net, pin, dropY, goRight = false, stubLen = NET_LABEL_TARGET_CLEARANCE) {
  const sy = snap5(pin.y - dropY);
  await wire([pin.x, pin.y, pin.x, sy]);
  await netLbl(net, { x: pin.x, y: sy }, goRight ? stubLen : -stubLen);
}

// CRITICAL: Must pass explicit { x, y } with noConnected:true to prevent JLCEDA Pro Y-sign flip bug!
async function markNoConnect(desig, pinNums) {
  const m = P[desig];
  if (!m) return;
  for (const num of pinNums) {
    const pin = m[String(num)];
    if (pin && pin.id) {
      try {
        await eda.sch_PrimitivePin.modify(pin.id, { x: pin.x, y: pin.y, noConnected: true });
      } catch (e) {
        ERRORS.push(`noConnect fail ${desig}.${num}: ` + e);
      }
    }
  }
}

// Default theme-adaptive color (null) for normal PCB notes; pass '#D97706' / '#DC2626' only for explicit warnings
async function pcbNote(x, y, text, warningColor = null) {
  const nx = snap5(x), ny = snap5(y);
  await eda.sch_PrimitiveText.create(nx, ny, text, 0, warningColor, null, 9, false, false, false);
  const w = Math.ceil(text.length * 5.2);
  trackPt(nx, ny, 2, w, 4, 12);
}

// =============================================================================
// Non-Electrical Front-Page Helpers (Sheet Index Table & System Block Diagram)
// Uses ONLY graphic primitives (Rectangle / Polygon / Text, default null colors)
// -> ZERO electrical pins/wires/nets, ZERO DRC warnings, ZERO BOM pollution!
// =============================================================================

/**
 * Draw a grid-aligned Sheet Index / Revision History / Power Tree table.
 * @param {number} x - Top-left X
 * @param {number} yTop - Top-left Y
 * @param {number[]} colWidths - Width of each column
 * @param {number} rowH - Height of each row (e.g. 28)
 * @param {string[]} headers - Column header strings
 * @param {string[][]} rows - 2D array of cell strings
 */
async function drawTable(x, yTop, colWidths, rowH, headers, rows) {
  const totalW = colWidths.reduce((a, b) => a + b, 0);
  const allRows = [headers, ...rows];
  const totalH = allRows.length * rowH;

  // Outer border & horizontal dividers
  await eda.sch_PrimitiveRectangle.create(x, yTop, totalW, totalH, 0, 0, null, 'none', 1, 0, 'None');
  for (let r = 1; r < allRows.length; r++) {
    const ry = yTop - r * rowH;
    await eda.sch_PrimitivePolygon.create([x, ry, x + totalW, ry], null, null, r === 1 ? 1.5 : 1, 0);
  }
  // Vertical column dividers
  let cx = x;
  for (let c = 0; c < colWidths.length - 1; c++) {
    cx += colWidths[c];
    await eda.sch_PrimitivePolygon.create([cx, yTop, cx, yTop - totalH], null, null, 1, 0);
  }
  // Cell text
  for (let r = 0; r < allRows.length; r++) {
    const isHeader = r === 0;
    const ty = yTop - r * rowH - Math.round(rowH * 0.65);
    let tx = x;
    for (let c = 0; c < colWidths.length; c++) {
      const val = String(allRows[r][c] ?? '');
      if (val) {
        await eda.sch_PrimitiveText.create(tx + 8, ty, val, 0, null, null, isHeader ? 11 : 10, isHeader, false, false);
      }
      tx += colWidths[c];
    }
  }
  trackPt(x, yTop - totalH, 0, totalW, 0, totalH);
  return { x, yTop, w: totalW, h: totalH, yBot: yTop - totalH, x2: x + totalW };
}

/**
 * Draw a non-electrical System Block Diagram node box and return anchor points.
 */
async function drawBlockNode(x, yTop, w, h, title, subtitle = '') {
  const rx = snap5(x), ry = snap5(yTop), rw = snap5(w), rh = snap5(h);
  await eda.sch_PrimitiveRectangle.create(rx, ry, rw, rh, 4, 0, null, 'none', 1.5, 0, 'None');
  const titleY = subtitle ? ry - Math.round(rh * 0.42) : ry - Math.round(rh * 0.58);
  await eda.sch_PrimitiveText.create(rx + 10, titleY, title, 0, null, null, 11, true, false, false);
  if (subtitle) {
    await eda.sch_PrimitiveText.create(rx + 10, ry - Math.round(rh * 0.78), subtitle, 0, null, null, 9, false, false, false);
  }
  trackPt(rx, ry - rh, 0, rw, 0, rh);
  return {
    x: rx,
    yTop: ry,
    w: rw,
    h: rh,
    left: { x: rx, y: snap5(ry - rh / 2) },
    right: { x: rx + rw, y: snap5(ry - rh / 2) },
    top: { x: snap5(rx + rw / 2), y: ry },
    bottom: { x: snap5(rx + rw / 2), y: ry - rh },
  };
}

/**
 * Draw a non-electrical orthogonal directional arrow (with optional bus/signal label).
 * @param {number[]} pts - Orthogonal polyline [x1, y1, x2, y2, ...]
 * @param {string} label - Optional signal/bus annotation
 * @param {{dx?: number, dy?: number}} labelOffset - Offset from midpoint of first/longest segment
 * @param {boolean} bidirectional - Also draw arrowhead at start point
 */
async function drawFlowArrow(pts, label = '', labelOffset = { dx: 0, dy: 8 }, bidirectional = false) {
  if (pts.length < 4) return;
  await eda.sch_PrimitivePolygon.create(pts, null, null, 1.5, 0);
  const drawHead = async (fx, fy, tx, ty) => {
    const dx = tx - fx, dy = ty - fy;
    const len = Math.hypot(dx, dy);
    if (len < 1) return;
    const ux = dx / len, uy = dy / len;
    const ah = 8, aw = 4;
    const bx = tx - ux * ah, by = ty - uy * ah;
    const p1x = bx - uy * aw, p1y = by + ux * aw;
    const p2x = bx + uy * aw, p2y = by - ux * aw;
    await eda.sch_PrimitivePolygon.create([p1x, p1y, tx, ty, p2x, p2y], null, null, 1.5, 0);
  };
  const n = pts.length;
  await drawHead(pts[n - 4], pts[n - 3], pts[n - 2], pts[n - 1]);
  if (bidirectional) await drawHead(pts[2], pts[3], pts[0], pts[1]);

  if (label) {
    // Place label near midpoint of longest segment
    let bestLen = -1, mx = (pts[0] + pts[2]) / 2, my = (pts[1] + pts[3]) / 2;
    for (let i = 0; i + 2 < pts.length; i += 2) {
      const l = Math.hypot(pts[i + 2] - pts[i], pts[i + 3] - pts[i + 1]);
      if (l > bestLen) {
        bestLen = l;
        mx = (pts[i] + pts[i + 2]) / 2;
        my = (pts[i + 1] + pts[i + 3]) / 2;
      }
    }
    await eda.sch_PrimitiveText.create(
      snap5(mx + (labelOffset.dx || 0)),
      snap5(my + (labelOffset.dy || 0)),
      label, 0, null, null, 9, false, false, false, 6
    );
  }
  for (let i = 0; i < pts.length; i += 2) trackPt(pts[i], pts[i + 1], 4, 4, 4, 4);
}

/**
 * Parse natural pixel dimensions { w, h } directly from a PNG / JPEG / SVG data URI.
 * Works in both JLCEDA Pro runtime (atob + Uint8Array) and Node.js (Buffer).
 * Used by placeLogo() to make image stretching mathematically impossible even when imgW/imgH are omitted.
 */
function parseImageDimensionsFromDataUri(dataUri) {
  if (!dataUri || typeof dataUri !== 'string') return null;
  const commaIdx = dataUri.indexOf(',');
  if (commaIdx < 0) return null;
  const header = dataUri.slice(0, commaIdx).toLowerCase();
  const payload = dataUri.slice(commaIdx + 1);

  const decodeBytes = (b64, maxBytes = 65536) => {
    const slice = b64.slice(0, Math.ceil((maxBytes * 4) / 3) + 4);
    if (typeof atob === 'function') {
      const bin = atob(slice);
      const out = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
      return out;
    }
    if (typeof Buffer !== 'undefined') return new Uint8Array(Buffer.from(slice, 'base64'));
    return null;
  };

  // PNG: signature 89 50 4E 47 0D 0A 1A 0A, IHDR width @ bytes 16..19, height @ bytes 20..23
  if (header.includes('image/png') && header.includes(';base64')) {
    const b = decodeBytes(payload, 32);
    if (b && b.length >= 24 && b[0] === 0x89 && b[1] === 0x50 && b[2] === 0x4e && b[3] === 0x47) {
      const w = ((b[16] << 24) | (b[17] << 16) | (b[18] << 8) | b[19]) >>> 0;
      const h = ((b[20] << 24) | (b[21] << 16) | (b[22] << 8) | b[23]) >>> 0;
      if (w > 0 && h > 0) return { w, h };
    }
  }

  // JPEG: scan SOF0/SOF1/SOF2 markers (FF C0 / C1 / C2)
  if ((header.includes('image/jpeg') || header.includes('image/jpg')) && header.includes(';base64')) {
    const b = decodeBytes(payload, 65536);
    if (b && b.length >= 4 && b[0] === 0xff && b[1] === 0xd8) {
      let i = 2;
      while (i + 9 < b.length) {
        if (b[i] !== 0xff) { i++; continue; }
        const marker = b[i + 1];
        if (marker === 0xc0 || marker === 0xc1 || marker === 0xc2) {
          const h = (b[i + 5] << 8) | b[i + 6];
          const w = (b[i + 7] << 8) | b[i + 8];
          if (w > 0 && h > 0) return { w, h };
          break;
        }
        const segLen = (b[i + 2] << 8) | b[i + 3];
        if (segLen < 2) break;
        i += 2 + segLen;
      }
    }
  }

  // SVG: read viewBox or width/height attributes
  if (header.includes('image/svg')) {
    const svg = header.includes(';base64')
      ? (typeof atob === 'function' ? atob(payload) : Buffer.from(payload, 'base64').toString('utf8'))
      : decodeURIComponent(payload);
    const vb = svg.match(/viewBox\s*=\s*["']\s*[\d.-]+\s+[\d.-]+\s+([\d.]+)\s+([\d.]+)\s*["']/i);
    if (vb) {
      const w = parseFloat(vb[1]), h = parseFloat(vb[2]);
      if (w > 0 && h > 0) return { w, h };
    }
    const mw = svg.match(/\bwidth\s*=\s*["']([\d.]+)/i);
    const mh = svg.match(/\bheight\s*=\s*["']([\d.]+)/i);
    if (mw && mh) {
      const w = parseFloat(mw[1]), h = parseFloat(mh[1]);
      if (w > 0 && h > 0) return { w, h };
    }
  }
  return null;
}

/**
 * Embed a user-specified company/team LOGO (from eda/assets/logo.png) onto the schematic.
 * - ALWAYS preserves exact natural aspect ratio: auto-parses natural (w, h) from PNG/JPEG/SVG
 *   dataUri when imgW/imgH are omitted — NEVER stretches or fills maxW x maxH!
 * - ALWAYS preserves original PNG alpha transparency: NEVER pre-composite transparent PNGs onto
 *   a solid white (#FFFFFF) canvas unless the user explicitly asks for an opaque badge.
 * - Automatically adds inner margin (default padding = 3u) and centers the scaled LOGO inside
 *   (x, yTop, maxW, maxH).
 * - NEVER stack on top of JLCEDA Pro's built-in "嘉立创EDA" title-block cell (use a clean blank
 *   header/brand zone, an empty cell, or a custom Sheet symbol instead).
 *
 * @param {string} dataUri - Base64 data URI, e.g. 'data:image/png;base64,...' (alpha intact)
 * @param {number} x - Target bounding box top-left X coordinate (SCH 10mil units)
 * @param {number} yTop - Target bounding box top-left Y coordinate
 * @param {number} maxW - Target bounding box width
 * @param {number} maxH - Target bounding box height
 * @param {number} [imgW=0] - Optional natural pixel width (auto-parsed from dataUri if <= 0)
 * @param {number} [imgH=0] - Optional natural pixel height (auto-parsed from dataUri if <= 0)
 * @param {string} [fileName='logo.png'] - Embedded asset filename
 * @param {{ padding?: number, alignX?: 'left'|'center'|'right', alignY?: 'top'|'center'|'bottom' }} [opts]
 */
async function placeLogo(dataUri, x, yTop, maxW, maxH, imgW = 0, imgH = 0, fileName = 'logo.png', opts = {}) {
  if (!dataUri) return null;
  let natW = imgW, natH = imgH;
  if (!(natW > 0 && natH > 0)) {
    const parsed = parseImageDimensionsFromDataUri(dataUri);
    if (parsed) { natW = parsed.w; natH = parsed.h; }
  }
  if (!(natW > 0 && natH > 0)) {
    throw new Error('placeLogo: unable to detect natural image dimensions; pass imgW and imgH explicitly to prevent stretching.');
  }

  const pad = Math.max(0, opts.padding !== undefined ? opts.padding : 3);
  const availW = Math.max(5, maxW - pad * 2);
  const availH = Math.max(5, maxH - pad * 2);
  const scale = Math.min(availW / natW, availH / natH);
  // Keep 2-decimal precision so aspect-ratio distortion stays < 0.1%
  const w = Math.max(5, Math.round(natW * scale * 100) / 100);
  const h = Math.max(5, Math.round(natH * scale * 100) / 100);

  const alignX = opts.alignX || 'center';
  const alignY = opts.alignY || 'center';
  let drawX = x + pad;
  if (alignX === 'center') drawX = x + (maxW - w) / 2;
  else if (alignX === 'right') drawX = x + maxW - pad - w;

  let drawY = yTop - pad;
  if (alignY === 'center') drawY = yTop - (maxH - h) / 2;
  else if (alignY === 'bottom') drawY = yTop - maxH + pad + h;

  drawX = Math.round(drawX * 100) / 100;
  drawY = Math.round(drawY * 100) / 100;

  const obj = await eda.sch_PrimitiveObject.create(dataUri, drawX, drawY, w, h, 0, false, fileName);
  trackPt(drawX, drawY - h, 0, w, 0, h);
  return obj;
}

/**
 * Genuinely REPLACE JLCEDA Pro's built-in "嘉立创EDA" logo inside the title block (Sheet-Symbol)
 * with a custom transparent company/team LOGO — ZERO overlay, ZERO white cover box, ZERO stretching!
 *
 * Verified empirical workflow in JLCEDA Pro V4.x:
 *   1. Clone official `Sheet-Symbol_<A4|A3>` into the personal library (`eda.lib_Symbol.copy`), or reuse if already created.
 *   2. Open the cloned symbol in Symbol Editor (`eda.lib_Symbol.openInEditor`), delete the built-in "嘉立创EDA" OBJ,
 *      auto-measure the title-block logo cell (`220 x 40` at `[cellX1, cellX1+220] x [10, 50]`), and embed the user's
 *      transparent PNG centered with exact natural aspect ratio (`padding = 4u`).
 *   3. Save & close the symbol tab, create a matching Sheet Device (`symbolType: 20`, `addIntoBom: false`, `addIntoPcb: false`).
 *   4. On the active schematic page, delete the old `sheet` component, place the custom Sheet Device at `(0, 0)`,
 *      restore/merge `otherProperty`, save, and close+reopen the schematic tab so the new BLOB renders cleanly.
 *
 * @param {string} dataUri - Transparent PNG/SVG data URI (optionally trim empty alpha==0 margins first, NEVER flatten onto white!)
 * @param {{
 *   pageSize?: 'A4' | 'A3',
 *   customName?: string,
 *   fileName?: string,
 *   padding?: number,
 *   company?: string,
 *   extraOtherProperty?: Record<string, string>,
 *   imgW?: number,
 *   imgH?: number,
 *   reuseExisting?: boolean
 * }} [opts]
 */
async function replaceTitleBlockLogo(dataUri, opts = {}) {
  if (!dataUri) throw new Error('replaceTitleBlockLogo: dataUri is required');
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  let natW = opts.imgW || 0;
  let natH = opts.imgH || 0;
  if (!(natW > 0 && natH > 0)) {
    const parsed = parseImageDimensionsFromDataUri(dataUri);
    if (parsed) { natW = parsed.w; natH = parsed.h; }
  }
  if (!(natW > 0 && natH > 0)) {
    throw new Error('replaceTitleBlockLogo: unable to parse natural image dimensions; pass imgW and imgH explicitly.');
  }

  const pageSize = (opts.pageSize || 'A3').toUpperCase();
  const sysLib = await eda.lib_LibrariesList.getSystemLibraryUuid();
  const personalLib = await eda.lib_LibrariesList.getPersonalLibraryUuid();
  const customName = opts.customName || `Sheet-Symbol_${pageSize}_CustomLogo`;
  const fileName = opts.fileName || 'logo.png';
  const pad = opts.padding !== undefined ? opts.padding : 4;

  // Remember current schematic page so we can restore & reopen it cleanly
  const curDoc = await eda.dmt_SelectControl.getCurrentDocumentInfo();
  const pageUuid = curDoc && curDoc.uuid;
  if (!pageUuid) throw new Error('replaceTitleBlockLogo: no active schematic page open.');

  // 1. Check if custom Sheet Device already exists in personal library (avoid clutter on multi-page sheets)
  let devUuid = null;
  let symUuid = null;
  if (opts.reuseExisting !== false) {
    const existingDevs = await eda.lib_Device.search(customName, personalLib);
    const hit = (existingDevs || []).find((d) => d.name === customName);
    if (hit) {
      devUuid = hit.uuid;
      symUuid = hit.symbolUuid;
    }
  }

  // 2. Otherwise clone official Sheet-Symbol_<pageSize>, edit it in Symbol Editor, and create matching Sheet Device
  if (!devUuid) {
    const OFFICIAL_SHEET_SYM_UUIDS = {
      A4: 'f2baecf085944dad81faf9a0fd6bfcea',
      A3: '6f8cc47a30c240bbb979c211cee8d9f2',
    };
    let baseSymUuid = OFFICIAL_SHEET_SYM_UUIDS[pageSize];
    if (!baseSymUuid) {
      const found = await eda.lib_Symbol.search(`Sheet-Symbol_${pageSize}`, sysLib);
      const match = (found || []).find((s) => s.type === 20 && s.name === `Sheet-Symbol_${pageSize}`);
      if (!match) throw new Error(`replaceTitleBlockLogo: official Sheet-Symbol_${pageSize} not found in system library.`);
      baseSymUuid = match.uuid;
    }

    symUuid = await eda.lib_Symbol.copy(baseSymUuid, sysLib, personalLib, [], customName);
    await sleep(800);
    const symTab = await eda.lib_Symbol.openInEditor(symUuid, personalLib);
    await sleep(1500);

    // Locate title-block outer RECT (top=190, height=180 in Y-up editor coords) -> logo cell is [cellX1, cellX1+220] x [10, 50]
    const rects = (await eda.sch_PrimitiveRectangle.getAll()) || [];
    let cellX1 = pageSize === 'A4' ? 458 : 943;
    for (const r of rects) {
      const ry = r.getState_TopLeftY();
      const rh = r.getState_Height();
      if (Math.abs(ry - 190) < 2 && Math.abs(rh - 180) < 2) {
        cellX1 = r.getState_TopLeftX();
        break;
      }
    }

    const cellW = 220, cellH = 40, cellYTop = 50;
    const scale = Math.min(Math.max(5, cellW - pad * 2) / natW, Math.max(5, cellH - pad * 2) / natH);
    const drawW = Math.round(natW * scale * 100) / 100;
    const drawH = Math.round(natH * scale * 100) / 100;
    const drawX = Math.round((cellX1 + (cellW - drawW) / 2) * 100) / 100;
    const drawY = Math.round((cellYTop - (cellH - drawH) / 2) * 100) / 100;

    // Delete built-in "嘉立创EDA" OBJ primitive(s) and place the transparent user LOGO natively
    const oldObjs = (await eda.sch_PrimitiveObject.getAll()) || [];
    for (const o of oldObjs) {
      await eda.sch_PrimitiveObject.delete(o.getState_PrimitiveId());
    }
    await eda.sch_PrimitiveObject.create(dataUri, drawX, drawY, drawW, drawH, 0, false, fileName);
    await eda.sch_Document.save();
    await sleep(1000);
    await eda.dmt_EditorControl.closeDocument(symTab);
    await sleep(600);

    devUuid = await eda.lib_Device.create(
      personalLib,
      customName,
      [],
      { symbolUuid: symUuid, symbolType: 20 },
      `Custom ${pageSize} Sheet with Company LOGO`,
      {
        designator: '',
        addIntoBom: false,
        addIntoPcb: false,
        otherProperty: {
          Company: opts.company || '',
          'Page Size': pageSize,
          Version: (opts.extraOtherProperty && opts.extraOtherProperty.Version) || 'V1.0',
          Drawed: (opts.extraOtherProperty && opts.extraOtherProperty.Drawed) || '',
          Reviewed: (opts.extraOtherProperty && opts.extraOtherProperty.Reviewed) || '',
          'Part Number': (opts.extraOtherProperty && opts.extraOtherProperty['Part Number']) || '',
          Description: (opts.extraOtherProperty && opts.extraOtherProperty.Description) || '',
        },
      }
    );
    await sleep(800);
  }

  // 3. Re-activate target schematic page, replace old sheet component, preserve non-@ metadata, save & reopen to flush BLOB
  await eda.dmt_EditorControl.openDocument(pageUuid);
  await sleep(1000);
  const comps = (await eda.sch_PrimitiveComponent.getAll()) || [];
  const oldSheet = comps.find((c) => c.getState_ComponentType && c.getState_ComponentType() === 'sheet');
  const prevOther = oldSheet ? (oldSheet.getState_OtherProperty() || {}) : {};
  if (oldSheet) {
    await eda.sch_PrimitiveComponent.delete(oldSheet.getState_PrimitiveId());
    await sleep(300);
  }
  // CRITICAL: In JLCEDA Pro V4.x, sch_PrimitiveComponent.create() on a Sheet device places the sheet
  // within ~1s but its Promise hangs forever waiting for a "part" callback -> race with 2.2s timeout!
  await Promise.race([
    eda.sch_PrimitiveComponent.create({ libraryUuid: personalLib, uuid: devUuid }, 0, 0, undefined, 0, false, false, false),
    sleep(2200),
  ]);
  // Only pass user-editable non-@ keys to modify (passing @Page Name / @Create Date can stall)
  const compsNow = (await eda.sch_PrimitiveComponent.getAll()) || [];
  const newSheet = compsNow.find((c) => c.getState_ComponentType && c.getState_ComponentType() === 'sheet');
  if (newSheet && (opts.company || opts.extraOtherProperty)) {
    const safePatch = {};
    for (const k of ['Company', 'Drawed', 'Reviewed', 'Version', 'Part Number', 'Description']) {
      if (prevOther[k]) safePatch[k] = prevOther[k];
    }
    if (opts.extraOtherProperty) {
      for (const [k, v] of Object.entries(opts.extraOtherProperty)) {
        if (!k.startsWith('@')) safePatch[k] = v;
      }
    }
    if (opts.company) safePatch.Company = opts.company;
    if (Object.keys(safePatch).length > 0) {
      await Promise.race([
        eda.sch_PrimitiveComponent.modify(newSheet.getState_PrimitiveId(), { otherProperty: safePatch }),
        sleep(2000),
      ]);
    }
  }
  await eda.sch_Document.save();
  await sleep(800);

  // Critical: close & reopen the schematic tab so the newly embedded symbol BLOB flushes into renderer & getPngFile()
  const reopenedDoc = await eda.dmt_SelectControl.getCurrentDocumentInfo();
  if (reopenedDoc && reopenedDoc.tabId) {
    await eda.dmt_EditorControl.closeDocument(reopenedDoc.tabId);
    await sleep(400);
    await eda.dmt_EditorControl.openDocument(pageUuid);
    await sleep(1000);
  }
  return { symUuid, devUuid, personalLib, customName };
}
