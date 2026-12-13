/**
 * The rooms' plans (src/floor-plan.js), as saved with the building. A room that has none, or whose mesh, walking setup or
 * places have changed since, is measured again from its collision mesh (and saved, while developing). Splats are never read.
 */
import { doorsOf } from '../../src/building.js';
import { anchorOf, emptyVenue, places, validateVenue } from '../../src/venue.js';
import { planKey, validatePlan } from '../../src/floor-plan.js';
import { loadWalk, validateViewerManifest } from '../saved-walk.js';
import { computeSolid } from './solid.js';

async function get(url, missing) {
  const response = await fetch(url);
  if (response.status === 404 && missing) return missing;
  if (!response.ok) throw Error((await response.text()) || `${url} is unavailable.`);
  return response.json();
}

/**
 * @param source  from source.js      @param ids its rooms
 * @param onRoom  called as each room is known: (id, {title, plan, venue}) or (id, {title, problem})
 */
export async function loadPlans(source, ids, onRoom) {
  const saved = await get(source.plans).catch(() => ({}));        // a damaged file only costs measuring again
  await Promise.all(ids.map(async id => {
    const base = source.manifest(id);
    let title = id;
    try {
      const manifest = validateViewerManifest(await get(base));
      title = manifest.title;
      const venue = validateVenue(await get(new URL('venue.json', base), emptyVenue()));
      const all = places(venue).map(place => ({ id: place.id, position: anchorOf(place) }));
      const doors = doorsOf(venue).map(door => ({ id: door.id, position: door.position }));
      let walk = null;
      try { walk = loadWalk(localStorage, { splatHash: manifest.splat.sha256, collisionHash: manifest.collision.sha256 }); } catch { /* damaged: the packaged one */ }
      walk ??= manifest.walkingSetup;
      if (!walk) throw Error('it has no walking setup yet: its scale is unknown.');
      const key = planKey({ collisionHash: manifest.collision.sha256, walk, doors, places: all });
      let plan = null;
      try { if (saved[id]?.key === key) plan = validatePlan(saved[id]); } catch { /* measured again below */ }
      if (!plan) {
        const scene = { collisionUrl: new URL(manifest.collision.file, base).href, collisionHash: manifest.collision.sha256 };
        plan = await computeSolid({ scene, floor: walk.floor, metresPerUnit: walk.metresPerUnit, entrance: walk.entrance, doors, places: all, key });
        const response = await source.savePlan?.(id, plan);
        if (response && !response.ok) console.warn(`The plan of ${title} could not be saved: ${await response.text()}`);
      }
      onRoom(id, { title, plan, venue, hasAR: Boolean(manifest.arMap) });
    } catch (error) { onRoom(id, { title, problem: error.message }); }
  }));
}
