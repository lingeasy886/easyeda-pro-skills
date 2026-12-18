# Change-Intent Preview & Confirmation Gate

## Purpose

For any feedback-driven change to an existing schematic, turn the requested
change into a clear visual representation before editing the live JLCEDA Pro document. The
user first confirms that the representation shows the correct target. Only after
the change is technically ready and the user approves immediate execution may
the design agent modify the schematic.

Reading, auditing and exporting do not require this gate. A brand-new blank
design may be created from approved requirements; once the user feeds back a
change to an existing drawing, this gate applies before the first edit.

## 1. Establish the change intent without modifying the schematic

- Record the target board, schematic and page(s), the user's feedback, the
  edit mode (**改图** or **overall design adjustment**), and what must remain
  unchanged. For 改图, use minimum-change scope and mark unaffected areas.
- Capture read-only evidence: current official full-page PNG, relevant zoomed
  crop, per-schematic Protel2 netlist and BOM if parts are involved. Do not
  save, move, delete or create electrical objects while preparing the preview.
- Resolve feasibility read-only: official part availability and stock if
  needed, pin maps, polarity, electrical/design constraints and any decision
  that could change the target. If a choice would materially alter the target,
  show the alternatives in the preview or ask before drawing a misleading one.

## 2. Draw the proposed target as an inspectable visual

Choose the medium that makes the intent clearest and easiest to review:

- **Interactive HTML webpage (preferred when it helps)** for before/after
  comparison, clearance explanations, multiple sheets, annotation toggles or
  navigation between change items. Use inline SVG or other code-native vector
  geometry; keep it self-contained and viewable without a build step.
- **SVG (preferred for standalone vector figures)** when one scalable,
  code-readable diagram is enough. Keep the SVG source editable and derive it
  from real coordinates/net relationships when geometry matters.
- **PNG/image** when a raster screenshot or annotated image is clearer or the
  host cannot present HTML/SVG. It remains valid for confirmation.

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
  tag is replaced by a native symbol, check adjacent signal nets (for example
  a `READ_OK` label beside the changed rail). The new symbol, its text and any
  shifted wire must not squeeze the signal label or consume its ≥20u clear
  space to its component connection point. If needed, move the signal label
  or its whole aligned group and show the resulting gap in the preview.
- **Keep the proposal inspectable.** Number each distinct requested change
  and make the target unambiguous. For changes that cannot be represented
  visually without inventing detail, mark the uncertain part and ask for the
  missing decision rather than pretending it is confirmed.

## 3. Obtain target confirmation

Send the visual preview and a short explanation of the numbered changes. Ask
the user to confirm that the target is correct or specify what to adjust. Wait for an
explicit reply. This confirmation is about the destination/meaning of the
change; it does not yet authorize editing the live schematic.

If the user requests a different layout, wording, component or scope, regenerate
the preview and obtain confirmation again. Silence, a thumbs-up on a prior
message, or an earlier request to "just change it" is not a substitute for
confirming the rendered target.

## 4. Prompt when the schematic is ready to modify

After target confirmation, finish the readiness checks without touching the
live schematic: relevant official LCSC parts are verified in stock, pin maps
and polarity are checked, required electrical/design decisions are resolved,
the affected scope is known, and no missing information blocks a safe edit.

When those conditions are met, explicitly ask the user whether to update the
schematic immediately, stating the boards/pages and the confirmed changes.
Wait for an execution decision. A reply such as "确认，立即更新" sent after
the preview may satisfy both target confirmation and execution approval; an
approval given before seeing the rendered preview does not.

If the user wants to defer the update, leave the schematic untouched, retain
the preview and current baseline, and report that it is pending. When work
resumes, re-check the live revision; if the baseline changed or the preview
is stale, regenerate and reconfirm it before editing.

## 5. Execute only the approved target

After target and execution approval, apply only the confirmed changes within
the approved scope. If implementation reveals a new dependency, safety issue,
part conflict or materially different geometry, pause and preview that delta
for confirmation instead of silently expanding the change. After editing,
run the normal automated checks, visual inspection and independent review;
send the reviewer the confirmed preview so it can verify that the final
result matches the approved target.
