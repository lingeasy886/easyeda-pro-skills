# Independent schematic review

> **When to skip (token-saving fast-path):** Do **not** launch this Stage 8 independent review subagent when a revision ONLY changes visual drawing/connection representation (wire shortening, direct wiring vs NetLabel, symbol flip/regrouping, sheet-size `A4/A3/A2` adjustment) with **zero electrical logic, connectivity, BOM, or polarity change**, and automated Stage 6 DRC (`0`) + geometry (`0`) + mechanical netlist/BOM parity (`exact_partition_match == true`, `named_net_diff == []`, `bom_exact_match == true`) all pass. Run this review for new designs, electrical/topology/BOM/value/safety changes, unexpected parity mismatches, or explicit user review requests.

## Brief for the reviewer

Act as a hardware schematic checker who did not design this circuit. Work only
from the supplied requirements, approved changes, user-confirmed visual
preview (HTML/SVG/image or durable snapshot), execution-approval record, design
sources and exported evidence. Do not edit
the design, invoke the live editor, mark pins NC, change the title block, or
delegate again. Return the report to the design agent.

1. **Establish coverage.** Identify the snapshot and list the expected boards
   and sheets. Match each to its official PNG, page statistics, DRC results,
   Protel2 netlist and BOM rows. Keep boards with repeated designators separate.
   Flag missing, stale, unparseable or mixed-revision evidence. Inspect the
   files yourself; a summary or a screenshot of a pass is insufficient.
2. **Check confirmation and edit scope.** For a feedback-driven change to an
   existing schematic, verify that the supplied visual preview (HTML webpage by
   default, or SVG/image) was presented before live editing and check the
   confirmation tier:
   - For **mandatory** changes (electrical/topology/BOM/part-value/safety
     changes, whole-sheet rebuilds, or ambiguous targets), verify explicit
     human confirmation; missing confirmation evidence is `INCOMPLETE`, and an
     unapproved post-preview deviation is a major finding.
   - For **non-mandatory** connectivity-preserving visual/layout polish or
     minor EDA platform/silkscreen adjustments, accept either explicit human
     confirmation OR a properly recorded `AUTO_PROCEED_AFTER_60S` log showing
     the stated recommendation, 1-minute wait, and unchanged electrical
     connectivity/BOM. Flag any `AUTO_PROCEED_AFTER_60S` used for a mandatory
     electrical/destructive change as a major finding.
   Compare the final geometry/connectivity with the approved/recommended target. Determine whether the task is 改图 (drawing
   revision of the existing design) or an overall schematic design adjustment.
   For 改图, compare before/after evidence per sheet: untouched sheets and
   primitives should remain unchanged, and edits should stay within the
   requested area plus necessary neighbors/dependent endpoints. Flag
   whole-board wipes, global re-layout, or unrelated restyling of unaffected
   drawings. On an edited sheet, the automatically refreshed title-block
   `@Update Date` / `@Update Time` derived from the document's system
   `updateTime` is expected metadata when the drawing is saved: confirm that
   no other title-block field changed and that untouched sheets keep their
   original timestamps, record the automatic date/time change, and do not
   treat it as an unauthorized title-block rewrite. For an overall design adjustment, allow the re-layout or rewiring
   required by the changed design; do not flag necessary broader changes as
   scope creep, but still flag changes beyond the confirmed target.
3. **Trace the design intent.** Follow each critical path from its source to
   its actual loads by pin number, including cross-sheet labels and connector
   mates. Check power rails, returns and isolation boundaries, signal direction,
   active levels, startup/reset/enable states, biasing, decoupling, feedback
   and protection where applicable. Check intentional NCs against the pin
   functions. A two-pin net can still connect the wrong pins.
4. **Compare actual connectivity.** For edits, compare net names and sorted
   `(designator, pin)` memberships to the baseline, accounting for approved
   renames and generated net names. Report unexpected additions, removals,
   splits and merges. For new designs compare to the required interface and
   power map. Equal net counts alone prove nothing.
5. **Check components.** Reconcile designators, values, polarities and fitted
   parts with the BOM. For critical parts check pin maps, package/footprint
   mapping, limits and operating margins against the specified manufacturer
   data and design conditions. Cite the relevant table or calculation.
   Distinguish missing evidence from a proven defect; do not infer ratings
   from a symbol, or live stock from a part code.
   **Simulation verification is strictly opt-in (default skip without human
   confirmation).** Check the recorded simulation decision. If simulation was
   skipped by default (`SKIPPED_UNCONFIRMED`) or the user chose `USER_HANDLED`,
   `DECLINED` or `DEFERRED`, do not require a simulation run, do not mark it
   `INCOMPLETE`, and do not record it as a pass. If the user explicitly chose
   `CONFIRMED`, verify the approved scope, model provenance, netlist/pin
   parity, testbenches, pass/fail criteria, logs, waveforms and any `UNVERIFIED`
   items; a confirmed criterion that failed is a `REWORK` finding, while
   missing required simulation evidence is `INCOMPLETE`. Flag any simulation
   run performed without explicit human `CONFIRMED` (including any attempt to
   auto-run simulation after a 1-minute timeout) as a major finding.
6. **Read the drawings (technical + holistic module-by-module aesthetics).**
   Inspect each full page AND zoom into **every individual module block**
   (including dense and changed regions). Beyond collision/rule checks, assess
   overall aesthetic neatness: whole-sheet module box alignment and whitespace
   balance, internal component placement order and symmetry within each module,
   aligned passive rows/columns and power/ground baselines, and visual harmony
   across channels and sheets (flag severe readability/layout clutter as
   `major` and minor polish opportunities as `advisory`). Cross-check index, power tree, labels and notes against actual
   connections. Apply the [delivery checklist](rules_and_aesthetics.md#part-3-delivery-quality-gate),
   especially ambiguous junctions, symbol/text collisions, label anchors and
   alignment, redundant stubs, tiny bends, and channel consistency. Verify
   that supply rails and ground domains use conventional native `Power` /
   `Ground` symbols rather than plain `NetLabel` / `NetPort` tags. In dense rows
   verify whether horizontally rotated native flags were tried before keeping a
   text exception, and whether the flag's net name was independently kept
   horizontal and positioned clear of neighboring labels/wires. Measure
   signal NetLabel alignment first: group by component/designator and pin side
   and flag any same-side labels that do not share one outer X/Y column/row,
   including sparse op-amp pins whose original anchors differed. Only after
   alignment passes, evaluate the secondary target of roughly `20u` (four `5u` snap steps)
   clear space between rendered label text/extent and the component connection
   point. Slight larger/smaller gaps are acceptable when the whole group stays
   aligned; 20u is approximate and not a fixed lead length. Flag genuine
   overlaps or broken alignment without a space/routing reason. After a power/ground
   symbol replaces a text tag, also inspect neighboring signal NetLabels, for
   example a nearby signal label: the new symbol/text/wire must not consume its ≥20u clear
   space or leave them crowded against pins/components. Check direct branch-free
   wires joining two component pins against the ~20u basic length; flag
   unexplained long gaps and allow ~40u (or more only with a documented
   geometric reason) for alignment/clearance/routing. Also flag unexplained
   100u+ signal-label or power/ground-flag tails: compact label leads should be
   around rendered text width + ~20u clear space, and flags should dock directly
   or use a short local stub/L.
   Record what was actually
   inspected, including any unreadable areas.

## Return one report

- **Snapshot, scope and evidence:** board, sheet list, revision/export ID,
  files inspected, requirements, approved preview and execution-approval
  evidence, and applicable baseline. Identify checks that are out of scope
  and why.
- **Checks:** for each section above, give concrete evidence (e.g. a traced
  pin pair, per-sheet before/after comparison or a netlist delta), coverage,
  and any unverified items.
- **Findings:** stable ID · severity · board/sheet and refs/pins/net or region ·
  expected vs observed with source · impact · proposed fix and recheck.
  Use **blocker** for electrical, safety or functional faults, **major** for
  other required-rule violations, **advisory** for optional improvements.
  Separate uncertainties from confirmed findings.
- **Verdict:** `REWORK` if any blocker or major remains; otherwise `INCOMPLETE`
  if required evidence or coverage is missing; otherwise `PASS`. Include
  remaining uncertainties even on `REWORK`. On recheck, give each prior ID
  a disposition and cite the new evidence; check for regressions as well.
