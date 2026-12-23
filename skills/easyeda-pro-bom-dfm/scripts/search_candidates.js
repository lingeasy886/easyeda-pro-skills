/**
 * easyeda-pro-bom-dfm — read-only JLCEDA Pro library candidate search.
 *
 * Invoke with --args '{"queries":[{"wd":"10k 0402 basic","limit":10,"tag":"..."}]}'
 * against any live session (1–100 queries per call). Returns JLCEDA device
 * records including supplier part number, attributes, and symbol/footprint UUIDs.
 */

const args = (typeof __CLI__ !== 'undefined' && __CLI__.args) || {};
const rawQueries = Array.isArray(args.queries) ? args.queries : [];
if (rawQueries.length === 0) {
  throw new Error('Provide a non-empty queries array via --args.');
}
if (rawQueries.length > 100) {
  throw new Error('At most 100 queries per call. Split the query file into chunks.');
}
const queries = rawQueries.map((q, index) => {
  const wd = String(typeof q === 'string' ? q : (q?.wd || '')).trim();
  if (!wd || wd.length > 256) {
    throw new Error(`Query #${index + 1} is empty or longer than 256 characters.`);
  }
  const item = { wd, limit: Math.min(10, Math.max(1, Number(q?.limit) || 10)) };
  const offset = Number(q?.offset);
  if (Number.isFinite(offset) && offset > 0) item.offset = Math.min(1000, Math.floor(offset));
  return item;
});

const startedAt = new Date().toISOString();
const groups = await eda.lib_Device.batchSearchDevices({ queries });
return {
  schemaVersion: 1,
  searchedAt: startedAt,
  queries: queries.map((q, i) => ({
    wd: q.wd,
    limit: q.limit,
    offset: q.offset || 0,
    tag: rawQueries[i]?.tag || null,
    refs: Array.isArray(rawQueries[i]?.refs) ? rawQueries[i].refs : [],
  })),
  groups: Array.isArray(groups) ? groups : [],
};
