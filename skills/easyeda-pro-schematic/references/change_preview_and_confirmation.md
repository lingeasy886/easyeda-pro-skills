# Change-Intent Preview & Confirmation Gate

## Purpose

For any proposed change to an existing schematic, turn the requested
change into a clear visual representation before editing the live JLCEDA Pro document.
Check technical readiness and obtain approval for the target and execution.
Section 3B defines the only timed exception for low-risk decisions.

Reading, auditing and exporting do not require this gate. A brand-new blank
design may be created from approved requirements; once the user feeds back a
change to an existing drawing, this gate applies before the first edit.

## 1. Establish the change intent without modifying the schematic

- Record the target board, schematic and page(s), the user's feedback, the
  edit mode (**改图** or **overall design adjustment**), and what must remain
  unchanged. For 改图, use minimum-change scope and mark unaffected areas.
- Apply the [all-sheet review](../SKILL.md) before proposing edits. Include the
  grouped findings and exceptions in one preview. Use the same item numbers
  in the findings, visual and approved scope so the user can select a subset.
- Capture read-only evidence: current official full-page PNG, relevant zoomed
  crop, per-schematic Protel2 netlist and BOM if parts are involved. Do not
  save, move, delete or create electrical objects while preparing the preview.
- Resolve feasibility read-only: official part availability and stock if
  needed, pin maps, polarity, electrical/design constraints and any decision
  that could change the target. If a choice would materially alter the target,
  show the alternatives in the preview or ask before drawing a misleading one.

## 2. Draw the proposed target as an inspectable visual

Choose the medium that makes the intent clearest and easiest to review:

- **Self-contained interactive HTML webpage (default/preferred)** for presenting
  results, before/after comparisons, clearance explanations, multiple sheets,
  annotation toggles or navigation between change items. Use inline SVG or other
  code-native vector geometry; keep it self-contained and viewable without a
  build step. Use HTML by default unless the user explicitly asks for an image
  or the host cannot present HTML.
- **SVG (for standalone vector figures)** when one scalable, code-readable
  diagram is enough. Keep the SVG source editable and derive it from real
  coordinates/net relationships when geometry matters.
- **PNG/image (only when explicitly requested or when HTML/SVG is unavailable)**
  when the user specifically asks for an image or the host cannot open HTML/SVG.

Present the page/file directly to the user. A text description alone is
insufficient. For HTML/SVG, retain the source alongside the review evidence
so the proposed intent is reproducible and code-reviewable.

- **Base it on reality.** For a local 改图, annotate the current official PNG
  or an accurate crop/vector rendering with the proposed target geometry.
  For a larger re-layout, draw a faithful schematic mock-up using the real
  pin, net and component relationships; never invent connections or promise
  unverified placement precision.
- **Show enough context.** Include the surrounding circuit needed to judge
  the change. Provide a full-page overview plus a zoomed local view when a
  small edit would be hard to read. Keep the title/block/page identifier
  visible or repeat it in the visual header.
- **Use unmistakable visual encoding.** Keep unchanged geometry neutral.
  Highlight proposed additions and destinations (for example cyan/green),
  mark removed items with a red X or faint ghost, use arrows for moves,
  old→new text for renames, and a compact legend. Do not obscure adjacent
  wires, labels or parts that remain in place. If annotations are only
  indicative, state that in the preview and in the message.
- **Label the scope and decisions.** State board/page, revision or timestamp,
  whether this is 改图 or an overall design adjustment, which sheets/regions
  are affected, which are unchanged, and any unresolved question. For 改图,
  visually indicate the requested local region and do not draw a whole-sheet
  restyle as an optional extra.
- **Preview conventional symbols and aligned clearance.** Show supply rails and
  ground domains with the conventional `Power` / `Ground` symbols they will
  use in the schematic. Prefer a clean downward ground symbol whenever the
  area below its pin is unobstructed; show sideways ground flags only as
  documented interference exceptions. Show signal NetLabels aligned in their shared
  columns/rows first, grouping all labels on the same component/pin side even
  when their existing anchors differ. Then mark the secondary target: roughly
  `20u` (four `5u` snap steps) clear space between rendered label text/extent and the
  component electrical connection point. Alignment takes priority; 20u is an
  approximate secondary target and longer aligned leads are allowed.
  For dense power/ground rows, try horizontally rotated native flags before
  retaining a text tag; show the chosen symbol orientation, plus the
  independently horizontal net-name text placement on the same row with a
  `5u` gap to the symbol graphic, and any remaining space
  exception in the preview.
- **Show compact inter-device wire lengths.** Draw branch-free wires linking two
  components at ~20u as the basic length. Show extension toward ~40u only where
  pin alignment, overlap avoidance or routing requires it, and state why when
  a run must be longer. Show signal label leads near rendered text width + ~20u
  and power/ground flags on direct or compact ≤15u local connections; avoid
  preserving remote labels/flags on 100u+ blank tails.
- **Show direct series-chain packing and symmetric fan-out.** For pure series
  chains of two or more 2-terminal parts with no intermediate label/tap/test
  point requirement, draw adjacent pins mated directly (zero gap wire) and show
  moved downstream parts plus endpoint leads together. For parallel multi-channel
  fan-out, show upper and lower outer routes mirrored with the same bend
  coordinate and matching leg geometry around the middle channel.
- **Preserve whitespace for neighboring signal labels.** When a power/ground
  tag is replaced by a native symbol, check adjacent signal nets (for example,
  a nearby signal label beside the changed rail). The new symbol, its text and any
  shifted wire must not squeeze the signal label or consume its ≥20u clear
  space to its component connection point. If needed, move the signal label
  or its whole aligned group and show the resulting gap in the preview.
- **Keep the proposal inspectable.** Number each distinct requested change
  and make the target unambiguous. For changes that cannot be represented
  visually without inventing detail, mark the uncertain part and ask for the
  missing decision rather than pretending it is confirmed.

## 3. Tiered confirmation policy (Mandatory vs Non-Mandatory 1-minute auto-proceed)

Not every intermediate prompt requires blocking indefinitely. Classify every
confirmation before asking:

### A. Mandatory human confirmation (NEVER auto-proceed on timeout)
Wait for an explicit human reply before proceeding whenever the decision involves:
- **Initial or expanded edit scope**, including purely visual changes. A general request to polish the drawing does not approve every similar finding;
- **Electrical, functional, topology, BOM, part-value, pinout or safety-boundary changes** (including part re-selection or cost-driven part changes; part selection/cost optimization is only triggered by schematic changes, new functions, or an explicit user request — never alter parts/values/footprints on a user-confirmed schematic or pure layout/visual work unless explicitly asked). **Changing, substituting, consolidating away, removing or altering any user-specified or user-approved part (part number, value, footprint, supplier/LCSC code, etc.) is always a mandatory-confirmation item: notify the user with reason, proposed alternative and cost/impact comparison, and wait for explicit approval before editing — never change such parts silently during schematic edits, new-feature work or cost optimization;**
- **Destructive / whole-sheet rebuilds** (`wipeAll` / full sheet regeneration) on an existing drawing;
- **Materially ambiguous user intent** where guessing could produce the wrong circuit;
- **Simulation verification** (always strict human opt-in; **if not human-confirmed, default to NOT running simulation** — see [simulation_verification.md](./simulation_verification.md)).

For mandatory items, silence or a prior general remark is never a substitute for
confirmation.

### B. Non-mandatory confirmation (wait 1 minute → auto-proceed with recommendation)
Applies only within the scope explicitly selected after the all-sheet review when the
pending choice is **low-risk, reversible, and preserves electrical connectivity,
BOM and safety**, with one clear recommended default — for example:
- Confirming a connectivity-preserving local visual/layout polish preview or
  proceeding with execution when readiness checks are already complete;
- Resolving an EDA platform naming constraint (e.g., adding a page-name suffix
  for JLCEDA Pro's project-wide unique sheet-name requirement);
- Authorizing minor adjacent silkscreen/value-text/label position nudges found
  during review that do not touch any component, pin or net;
- Choosing between minor stylistic layout alternatives when one option is
  clearly marked `(Recommended)`.

**1-minute auto-proceed protocol:**
1. Show the preview, recommendation and unchanged scope. If the host lacks a
   reliable interruptible timer, or the user requested explicit sign-off, ask
   once and **wait for explicit approval**. Do not announce a countdown.
2. Otherwise announce the recommended action and the 60-second window. Start a
   non-blocking host timer. Cancel automatic execution on any reply and follow
   the user's instructions. Never infer elapsed time from silence or use shell sleep.
3. Only after the timer actually expires without a reply, recheck the target,
   baseline and readiness. Stop if anything changed. Record `AUTO_PROCEED_AFTER_60S`
   with start/end times, scope and preserved constraints, apply only that choice
   and describe it in the next update. Verify parity against the original baseline.

## 4. Avoid redundant split prompts when ready to modify

Complete read-only readiness checks (stock, pin maps, polarity, scope,
constraints) **before** presenting the preview whenever possible, so target
confirmation and execution approval can be confirmed in **one single decision**
instead of two separate blocking back-to-back prompts.

Only ask a separate execution-approval prompt if readiness checks could not be
completed until after target confirmation. If the user asks to defer the update,
leave the schematic untouched, retain the preview and current baseline, and
re-check freshness when resuming.

## 5. Execute only the approved (or logged auto-proceeded) target

After explicit approval (or logged `AUTO_PROCEED_AFTER_60S` for a non-mandatory
item), apply only the confirmed/recommended changes within scope. If
implementation reveals a new electrical dependency, safety issue, part conflict
or materially different high-impact geometry, pause and seek **mandatory**
confirmation for that delta instead of silently expanding the change. After
editing, run Stage 6 (include the original `--baseline` for visual work), inspect
the official images in Stage 7 and apply the [Stage 8 criteria](../SKILL.md#stage-8--independent-schematic-sign-off).
When review is required include the preview and execution record. A timed notice
never authorizes an electrical change, destructive rebuild, simulation or part substitution.
