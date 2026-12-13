/**
 * Building document: which door of one finished room leads to which door of another.
 *
 * It holds links and nothing else. A door is named by its room (scene library id) and its place id in that room's
 * venue.json, so rooms are never changed or copied, and renaming or moving a door there keeps its link.
 * A link works in both directions, and a door has at most one.
 */

export const BUILDING_TYPE = 'namma-building';
export const BUILDING_VERSION = 1;
const MAX_LINKS = 1000;

const demand = (ok, message) => { if (!ok) throw new Error(message); };

export const sameDoor = (a, b) => a.room === b.room && a.door === b.door;

export const emptyBuilding = () => ({ version: BUILDING_VERSION, type: BUILDING_TYPE, links: [] });

function cleanDoor(end) {
  demand(typeof end?.room === 'string' && /^[a-zA-Z0-9-]{1,100}$/.test(end.room), 'A door link has an invalid room id.');
  demand(typeof end.door === 'string' && /^[a-z0-9][a-z0-9-]{0,63}$/.test(end.door), 'A door link has an invalid door id.');
  return { room: end.room, door: end.door };
}

/** Check an untrusted building document and return a clean copy. Throws an Error with a readable message. */
export function validateBuilding(input) {
  demand(input?.type === BUILDING_TYPE && input.version === BUILDING_VERSION, 'Unsupported building file.');
  demand(Array.isArray(input.links) && input.links.length <= MAX_LINKS, `A building holds a list of at most ${MAX_LINKS} door links.`);
  const building = emptyBuilding();
  for (const link of input.links) {
    demand(Array.isArray(link) && link.length === 2, 'A door link joins exactly two doors.');
    const [a, b] = link.map(cleanDoor);
    demand(a.room !== b.room, 'A door must lead to a different room.');
    for (const end of [a, b]) demand(!leadsTo(building, end), `Door "${end.door}" already leads somewhere. Unlink it first.`);
    building.links.push([a, b]);
  }
  return building;
}

/** The door you come out of when you walk through `door` ({room, door}), or null when it leads nowhere. */
export function leadsTo(building, door) {
  for (const [a, b] of building.links) {
    if (sameDoor(a, door)) return b;
    if (sameDoor(b, door)) return a;
  }
  return null;
}

/** Link two doors. Returns a new, validated building. */
export const linkDoors = (building, a, b) => validateBuilding({ ...building, links: [...building.links, [a, b]] });

/** Remove the link of a door, whichever end it is. Returns a new, validated building. */
export const unlinkDoor = (building, door) =>
  validateBuilding({ ...building, links: building.links.filter(link => !link.some(end => sameDoor(end, door))) });

/** The places of a venue you can walk through. Exit signs share the doors' category but are only signs. */
export const doorsOf = venue => venue.pois.filter(poi => poi.category === 'entrance' && !/^exit sign\b/i.test(poi.name));
