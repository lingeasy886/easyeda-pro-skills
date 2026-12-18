---
name: jlceda-pro-schematic
description: >-
  End-to-end schematic design, LCSC/JLCPCB official SMT part sourcing, programmatic
  layout & routing, DRC/netlist/geometry auditing, and visual quality polishing in
  JLCEDA Pro (嘉立创 EDA 专业版). Use this skill whenever the user asks to create,
  edit, optimize, refactor, audit, verify, or export schematics in JLCEDA Pro /
  LCEDA-Pro, or to check LCSC SMT stock and produce zero-error / zero-warning
  schematics with engineering-grade visual layout.
metadata:
  version: "0.1.0"
---

# JLCEDA Pro Schematic Engineering & Polishing Skill

Follow Stages 1–7 after connection to build or polish schematics in **JLCEDA Pro (嘉立创 EDA 专业版)**. Design completion requires automated checks, visual inspection and an independent schematic review. For a review-only request, report findings without changing the design.

## Hard Non-Negotiable Principles

1. **Protect the user's live window**: Always invoke against the user's open JLCEDA Pro session (`origin: "user"`), save incrementally, and **never close the user's window**.
2. **100% Official LCSC SMT In-Stock Parts**: Every component must come from the JLCEDA system library (`libraryType: '3'`) with verified real LCSC `C` code and `stockNumber > 0`. Prioritize **Basic Parts** and **0402** passives where voltage/power ratings permit. Never fabricate placeholder parts or custom symbols without footprints.
3. **True 0 Error + 0 Warning DRC**: Every unused NC / spare GPIO pin must be marked with the official No-Connect flag (`×`) via `eda.sch_PrimitivePin.modify(pinId, { x: pin.x, y: pin.y, noConnected: true })` (always pass explicit `x, y` to avoid JLCEDA Pro's Y-sign flip bug!).
4. **Never claim a visual fix worked without inspecting the official exported PNGs**: Always export via `eda.sch_ManufactureData.getPngFile()` (never trust cached viewport screenshots) and visually inspect both full pages and zoomed crops of modified regions.
5. **Default Theme-Adaptive Colors**: Always pass `color = null` / `textColor = null` (`fillStyle = 'None'`) for module boxes, titles, and routine PCB notes so JLCEDA Pro auto-adapts cleanly across dark editor mode and white print mode. Reserve custom highlight colors (amber/red) strictly for explicit Warning/Caution callouts.
6. **Language Matching for Directories, Diagrams, Titles & Remarks**: Unless the user explicitly mandates a specific language, query `await eda.sys_I18n.getCurrentLanguage()` (fallback: host OS locale) and write all **Sheet Directory tables, System Block Diagrams, Power Trees, module box titles, revision logs, and PCB/engineering remarks** in that language (e.g., Simplified Chinese for `zh-Hans`; English for `en`). Keep electrical net names (`SPI_MOSI`, `+3.3V_A`), designators (`U1`, `R1`), and SI units (`10kΩ`, `100nF`) in universal ASCII engineering notation.
7. **Drawer / Author Name in Title Blocks & Revision Tables**: Never hardcode an AI assistant name (e.g., `"Antigravity"`) in the title block `Drawed` field or revision table author column. Always resolve the author via `eda.sys_Environment.getUserInfo()` (`nickname || username`), and if unavailable (e.g., offline / not logged in), fall back to the **current computer name** (`scutil --get ComputerName` on macOS, `%COMPUTERNAME%` on Windows, `hostname` on Linux) — or use the helper `getDrawerName(HOST_COMPUTER_NAME)` in `scripts/jlceda_common_helpers.js`.
8. **Company / Team LOGO (True Native Title-Block Replacement, Zero Overlay, Zero Stretching, Preserve Transparency)**: Keep JLCEDA Pro's default branding unless the user provides or specifies a custom company/team LOGO. When specified:
   - Persist the original file inside the project at `eda/assets/logo.<ext>` (prefer transparent RGBA PNG).
   - **Strictly preserve PNG alpha transparency**: NEVER composite/flatten a transparent PNG onto a solid white (`#FFFFFF`) or opaque canvas unless the user explicitly asks for an opaque badge (if the PNG has excessive empty transparent margins, tightly crop only empty `alpha == 0` edges while keeping the background 100% transparent).
   - **True native title-block replacement (NEVER overlay on top of `"嘉立创EDA"`!)**: To place a custom LOGO in the title block's bottom-left logo cell, use `replaceTitleBlockLogo(...)` in `scripts/jlceda_common_helpers.js`: clone the official `Sheet-Symbol_<A4|A3>` into the personal library (`lib_Symbol.copy`), open it in Symbol Editor (`lib_Symbol.openInEditor`), **delete the built-in `"嘉立创EDA"` `OBJ`**, embed the user's transparent PNG centered with exact natural aspect ratio inside the `220×40` cell (`padding = 4u`), save, create a matching `symbolType: 20` Sheet Device (`lib_Device.create`), replace the schematic page's `sheet` component (preserving all title-block metadata), save, and **close + reopen the schematic tab** so the new BLOB renders cleanly (`0` floating overlay objects, `0` DRC warnings, dragging cannot reveal `"嘉立创EDA"`).
   - **Standalone / cover-sheet LOGO**: When placing a LOGO outside the title block (e.g., on `00_Index_BlockDiagram` header), use `placeLogo(...)` (auto-parses natural PNG/JPEG/SVG `(w, h)`, scales uniformly with inner padding, and centers — never stretches to `maxW × maxH`).
   - **Dark-mode contrast check**: If a transparent PNG uses dark ink (e.g., black/dark-navy text), do NOT silently add a white backing box — keep it transparent (which prints sharply on white PDF/PNG export) and ask if the user has a light-ink/white-text transparent LOGO variant for dark-mode canvas viewing.

---

## Connection & 7-Stage Closed-Loop Workflow

### Stage 0 — Connect to Live JLCEDA Pro CLI
Always unset `ELECTRON_RUN_AS_NODE` on macOS (otherwise `LCEDA-Pro` drops into plain Node.js help):

```bash
env -u ELECTRON_RUN_AS_NODE "/Applications/嘉立创EDA(专业版).app/Contents/MacOS/LCEDA-Pro" invoke \
  --session <SESSION_ID> \
  --code-file /abs/path/to/script.js
```

- Use `--code-file` (not `--file`).
- Keep each `invoke` under ~45s (60s timeout): run **one schematic page per script** (`build_s1.js`, `build_s2.js`, ...), followed by `verify_and_export.js`.
- Record the intended boards, sheets and requirements. Before editing an existing circuit, capture its Protel2 netlist per schematic and the permitted connectivity changes for independent comparison.

### Stage 1 — Official Part Selection & Real-Time LCSC SMT Stock Lock
1. Search official devices in JLCEDA Pro library (`libraryType: '3'`), record real `{ uuid, libraryUuid, lcsc }` in `eda/catalog.json`.
2. Audit live stock, Basic/Extended tier, and pricing via LCSC public detail API (no WAF):
   ```text
   https://wmsc.lcsc.com/ftps/wm/product/detail?productCode=<C_CODE>
   ```
3. Replace any `stockNumber == 0` part immediately, and **re-verify pin numbering & coordinates** on the replacement symbol.

### Stage 2 — Macro Sheet, Multi-Page Front Matter & Grid-Aligned Module Boxes
1. Use A3 (`1655 × 1170`) for multi-block sheets; reserve bottom-right title block (`x > 960, y < 230`).
2. **Mandatory Front Pages for Multi-Sheet Projects (`≥ 2` circuit sheets)**:
   - **2–3 circuit sheets**: Add **1 combined front sheet** (`00_Index_BlockDiagram`) as Page 1 containing:
     - **Sheet Directory & Revision History Table** (Page #, Sheet Name, Modules, Key ICs, Revision Log);
     - **System Architecture Block Diagram** (functional blocks, L→R signal/bus flow arrows, control/feedback loops);
     - **Power Tree & Ground Domain Partition** (input → regulators → rails with voltage/current & `PGND/AGND/DGND` star-ground note).
   - **≥ 4 circuit sheets**: Split into **2 dedicated front sheets**:
     - **Page 1 (`00_Index`)**: Sheet Directory Table, Revision History, Key Electrical Specs, Naming/Grounding Conventions & PCB DFX Summary;
     - **Page 2 (`01_System_Block_Diagram`)**: Full-sheet System Architecture Block Diagram, Power Tree & Cross-Sheet Bus Map.
   - **Non-Electrical Primitives Only (0 DRC / 0 BOM Pollution)**: Draw index tables and block diagrams strictly with graphic primitives (`drawTable`, `drawBlockNode`, `drawFlowArrow` in `jlceda_common_helpers.js`, backed by `sch_PrimitiveRectangle` / `sch_PrimitivePolygon` / `sch_PrimitiveText` with default `null` colors) — **never** use `sch_PrimitiveWire`, electrical pins, or `NetLabel` on cover/diagram pages.
   - **Language Consistency**: Match the JLCEDA Pro UI language or current OS system locale for all directory tables, block diagrams, power trees, titles, and remarks, unless the user explicitly specifies another language.
3. Group circuits on every functional sheet into clear blocks wrapped by **grid-aligned rectangles**:
   - Unified outer silhouette across pages (e.g., `x: 20..1620`, `yTop: 1110`);
   - Same-row boxes share exact `yTop` and `yBot`; same-column boxes share exact `x1` and `x2`; uniform gutters (`20u`);
   - Pass `fixedBox` into `endBlock(...)` to assert zero content overflow, and use default colors (`color = null`, `fillStyle = 'None'`, `textColor = null`).

### Stage 3 — Component Placement, Pin Measurement & Polarity Verification
- Reuse the battle-tested helpers in [scripts/jlceda_common_helpers.js](./scripts/jlceda_common_helpers.js).
- Align origins & flags to `snap5` (eliminates half-grid steps while keeping `NETOBJECTONGRID = 0`).
- **Never guess pin coordinates**: immediately call `eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(id)` after placing each part, and wire from measured pins.
- **Always normalize polarized/directional parts** (diodes, TVS, MOSFETs, electrolytic caps, headers) with `orientPin(desig, pinA, pinB, mode)` right after placement.

### Stage 4 — Engineering Routing & Visual Polishing
Apply the full rulebook in [references/rules_and_aesthetics.md](./references/rules_and_aesthetics.md). Key daily rules:
- **Coaxial straight-line alignment, direct 1-to-1 pin mating, direct shunt docking & zero micro-jogs**: Align directly connected pins coaxially (`pinA.x === pinB.x` or `pinA.y === pinB.y`, e.g., pull-up `R` → switch pin, vertical resistor directly atop a MOSFET drain) so connections are single straight lines with **zero small Z-bends or `5–10u` micro-elbows** (rotate passives if needed rather than introducing a tiny turn). Whenever two components connect strictly **1-to-1 in series** with no intermediate T-branch and no external alignment constraint (e.g., series resistor → LED, drain resistor → MOSFET drain), **mate their pins directly pin-to-pin (`0` intermediate wire)**. For **shunt capacitors, clamp diodes, and pull-down resistors** hanging from a horizontal signal/power line (e.g., RC low-pass filter caps, output filter caps, gate pull-downs), **dock the shunt part's top pin directly onto the horizontal line (`0` vertical drop wire)** so it saves vertical space and eliminates label/line collisions below.
- **Flatten main trunks (no U-shaped dips)**: Keep main horizontal/vertical signal and power rails flattened in a straight line (e.g., input connector → fuse → series protection diode straight across), and drop a clean vertical T-branch down to shunt devices (TVS, filter caps, pull-downs) — never dip the main line down to a shunt pin and climb back up.
- **Compact main-loop placement & continuous local bus rails**: Keep primary loop components (e.g., buck/boost output inductor, pass element, series filter) tight and close to their driving IC pin — never float an inductor high/far away on long blank detour wires. Wire the stage output directly into ONE continuous local output bus rail connecting its feedback divider, output capacitors, and test point, and place the single shared **output power rail flag at the final/downstream end above the last output filter capacitor** (rather than upstream before the capacitors) so left-to-right power flow is immediately clear.
- **Zero component / symbol / flag / NetLabel / wire interference**: NEVER place any passive, switch, power/GND flag, NetLabel text, or wire inside or crossing another component's symbol body (including multi-pin ICs, cascaded logic gates, relays, connectors, switches), and NEVER let wires cross through any `Power`/`Ground` symbol stem/bars/text. When two cascaded ICs need a NetLabel between them, leave `≥ labelWidth + 25u` horizontal pitch or route a clean L-drop into open whitespace below the upstream IC. Keep **≥2-grid (`≥20u`) spacing** between parallel bus wires.
- **Direct pin-to-flag docking & ultra-short IC power/ground stubs (`≤10u`)**: Whenever clearance permits (no adjacent-pin, body, wire, or text collision), dock `Power` and `Ground` flags directly onto component pins (`dx = 0, dy = 0`) — including bypass caps, op-amp supply pins (`V+`/`V-`), pull-ups/pull-downs, MOSFET sources, switches, and test points. When an extension wire IS needed to clear neighboring pins on an IC or connector, keep each leg **compact (`5–10u` max, never `20–30u` long trailing stems)**.
- **No 4-way crosses (`+`)**: split every 4-way node into two clean 3-way T-junctions offset by `≥15u`.
- **Sideways ground flags (`gndSide`)**: on side/top GND pins (when not directly dockable or tied to a shared vertical GND trunk), exit horizontally with a tight `5–10u` stub (default `10u`) and rotate `Ground`/`AnalogGround` (`rot=270` right `►`, `rot=90` left `◄`) instead of drawing upside-down U arches.
- **Strict NetLabel origin (`3`/`9`, NEVER center) & full-column alignment**:
  - Keep JLCEDA Pro's default **Bottom-Left origin (`alignMode = 3`)** on left-exiting stubs (snapped to the exact left free endpoint), and optionally **Bottom-Right (`alignMode = 9`)** on right-exiting stubs (snapped to the exact right free endpoint).
  - **NEVER change a NetLabel's origin to Center (`alignMode = 6` / `5` / `4`)** in normal wiring — centered origins break clean endpoint snapping onto wire tips. Even on internal horizontal trunks, use left-anchored (`alignMode = 3`) or pull a clean endpoint stub.
  - **Align EVERY label on the same IC side/column** (including `EN`, `BOOT`, `RST`, power/control pins on that side) to ONE exact outer alignment coordinate (`netLblToX`), sized to the longest label in that column.
- **Rotate/mirror 3-pin clamps** (e.g., `BAT54S`) for straight-through vertical/horizontal connections without U-turns.
- **Mark all unused pins with No-Connect (`×`)** using `{ x: pin.x, y: pin.y, noConnected: true }`.
- **Add concise PCB DFX notes** (impedance, trace width, Kelvin sense, star ground) in default color (`null`).

### Stage 5 — Automated Verification & Official Export
Activate a page of each in-scope schematic in turn. Run the following once per schematic, in a fresh output directory per revision and schematic. The exporter saves pages; for read-only reviews use supplied snapshots or collect evidence without saving. Reconcile the expected sheet list against the export; the active schematic does not cover other boards.

```bash
# 1. Run DRC + netlist + BOM + geometry scan + official PNG ZIP export
env -u ELECTRON_RUN_AS_NODE "/Applications/嘉立创EDA(专业版).app/Contents/MacOS/LCEDA-Pro" invoke \
  --session <SESSION_ID> \
  --code-file <SKILL_DIR>/scripts/verify_and_export.js > /tmp/jlceda_verify.json

# 2. Unpack PNGs + netlist and produce review-input.json on automated success
python3 <SKILL_DIR>/scripts/audit_schematic.py /tmp/jlceda_verify.json --out-dir ./eda/exports/<revision>/<schematic>
```

Stop on a failed command, incomplete evidence, or any non-zero result below. The script does not grant design approval.
- `DRC errors or warnings > 0`
- `Single-pin nets > 0`
- `Module box overlaps > 0`
- `Component-to-component body overlaps (including parts/flags inside IC bodies) > 0`
- `NetLabel text overlapping component bodies > 0`
- `Orthogonal wires crossing ANY component body (2-pin passives AND multi-pin ICs/connectors/relays/switches) > 0`
- `Wires interfering with Power/Ground NetFlag symbols > 0`
- `Tiny micro-jogs / short-turn elbows (<= 10u consecutive turns with <= 6u leg) > 0`
- `Center-anchored NetLabels (alignMode in {4, 5, 6}) > 0`
- `Tight parallel wires (spacing <= 5u, overlap >= 25u) > 0`

### Stage 6 — Visual Inspection & Iterative Polish
1. Open every freshly unpacked full-res PNG in `eda/exports/` and inspect dense blocks with zoomed crops.
2. Check for silkscreen collisions, misaligned labels, stray stubs, or box crowding.
3. Fix affected sheets within scope, save, repeat Stage 5 and re-inspect. Retain the final evidence for Stage 7.

### Stage 7 — Independent schematic sign-off

1. **Before declaring a new or revised design complete, launch one fresh, independent subagent** using the host's delegation tool. Choose a reviewer who did not design or edit the circuit. Use a clean context where supported. Send the [professional checker brief](./references/independent_review.md), requirements, expected scope, approved changes, baseline (for edits), relevant datasheets and the final per-schematic `review-input.json`, `.net`, official PNGs and audit logs. Include interface mates across boards. Do not give the reviewer the designer's conclusions. Wait for its report. A checker receiving this assignment follows the brief only and never delegates.
2. Keep the checker read-only. Save the returned report with the reviewed snapshot as `independent-review.md`. Report automated results and the independent verdict separately, including coverage, findings and unresolved items. If delegation is unavailable, declined or fails, mark **independent review incomplete**; self-review is not a substitute.
3. Only `PASS` on the exact final revision closes the review. On `REWORK`, correct confirmed issues within the authorized scope; on `INCOMPLETE`, collect missing evidence. After design changes rerun Stages 5–7 with fresh exports, prior issue IDs and the original baseline. Stop and report unresolved items if evidence, authorization or a design decision is missing, or if the same problem persists without progress. Never suppress warnings or silently change electrical intent to pass.
4. Retain the report and supporting exports. Clean only disposable intermediates, leaving the user's editor open on the first sheet zoomed to fit after design work.

---

## Reference Documentation & Helpers

- **Engineering Rules, Aesthetics & Delivery Checklist**: [references/rules_and_aesthetics.md](./references/rules_and_aesthetics.md)
- **JLCEDA Pro API Pitfalls, Verified Enums & Wipe/Align Recipes**: [references/jlceda_pro_api_pitfalls.md](./references/jlceda_pro_api_pitfalls.md)
- **Reusable Builder Helper Library**: [scripts/jlceda_common_helpers.js](./scripts/jlceda_common_helpers.js)
- **Generic Verification & Official Export Script**: [scripts/verify_and_export.js](./scripts/verify_and_export.js)
- **Automated Quality Gate Auditor**: [scripts/audit_schematic.py](./scripts/audit_schematic.py)
