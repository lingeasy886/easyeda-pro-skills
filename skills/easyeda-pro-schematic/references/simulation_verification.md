# Optional Simulation Verification (User-Confirmed)

Simulation verification checks whether a schematic's **design logic and analog
signal behavior** match the intended function. DRC, connectivity, geometry and
visual checks prove that the drawing is well-formed; they do not prove gain,
bandwidth, thresholds, state transitions, timing or stability. Simulation is
therefore a separate verification activity, not a replacement for drawing
checks or an automatic consequence of approving an edit.

## 1. Strict human opt-in gate (default: DO NOT RUN without explicit confirmation)

Simulation verification is **strictly opt-in per board, revision and circuit
block — and defaults to NOT running unless explicitly confirmed by a human**.
The user may already have run their own checks and may not want duplicate
work or extra tool/model setup. **The 1-minute auto-proceed rule for
non-mandatory confirmations NEVER applies to simulation verification.** Before
running any simulation, installing simulators, or creating or attaching
simulation models to the live project:

1. **Notify the user of the proposed verification.** Present a short proposal
   containing:
   - board, schematic, sheets and circuit blocks in scope, plus the exact
     revision/netlist to be simulated;
   - requested categories: **digital logic**, **analog signal**, and/or
     mixed-signal interfaces;
   - analyses and test cases with concrete pass/fail criteria;
   - required model sources, model availability and model limitations;
   - required tools and any missing dependency that would need installation;
   - what simulation cannot prove (for example PCB parasitics, thermal,
     EMI/ESD, manufacturing variation beyond the models and final bench
     performance);
   - an explicit note that **simulation will be skipped by default unless the
     user confirms**.
2. **Ask explicitly whether the user wants the proposed simulation performed.**
   Approval to edit the schematic, view a preview, push code, or **silence /
   timeout without reply** NEVER authorizes simulation. If no human
   confirmation is received (for example after a 1-minute wait on an
   accompanying non-mandatory prompt, or when the user replies to other items
   without approving simulation), **default to skipping simulation** and move
   on cleanly with the schematic workflow.
3. **Record the decision** in `eda/sim/<revision>/approval_record.json`
   (or the project's equivalent durable evidence) with the exact user
   statement (or timeout/default-skip note), timestamp and status:
   - `CONFIRMED` — explicit human approval; run only the approved analyses and
     criteria. If the scope or pass criteria changes materially, notify the
     user and reconfirm.
   - `SKIPPED_UNCONFIRMED` — default outcome when the user did not explicitly
     confirm simulation (including unanswered prompts / 1-minute timeout). Do
     not run simulation, do not install tools or download models, and do not
     treat the board as failed.
   - `USER_HANDLED` — the user states they already checked the relevant
     behavior. Do not duplicate the run unless asked; record any user-supplied
     report as evidence and leave the designer's simulation status as
     `USER_HANDLED`, never as the designer's own `PASS`.
   - `DECLINED` — the user explicitly does not want simulation. Skip it without
     treating the board as failed.
   - `DEFERRED` — the user wants it later. Do not run it now; keep the gap
     visible in the final verification summary.

If the user has already explicitly asked for a specific simulation, that
request is confirmation; still state the concrete scope, pass criteria and
limits before running. Simulation confirmation authorizes **simulation
workflow only**. Any schematic modification suggested by a simulation result
still requires the normal preview, target confirmation and execution approval.

## 2. Incremental, board-appropriate adoption

Digital and analog simulation capabilities are introduced gradually according
to the board's risk, available models and the user's priorities. They are not
all-or-nothing requirements for every schematic.

- **Digital logic verification**: truth tables, state transitions,
  reset/enable/interlock behavior, active levels, contention, fan-out, level
  translation and timing/interface behavior where models support it.
- **Analog signal verification**: SPICE operating point, input/output and
  common-mode range, headroom, gain/bandwidth, transient response, noise,
  stability and tolerance/corner behavior on selected signal chains.
- **Mixed-signal interfaces**: logic thresholds, ADC/DAC ranges, comparator
  thresholds/hysteresis, isolation/level-shifting boundaries and startup
  sequencing.

Start with the highest-risk or simplest model-complete blocks. Record which
blocks are covered and which remain `UNVERIFIED` or `N/A`; partial coverage is
acceptable only when it is explicit. Do not force a symbolic or ideal model
when only a real vendor model is adequate, and do not block an entire board
because one unrelated block lacks a model.

## 3. Netlist and model provenance

- **Use the actual schematic netlist as the source of truth.** Prefer the
  exported Protel2 connectivity plus a verified pin map, or JLCEDA Pro's
  `sch_ManufactureData.getSimulationNetlistFile(..., 'Ngspice')`. Verify
  pin-level mapping between schematic and simulation netlist before trusting a
  result. Never hand-draw a separate simulation schematic and assume it matches
  the project.
- JLCEDA Pro exposes simulation-model libraries (`eda.lib_SimulationModel`) and
  Ngspice simulation models. A project whose parts have no bound simulation
  model may return an empty simulation netlist; that is **not** a pass and
  must be reported as missing model coverage.
- Prefer official manufacturer SPICE models or verified JLCEDA Pro simulation
  models with matching part/version/pin mapping. If a behavioral, macro,
  equivalent or ideal model is used, label it as such and document its source
  and validity limits.
- Store model files, model versions/hashes and pin-mapping notes under the
  simulation evidence directory. Do not silently replace a real part with an
  ideal model, alter component values, or modify the live schematic just to
  make a simulation run.

## 4. Verification plan and pass criteria

Before execution, write a plan (for example
`eda/sim/<revision>/simulation_plan.json` or `.md`) with one row per check:

| ID | Board / sheet / block | Type | Analysis or test case | Conditions / corners | Pass criteria | Model & provenance | Status |
| --- | --- | --- | --- | --- | --- | --- | --- |
| S-01 | Example analog channel | Analog | DC operating point + input/output swing | Worst-case rails, load, tolerance | All specified nodes inside limits; no overvoltage | Vendor model rev/hash | `PENDING` |
| S-02 | Example control path | Digital | Truth table + reset/power-up | All input vectors, reset release | Outputs match approved truth table | Behavioral model / netlist parity verified | `PENDING` |

Pass criteria must be stated before the run and be measurable from simulation
output. Do not replace a failed criterion with "the waveform looks fine".
If the user supplied their own test criteria or acceptance limits, use them
when compatible and reference their source.

## 5. Digital logic simulation

- Extract source/destination connectivity from the actual schematic and map
  each simulation node back to designator + pin + net.
- Check the approved truth table or state-transition table, including power-up,
  reset release, enable/disable, fault state, active-high/low polarity,
  interlock and safe default state.
- Test contention, open-drain/pull-up behavior, three-state or shared buses,
  fan-out/drive, cross-domain level translation and timing only where models
  and specifications support those effects.
- Use an event-driven logic simulator such as Icarus Verilog (`iverilog`/`vvp`)
  or an existing user-approved tool. Verify that every behavioral model's
  input/output mapping matches the real part; an ideal gate model does not
  prove voltage thresholds, propagation delay or drive strength.
- Save test vectors, simulator log, waveforms (VCD) and assertion results.

## 6. Analog signal simulation

- Verify each selected channel from source to load, including input source
  impedance/range, bias and common-mode conditions, supply rails/headroom,
  gain/attenuation, output swing and load, filtering/bandwidth, transient
  settling/overload recovery, noise/offset, stability where applicable and
  tolerance/corner sensitivity.
- Use DC operating-point, AC, transient and noise analyses appropriate to the
  block; compare results against both the chosen design criteria and the
  device's datasheet absolute-maximum/recommended operating limits.
- The schematic capture may need interface models for sources, loads and
  probes. Those testbench elements belong to the simulation evidence, not to
  the production schematic; keep them clearly separated.
- Save the deck/netlist, models/manifest, logs, numeric results and waveform
  plots. If a vendor model is unavailable, record the affected analysis as
  `UNVERIFIED` rather than substituting an unapproved ideal device.

### Unloaded RC divider calibration (confirmed runs only)

Run [run_spice_baseline.py](../scripts/run_spice_baseline.py) from the skill directory:

```bash
python3 scripts/run_spice_baseline.py --ngspice ngspice --output calibration
python3 scripts/run_spice_baseline.py --ngspice ngspice --spec divider.json --output reduced-model
```

Use a new directory for each run. The first command uses a synthetic fixture.
The second takes SI values, e.g. `{"vin_v":1,"rup_ohm":2000,"rdown_ohm":3000,"cap_f":1e-6,"tolerances_pct":[1,1,5]}`.
Tolerance order is upper resistor, lower resistor, shunt capacitor. For a design,
verify the exported pin sets, branches, values, tolerances and reference node first.
Keep the export digest, terminal mapping, drive range, omitted loads and switch
states alongside the spec. The script accepts numbers only; it cannot establish
netlist parity or validate an ADC, switch, device rating or threshold.

For nominal and all eight independent extrema, compare the DC sweep and gain
`K = Rdown/(Rup+Rdown)`, unit AC magnitude crossing `K/√2` and 63.2% step time
against `τ = (Rup ∥ Rdown) C` and `fc = 1/(2πτ)`. The sweep error is normalized
to the full-scale output. Preserve each deck, log and two-column data file with
`spice_baseline_results.json`. Exit 0 requires every error ≤1%; exit 1 indicates
a failed criterion, 2 invalid inputs or missing evidence. Inspect individual
statuses if a failed case coincides with missing data. The 1% limit checks
solver agreement with each case, independent of the allowed component spread.

## 7. Status, evidence and sign-off

Keep the following machine-readable and human-readable evidence under
`eda/sim/<revision>/<schematic>/`: `approval_record.json`, `simulation_plan.*`,
exported netlist, model manifest, testbenches, logs, waveforms and
`results.json` plus `report.md`.

Use these statuses explicitly:

- `PASS` — every criterion in the confirmed scope passed on the exact final
  revision with recorded models and tools.
- `FAIL` — at least one confirmed criterion failed; rework the design or
  testbench as appropriate and rerun.
- `UNVERIFIED` — a confirmed item lacks an approved model/tool/test, or the
  evidence is incomplete. Never report it as `PASS`.
- `USER_HANDLED` / `DECLINED` / `DEFERRED` / `SKIPPED_UNCONFIRMED` —
  non-confirmed or user-handled decisions; preserve them as a coverage note,
  never as a simulation pass and never as a failure.
- `N/A` — not applicable with a recorded reason.

Any schematic or model change invalidates previous simulation results for the
affected blocks; rerun the confirmed checks before claiming final completion.
If the user confirmed simulation, include the evidence in the independent
review package. If they did not, record that decision so the reviewer does
not treat an intentionally skipped check as missing required work.

## 8. Tooling

Use only tools available in the environment or explicitly approved by the
user. Typical open toolchains are Ngspice (`ngspice -b`) for analog/mixed-
signal SPICE, Icarus Verilog (`iverilog`/`vvp`) for digital logic, and Python
for netlist parity checks, assertion evaluation and waveform/report
generation. Check availability before proposing a run; if a simulator or
vendor model must be installed or downloaded, include that in the
user-confirmation proposal.

Simulation is not a substitute for bench validation. Record recommended
test points, test conditions and expected measurements for physical
prototype verification, especially for PCB-dependent, thermal, EMI/ESD and
production-tolerance effects.
