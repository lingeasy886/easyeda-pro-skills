// LCEDA-Pro invoke --session <id> --code-file verify_pcb.js
// Read the active PCB and run DRC. Does not import, rebuild, edit, switch tabs or save.
const current = () => eda.dmt_SelectControl.getCurrentDocumentInfo();
const doc = await current();
if (doc?.documentType !== 3 || !doc.uuid) throw new Error('Activate the intended PCB before checking');
const ensureActive = async () => {
  const active = await current();
  if (active?.uuid !== doc.uuid || active.parentProjectUuid !== doc.parentProjectUuid) {
    throw new Error('Document changed during PCB check; discard results');
  }
};
const components = [];
let padCount = 0;
for (const c of await eda.pcb_PrimitiveComponent.getAll()) {
  const pads = await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(c.getState_PrimitiveId());
  padCount += pads.length;
  components.push({
    ref: c.getState_Designator(), supplierId: c.getState_SupplierId(),
    footprint: c.getState_Footprint()?.name, layer: c.getState_Layer(),
    xMm: c.getState_X() * 0.0254, yMm: c.getState_Y() * 0.0254, rotation: c.getState_Rotation(),
    pads: pads.map(p => ({ number: p.getState_PadNumber(), net: p.getState_Net() })),
  });
}
await ensureActive();
const ruleConfiguration = await eda.pcb_Drc.getCurrentRuleConfigurationName();
const drc = await eda.pcb_Drc.checkDetailed({ includeGroups: true });
const calculation = await eda.pcb_Document.getCalculatingRatlineStatus();
// The first page alone can disprove zero. Do not mistake a truncated page for the total.
const page = await eda.pcb_Document.getRatlines({ limit: 20 });
const items = page?.items;
const count = page?.total ?? (page?.hasMore === false && Array.isArray(items) ? items.length : null);
const noRatlines = calculation === 'active' && count === 0 && page?.hasMore === false &&
  Array.isArray(items) && items.length === 0;
const drcPassed = drc?.state === 'passed' && drc.failedItems === 0 && drc.totalCount === 0 &&
  Array.isArray(drc.violations) && drc.violations.length === 0;
let dfmAvailability;
try {
  dfmAvailability = await eda.pcb_Dfm.getDfmAvailability();
} catch (error) {
  dfmAvailability = { available: false, reason: String(error) };
}
await ensureActive();
return {
  pcbUuid: doc.uuid, projectUuid: doc.parentProjectUuid, ruleConfiguration,
  electricalChecksPassed: padCount > 0 && drcPassed && noRatlines,
  drc, ratlines: { calculation, count, hasMore: page?.hasMore, sample: items },
  dfmAvailability, componentCount: components.length, padCount, components,
};
