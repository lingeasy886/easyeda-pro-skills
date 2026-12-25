# easyeda-pro-skills

**English** · [简体中文](./README.zh-CN.md)

AI agent skills for **EasyEDA Pro / JLCEDA Pro V4.x**. Design schematics, lay out and route PCBs, compare LCSC parts and assembly costs, and verify manufacturing files before release.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![EasyEDA Pro](https://img.shields.io/badge/EasyEDA_Pro-V4.x-0ea5e9.svg)](https://pro.lceda.cn/)
[![Agent Skills](https://img.shields.io/badge/Agent_Skills-Compatible-22c55e.svg)](#installation)

---

## ✨ Overview

Use these open-source skills with **Antigravity, Codex, Claude Code, Cursor**, or another agent that supports `.agents/skills/`.

Choose the skill by task. Keep the project, board, revision and evidence together across all three workflows. A read-only audit ends with findings. Any change requires authorization for its scope.

1. **Schematic → PCB:** Hand off the Protel2 netlist, BOM, pin assignments, intentional no-connects (NC), datasheets and key constraints for the same revision. Capture a baseline before visual edits. Electrical or part changes require explicit approval.
2. **PCB → Manufacturing:** Review mechanical constraints, stackup, rules for all nets, placement, actual copper, DRC, ratlines and netlist. Record the revision and outstanding checks. Confirm the board is saved before exporting its native BOM, pick-and-place file (CPL) and Gerbers.
3. **Part substitution → Design verification:** Present the plan for approval. Apply approved changes in the schematic, check PCB footprints, pads and assembly orientation, then capture and verify again. Quotes, diagnostics and read-only reviews leave the design unchanged.

Automated checks cover the available export data. Review visuals and process suitability separately, arrange independent review where required, and run a current DFM check before ordering. Simulation requires explicit approval and is skipped by default.

---

## 🧭 Keeping skills reusable

Keep `skills/**` reusable across projects. Use neutral examples such as `U1`, `R1`, `VIN` and `SIG_A`. Keep real project identifiers, names, net and layer names, coordinates, part numbers, temporary paths and results in the project. Pass custom constraints through `--spec`, parameters or input files. Script defaults must be generic. Platform constants and public fabrication standards are welcome.

See [AGENTS.md](./AGENTS.md) for the maintenance rules and validation checklist.

---

## 📸 Showcase: Four-sheet UVLED driver

All 4 sheets below were generated, routed, audited, and exported end-to-end in **EasyEDA Pro V4.x** using `easyeda-pro-schematic` (**167 official LCSC SMT in-stock instances · 67 unique LCSC part numbers · 98.5% 0402 passives · 15 grid-aligned module boxes · `0 Error / 0 Warning` DRC · `0` single-pin nets · `0` body crossings · `0` box overlaps**):

| Page 1/4 — `00_Index_BlockDiagram` (Non-Electrical Overview) | Page 2/4 — `01_Power_CC_CV` (Boost · Pass FET · CC/CV Loop) |
| :---: | :---: |
| [![00_Index_BlockDiagram](./assets/examples/uvled-driver/00_Index_BlockDiagram.png)](./assets/examples/uvled-driver/00_Index_BlockDiagram.png) | [![01_Power_CC_CV](./assets/examples/uvled-driver/01_Power_CC_CV.png)](./assets/examples/uvled-driver/01_Power_CC_CV.png) |
| **Page 3/4 — `02_Ref_DAC_ADC` (Dual Ref · Dual 16-bit DAC · 24-bit ADC)** | **Page 4/4 — `03_MCU_USB_RS485` (ESP32-S3 · USB-C · RS485)** |
| [![02_Ref_DAC_ADC](./assets/examples/uvled-driver/02_Ref_DAC_ADC.png)](./assets/examples/uvled-driver/02_Ref_DAC_ADC.png) | [![03_MCU_USB_RS485](./assets/examples/uvled-driver/03_MCU_USB_RS485.png)](./assets/examples/uvled-driver/03_MCU_USB_RS485.png) |

> Click any schematic preview above to view the full-resolution official PNG export (`1676 × 1191`).

### Native title block logo replacement

The `replaceTitleBlockLogo()` helper natively replaces EasyEDA Pro's built-in title-block logo inside the `Sheet-Symbol` itself (**0 floating overlay objects**, transparent PNG preserved directly over the canvas grid, exact natural aspect ratio centered with inner margin, and active account author name auto-filled):

![Native Title-Block LOGO Replacement](./assets/examples/uvled-driver/titleblock_logo_zoom.png)

---

## 📦 Available skills

| Skill | Status | Highlights |
| :--- | :---: | :--- |
| [`easyeda-pro-schematic`](./skills/easyeda-pro-schematic/SKILL.md) | ✅ Ready | Read-only export · visual preview and baseline comparison · circuit design · optional LCSC stock and simulation · DRC, geometry and PNG checks |
| [`easyeda-pro-pcb`](./skills/easyeda-pro-pcb/SKILL.md) | 🧪 Preview | Read-only review · scoped edits · board design · stackup and routing rules · DRC, ratlines, topology and routing geometry |
| [`easyeda-pro-bom-dfm`](./skills/easyeda-pro-bom-dfm/SKILL.md) | ✅ Ready | Basic-part substitution and feeder costs · approval records · manufacturing diagnostics · release verification, manifest and checksums |

---

## 🗂️ Repository structure

```text
easyeda-pro-skills/
├── README.md
├── README.zh-CN.md                               # Simplified Chinese guide
├── AGENTS.md                                    # Maintenance rules
├── tests/                                       # Offline design checks and simulated EDA exports
├── LICENSE
├── .gitignore
├── install.sh                                   # One-click global installer for Antigravity / Codex / Claude Code / .agents
├── assets/
│   └── examples/
│       └── uvled-driver/                        # 4-sheet UVLED Driver official PNG showcase
│           ├── 00_Index_BlockDiagram.png
│           ├── 01_Power_CC_CV.png
│           ├── 02_Ref_DAC_ADC.png
│           ├── 03_MCU_USB_RS485.png
│           └── titleblock_logo_zoom.png
└── skills/
    ├── easyeda-pro-schematic/
    │   ├── SKILL.md                             # Connection and 8-stage schematic workflow
    │   ├── references/
    │   │   ├── change_preview_and_confirmation.md # Visual preview and execution approval
    │   │   ├── simulation_verification.md        # Opt-in simulation and evidence
    │   │   ├── rules_and_aesthetics.md          # Engineering, visual rules and delivery checklist
    │   │   ├── independent_review.md            # Read-only reviewer brief and verdict criteria
    │   │   └── easyeda_pro_api_pitfalls.md      # Empirically verified EasyEDA Pro CLI/API pitfalls & enums
    │   └── scripts/
    │       ├── easyeda_common_helpers.js        # Reusable schematic builder helpers (bypassCap, gndSide, netLbl, markNoConnect, drawTable, drawBlockNode, placeLogo, replaceTitleBlockLogo)
    │       ├── verify_and_export.js             # Project-agnostic DRC, netlist, BOM, geometry scan & official PNG ZIP exporter
    │       ├── run_spice_baseline.py            # Opt-in ngspice RC calibration and independent tolerance corners
    │       └── audit_schematic.py               # Automated Quality Gate auditor (DRC / netlist / body-cross / parallel / LCSC stock)
    ├── easyeda-pro-pcb/
    │   ├── SKILL.md                             # General PCB layout and review workflow
    │   ├── references/
    │   │   ├── pcb_standards_and_rules.md       # Source references, mechanics, fabrication and electrical constraints
    │   │   ├── design_rules_workflow.md         # Full-net rule design, fab baseline, impedance calculation, confirmation and delta changes
    │   │   ├── impedance_calculation.md         # Signal classification, target-impedance sources, candidates and post-route checks
    │   │   ├── impedance_sources.md             # Standard/version register and applicability for interface impedance targets
    │   │   ├── differential_and_length_matching.md # Differential routing, parallel buses, intra-pair and inter-pair length and delay matching
    │   │   ├── high_speed_layout_practices.md   # Guard traces, return vias, C-PHY, stubs and RF layout options
    │   │   ├── functional_layout.md             # Functional clustering, routing channels, critical-path placement and layer direction
    │   │   ├── component_underbody_keepout.md   # Body clearances
    │   │   ├── routing_rules_and_craftsmanship.md # Routing checks and optional spec
    │   │   ├── stitching_vias_and_thermal.md    # Ground, return and thermal vias
    │   │   ├── silkscreen_rules.md              # Assembly and polarity markings
    │   │   ├── independent_pcb_review.md        # Independent review criteria
    │   │   ├── layout_preview_and_confirmation.md # Visual layout-strategy review gate before placement commits or routing
    │   │   ├── simulation_and_si_workflow.md    # Built-in SPICE limits, PCB constraint checks and external post-layout SI workflow
    │   │   ├── simulation_tool_installation.md  # Open-source/free tool selection, installation and Gerber-based SI setup
    │   │   ├── easyeda_fabrication_reference.md  # Offline JLCPCB stackup/fabrication snapshot, calculator inputs and official URLs
    │   │   ├── low_leakage.md                   # Optional high-impedance design notes
    │   │   ├── pcb_aesthetics_and_layout.md     # Alignment and assembly legends
    │   │   └── easyeda_pro_pcb_api_pitfalls.md  # Verified CLI conventions and failure modes
    │   └── scripts/
    │       ├── easyeda_pcb_helpers.js           # Millimeter layout helpers and command groups
    │       ├── verify_pcb.js                    # Active PCB DRC, ratlines, component pads and DFM availability
    │       ├── export_pcb_routing_snapshot.js    # Read-only layer, rule and geometry capture
    │       ├── audit_routing_quality.py          # Routing checks and evidence gaps
    │       ├── compare_pcb_nets.py              # Protel2, PCB and optional flying-probe comparison
    │       ├── compare_drills.py                # Snapshot and through-drill reconciliation
    │       ├── run_tem_baseline.py              # Opt-in two-mesh openEMS TEM calibration
    │       └── check_simulation_tools.sh        # Read-only check of local SPICE/openEMS simulation tool prerequisites
    └── easyeda-pro-bom-dfm/
        ├── SKILL.md                             # Substitution, feeder-change cost, verification and release workflow
        ├── references/
        │   ├── spec_and_candidates.md           # Complete spec JSON and candidate pool formats
        │   ├── substitution_policy.md           # Compatibility rules, protected categories, locks and approval protocol
        │   ├── feeder_change_cost_model.md      # Feeder / Extended-part / MOQ cost model and solver notes
        │   ├── manufacturing_checks.md          # BOM / CPL / Gerber / DRC / stock / approval gates
        │   ├── release_package_spec.md          # Release tree, manifest, checksums and handoff checklist
        │   └── easyeda_bom_dfm_api_notes.md     # Verified JLCEDA Pro BOM/CPL/Gerber and LCSC API notes
        └── scripts/
            ├── bom_dfm.py                       # queries / search / plan / approve / collect / verify / package / release
            ├── export_manufacturing.js          # Read-only PCB snapshot + native BOM/CPL/Gerber exporter
            ├── search_candidates.js             # Read-only JLCEDA library candidate search
            ├── bomdfm_lib/                      # Planning, costing, LCSC client, verification, packaging
            └── tests/test_bom_dfm.py            # Synthetic unit and integration tests
```

---

<a id="installation"></a>
## 🚀 Installation

### Option 1: Global installation (recommended)

**Back up local edits first.** `install.sh` replaces existing skill directories with the same names.

```bash
git clone https://github.com/lingeasy886/easyeda-pro-skills.git
cd easyeda-pro-skills
chmod +x install.sh
./install.sh
```

The installer also updates existing T3 Antigravity skill directories. Standard targets:
- `~/.gemini/config/skills/` (Antigravity)
- `~/.agents/skills/` (Standard Agent Skills directory)
- `~/.codex/skills/` (Codex)
- `~/.claude/skills/` (Claude Code)

### Option 2: Install in a team repository

From the cloned repository, replace `/path/to/your-hardware-project` with your project path:

```bash
mkdir -p /path/to/your-hardware-project/.agents/skills
cp -R skills/easyeda-pro-schematic skills/easyeda-pro-pcb skills/easyeda-pro-bom-dfm /path/to/your-hardware-project/.agents/skills/
```

---

## 🛠️ Usage examples

### 1. Ask your AI agent

Once installed, simply instruct your AI coding agent while your EasyEDA Pro project is open:

- *"Design a buck + LDO power stage. Check ratings, dissipation and availability before selecting Basic parts. Report the DRC results."*
- *"Polish the schematic layout only. Reroute wires that cross symbols and align section boxes and labels. Preserve component properties and NC states. Compare the netlist and BOM before and after, then inspect every exported sheet."*
- *"Replace the logo inside the title block with our transparent logo (`eda/assets/logo.png`). Preserve its aspect ratio and avoid overlays."*
- *"Lay out the active PCB in EasyEDA Pro. Review the mechanical drawing first, retain the official footprints, place connectors with signal and return paths in mind, and check the manufacturing layers."*
- *"Review SMT costs. Prefer LCSC Basic alternatives while preserving ratings and locked parts. Account for loaded feeders and minimum order quantities. Show me the plan and wait for approval before making changes. Then verify the BOM, CPL and Gerbers and package the release."*

### 2. Verify the active PCB

Set `LCEDA_PRO_CLI` to the executable and `SESSION` to the live session ID in the following Bash examples. Use a fresh working directory for evidence paths. Activate the intended PCB and keep it unchanged during collection. Report stale pours in a read-only review. Rebuild only during an authorized edit, then capture again.

```bash
pcb=skills/easyeda-pro-pcb/scripts
env -u ELECTRON_RUN_AS_NODE "$LCEDA_PRO_CLI" invoke --session "$SESSION" --code-file "$pcb/verify_pcb.js" > pcb-audit.json
python3 "$pcb/compare_pcb_nets.py" board.net pcb-audit.json
env -u ELECTRON_RUN_AS_NODE "$LCEDA_PRO_CLI" invoke --session "$SESSION" --code-file "$pcb/export_pcb_routing_snapshot.js" > routing.json
python3 "$pcb/audit_routing_quality.py" routing.json --out routing-report.json
```

Use the same revision's JLCEDA Protel2 netlist. Check `value.electricalChecksPassed`, topology and routing results separately. Add `--spec routing-spec.json` for [project constraints](./skills/easyeda-pro-pcb/references/routing_rules_and_craftsmanship.md#审计范围与配置). Missing rules or incomplete ratline evidence block the corresponding check. Inspect actual copper, isolation and assembly separately. See [independent review criteria](./skills/easyeda-pro-pcb/references/independent_pcb_review.md) for critical changes and full-board delivery.

### 3. Verify a schematic and compare revisions

Open a page of the target schematic first. Repeat for each schematic in scope, using a fresh output directory each time.

```bash
sch=skills/easyeda-pro-schematic/scripts
env -u ELECTRON_RUN_AS_NODE "$LCEDA_PRO_CLI" invoke --session "$SESSION" --code-file "$sch/verify_and_export.js" > before.json
python3 "$sch/audit_schematic.py" before.json --out-dir before-review

# Only after an authorized visual edit, using the same exporter:
env -u ELECTRON_RUN_AS_NODE "$LCEDA_PRO_CLI" invoke --session "$SESSION" --code-file "$sch/verify_and_export.js" > after.json
python3 "$sch/audit_schematic.py" after.json --baseline before.json --out-dir after-review
```

The exporter visits the active schematic's pages without saving. Without `--baseline`, `parity` is `null`. For visual edits compare identity, page order, component properties, BOM, pin/NC states, terminal groups and named networks. Inspect all official images, including unchanged sheets. Only a verified visual edit qualifies for the [Stage 8 exception](./skills/easyeda-pro-schematic/SKILL.md). New designs, electrical or BOM changes and explicit review requests require [independent review](./skills/easyeda-pro-schematic/references/independent_review.md).

### 4. Manufacturing diagnostics and release

Confirm the saved PCB revision and prepare a [manufacturing spec](./skills/easyeda-pro-bom-dfm/references/spec_and_candidates.md). Example without substitution:

```bash
dfm=skills/easyeda-pro-bom-dfm/scripts/bom_dfm.py
python3 "$dfm" collect --session "$SESSION" --out-dir capture
python3 "$dfm" verify capture/manufacturing.json --spec spec.json --out-dir diagnostic
# Run only when preparing a formal release:
python3 "$dfm" package capture/manufacturing.json --spec spec.json --out-dir release
```

`verify` is diagnostic. `package` and `release` run [formal checks](./skills/easyeda-pro-bom-dfm/references/manufacturing_checks.md) on the raw capture. For an approved substitution add `--approved-plan approved_plan.json` to both verification and packaging. Review warnings, production drawings and current inventory before ordering. Use a fresh directory and archive name for each release.

---

## ✅ Automated schematic checks

`audit_schematic.py` returns a non-zero exit status if a check fails:

| Gate | Requirement |
| :--- | :--- |
| Official DRC (`eda.sch_Drc.check`) | `0` Errors, `0` Warnings |
| Review evidence | Page statistics, BOM counts and exported PNG count agree; DRC and circuit netlist are available |
| Protel2 Netlist Integrity | `0` single-pin nets |
| Module Box Layout | `0` overlapping boxes |
| Component & Flag Clearance | `0` overlapping component/flag bodies (incl. inside multi-pin ICs) |
| NetLabel-to-IC Clearance | No estimated horizontal label overlap with multi-pin bodies |
| Wire-to-Body & Flag Clearance | No detected orthogonal body crossings or flag interference |
| Micro-Jog / Elbow Elimination | No two-segment orthogonal elbows with both legs `<= 6.5u` on non-flag wires |
| NetLabel Origin Standard | `0` center-anchored NetLabels (`alignMode` in `{4, 5, 6}`) |
| Parallel Bus Spacing | No detected pairs with `0.5u < spacing <= 5.5u` and `overlap >= 25u` |
| LCSC Stock (`--check-lcsc`) | Included BOM items have codes and positive reported stock; check build quantities separately |

PNG checks cover file structure and CRC. Review image content, alignment and readability visually.

### Offline regression tests

```bash
python3 -m unittest discover -s tests -q
python3 -m unittest discover -s skills/easyeda-pro-bom-dfm/scripts/tests -q
node --test tests/exporters.test.js
```

The JavaScript tests use simulated EDA APIs. Verify compatibility with the installed editor before relying on production exports.

For a read-only PCB regression, capture the unchanged board twice and audit the second snapshot with `--repeat-of first.json`. Confirm the scale and Y direction of poured paths before checking reference layers. Run `bash skills/easyeda-pro-pcb/scripts/check_simulation_tools.sh spice` or replace `spice` with `si` to check external commands without starting a solver.

---

## 🤝 Contributing

Issues and Pull Requests are very welcome! Areas we are actively expanding:
- Windows / Linux CLI wrapper paths & EasyEDA Pro V4/V5 API compatibility notes;
- Extending `easyeda-pro-pcb` to additional board types, fab processes and export formats;
- Reusable circuit block templates (USB-C PD, RS485, CAN, precision analog front-ends, MCU minimum systems).

---

## 📄 License

Released under the [MIT License](./LICENSE).
