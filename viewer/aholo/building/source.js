/** Where the rooms of a building come from: the local scene library while developing, or a published building. */
export const librarySource = {
  library: true,
  manifest: id => new URL(`/__scenes/${encodeURIComponent(id)}/scene.json`, location.href),
  building: new URL('/__building', location.href),
  plans: new URL('/__building/rooms', location.href),
  savePlan: (id, plan) => fetch(`/__building/rooms/${encodeURIComponent(id)}`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(plan) }),
};

/** @param url  its building.json, next to floor-plan.json and rooms/<id>/ (scripts/package-building.mjs) */
export function publishedSource(url) {
  if (url.origin !== location.origin) throw Error('The building must be hosted with this viewer.');
  return { library: false, building: url, plans: new URL('floor-plan.json', url), manifest: id => new URL(`rooms/${encodeURIComponent(id)}/scene.json`, url), savePlan: null };
}
