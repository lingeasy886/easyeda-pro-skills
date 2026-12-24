# Changelog

All notable changes to **easyeda-pro-skills** will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed
- **Unified skill naming**: renamed the legacy-prefixed PCB and schematic skills so all skills under `skills/` consistently use the `easyeda-pro-` prefix.
- **Unified skill file naming**: renamed all remaining legacy-prefixed reference/helper files to the `easyeda_*` prefix (`easyeda_pro_api_pitfalls.md`, `easyeda_common_helpers.js`, `easyeda_pro_pcb_api_pitfalls.md`, `easyeda_pcb_helpers.js`, `easyeda_bom_dfm_api_notes.md`, `easyeda_fabrication_reference.md`) and updated all repository references; manufacturing export `source` label now uses `easyeda-pro-cli`.

### Added
- **`easyeda-pro-bom-dfm` skill** (`v0.1.0`): LCSC Basic-part substitution proposal workflow with explicit human approval and locked/protected-part guards; MOQ/stock-aware SMT feeder-change and Extended-part cost optimization; read-only PCB manufacturing snapshot export; one-click BOM / CPL / Gerber / DRC / stock / approved-plan verification; immutable release packaging with canonical BOM/CPL, native exports, manifest, SHA-256 checksums and offline reports.
- **BOM/DFM tooling**: `scripts/bom_dfm.py` (`queries|search|plan|approve|collect|verify|package|release`), `export_manufacturing.js`, `search_candidates.js`, and stdlib-only `bomdfm_lib` modules plus synthetic tests.
- **Reference set**: spec/candidate input formats, substitution policy and approval gates, feeder-change cost model, BOM/CPL/Gerber verification rules, release package specification, and JLCEDA Pro BOM/DFM/LCSC API notes.

## [0.2.0] - 2026-12-23

### Added
- **`easyeda-pro-pcb` skill expansion** (`v0.2.0`): end-to-end PCB workflow covering board outline and mounting, constrained functional layout, routing craftsmanship, power/ground pours, silkscreen, verification, and independent read-only review.
- **Silkscreen design rules** (`skills/easyeda-pro-pcb/references/silkscreen_rules.md`): conventional vs high-precision character process limits, pad/mask/via/edge clearances, 0°/90° direction discipline, connector/plug signal and power-polarity labelling requirements, leader rules, and delivery checklist.
- **Stitching, return and thermal via guideline** (`skills/easyeda-pro-pcb/references/stitching_vias_and_thermal.md`): functional classification and placement scenarios for ground stitching, signal return, shielding/via fence, connector/SMA/crystal/edge/mounting-hole grounding, DCDC/LDO thermal arrays, high-current via clusters, anti-overstitching and isolation exclusions, with public references.
- **Schematic workflow enhancements**: visually confirmed change-intent preview gate, holistic schematic aesthetics, tiered confirmation, optional simulation/verification workflow, and independent review guidance.
- **Expanded PCB audit and snapshot tooling**:
  - `export_pcb_routing_snapshot.js` now exports component footprint/layer metadata for passive and routing checks.
  - `audit_routing_quality.py` adds signal-net width consistency (`signalWidthVariationsCount`), same-side trace-under-`≤0402` R/C detection (`trackUnderSmallPassiveCount`), local meander/backtracking review (`localMeanderPairsCount`), stitching density/nearest-neighbor/return-via statistics, optional thermal-zone checks, power-layer routing share, and long outer-ground-trace review.
  - New routing craftsmanship, routing-order, copper/ground-strategy, and independent review gate rules.
- **Repository maintenance policy** (`AGENTS.md`, README section, skill SKILL.md notes): skills and scripts must remain generic and project-agnostic; project-specific identifiers, net/rule/layer names, coordinates, designators, and scratch paths are prohibited and must be supplied through `--spec`/parameters/input files.

### Changed
- Generalized skill examples and script defaults across schematic and PCB skills: removed project-specific UUIDs, board/product names, net/rule/layer names, exact region coordinates, and project-bound designator examples.
- Clarified online optimization and routing order: signals and critical return paths first; power rails and power ground last; power primarily on the configured power layer (signal layer), ground through inner ground plane/vias for minimum return loops.
- Added no-redundant outer ground trace rule: delete long ground traces whose endpoints already reach the same-net plane/vias and replace with short fanout + vias/pour.

## [0.1.0] - 2026-12-15

### Added
- **`easyeda-pro-schematic` skill** (`v0.1.0`): End-to-end 6-stage closed-loop SOP for EasyEDA Pro / JLCEDA Pro (V4.x) schematic design, LCSC SMT stock verification, programmatic layout & routing, automated verification, and visual polishing.
- **Engineering & Aesthetics Rulebook** (`references/rules_and_aesthetics.md`):
  - 15 engineering layout & routing rules covering coaxial straight-line alignment, direct 1-to-1 series pin mating, direct shunt-to-bus docking, compact main-loop & continuous local output rail routing (with downstream output power flag above final output cap), ultra-short IC power/ground stubs (`≤10u`), sideways ground flags, zero 4-way crosses, endpoint-anchored & column-aligned NetLabels (preserving default Bottom-Left `3` / right-exit `9`, never center), zero component/flag/NetLabel interference, mandatory No-Connect (`×`) flags, and multi-sheet non-electrical Index & Block Diagram front matter.
  - 8 visual aesthetics & typography rules and a 14-item delivery quality gate.
- **Empirically Verified JLCEDA Pro V4.x API Pitfalls Reference** (`references/easyeda_pro_api_pitfalls.md`): CLI invocation, orphan NetLabel cleanup, pin-modification Y-sign workaround, `getState_Line()` 4-tuple segment parsing, `PART BBOX` extraction, pin-to-pin `create()` auto-binding vs `modify()`, native `Sheet-Symbol` title-block LOGO replacement, and verified enums.
- **Reusable Builder Helpers** (`scripts/easyeda_common_helpers.js`): `place`, `orientPin`, `wire`, `link`, `pwr`, `gnd`, `gndSide`, `gndSideDirect`, `bypassCap`, `netLbl`, `netLblToX`, `port`, `markNoConnect`, `pcbNote`, non-electrical front-page helpers (`drawTable`, `drawBlockNode`, `drawFlowArrow`), auto-aspect `placeLogo`, and native `replaceTitleBlockLogo`.
- **Automated Verification & Quality Gate** (`scripts/verify_and_export.js`, `scripts/audit_schematic.py`):
  - Full-symbol `PART BBOX` extraction for all components and `NetFlag`s.
  - Enforces `0` DRC errors/warnings, `0` single-pin nets, `0` module-box overlaps, `0` component/flag body overlaps, `0` NetLabel-to-IC overlaps, `0` orthogonal wire body crossings, `0` wire-to-flag interferences, `0` tiny micro-jogs, `0` center-anchored NetLabels, `0` tight parallel wires, and optional live LCSC SMT stock check (`--check-lcsc`).
  - Supports both multi-page ZIP and single-page raw PNG exports from `eda.sch_ManufactureData.getPngFile()`.
- **One-Click Global Installer** (`install.sh`): Installs all skills into Antigravity (`~/.gemini/config/skills` & T3 Antigravity config), `.agents/skills`, Codex, and Claude Code.
- **Reference Showcase**: 4-sheet UVLED Driver official vector PNG exports and native title-block LOGO replacement preview in `README.md`.

[0.2.0]: https://github.com/lingeasy886/easyeda-pro-skills/releases/tag/v0.2.0
[0.1.0]: https://github.com/lingeasy886/easyeda-pro-skills/releases/tag/v0.1.0
