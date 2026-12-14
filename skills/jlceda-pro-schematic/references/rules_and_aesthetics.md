# JLCEDA Pro Schematic Rules, Visual Aesthetics & Quality Gate

> Synthesized from **IEC 61082-1 / GB/T 6988**, **IEC 60617 / IEEE Std 315**, **IPC-2612**, **ASME Y14.15**, *The Art of Electronics*, Huawei / TI / NASA hardware review checklists, and iterative live JLCEDA Pro engineering sessions.

---

## Part 1: 15 Engineering Layout & Routing Rules

### 1. Shortest Connections, Straight-Line Alignment & Tight Spacing
- **Shortest physical path**: Arrange interconnected pins close together and coaxial at placement time to minimize wire lengths from the source.
- **Zero avoidable steps (L/Z jogs)**: Whenever two connected components or cascaded stages can be aligned coaxially (e.g., `R16/Q6/R17/Q5`, `LED4/R48` compensating `-5u` symbol pin offset, `U22.5 (FB) -> R32/R33` after shifting a blocking power flag down), align them onto a single straight line.
- **Compress series passives**: Never leave long blank purple wires between series resistors/caps (e.g., feedback dividers `R_A/R_B`, `R_C/R_D`, `R3/R2`, `R32/R33`, `R25/R26`, `R39/C45`). Keep their intermediate node minimal (direct pin-to-pin or 5u tap).
- **Tight peripheral pull-ups/pull-downs**: Place IC peripheral pull-up/pull-down resistors and ports right next to their pins at matching height.
- **Parallel bus clearance ≥ 2 major grids (`≥20u`)**: Adjacent parallel bus wires (e.g., USB `CC2 / DP / DN / CC1`) must keep at least 2 full grid squares (`≥20u`) vertical/horizontal clearance so lines never look cramped.

### 2. Signal & Power Flow Conventions (IEC 61082-1 / GB/T 6988)
- **Main signals**: Left → Right (inputs/connectors left, processing center, drivers/outputs right).
- **Feedback loops**: Right → Left (output back to summing/FB input).
- **Power hierarchy**: Positive high-voltage rails on top, lower voltages mid, reference grounds and negative rails at bottom.
- **Human-readable connectivity**: Prefer direct clean wires between adjacent stages rather than shattering every nearby node into disconnected net-label islands.

### 3. Zero-Wire Standalone Bypass Caps & Visual Multi-Cap Alignment
- **Zero-wire rule**: Standalone decoupling caps connected directly between a power rail and ground must have **zero purple wires** above or below — attach `Power` and `Ground` net flags directly onto the cap's top and bottom pins.
- **Multi-cap visual alignment**: Align rows of standalone bypass caps (`C3/C4/C7/C9`, `C34/C35`, `C39/C40`, `C43/C44`) by their **final rendered graphic silhouette** (accounting for symbols with `±15` vs `±20` pin spans), with `55–65u` pitch so designators/values never collide.
- **Bus shunt caps**: Mate shunt filter caps directly onto the bus rail and directly onto GND below.

### 4. Sideways Ground Flags Instead of Upside-Down U Arches
- For ground pins on the side or top of an IC, exit with a short horizontal wire and attach a **90°-rotated sideways ground flag** (`rot=270` pointing RIGHT `►`; `rot=90` pointing LEFT `◄`).
- Never enter a downward ground flag (`rot=0`) from straight underneath through its symbol body.

### 5. Zero 4-Way Cross Junctions (`+`) (ASME Y14.15 / IEC 61082)
- **Strictly prohibit 4-way dotted crosses (`+`)**. Offset one branch by `≥15u` to create two unambiguous 3-way T-junctions.
- Unavoidable non-connecting crossings must always be `90°` orthogonal with no dot.

### 6. Endpoint-Anchored NetLabels, Column Alignment & Naming (IEEE 315 / IPC-2612)
- **Free-endpoint wires**: Anchor the `NetLabel` strictly on the wire's free endpoint (`(tx, ty)`), with wire length `≥ textWidth`:
  - Exiting LEFT: `alignMode = 3` (`LEFT_BOTTOM`) at the leftmost endpoint.
  - Exiting RIGHT: `alignMode = 9` (`RIGHT_BOTTOM`) at the rightmost endpoint.
- **No-endpoint internal trunks (sole exception)**: Center the label in clean whitespace with `alignMode = 6` (`CENTER_BOTTOM`).
- **Same-row / same-column alignment**: Align all net labels and ports along the same IC side or staircase fan-out to ONE shared outer vertical line (sized to the longest label in that group), plus align differential/paired signals (`SENSE_P/N`, `RS485_A/B`).
- **Naming conventions**: UPPERCASE_WITH_UNDERSCORES for all key nets; never leave auto-generated net names on key signals; use one consistent active-low suffix across the entire project (e.g., `_N`); clearly separate mixed-signal grounds (`PGND` / `AGND` / `DGND`) with explicit star-ground bridges (`0Ω` / bead).

### 7. Silkscreen-Aware Pitch
- JLCEDA Pro renders vertical 2-pin designators/values to the **right** of the symbol. Maintain sufficient horizontal pitch:
  - Standard `0402` R/C: `55–65u`
  - TVS / Schottky / Diode arrays (`SMBJ15A`, `BAT54S`): `65–75u`
  - Long-name ICs / beads / references (`TLV431ACDBZR-TP`, `BLM18PG121SN1D`): `85–100u`
- Keep `35–45u` vertical gap between one row's GND text and the next row's Power flag.

### 8. Polarity, Orientation & Port Conventions
- Negative power flags on IC pins (e.g., `-3.3V_A`): exit downward with `rot = 180` (bar pointing down).
- Polarized electrolytic capacitors: always upright (anode up, cathode down).
- Bypass jumper headers (`JP1`/`JP2`): face pins directly toward the bypassed resistor.
- Verified `NetPort` rotations:
  - `IN`: left (`dx < 0`) → `rot=0`; right (`dx > 0`) → `rot=180`
  - `OUT` / `BI`: right (`dx > 0`) → `rot=0`; left (`dx < 0`) → `rot=180`

### 9. Straight-Through Rotation/Mirroring for 3-Pin Clamps & Dual Devices
- Rotate or mirror `BAT54S`, `BAV199`, MOSFETs, TVS arrays, and LDOs so their primary connections pass straight through without Z-jogs or U-turns (e.g., `BAT54S` rotated `270°` puts `+3.3V_D` straight up, `DGND` straight down, and midpoint straight onto the signal line).

### 10. Zero Component-Body Crossings & Automated Anti-Short Checks
- Route all op-amp feedback loops, diode shorts, and IC decoupling paths **outside** component bodies. Never draw a wire across any IC, resistor, capacitor, or diode body.
- Enforce automated `pathHitsPin` (no accidental pin touches), `orthBodyHits == 0` (zero orthogonal wire segments intersecting component interiors), and `tightParallel == 0` (no `≤5u` cramped parallel wires).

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

## Part 3: 14-Item Delivery Quality Gate

- [ ] Component count matches BOM exactly (no double placement, no missing parts); sequential standard designators.
- [ ] 100% official LCSC `C` codes with verified `stockNumber > 0`; Basic Parts & 0402 prioritized.
- [ ] All unused NC / spare GPIO pins marked with No-Connect (`×`) using `{ x, y, noConnected: true }`.
- [ ] **DRC = 0 Error, 0 Warning** (`CHECKFLOATPIN = 0`, `OBJECTOUTSIDESHEET = 0`, `ONENETNAME = 0`, `SHOWDANDLING = 0`, `NETOBJECTONGRID = 0`, `ATTRMATCHCODE = 0`).
- [ ] Protel2 netlist has **0 single-pin nets**; all critical power/signal nets verified ≥2 pins and isolated pairs verified crosstalk-free.
- [ ] Zero 4-way crosses (`+`); clean L→R signal flow, R→L feedback, top-positive/bottom-negative power flow.
- [ ] **Multi-sheet front pages & language consistency (when circuit sheets ≥ 2)**: Directory/Index table + System Block Diagram + Power Tree included (`00_Index_BlockDiagram` for 2–3 circuit sheets, or dedicated `00_Index` + `01_System_Block_Diagram` for ≥4 sheets), drawn purely with non-electrical graphics (`0` DRC/BOM impact); all directory/diagram text, module titles, and remarks match the OS/EDA language (or the user's explicitly requested language).
- [ ] All module boxes grid-aligned (shared row/column edges, uniform gutters), **0 overlaps**, clear of title block, using default theme-adaptive colors (`null`); complete title block metadata with `Drawed` / revision author set to the active JLCEDA Pro username (fallback: OS computer name); if a custom company/team LOGO is specified, it is saved in `eda/assets/` and either **natively replaces `"嘉立创EDA"` inside a custom `Sheet-Symbol`** (`replaceTitleBlockLogo`, 0 overlay objects) or sits cleanly in a blank cover/header zone (`placeLogo`), with exact natural aspect ratio + preserved PNG transparency (zero stretching, zero opaque white cover patch).
- [ ] Official full-res vector PNGs exported via `eda.sch_ManufactureData.getPngFile()`.
- [ ] **0 orthogonal wire crossings through component bodies** (`orthBodyHits == 0`) & **0 cramped `≤5u` parallel wires** (`tightParallel == 0`); manual visual inspection confirms zero silkscreen overlaps.
- [ ] Endpoint-anchored `NetLabel` alignment (`3`/`9`/`6`), same-column/same-row label alignment, consistent naming & active-low suffix.
- [ ] Shortest connections, zero avoidable steps, tight series passives, zero-wire bypass caps, visual multi-cap alignment, sideways ground flags, straight-through 3-pin clamps.
- [ ] PCB Layout DFX notes embedded in critical blocks; test points / debug headers present.
- [ ] 30%–40% balanced whitespace, multi-channel symmetry, horizontal typography, unified units, cross-sheet visual consistency.
- [ ] Temporary JSON/crop files cleaned; active project saved with Sheet 1 zoomed to fit; user's JLCEDA Pro window left open.
