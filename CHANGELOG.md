# Changelog

All notable changes to **easyeda-pro-skills** will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-15

### Added
- **`jlceda-pro-schematic` skill** (`v0.1.0`): End-to-end 6-stage closed-loop SOP for EasyEDA Pro / JLCEDA Pro (V4.x) schematic design, LCSC SMT stock verification, programmatic layout & routing, automated verification, and visual polishing.
- **Engineering & Aesthetics Rulebook** (`references/rules_and_aesthetics.md`):
  - 15 engineering layout & routing rules covering coaxial straight-line alignment, direct 1-to-1 series pin mating, direct shunt-to-bus docking, compact main-loop & continuous local output rail routing (with downstream output power flag above final output cap), ultra-short IC power/ground stubs (`≤10u`), sideways ground flags, zero 4-way crosses, endpoint-anchored & column-aligned NetLabels (preserving default Bottom-Left `3` / right-exit `9`, never center), zero component/flag/NetLabel interference, mandatory No-Connect (`×`) flags, and multi-sheet non-electrical Index & Block Diagram front matter.
  - 8 visual aesthetics & typography rules and a 14-item delivery quality gate.
- **Empirically Verified JLCEDA Pro V4.x API Pitfalls Reference** (`references/jlceda_pro_api_pitfalls.md`): CLI invocation, orphan NetLabel cleanup, pin-modification Y-sign workaround, `getState_Line()` 4-tuple segment parsing, `PART BBOX` extraction, pin-to-pin `create()` auto-binding vs `modify()`, native `Sheet-Symbol` title-block LOGO replacement, and verified enums.
- **Reusable Builder Helpers** (`scripts/jlceda_common_helpers.js`): `place`, `orientPin`, `wire`, `link`, `pwr`, `gnd`, `gndSide`, `gndSideDirect`, `bypassCap`, `netLbl`, `netLblToX`, `port`, `markNoConnect`, `pcbNote`, non-electrical front-page helpers (`drawTable`, `drawBlockNode`, `drawFlowArrow`), auto-aspect `placeLogo`, and native `replaceTitleBlockLogo`.
- **Automated Verification & Quality Gate** (`scripts/verify_and_export.js`, `scripts/audit_schematic.py`):
  - Full-symbol `PART BBOX` extraction for all components and `NetFlag`s.
  - Enforces `0` DRC errors/warnings, `0` single-pin nets, `0` module-box overlaps, `0` component/flag body overlaps, `0` NetLabel-to-IC overlaps, `0` orthogonal wire body crossings, `0` wire-to-flag interferences, `0` tiny micro-jogs, `0` center-anchored NetLabels, `0` tight parallel wires, and optional live LCSC SMT stock check (`--check-lcsc`).
  - Supports both multi-page ZIP and single-page raw PNG exports from `eda.sch_ManufactureData.getPngFile()`.
- **One-Click Global Installer** (`install.sh`): Installs all skills into Antigravity (`~/.gemini/config/skills` & T3 Antigravity config), `.agents/skills`, Codex, and Claude Code.
- **Reference Showcase**: 4-sheet UVLED Driver official vector PNG exports and native title-block LOGO replacement preview in `README.md`.

[0.1.0]: https://github.com/lingeasy886/easyeda-pro-skills/releases/tag/v0.1.0
