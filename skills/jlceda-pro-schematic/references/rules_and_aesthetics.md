# JLCEDA Pro Schematic Rules, Visual Aesthetics & Quality Gate

> Synthesized from **IEC 61082-1 / GB/T 6988**, **IEC 60617 / IEEE Std 315**, **IPC-2612**, **ASME Y14.15**, *The Art of Electronics*, Huawei / TI / NASA hardware review checklists, and iterative live JLCEDA Pro engineering sessions.

---

## Part 1: 15 Engineering Layout & Routing Rules

### 1. Shortest Connections, Coaxial Straight-Line Alignment & Flattened Main Trunks
- **Shortest physical path**: Arrange interconnected pins close together and coaxial at placement time to minimize wire lengths from the source.
- **Compact main-loop placement (no floating long detour wires)**: Place core power-stage and main-path components (such as a switching converter's output inductor, pass FET, or series filter) **tightly adjacent to their driving IC pins** (pulling them inward and closer in height/offset rather than floating them high above on long blank wires) so the primary electrical relationship is unmistakable at a glance.
- **Zero avoidable jogs & micro-elbows (`≤ 10u` turns)**: Whenever two directly connected components can be aligned coaxially (e.g., pull-up resistor → switch pin, gate resistor → MOSFET, LED → series resistor compensating symbol pin offsets, IC feedback pin → divider), **match their pin X (vertical run) or pin Y (horizontal run) directly** so the wire is one straight segment. NEVER create tiny `5–10u` micro-elbows or small U/Z hooks between adjacent pins (e.g., a vertical transistor drain stepping `5u` into an adjacent horizontal resistor) — rotate the passive (e.g., vertical resistor directly coaxially above the drain) or reposition cleanly instead.
- **Direct pin-to-pin mating for standalone 2-component series pairs**: When two components connect strictly **1-to-1 in series** (no T-tap/branch in between and no external row/column alignment constraint requiring spacing — e.g., series current-limiting resistor → indicator LED, vertical load/gate resistor → transistor drain, simple RC/RD series pair), **mate their pins directly pin-to-pin (`pinA.x === pinB.x && pinA.y === pinB.y`, zero intermediate purple wire!)**.
- **Flatten main trunks (no U-shaped dips to shunt parts)**: On horizontal or vertical main power/signal trunks (e.g., input connector → fuse → series diode with a shunt TVS, or series resistor → shunt filter cap), **prioritize pulling the main rail straight/flat** at the primary pin height and dropping a clean T-branch to the shunt component. Never dip the main rail down to a shunt pin and climb back up in a U-bend.
- **Compress series passives**: Never leave long blank purple wires between series resistors/caps (e.g., voltage/feedback dividers, RC filters, snubbers). Keep their intermediate node minimal (direct pin-to-pin or minimal T-tap).
- **Tight peripheral pull-ups/pull-downs**: Place IC peripheral pull-up/pull-down resistors and ports right next to their pins at matching height (while strictly outside the IC's symbol bounding box!).
- **Parallel bus clearance ≥ 2 major grids (`≥20u`)**: Adjacent parallel bus wires (e.g., USB `CC2 / DP / DN / CC1`) must keep at least 2 full grid squares (`≥20u`) vertical/horizontal clearance so lines never look cramped.

### 2. Signal & Power Flow Conventions (IEC 61082-1 / GB/T 6988)
- **Main signals**: Left → Right (inputs/connectors left, processing center, drivers/outputs right).
- **Feedback loops**: Right → Left (output back to summing/FB input).
- **Power hierarchy**: Positive high-voltage rails on top, lower voltages mid, reference grounds and negative rails at bottom.
- **Human-readable connectivity & continuous local output rails**: Prefer direct clean wires between adjacent stages rather than shattering every nearby node into disconnected net-label or power-flag islands. In particular, wire a regulator/converter output (inductor or LDO output pin) directly into **one continuous local output bus rail** tying together its feedback divider, feedforward/output capacitors, and test point with a single shared rail flag — and place that **output rail Power flag at the final downstream end (above the final output filter capacitor)** to clearly mark the filtered output rail, never floating upstream before the capacitors or scattered across duplicate flags.

### 3. Direct Pin-to-Flag Docking (Zero Unnecessary Intermediate Wires) & Multi-Cap Alignment
- **Direct pin-to-flag docking rule**: Whenever clearance allows (zero collision with neighboring pins, component bodies, feedback wires, or text), **dock `Power` and `Ground` NetFlags directly onto the component pin tip (`dx = 0, dy = 0`) and remove the unnecessary intermediate purple wire** — this applies to:
  - Standalone decoupling/bypass caps (`Power` directly on top pin, `Ground` directly on bottom pin);
  - Op-amp / comparator / logic IC supply pins (`V+` / `V-` / `GND`);
  - Pull-up/pull-down resistor rail ends, MOSFET source grounds, diode/TVS ground pins, switches, and test points (`TP`).
- **When an extension wire IS allowed (keep stubs `≤ 10u`)**: Only insert a wire stub between an IC/connector pin and a Power/Ground flag when direct docking would collide with adjacent tight-pitch pins, symbol graphics, or silkscreen (or tie adjacent GND pins cleanly onto one shared GND bus with a single downward GND flag). Keep every required power/ground stub **short (`5–10u` per leg max — never `20–30u` long trailing stems)**.
- **Multi-cap visual alignment**: Align rows of standalone bypass caps by their **final rendered graphic silhouette** (accounting for symbols with `±15` vs `±20` pin spans), with `55–65u` pitch so designators/values never collide.
- **Bus & signal-line shunt components (zero drop wire)**: Mate shunt filter capacitors, clamp diodes, and pull-down resistors **directly onto the horizontal signal/power line (`topPin.y === wireY`, `0` vertical intermediate wire)** and dock `Ground` directly onto their bottom pin (`0` bottom wire). Never insert a `15–25u` vertical drop wire above a shunt RC filter cap when it can touch the horizontal line directly — doing so wastes vertical height and causes its ground flag to collide with adjacent channels or notes below.

### 4. Sideways Ground Flags Instead of Upside-Down U Arches
- For ground pins on the side or top of an IC, dock directly (`gndSideDirect`) when clear, or exit with a **tight horizontal stub (`5–10u`, default `10u`)** and attach a **90°-rotated sideways ground flag** (`rot=270` pointing RIGHT `►`; `rot=90` pointing LEFT `◄`).
- Never enter a downward ground flag (`rot=0`) from straight underneath through its symbol body.

### 5. Zero 4-Way Cross Junctions (`+`) (ASME Y14.15 / IEC 61082)
- **Strictly prohibit 4-way dotted crosses (`+`)**. Offset one branch by `≥15u` to create two unambiguous 3-way T-junctions.
- Unavoidable non-connecting crossings must always be `90°` orthogonal with no dot.

### 6. Endpoint-Anchored NetLabels (Default Origin, Never Center), Strict Column Alignment & Naming (IEEE 315 / IPC-2612)
- **Preserve endpoint-snapping origin (`3` default, `9` allowed for right stubs, NEVER center)**:
  - JLCEDA Pro's native default `NetLabel` origin is **`alignMode = 3` (`LEFT_BOTTOM`, 左下)**.
  - **Free-endpoint wire exiting LEFT**: Keep default **`alignMode = 3` (`LEFT_BOTTOM`)** anchored on the **exact leftmost free endpoint `(tx, ty)`**, with wire length `≥ textWidth`.
  - **Free-endpoint wire exiting RIGHT**: Use **`alignMode = 9` (`RIGHT_BOTTOM`, 右下)** anchored on the **exact rightmost free endpoint `(tx, ty)`**, with wire length `≥ textWidth`.
  - **NEVER set NetLabel origin to Center (`alignMode = 6` / `5` / `4`, e.g., `CENTER_BOTTOM`)** in normal schematics — centered origin breaks clean endpoint snapping onto wire tips and causes labels to drift over junctions/pins. Even on internal horizontal segments, either pull a clean free stub with endpoint-anchored `3`/`9`, or place a left-anchored (`alignMode = 3`) label cleanly in open horizontal whitespace without touching any junction dot or pin.
- **Strict full-column / same-row alignment**: **Every** NetLabel and NetPort along the same IC side (including `EN`, `BOOT`, `RST`, and power/control stubs on that side — zero exceptions!) or staircase fan-out MUST align to **ONE shared outer vertical line** (`tx`, sized to the longest label in that column, using `netLblToX`). Differential/paired signals (`SENSE_P/N`, `RS485_A/B`, `USB_DP/DN`) must also align cleanly to the same vertical X edge.
- **Naming conventions**: UPPERCASE_WITH_UNDERSCORES for all key nets; never leave auto-generated net names on key signals; use one consistent active-low suffix across the entire project (e.g., `_N`); clearly separate mixed-signal grounds (`PGND` / `AGND` / `DGND`) with explicit star-ground bridges (`0Ω` / bead).

### 7. Silkscreen-Aware Pitch
- JLCEDA Pro renders vertical 2-pin designators/values to the **right** of the symbol. Maintain sufficient horizontal pitch:
  - Standard `0402` R/C: `55–65u`
  - TVS / Schottky / dual-diode arrays: `65–75u`
  - Long-name ICs / ferrite beads / voltage references: `85–100u`
- Keep `35–45u` vertical gap between one row's GND text and the next row's Power flag.

### 8. Polarity, Orientation & Port Conventions
- Negative power flags on IC pins (e.g., `-3.3V_A`): exit downward with `rot = 180` (bar pointing down).
- Polarized electrolytic capacitors: always upright (anode up, cathode down).
- Bypass/termination jumper headers: face pins directly toward the bypassed resistor.
- Verified `NetPort` rotations:
  - `IN`: left (`dx < 0`) → `rot=0`; right (`dx > 0`) → `rot=180`
  - `OUT` / `BI`: right (`dx > 0`) → `rot=0`; left (`dx < 0`) → `rot=180`

### 9. Straight-Through Rotation/Mirroring for 3-Pin Clamps & Dual Devices
- Rotate or mirror `BAT54S`, `BAV199`, MOSFETs, TVS arrays, and LDOs so their primary connections pass straight through without Z-jogs or U-turns (e.g., `BAT54S` rotated `270°` puts `+3.3V_D` straight up, `DGND` straight down, and midpoint straight onto the signal line).

### 10. Zero Component-Body, Symbol-Interior, NetLabel & Power/GND-Flag Interference
- **Never place components inside another component's symbol body**: Measure every symbol's real `PART BBOX` (including tall RF/MCU modules with extended antenna keepout outlines, connectors, relays, switches). Never place resistors, capacitors, switches, wires, or power/GND flags inside another component's bounding box or overlapping adjacent components.
- **Never overlap NetLabel text with adjacent IC/component bodies**: Account for every NetLabel's rendered text width (`≈ length × 6.5u`) and height (`≈ 12u` above the wire). When two cascaded ICs sit left-to-right and the downstream IC needs an input NetLabel on its left side, either separate the ICs by `≥ labelWidth + 25u` or drop a clean L-branch into open whitespace below the upstream IC — never let a NetLabel stub or text intrude into the neighboring IC!
- **Never cross component bodies or Power/GND flags with wires**: Route all op-amp feedback loops, diode shorts, relay drives, and IC decoupling paths **completely outside** component bodies AND outside `Power`/`Ground` symbol bodies (stem, ground bars, and net text). Never place a `Ground`/`Power` symbol on top of another wire, pin, component, or PCB note text.
- **Enforce automated full-symbol geometry checks**: `pathHitsPin == 0`, `compOverlaps == 0`, `labelBodyHits == 0` (zero NetLabel text overlapping any component body), `orthBodyHits == 0`, `flagInterference == 0`, `microJogs == 0` (zero tiny `≤ 10u` micro-elbows), and `tightParallel == 0`.

### 11. Multi-Part Component Splitting
- Split multi-part ICs (dual op-amps, dual comparators) cleanly by circuit function across blocks; keep power pins (`V+`/`V-`) on unit `.1` and align their decoupling caps neatly.

### 12. Staircase Fan-Out for High-Density MCUs & Connectors
- Fan out bottom/top dense IC pins with uniform arithmetic step depths (e.g., `20 / 40 / 60 / 80`), splitting left/right with aligned endpoints.

### 13. Mandatory No-Connect (`×`) Flags on All Unused Pins
- Mark every unused NC pin and spare GPIO with the official No-Connect flag (`×`) via `eda.sch_PrimitivePin.modify(pin.id, { x: pin.x, y: pin.y, noConnected: true })` to declare deliberate non-connection and guarantee `CHECKFLOATPIN = 0` & `OBJECTOUTSIDESHEET = 0`.

### 14. Sequential Designators, Metadata & Multi-Sheet Index / Block Diagram Pages
- Use standard prefixes (`R/C/L/FB/U/Q/D/J/SW/F/JP/TP`), ordered logically top-left to bottom-right per sheet.
- Populate title block project name, sheet name, revision, author (`Drawed`), date, and page numbering (`Page X of Y`).
- **Author / Drawer Name (`Drawed` & Revision Log)**: Resolve from the active JLCEDA Pro account via `eda.sys_Environment.getUserInfo()` (`nickname || username`); if unavailable (offline / logged out), fall back to the **current computer name** (`scutil --get ComputerName` / `COMPUTERNAME` / `hostname`). Never hardcode AI/agent names unless explicitly asked by the user.
- **Company / Team LOGO (True Native Title-Block Replacement, Zero Overlay, Zero Stretching, Preserve Alpha)**: Keep JLCEDA Pro's default title-block branding unless the user explicitly provides a custom company/team LOGO. When provided:
  1. Save the original asset in `eda/assets/logo.<ext>` (prefer transparent RGBA PNG) and **keep its alpha channel 100% intact** — NEVER pre-composite/flatten a transparent PNG onto an opaque `#FFFFFF` canvas unless explicitly requested by the user (only empty `alpha == 0` outer margins may be tightly cropped while preserving full transparency).
  2. **True title-block LOGO replacement (NEVER overlay on top of `"嘉立创EDA"`!)**: Use `replaceTitleBlockLogo(...)` in `jlceda_common_helpers.js` to clone the official `Sheet-Symbol_<A4|A3>` into the personal library, open it in Symbol Editor, **delete the built-in `"嘉立创EDA"` `OBJ`**, embed the user's transparent PNG centered inside the `220×40` logo cell (`padding = 4u`) with auto-parsed exact natural aspect ratio, save & bind a `symbolType: 20` Sheet Device, replace the page's `sheet` component (preserving all title-block fields), and close+reopen the schematic tab so the new BLOB flushes cleanly. This yields **0 floating overlay objects** and permanently replaces `"嘉立创EDA"` rather than covering it.
  3. **Standalone / cover-sheet LOGO**: For cover-page headers or blank brand zones outside the title block, embed via `placeLogo(...)` (auto-parses exact natural pixel `(w, h)` from PNG/JPEG/SVG header, scales uniformly, adds inner padding, and centers — **never** stretches to fill a cell).
  4. **Dark-mode contrast**: For dark-ink transparent logos on JLCEDA Pro's dark editor canvas, do NOT silently add an opaque white box — keep transparency intact (prints crisply on white PDF/PNG) and ask whether the user has a light-ink/dark-mode variant if dark-canvas readability is desired.
- **Multi-Sheet Front Pages (Mandatory when circuit sheets ≥ 2)**:
  - **2–3 circuit sheets**: Add a combined Page 1 (`00_Index_BlockDiagram`) containing **Sheet Directory + Revision Table**, **System Architecture Block Diagram**, and **Power Tree / Ground Partition**.
  - **≥ 4 circuit sheets**: Split into **Page 1 (`00_Index`)** (Sheet Directory, Revision Log, Key Specs, Naming/Grounding & PCB DFX Summary) and **Page 2 (`01_System_Block_Diagram`)** (Full-Sheet System Architecture Block Diagram + Power Tree + Cross-Sheet Signal Map).
  - **Zero DRC & BOM Pollution**: Draw all tables, block nodes, and directional arrows exclusively with **non-electrical graphics** (`sch_PrimitiveRectangle`, `sch_PrimitivePolygon`, `sch_PrimitiveText`, using default `color = null` / `fillStyle = 'None'`). Never place electrical `sch_PrimitiveWire` or `NetLabel` objects on Index/Block-Diagram pages.
  - **Language Convention (Index, Diagrams, Titles & Remarks)**: Use the **same language as the host OS locale or JLCEDA Pro's configured UI language** for all directory tables, system block diagrams, power trees, module titles, revision history, and PCB/engineering remarks — unless the user explicitly requires a specific language. Keep electrical net names, designators, and SI units in universal engineering ASCII notation.

### 15. Embedded PCB Layout DFX Notes & Testability
- Add concise PCB layout constraints right inside critical blocks (differential impedance, high-current trace width, Kelvin 4-wire sense, star-ground point, keep ESD/decoupling close to connector/IC).
- Include test points (`TP`) or debug headers for key rails, references, and UART/SWD/USB interfaces.

---

## Part 2: 8 Visual Aesthetics & Typography Rules

1. **30%–40% Whitespace ("Tight Inside, Airy Outside")**: Keep blocks internally compact while leaving clean breathing aisles between blocks for 5-second readability.
2. **Grid-Aligned Macro Boxes**: Align all module rectangles into crisp rows & columns — shared outer frame across sheets (e.g., `x: 20..1620`, `yTop: 1110`), identical row tops/bottoms, identical column left/right edges, uniform `20u` gutters, and balanced visual centering of block contents.
3. **Geometric Symmetry for Multi-Channel & Differential Circuits**: Dual DAC/ADC channels, LED columns, and differential amplifiers must match X/Y pitch, bend geometry, and label lengths identically.
4. **Horizontal-First Text & 3-Tier Typography**: Keep all designators, values, net names, and notes horizontal; differentiate hierarchy strictly by size/weight (Tier 1: bold `13pt` block titles > Tier 2: standard designators/nets > Tier 3: `9pt` PCB notes).
5. **Information Hygiene & Consistent Units**: Keep verbose MPN/package strings in BOM/attributes; unify units across the entire project (`10kΩ`, `100nF`, `10uF` — never mix `10K`, `0.1uF`, `103`).
6. **90° Orthogonal Order**: Strictly horizontal/vertical wires; consistent micro-rhythm (equal staircase steps, aligned pull-up tops, aligned cap rows, aligned GND baselines).
7. **Default Theme-Adaptive Colors First (Contrast Law)**: Use JLCEDA Pro's native default color scheme (`color = null`, `textColor = null`, `fillStyle = 'None'`) for all frames, titles, and normal PCB notes so readability stays crisp in both dark canvas and white print modes. Reserve custom highlight colors (amber/red) strictly for explicit Warning/Caution notes.
8. **Cross-Sheet Style Consistency**: Power bars, ground symbols (`PGND`/`AGND`/`DGND`), `NetPort` styles, No-Connect `×` flags, and common subcircuit patterns must stay 100% uniform across all sheets.

---

## Part 3: Delivery Quality Gate

- [ ] Component count matches BOM exactly (no double placement, no missing parts); sequential standard designators.
- [ ] 100% official LCSC `C` codes with verified `stockNumber > 0`; Basic Parts & 0402 prioritized.
- [ ] All unused NC / spare GPIO pins marked with No-Connect (`×`) using `{ x, y, noConnected: true }`.
- [ ] **DRC = 0 Error, 0 Warning** (`CHECKFLOATPIN = 0`, `OBJECTOUTSIDESHEET = 0`, `ONENETNAME = 0`, `SHOWDANDLING = 0`, `NETOBJECTONGRID = 0`, `ATTRMATCHCODE = 0`).
- [ ] Protel2 netlist has **0 single-pin nets**; all critical power/signal nets verified ≥2 pins and isolated pairs verified crosstalk-free.
- [ ] Zero 4-way crosses (`+`); clean L→R signal flow, R→L feedback, top-positive/bottom-negative power flow.
- [ ] **Multi-sheet front pages & language consistency (when circuit sheets ≥ 2)**: Directory/Index table + System Block Diagram + Power Tree included (`00_Index_BlockDiagram` for 2–3 circuit sheets, or dedicated `00_Index` + `01_System_Block_Diagram` for ≥4 sheets), drawn purely with non-electrical graphics (`0` DRC/BOM impact); all directory/diagram text, module titles, and remarks match the OS/EDA language (or the user's explicitly requested language).
- [ ] All module boxes grid-aligned (shared row/column edges, uniform gutters), **0 overlaps**, clear of title block, using default theme-adaptive colors (`null`); complete title block metadata with `Drawed` / revision author set to the active JLCEDA Pro username (fallback: OS computer name); if a custom company/team LOGO is specified, it is saved in `eda/assets/` and either **natively replaces `"嘉立创EDA"` inside a custom `Sheet-Symbol`** (`replaceTitleBlockLogo`, 0 overlay objects) or sits cleanly in a blank cover/header zone (`placeLogo`), with exact natural aspect ratio + preserved PNG transparency (zero stretching, zero opaque white cover patch).
- [ ] Official full-res vector PNGs exported via `eda.sch_ManufactureData.getPngFile()`.
- [ ] **0 component/flag overlaps** (`compOverlaps == 0`, nothing placed inside IC/MCU bodies), **0 orthogonal wire crossings through ANY component body** (`orthBodyHits == 0`), **0 wire-to-Power/GND-flag interferences** (`flagInterference == 0`), & **0 cramped `≤5u` parallel wires** (`tightParallel == 0`); manual visual inspection confirms zero silkscreen overlaps.
- [ ] **0 center-anchored NetLabels** (`centerNetLabels == 0`: keep default `3` `LEFT_BOTTOM` or `9` `RIGHT_BOTTOM` snapped to free endpoints, never `6`/`5`/`4`), strict full-column alignment across ALL pins on the same IC side (including `EN`/`BOOT`/power stubs), consistent naming & active-low suffix.
- [ ] Coaxial straight-line alignment (zero avoidable Z-jogs), flattened main trunks (no U-shaped dips to shunt devices), direct pin-to-flag docking wherever clearance permits (remove redundant short intermediate wires), tight series passives, visual multi-cap alignment, sideways ground flags, straight-through 3-pin clamps.
- [ ] PCB Layout DFX notes embedded in critical blocks; test points / debug headers present.
- [ ] 30%–40% balanced whitespace, multi-channel symmetry, horizontal typography, unified units, cross-sheet visual consistency.
- [ ] A separate read-only subagent completed the [independent review](independent_review.md) on the final revision, with `PASS`, no unresolved blockers or major issues, and no missing required evidence. Any later design change invalidates that verdict.
- [ ] Review report and evidence retained; disposable intermediates cleaned; design work saved with Sheet 1 zoomed to fit; user's JLCEDA Pro window left open.
