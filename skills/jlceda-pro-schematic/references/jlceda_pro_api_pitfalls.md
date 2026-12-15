# JLCEDA Pro CLI & API Empirical Pitfalls Reference

Battle-tested pitfalls and exact verified workarounds for **JLCEDA Pro V4.x** (`LCEDA-Pro invoke` & extension API).

## Pitfall Table

| Symptom | Root Cause | Verified Solution |
| :--- | :--- | :--- |
| `LCEDA-Pro` prints Node.js `--help` instead of executing CLI | Parent shell has `ELECTRON_RUN_AS_NODE=1` set | Always prefix with `env -u ELECTRON_RUN_AS_NODE "/Applications/嘉立创EDA(专业版).app/Contents/MacOS/LCEDA-Pro" invoke --session <ID> --code-file <PATH>` |
| CLI rejects `--file` | Flag name is `--code-file` (or `--code`) | Use `--code-file /abs/path/script.js` |
| `REQUEST_TIMEOUT` after 60s | Single script wipes + deletes many orphan NetLabels + builds 60+ parts in one call | Split into **one page per invoke** (`build_s1.js`, `build_s2.js`, ...). If wiping a heavily cluttered page, wipe in its own quick call first. |
| Deleted all parts & wires, but old `NetLabel`s still float on canvas | `sch_PrimitiveAttribute.getAll()` / `.delete()` cannot remove orphaned standalone `NetLabel`s | Delete normal primitives + `save()`, then query `sch_Document.getElementsInRegion(..., types: ['NetLabel'])` and delete each via `sch_SourcePrimitiveAttribute.removeNetLabel(...)`. |
| Rebuilt page ends up with **double components** (2× count) | `removeNetLabel` is a Source API that mutates disk and triggers async reload; if prior `save()` hasn't settled, old parts resurrect | After normal wipe, `await eda.sch_Document.save()` + wait `1200ms`. After `removeNetLabel`, wait `1500ms`, re-check non-sheet components, and re-wipe if `rem.length > 0`. |
| `sch_PrimitivePin.modify(pinId, { noConnected: true })` teleports pin outside sheet & triggers `OBJECTOUTSIDESHEET` | JLCEDA Pro internal bug flips `y -> -y` when `x/y` are omitted in `sch_PrimitivePin.modify` | **Always pass explicit original pin coords**: `await eda.sch_PrimitivePin.modify(pin.id, { x: pin.x, y: pin.y, noConnected: true })`. Never call `sch_SourcePin.setNoConnect` (returns `INTERNAL_ERROR: 该接口尚未实现`). |
| `getCurrentRenderedAreaImage()` returns stale, clipped, or zoomed-out image | Viewport screenshot depends on tab focus, pan/zoom, and paint timing | **Always export official vector PNGs via `await eda.sch_ManufactureData.getPngFile()`**, which returns a ZIP `Blob` containing crisp full-resolution PNGs for ALL sheets. |
| Sideways ground flag points the wrong direction | Rotation mapping differs from naive expectations | Verified empirically on official PNGs: `rot = 0` points **DOWN**, **`rot = 270`** points **RIGHT (`►`)**, **`rot = 90`** points **LEFT (`◄`)**. |
| Polarized part (`D`, `Q`, `C_elec`) ends up reversed after `create(..., 90)` | `create` rotation and `getState_Rotation()` differ on `90°`/`270°` for some library symbols | Always inspect real pins via `getAllPinsByPrimitiveId(id)` and run `orientPin(desig, pinA, pinB, 'A_UP' \| 'A_LEFT' \| 'A_RIGHT')` right after placing. |
| `createNetLabel(x, y, net)` returns `undefined`; `getAll(wireId)[0]` modifies wrong attribute | `createNetLabel` returns `undefined`, and child index `0` on a wire is often `key === 'Relevance'` | Save `wireObj` when creating the wire; after `createNetLabel(tx, ty, net)`, call `eda.sch_PrimitiveAttribute.getAll(wireObj.getState_PrimitiveId())`, find `k.getState_Key() === 'Name' && k.getState_Value() === net`, then call `modify(nl.id, { alignMode })`. |
| `NetLabel` origin changed to center (`alignMode = 6`), drifting over junctions and failing to snap to wire endpoints | Calling `netLblMid` or setting `alignMode = 6` (`CENTER_BOTTOM`) overrides JLCEDA Pro's default `3` (`LEFT_BOTTOM`) | Keep default **`alignMode = 3` (`LEFT_BOTTOM`)** on left-exiting stubs (anchored at exact left endpoint) and **`alignMode = 9` (`RIGHT_BOTTOM`)** on right-exiting stubs (anchored at exact right endpoint). **Never use `alignMode = 4/5/6` (Center)** in normal wiring; even on internal wires, use `3` or pull a clean endpoint stub. |
| Components placed inside tall RF/MCU symbol bodies (e.g., extended antenna keepout outlines) pass naive 2-pin `bodyBoxes` audit | Checking `pins.length === 2` misses all multi-pin ICs, relays, switches, and symbols whose outline extends beyond their pins | Query `await eda.lib_Symbol.getDocumentSource(comp.getState_Symbol().uuid, 'project')` (cached per symbol UUID) and parse the `PART` record's `"BBOX": [x1, y1, x2, y2]` (Y-up local coords, rotated CCW by `getState_Rotation()` after `mirror ? -x : x`) for **every** part and `netflag`! |
| Custom hex colors (`#1E3A8A`, `#64748B`, `#94A3B8`) look dim or unreadable on dark canvas / white print | Fixed hex colors do not invert across EDA themes | Pass **`color = null`** and **`textColor = null`** (`fillStyle = 'None'`) for all normal boxes, titles, and notes so JLCEDA Pro uses its high-contrast theme-adaptive defaults. |
| Parsing `sch_PrimitiveWire.getState_Line()` drops segments or creates phantom crossings | `getState_Line()` stores merged multi-segment wires as flat 4-number segment tuples `[x1, y1, x2, y2, x3, y3, x4, y4, ...]` (`length % 4 === 0`) or nested arrays; stepping by `i += 2` pairs the end of one segment with the start of another! | Normalize with `const parts = Array.isArray(line[0]) ? line : [line];` and step by `const step = seg.length % 4 === 0 ? 4 : 2;` (`for (let i = 0; i + 3 < seg.length; i += step)`). |
| `sch_PrimitiveComponent.modify(id, { x, y })` throws `仅当器件类型为元件时允许使用该函数进行修改` | `modify()` only supports `componentType === 'part'`, not `netflag` / `netport` | To move a `Power`/`Ground` NetFlag, delete the old flag (`sch_PrimitiveComponent.delete(id)`) and recreate it at the new `(x, y)` via `createNetFlag(...)`. |
| Direct pin-to-pin mated components trigger `OVERLAPPIN` + `CHECKFLOATPIN` DRC errors after `modify(id, { x, y })` | `modify()` repositions geometry without triggering JLCEDA Pro's zero-length pin-to-pin binding wire `[x, y, x, y]` (and `sch_PrimitiveWire.create([x, y, x, y])` rejects zero-length wires) | Always place directly mated pin-to-pin components via **`sch_PrimitiveComponent.create({ libraryType: '3', libraryUuid, uuid }, ...)`** (when modifying an existing sheet, delete & recreate one of the mated parts at the target coordinate), which auto-binds the touching pins with **0 DRC and 0 intermediate wire**. |
| Regex parsing Protel2 netlist reports fake single-pin nets | Part names can contain `)` (e.g., `15EDGRC-3.81-04P-14-00A(H)`), truncating naive `[^\)]*` regexes | Match standalone closing parenthesis lines: `r'\(\r?\n([^\r\n]+)\r?\n(.*?)\r?\n\)'`. |
| Multi-cap row aligned by origin `y` looks vertically uneven | Different LCSC capacitor symbols have different pin spans (e.g., `±20` vs `±15`) | Measure real `topPin`/`botPin` or align by rendered visual plate/body center rather than assuming uniform `±20`. |
| Embedded LOGO is stretched to fill the entire title-block cell | Calling `sch_PrimitiveObject.create(dataUri, x, y, cellW, cellH, ...)` directly with cell dimensions (or omitting `imgW`/`imgH`) forces non-uniform scaling | Use upgraded `placeLogo(...)` which auto-parses natural `(w, h)` from PNG IHDR / JPEG SOF / SVG `viewBox` (via `atob` + `Uint8Array`), scales uniformly with inner padding (`3u`), and centers inside the box. |
| Transparent PNG LOGO turns into an opaque white rectangle inside the bottom-left `"嘉立创EDA"` cell, or dragging it reveals `"嘉立创EDA"` underneath | Scripts overlay a floating `sch_PrimitiveObject` (and pre-composite onto `#FFFFFF` `alpha=255` to mask `"嘉立创EDA"`), instead of replacing the logo inside the `Sheet-Symbol` itself | **NEVER overlay or brush white over `"嘉立创EDA"`**. Use `replaceTitleBlockLogo(...)`: clone official `Sheet-Symbol_<A4\|A3>` to personal library (`lib_Symbol.copy`), open in Symbol Editor (`lib_Symbol.openInEditor`), **delete** the built-in `"嘉立创EDA"` `OBJ`, embed the original transparent RGBA PNG centered in the `220×40` cell, save, create a `symbolType: 20` Sheet Device, replace the page's `sheet` component, and **close+reopen** the page tab. |
| `eda.lib_Symbol.updateDocumentSource(sheetSymUuid, 'project', patched)` returns `false`, or `sch_PrimitiveComponent.create()` hangs when placing a custom `Sheet` device | (1) `updateDocumentSource` is rejected on `'project'` library; (2) `sch_PrimitiveComponent.create` on a `symbolType: 20` Sheet device completes placement in `<1s` then hangs its Promise waiting for a `"part"` callback; (3) the open tab won't render the new symbol `BLOB` until reopened | Edit cloned symbol via `lib_Symbol.openInEditor` + `sch_PrimitiveObject.delete`/`create` + `save()`; wrap `sch_PrimitiveComponent.create({ libraryUuid: personalLib, uuid: devUuid }, 0, 0, ...)` in **`Promise.race([..., sleep(2200)])`** (bake `Company`/`Drawed`/`Version` into `lib_Device.create` and pass only non-`@` keys to `modify`); then `save()` + **close & reopen the page tab**. |

---

## Verified Official Enums

### `ESCH_PrimitiveTextAlignMode`
- `1 = LEFT_TOP`, `2 = LEFT_MIDDLE`, **`3 = LEFT_BOTTOM`** (JLCEDA Pro default — use for wires exiting LEFT and any internal horizontal label)
- `4 = CENTER_TOP`, `5 = CENTER`, `6 = CENTER_BOTTOM` (**AVOID on NetLabels** — centered origin cannot cleanly snap to wire endpoints!)
- `7 = RIGHT_TOP`, `8 = RIGHT_MIDDLE`, **`9 = RIGHT_BOTTOM`** (allowed for wires exiting RIGHT so origin snaps flush to the right endpoint)

### `ESCH_PrimitiveFillStyle`
- `'None'` (always pass for transparent module boxes!), `'Solid'`, `'Grid'`, `'Horizontal Line'`, `'Vertical Line'`, `'Rhombic Grid'`, `'Left Slash Line'`, `'Right Slash Line'`

### `ESCH_PrimitiveLineType`
- `0 = SOLID`, `1 = DASHED`, `2 = DOTTED`, `3 = DOT_DASHED`

### `createNetPort` Direction & Rotation
- `direction: 'IN'`: left (`dx < 0`) → `rot = 0`; right (`dx > 0`) → `rot = 180`
- `direction: 'OUT' | 'BI'`: right (`dx > 0`) → `rot = 0`; left (`dx < 0`) → `rot = 180`

### `createNetFlag` Kinds & Rotations
- `identification`: `'Power' | 'Ground' | 'AnalogGround' | 'ProtectGround'`
- Power bar: `rot = 0` (upward), `rot = 180` (downward for negative rails like `-3.3V_A`)
- Ground / AnalogGround: `rot = 0` (downward), `rot = 270` (pointing RIGHT `►`), `rot = 90` (pointing LEFT `◄`)

### Active User & UI Language Detection
- **Current logged-in user (synchronous)**: `eda.sys_Environment.getUserInfo()` → `{ username?: string; nickname?: string; uuid?: string; customerCode?: string }`. Use `nickname || username`; fall back to OS computer name (`scutil --get ComputerName` / `COMPUTERNAME` / `hostname`) if empty.
- **Current EDA UI language (async)**: `await eda.sys_I18n.getCurrentLanguage()` → e.g. `'zh-Hans'`, `'en'`. Fall back to host OS locale if unavailable.

### Custom Company / Team LOGO Embedding & Native Title-Block Replacement
- **Mode 1 — True Native Title-Block Replacement (Recommended when placing LOGO in the title block)**:
  - Official system sheet symbols (`libraryType: '3'`, `type: 20`):
    - `Sheet-Symbol_A4`: `symbolUuid = 'f2baecf085944dad81faf9a0fd6bfcea'` (title-block logo cell `[458..678] × [10..50]` in Y-up editor coords, `220 × 40`)
    - `Sheet-Symbol_A3`: `symbolUuid = '6f8cc47a30c240bbb979c211cee8d9f2'` (title-block logo cell `[943..1163] × [10..50]` in Y-up editor coords, `220 × 40`)
  - Verified API chain (encapsulated in `replaceTitleBlockLogo()` in `jlceda_common_helpers.js`):
    1. `eda.lib_Symbol.copy(baseSymUuid, sysLib, personalLib, [], customName)`
    2. `eda.lib_Symbol.openInEditor(symUuid, personalLib)` → `eda.sch_PrimitiveObject.getAll()` → `delete` built-in `"嘉立创EDA"` `OBJ` → `eda.sch_PrimitiveObject.create(transparentPngDataUri, drawX, drawY, drawW, drawH, 0, false, 'logo.png')` → `eda.sch_Document.save()` → `closeDocument(symTab)`
    3. `eda.lib_Device.create(personalLib, customName, [], { symbolUuid: symUuid, symbolType: 20 }, ..., { designator: '', addIntoBom: false, addIntoPcb: false, otherProperty })`
    4. On each schematic page: delete old `sheet` component → `eda.sch_PrimitiveComponent.create({ libraryUuid: personalLib, uuid: devUuid }, 0, 0, undefined, 0, false, false, false)` → restore/merge `otherProperty` → `save()` → **close & reopen schematic tab** (`closeDocument` → `openDocument`) so the new `BLOB` renders immediately!
  - Result: `"嘉立创EDA"` is permanently replaced inside the symbol itself (`0` overlay objects, `0` white patch, `100%` alpha transparency preserved, `0` DRC warnings).
- **Mode 2 — Standalone / Cover-Page LOGO (`placeLogo`)**:
  - **API**: `await eda.sch_PrimitiveObject.create(dataUri, startX, startY, width, height, 0, false, 'logo.png')` where `dataUri` is `'data:image/png;base64,...'` (keep original RGBA alpha intact; `startY` is the **top** edge and the image extends downward to `startY - height`).
  - Always use `placeLogo(dataUri, x, yTop, maxW, maxH, imgW, imgH, fileName, opts)` in `jlceda_common_helpers.js`: auto-parses natural `(w, h)` via `atob` + `Uint8Array`, scales uniformly (`< 0.1%` distortion), applies inner padding (`3u`), and centers inside `(x, yTop, maxW, maxH)`.
  - Include `eda.sch_PrimitiveObject.getAll()` → `delete(...)` inside `initPage()`'s `wipeAll()` so repeated builds never stack duplicate standalone logos.
