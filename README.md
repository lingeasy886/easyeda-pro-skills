# easyeda-pro-skills

> **AI Agent Skills for EasyEDA Pro / JLCEDA Pro (嘉立创 EDA 专业版)** — End-to-end schematic & PCB engineering workflows, real-time LCSC/JLCPCB SMT part sourcing, programmatic layout & routing helpers, native title-block LOGO replacement, automated DRC/netlist/geometry quality gates, and visual aesthetics standards.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![EasyEDA Pro](https://img.shields.io/badge/EasyEDA_Pro-V4.x-0ea5e9.svg)](https://pro.lceda.cn/)
[![Agent Skills](https://img.shields.io/badge/Agent_Skills-Compatible-22c55e.svg)](#quick-installation)

---

## ✨ Overview / 项目简介

`easyeda-pro-skills` is an open-source collection of **AI Agent Skills** engineered for **EasyEDA Pro / JLCEDA Pro (嘉立创 EDA 专业版 V4.x)**, natively compatible with **Antigravity, Codex, Claude Code, Cursor**, and any standard `.agents/skills/` workflow.

`easyeda-pro-skills` 是一套面向 **EasyEDA Pro / 嘉立创 EDA 专业版（V4.x）** 的开源 AI Agent 技能合集，兼容 **Antigravity、Codex、Claude Code、Cursor** 及标准 `.agents/skills/` 生态。

By combining international schematic drafting standards (**IEC 61082 / IEEE 315 / IPC-2612 / ASME Y14.15**), empirically verified EasyEDA Pro CLI/API workarounds, reusable builder helpers, and strict automated quality gates, it enables AI agents to produce production-ready schematics with:

- **True `0 Error / 0 Warning` DRC** (including official No-Connect `×` flags on every unused pin)
- **100% Official LCSC SMT In-Stock Parts** (Basic Parts & `0402` prioritized, verified via live LCSC API)
- **Zero-Defect Geometry** (`0` single-pin nets, `0` component-body wire crossings, `0` module-box overlaps, `0` cramped parallel wires)
- **Engineering-Grade Visual Layout** (grid-aligned module boxes, theme-adaptive default colors, endpoint-anchored & column-aligned labels, zero-wire bypass caps, sideways ground flags)
- **Multi-Sheet Architecture Front Matter** (non-electrical Sheet Index, Revision History, System Block Diagram & Power Tree with `0` DRC / `0` BOM pollution)
- **Smart Metadata & Native Title-Block Branding** (auto-matches EDA/OS language, auto-populates drawer from active EDA account or hostname, and **natively replaces** the title block's built-in logo inside the `Sheet-Symbol` with your transparent PNG — zero overlay, zero stretching, zero white patch)

---

## 🧭 Skill Maintenance Rule / 技能维护原则（禁止项目特化）

All skill content must remain **generic and reusable across projects**. Do **not** write current or historical test-project specific identifiers into `skills/**` — including project/board/PCB UUIDs, project or product names, project-only net/bus/rule-class/custom-layer names, exact project coordinates/regions, project-bound designator/part examples, or scratch paths/results. Use neutral placeholders (`U1`, `R1`, `J1`, `VIN`, `VOUT`, `SIG_A`, `CLK`, `AGND`, `DGND`, `电源层`, `地层`, `[x1..x2, y1..y2]`, etc.) and keep project-specific configuration in `--spec`/parameters/input files. Script defaults must be generic; platform/EDA built-in constants and public industry/fabrication references are allowed.

技能与脚本必须保持**项目无关、可复用**，禁止把当前或历史测试项目的 UUID、板名/项目名、专属网络名/规则类名/层名、精确坐标窗口、绑定项目的位号/器件示例或临时路径/结果写入 `skills/**`。项目专属内容应留在项目工程或通过 `--spec`/参数/输入文件注入；脚本默认值必须通用。完整维护要求与修改前检查流程见 [AGENTS.md](./AGENTS.md)。

---

## 📸 Showcase / 实测作品展示（UVLED Driver 4-Sheet Reference Design）

All 4 sheets below were generated, routed, audited, and exported end-to-end in **EasyEDA Pro V4.x** using `easyeda-pro-schematic` (**167 official LCSC SMT in-stock instances · 67 unique LCSC part numbers · 98.5% 0402 passives · 15 grid-aligned module boxes · `0 Error / 0 Warning` DRC · `0` single-pin nets · `0` body crossings · `0` box overlaps**):

| Page 1/4 — `00_Index_BlockDiagram` (Non-Electrical Overview) | Page 2/4 — `01_Power_CC_CV` (Boost · Pass FET · CC/CV Loop) |
| :---: | :---: |
| [![00_Index_BlockDiagram](./assets/examples/uvled-driver/00_Index_BlockDiagram.png)](./assets/examples/uvled-driver/00_Index_BlockDiagram.png) | [![01_Power_CC_CV](./assets/examples/uvled-driver/01_Power_CC_CV.png)](./assets/examples/uvled-driver/01_Power_CC_CV.png) |
| **Page 3/4 — `02_Ref_DAC_ADC` (Dual Ref · Dual 16-bit DAC · 24-bit ADC)** | **Page 4/4 — `03_MCU_USB_RS485` (ESP32-S3 · USB-C · RS485)** |
| [![02_Ref_DAC_ADC](./assets/examples/uvled-driver/02_Ref_DAC_ADC.png)](./assets/examples/uvled-driver/02_Ref_DAC_ADC.png) | [![03_MCU_USB_RS485](./assets/examples/uvled-driver/03_MCU_USB_RS485.png)](./assets/examples/uvled-driver/03_MCU_USB_RS485.png) |

> Click any schematic preview above to view the full-resolution official vector PNG export (`1676 × 1191`).

### Native Title-Block LOGO Replacement Detail (Zero Overlay · Zero Stretching · Alpha Preserved)

The `replaceTitleBlockLogo()` helper natively replaces EasyEDA Pro's built-in title-block logo inside the `Sheet-Symbol` itself (**0 floating overlay objects**, transparent PNG preserved directly over the canvas grid, exact natural aspect ratio centered with inner margin, and active account author name auto-filled):

![Native Title-Block LOGO Replacement](./assets/examples/uvled-driver/titleblock_logo_zoom.png)

---

## 📦 Skills & Roadmap / 技能清单与路线图

| Skill | Status | Highlights / 核心能力 |
| :--- | :---: | :--- |
| [`easyeda-pro-schematic`](./skills/easyeda-pro-schematic/SKILL.md) | ✅ Ready | 8-stage schematic design workflow with visually confirmed change intent (interactive HTML/SVG or image) and execution approval · minimum-change drawing revisions · engineering and visual checks · multi-sheet Index & Block Diagram helpers · real-time LCSC SMT stock audit · native `replaceTitleBlockLogo()` & auto-aspect `placeLogo()` · DRC/netlist/geometry/PNG checks · independent reviewer subagent |
| [`easyeda-pro-pcb`](./skills/easyeda-pro-pcb/SKILL.md) | 🧪 Preview | Drawing-first board outline and mounting · official footprints · layout, routing, pours and silkscreen · DRC, ratlines and Protel2 / flying-probe comparison |
| [`easyeda-pro-bom-dfm`](./skills/easyeda-pro-bom-dfm/SKILL.md) | ✅ Ready | LCSC Basic-part substitution with explicit approval & locked-part guards · MOQ / stock-aware SMT feeder-change cost optimization · one-click BOM / CPL / Gerber / DRC / approved-plan verification · immutable release packaging with manifest & SHA-256 |

---

## 🗂️ Repository Structure / 目录结构

```text
easyeda-pro-skills/
├── README.md
├── LICENSE
├── .gitignore
├── install.sh                                   # One-click global installer for Antigravity / Codex / Claude Code / .agents
├── assets/
│   └── examples/
│       └── uvled-driver/                        # 4-sheet UVLED Driver official vector PNG showcase
│           ├── 00_Index_BlockDiagram.png
│           ├── 01_Power_CC_CV.png
│           ├── 02_Ref_DAC_ADC.png
│           ├── 03_MCU_USB_RS485.png
│           └── titleblock_logo_zoom.png
└── skills/
    ├── easyeda-pro-schematic/
    │   ├── SKILL.md                             # Connection and 8-stage schematic workflow
    │   ├── references/
    │   │   ├── change_preview_and_confirmation.md # Image-based target preview and execution approval gate
    │   │   ├── rules_and_aesthetics.md          # Engineering, visual rules and delivery checklist
    │   │   ├── independent_review.md            # Read-only reviewer brief and verdict criteria
    │   │   └── easyeda_pro_api_pitfalls.md      # Empirically verified EasyEDA Pro CLI/API pitfalls & enums
    │   └── scripts/
    │       ├── easyeda_common_helpers.js        # Reusable schematic builder helpers (bypassCap, gndSide, netLbl, markNoConnect, drawTable, drawBlockNode, placeLogo, replaceTitleBlockLogo)
    │       ├── verify_and_export.js             # Project-agnostic DRC, netlist, BOM, geometry scan & official PNG ZIP exporter
    │       └── audit_schematic.py               # Automated Quality Gate auditor (DRC / netlist / body-cross / parallel / LCSC stock)
    ├── easyeda-pro-pcb/
    │   ├── SKILL.md                             # General PCB layout and review workflow
    │   ├── references/
    │   │   ├── pcb_standards_and_rules.md       # Source references, mechanics, fabrication and electrical constraints
    │   │   ├── design_rules_workflow.md         # Full-net rule design, fab baseline, impedance calculation, confirmation and delta changes
    │   │   ├── impedance_calculation.md         # Signal classification, target-impedance sources, candidates and post-route checks
    │   │   ├── impedance_sources.md             # Standard/version register and applicability for interface impedance targets
    │   │   ├── high_speed_layout_practices.md   # Guard traces, return vias, differential symmetry, stubs and RF layout options
    │   │   ├── functional_layout.md             # Functional clustering, routing channels, critical-path placement and layer direction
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
    │       ├── compare_pcb_nets.py              # Protel2, PCB and optional flying-probe comparison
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

## 🚀 Quick Installation / 快速安装

### Option 1: One-Click Global Install (Recommended / 推荐，全项目通用)

```bash
git clone https://github.com/lingeasy886/easyeda-pro-skills.git
cd easyeda-pro-skills
chmod +x install.sh
./install.sh
```

`install.sh` copies `skills/*` into the standard global Agent skill directories:
- `~/.gemini/config/skills/` (Antigravity)
- `~/.agents/skills/` (Standard Agent Skills directory)
- `~/.codex/skills/` (Codex)
- `~/.claude/skills/` (Claude Code)

### Option 2: Per-Repository Install (Team Git Sharing / 团队项目内共享)

```bash
mkdir -p /path/to/your-hardware-project/.agents/skills
cp -R skills/easyeda-pro-schematic skills/easyeda-pro-pcb skills/easyeda-pro-bom-dfm /path/to/your-hardware-project/.agents/skills/
```

---

## 🛠️ Quick Usage / 使用示例

### 1. Trigger via AI Agent Prompt

Once installed, simply instruct your AI coding agent while your EasyEDA Pro project is open:

- *"Design a precision buck + LDO power stage in my open EasyEDA Pro schematic using 100% LCSC Basic 0402 in-stock parts, grid-aligned module boxes, and verify 0 Error / 0 Warning DRC."*
- *"在当前打开的嘉立创 EDA 工程中按规范精修原理图：消除导线穿器件本体、补全未使用引脚非连接标识、对齐分区框与网络标签，并导出官方高清 PNG 做全量门禁校验。"*
- *"将我们团队的透明 LOGO（`eda/assets/logo.png`）原生替换进当前工程的标题栏图框，不要遮盖叠加也不要拉伸变形。"*
- *"在嘉立创 EDA 专业版中布局当前 PCB。先查工程内的结构图，保留立创官方封装，按信号和回流路径安排接口，并核对制造层。"*
- *"对当前工程做一次 SMT 降本评审：在保持参数不降级、锁定料不变的前提下优先 LCSC Basic 替代料，结合现有产线飞达状态和 MOQ 优化换线成本；先出可审阅方案，经我确认后再改，最后做 BOM / CPL / Gerber 一键核验和发布打包。"*

### 2. Verify the active PCB / 核对当前 PCB

Activate the intended PCB and rebuild any stale pours first. The checker reports the current state without importing, saving or changing the layout. Check `value.electricalChecksPassed` separately from the topology comparison.

```bash
env -u ELECTRON_RUN_AS_NODE "/Applications/嘉立创EDA(专业版).app/Contents/MacOS/LCEDA-Pro" invoke \
  --session <LIVE_SESSION_ID> --code-file skills/easyeda-pro-pcb/scripts/verify_pcb.js > /tmp/pcb-audit.json
python3 skills/easyeda-pro-pcb/scripts/compare_pcb_nets.py board.net /tmp/pcb-audit.json
```

Use the JLCEDA Protel2 netlist from the same revision. For optional Gerber probe comparison, see the [PCB workflow](./skills/easyeda-pro-pcb/SKILL.md).

### 3. Run the Schematic Verification & Quality Gate

Open a page of the target schematic first. Repeat for each schematic in scope, using a fresh output directory each time.

```bash
# 1. Run full DRC + Protel2 netlist + BOM + geometry scan + official vector PNG export (macOS example)
env -u ELECTRON_RUN_AS_NODE "/Applications/嘉立创EDA(专业版).app/Contents/MacOS/LCEDA-Pro" invoke \
  --session <LIVE_SESSION_ID> \
  --code-file skills/easyeda-pro-schematic/scripts/verify_and_export.js > /tmp/verify.json

# 2. Unpack official PNGs / netlist and prepare review evidence (omit --check-lcsc to skip live stock)
python3 skills/easyeda-pro-schematic/scripts/audit_schematic.py /tmp/verify.json \
  --out-dir ./eda/exports/<revision>/<schematic> --check-lcsc
```

The commands run automated checks only. After visual inspection the design agent launches a separate, read-only [schematic reviewer](./skills/easyeda-pro-schematic/references/independent_review.md) with the requirements, `review-input.json`, netlists, BOM and official images. Only a `PASS` on the final revision completes review. Missing evidence or an unavailable reviewer leaves it incomplete.

---

## ✅ Built-In Automated Quality Gate / 自动化质量门禁

`audit_schematic.py` returns a non-zero exit status if a check fails:

| Gate | Requirement |
| :--- | :--- |
| Official DRC (`eda.sch_Drc.check`) | `0` Errors, `0` Warnings |
| Review evidence | Page statistics, BOM counts and exported PNG count agree; DRC and circuit netlist are available |
| Protel2 Netlist Integrity | `0` single-pin nets |
| Module Box Layout | `0` overlapping boxes |
| Component & Flag Clearance | `0` overlapping component/flag bodies (incl. inside multi-pin ICs) |
| NetLabel-to-IC Clearance | `0` NetLabel text boxes overlapping multi-pin IC/component bodies |
| Wire-to-Body & Flag Clearance | `0` orthogonal wires crossing ANY component body or Power/GND flag |
| Micro-Jog / Elbow Elimination | `0` tiny `<= 6u` micro-elbows between connected pins |
| NetLabel Origin Standard | `0` center-anchored NetLabels (`alignMode` in `{4, 5, 6}`) |
| Parallel Bus Spacing | `0` tight parallel wires (`spacing <= 5u`, `overlap >= 25u`) |
| LCSC SMT Stock (`--check-lcsc`) | `100%` real LCSC `C` codes with `stockNumber > 0` |

---

## 🤝 Contributing / 参与贡献

Issues and Pull Requests are very welcome! Areas we are actively expanding:
- Windows / Linux CLI wrapper paths & EasyEDA Pro V4/V5 API compatibility notes;
- Extending `easyeda-pro-pcb` to additional board types, fab processes and export formats;
- Reusable circuit block templates (USB-C PD, RS485, CAN, precision analog front-ends, MCU minimum systems).

---

## 📄 License

Released under the [MIT License](./LICENSE).
