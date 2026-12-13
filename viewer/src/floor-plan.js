/**
 * The floor plan of a building: rooms placed side by side by their linked doors.
 *
 * A room's plan holds what the map needs of it, in metres in its own walking frame (x, z; seen from above, x to the right
 * and z down): the walkable floor, the direction of its walls, where each door is and which way it faces, and the walking
 * paths from its doors to its places, for directions from other rooms (src/building-route.js). It comes from
 * the collision mesh alone and is saved, so directions are worked out once, for the walk and for the map.
 *
 * A link is one real door seen from its two sides: the two door points are put together and the second room is turned so
 * its side of the door faces the other way. Placing starts at one room and follows the links.
 */
import { doorFacing, doorSpot, measureWalls, wrap } from './doorway.js';
import { boundaryEdges, simplifyPath } from './route.js';

export const PLAN_TYPE = 'namma-room-plan';
export const PLAN_VERSION = 3;

const GAP = 0.5;                      // metres between the two sides of one door, and
const TWIST = 10 * Math.PI / 180;     // turn between them, that measuring explains when a loop of doors closes
const CELL = 0.2;                     // metres: the grid on which rooms are checked for overlap
const OVERLAP = 0.3;                  // square metres of shared floor that are more than a ragged edge

const round = value => Math.round(value * 1000) / 1000;

/**
 * The part of the walkable area you can walk to from the entrance (table tops are walkable patches nobody can reach).
 * @returns {{mesh: number[], indices: number[]}} x, y, z per corner, and triangles
 */
function reachableFloor(navigation, entrance) {
  const { positions, indices } = navigation.walkableMesh();
  const ids = new Map(), corner = new Int32Array(positions.length / 3), parent = [];
  const find = i => { while (parent[i] !== i) i = parent[i] = parent[parent[i]]; return i; };
  for (let i = 0; i < corner.length; i++) {
    const name = [0, 1, 2].map(k => Math.round(positions[i * 3 + k] * 1000)).join();
    if (!ids.has(name)) { ids.set(name, parent.length); parent.push(parent.length); }
    corner[i] = ids.get(name);
  }
  for (let t = 0; t < indices.length; t += 3) {
    const a = find(corner[indices[t]]);
    parent[find(corner[indices[t + 1]])] = a;
    parent[find(corner[indices[t + 2]])] = find(a);
  }
  // Each connected patch is tried at its largest triangle.
  const patches = new Map();
  for (let t = 0; t < indices.length; t += 3) {
    const [a, b, c] = [0, 1, 2].map(k => indices[t + k] * 3), id = find(corner[indices[t]]);
    const area = Math.abs((positions[b] - positions[a]) * (positions[c + 2] - positions[a + 2]) - (positions[c] - positions[a]) * (positions[b + 2] - positions[a + 2])) / 2;
    const patch = patches.get(id) ?? patches.set(id, { area: 0, triangles: [] }).get(id);
    patch.triangles.push(t);
    if (area > patch.area) { patch.area = area; patch.middle = [0, 1, 2].map(k => (positions[a + k] + positions[b + k] + positions[c + k]) / 3); }
  }
  const keep = [];
  for (const patch of patches.values()) {
    if (patch.middle && navigation.route(entrance, entrance.clone().set(...patch.middle))) keep.push(...patch.triangles);
  }
  const index = new Map(), out = { mesh: [], indices: [] };
  for (const t of keep) for (let k = 0; k < 3; k++) {
    const i = corner[indices[t + k]];
    if (!index.has(i)) { index.set(i, out.mesh.length / 3); const v = indices[t + k] * 3; out.mesh.push(positions[v], positions[v + 1], positions[v + 2]); }
    out.indices.push(index.get(i));
  }
  return out;
}

/**
 * Measure a room for the floor plan.
 * @param corners   its collision mesh (TriangleBVH.corners, reconstruction coordinates)  @param toNav matrix elements to the walking frame
 * @param entrance  Vector3 on its walkable floor     @param doors [{id, point: {x, y, z}}] in the walking frame
 * @param places    [{id, point}] every place of the room, doors too
 * @param key       what it was measured from (see planKey)
 */
export function measureRoom({ navigation, corners, toNav, entrance, doors, places = doors, key }) {
  const walls = measureWalls(corners, toNav), floor = reachableFloor(navigation, entrance);
  if (!floor.indices.length) throw Error('no walkable floor was found.');
  const flat = [];
  for (let i = 0; i < floor.mesh.length; i += 3) flat.push(round(floor.mesh[i]), round(floor.mesh[i + 2]));
  // To a door: where you stand in it. To anything else: the floor beside it, as for directions within the room.
  const spots = new Map(doors.map(({ id, point }) => [id, doorSpot(navigation, point, entrance)]).filter(([, spot]) => spot)), paths = {};
  for (const [door, from] of spots) {
    paths[door] = {};
    for (const { id, point } of places) {
      const to = id === door ? null : spots.get(id) ?? navigation.reachableTarget(point, from)?.point, path = to && navigation.route(from, to);
      if (path) paths[door][id] = simplifyPath(path).map(p => [round(p.x), round(p.z)]);
    }
  }
  return validatePlan({
    type: PLAN_TYPE, version: PLAN_VERSION, key, walls: round(walls.angle),
    floor: { positions: flat, indices: floor.indices, edges: boundaryEdges(floor.mesh, floor.indices).map(edge => edge.map(round)) },
    doors: Object.fromEntries(doors.flatMap(({ id, point }) => {
      const facing = doorFacing(navigation, point, entrance, walls);
      return facing ? [[id, { at: [round(point.x), round(point.z)], facing: [facing.x, facing.z] }]] : [];
    })), paths,
  });
}

/** Everything a plan depends on: a room whose key differs from its saved plan's is measured again. */
export const planKey = ({ collisionHash, walk, doors, places }) => JSON.stringify([PLAN_VERSION, collisionHash, walk.floor.origin, walk.floor.quaternion,
  walk.metresPerUnit, walk.entrance, doors.map(door => door.id), places.map(place => [place.id, place.position])]);

const demand = (ok, message) => { if (!ok) throw new Error(message); };
const numbers = (value, length) => Array.isArray(value) && (length === undefined || value.length === length) && value.every(Number.isFinite);

/** Check an untrusted room plan and return a clean copy. */
export function validatePlan(input) {
  demand(input?.type === PLAN_TYPE && input.version === PLAN_VERSION && typeof input.key === 'string' && input.key.length < 1e6, 'Unsupported room plan.');
  const { positions, indices, edges } = input.floor ?? {};
  demand(numbers(positions) && positions.length % 2 === 0 && numbers(indices) && indices.length >= 3 && indices.length % 3 === 0 &&
    indices.every(i => Number.isInteger(i) && i >= 0 && i < positions.length / 2) && Array.isArray(edges) && edges.every(edge => numbers(edge, 4)), 'Invalid floor in a room plan.');
  demand(Number.isFinite(input.walls) && input.doors && typeof input.doors === 'object', 'Invalid room plan.');
  const doors = {};
  for (const [id, door] of Object.entries(input.doors)) {
    demand(/^[a-z0-9][a-z0-9-]{0,63}$/.test(id) && numbers(door?.at, 2) && numbers(door.facing, 2) && Math.abs(Math.hypot(...door.facing) - 1) < 1e-3, 'Invalid door in a room plan.');
    doors[id] = { at: [...door.at], facing: [...door.facing] };
  }
  const isId = id => /^[a-z0-9][a-z0-9-]{0,63}$/.test(id), paths = {};
  demand(input.paths && typeof input.paths === 'object', 'Invalid paths in a room plan.');
  for (const [door, to] of Object.entries(input.paths)) {
    demand(isId(door) && to && Object.entries(to).every(([id, path]) => isId(id) && Array.isArray(path) && path.length && path.every(point => numbers(point, 2))), 'Invalid paths in a room plan.');
    paths[door] = { ...to };
  }
  return { type: PLAN_TYPE, version: PLAN_VERSION, key: input.key, walls: input.walls, floor: { positions, indices, edges }, doors, paths };
}

// ---- placing -----------------------------------------------------------------------------------------

/** A room's place in the building: turned by `turn` (a heading grows by it), then moved by (x, z). */
export const toBuilding = (place, [x, z]) => {
  const c = Math.cos(place.turn), s = Math.sin(place.turn);
  return [x * c + z * s + place.x, z * c - x * s + place.z];
};
/** The place of room `b` seen from room `a`: the map drawn in the frame of the room you walk in. */
export function relative(a, b) {
  const c = Math.cos(-a.turn), s = Math.sin(-a.turn), x = b.x - a.x, z = b.z - a.z;
  return { turn: b.turn - a.turn, x: x * c + z * s, z: z * c - x * s };
}
const headingOf = (place, door) => Math.atan2(...door.facing) + place.turn;
const sideOf = (place, door) => { const heading = headingOf(place, door), [x, z] = toBuilding(place, door.at); return { x, z, heading }; };

/**
 * Place rooms by their links.
 * @param links  building.links    @param plans Map of room id => plan
 * @param first  the room to start from, when it has a plan
 * @returns {{groups: Array<{places: Map, doors, loops, overlaps}>, alone: string[], unused}}
 *   `groups`: rooms joined by links, each group in a frame of its own (rooms that are not linked have no place relative to it);
 *   `doors`: {link, x, z, heading} one per link that placed a room; `loops`: {link, a, b, gap, twist, closes} one per further
 *   link, whose two sides are where the other links put them; `overlaps`: {rooms, area, cells}; `alone`: rooms without a
 *   usable link; `unused`: links whose door or room has no plan.
 */
export function layOut(links, plans, first = null) {
  const doorOf = end => plans.get(end.room)?.doors[end.door];
  const usable = links.filter(link => link.every(doorOf)), unused = links.filter(link => !usable.includes(link));
  const order = [first, ...usable.flat().map(end => end.room)].filter(id => plans.has(id));
  const groups = [], seen = new Set();
  for (const start of order) {
    if (seen.has(start) || !usable.some(link => link.some(end => end.room === start))) continue;
    // The walls of the first room square to the page.
    const places = new Map([[start, { turn: -wrap(plans.get(start).walls, Math.PI / 2), x: 0, z: 0 }]]), doors = [], used = new Set();
    for (const id of places.keys()) {                          // grows while it is walked: each placed room places its neighbours
      for (const link of usable) {
        const here = link.find(end => end.room === id), there = link.find(end => end !== here);
        if (!here || used.has(link) || places.has(there.room)) continue;
        const side = sideOf(places.get(id), doorOf(here)), door = doorOf(there);
        const turn = wrap(side.heading + Math.PI - Math.atan2(...door.facing));
        const [x, z] = toBuilding({ turn, x: 0, z: 0 }, door.at);
        places.set(there.room, { turn, x: side.x - x, z: side.z - z });
        used.add(link); doors.push({ link, ...side });
      }
    }
    const loops = usable.filter(link => !used.has(link) && places.has(link[0].room)).map(link => {
      const [a, b] = link.map(end => sideOf(places.get(end.room), doorOf(end)));
      const gap = Math.hypot(a.x - b.x, a.z - b.z), twist = Math.abs(wrap(a.heading + Math.PI - b.heading));
      return { link, a, b, gap, twist, closes: gap <= GAP && twist <= TWIST };
    });
    for (const id of places.keys()) seen.add(id);
    groups.push({ places, doors, loops, overlaps: findOverlaps(places, plans) });
  }
  return { groups, alone: [...plans.keys()].filter(id => !seen.has(id)), unused };
}

/** The grid cells a placed room's floor covers (those whose middle lies on it), as "i,k". */
function cellsOf(place, { positions, indices }) {
  const cells = new Set();
  for (let t = 0; t < indices.length; t += 3) {
    const [a, b, c] = [0, 1, 2].map(k => toBuilding(place, [positions[indices[t + k] * 2], positions[indices[t + k] * 2 + 1]]));
    const span = axis => [Math.ceil(Math.min(a[axis], b[axis], c[axis]) / CELL - 0.5), Math.floor(Math.max(a[axis], b[axis], c[axis]) / CELL - 0.5)];
    const [i0, i1] = span(0), [k0, k1] = span(1);
    const side = (p, q, x, z) => (q[0] - p[0]) * (z - p[1]) - (q[1] - p[1]) * (x - p[0]);
    for (let i = i0; i <= i1; i++) for (let k = k0; k <= k1; k++) {
      const x = (i + 0.5) * CELL, z = (k + 0.5) * CELL, signs = [side(a, b, x, z), side(b, c, x, z), side(c, a, x, z)];
      if (signs.every(v => v >= 0) || signs.every(v => v <= 0)) cells.add(`${i},${k}`);
    }
  }
  return cells;
}

function findOverlaps(places, plans) {
  const rooms = [...places].map(([id, place]) => ({ id, cells: cellsOf(place, plans.get(id).floor) })), found = [];
  for (let i = 0; i < rooms.length; i++) for (let j = i + 1; j < rooms.length; j++) {
    const shared = [...rooms[i].cells].filter(cell => rooms[j].cells.has(cell)), area = shared.length * CELL * CELL;
    if (area >= OVERLAP) found.push({ rooms: [rooms[i].id, rooms[j].id], area, cells: shared.map(cell => cell.split(',').map(n => n * CELL)) });
  }
  return found;
}

// ---- drawing -----------------------------------------------------------------------------------------

/** SVG path data (Path2D reads it too): a room's floor and its outline in its own frame, and overlap squares. */
export const floorPath = ({ positions, indices }) => {
  let d = '';
  for (let t = 0; t < indices.length; t += 3) d += [0, 1, 2].map(k => `${k ? 'L' : 'M'}${positions[indices[t + k] * 2]} ${positions[indices[t + k] * 2 + 1]}`).join('') + 'Z';
  return d;
};
export const outlinePath = ({ edges }) => edges.map(([ax, az, bx, bz]) => `M${ax} ${az}L${bx} ${bz}`).join('');
export const cellsPath = cells => cells.map(([x, z]) => `M${round(x)} ${round(z)}h${CELL}v${CELL}h${-CELL}Z`).join('');
/** The place as the six numbers of an SVG or canvas matrix. */
export const matrixOf = ({ turn, x, z }) => [Math.cos(turn), -Math.sin(turn), Math.sin(turn), Math.cos(turn), x, z];

/** Extent of placed rooms. */
export function extentOf(places, plans) {
  const box = { minX: Infinity, maxX: -Infinity, minZ: Infinity, maxZ: -Infinity };
  for (const [id, place] of places) {
    const { floor: { positions }, doors } = plans.get(id);
    const points = Object.values(doors).map(door => door.at);
    for (let i = 0; i < positions.length; i += 2) points.push([positions[i], positions[i + 1]]);
    for (const point of points) {
      const [x, z] = toBuilding(place, point);
      box.minX = Math.min(box.minX, x); box.maxX = Math.max(box.maxX, x); box.minZ = Math.min(box.minZ, z); box.maxZ = Math.max(box.maxZ, z);
    }
  }
  return box;
}

/** The middle of a room's floor, for its name. Own frame. */
export function middleOf({ positions, indices }) {
  let x = 0, z = 0, total = 0;
  for (let t = 0; t < indices.length; t += 3) {
    const [a, b, c] = [0, 1, 2].map(k => [positions[indices[t + k] * 2], positions[indices[t + k] * 2 + 1]]);
    const area = Math.abs((b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])) / 2, m = [(a[0] + b[0] + c[0]) / 3, (a[1] + b[1] + c[1]) / 3];
    x += m[0] * area; z += m[1] * area; total += area;
  }
  return [x / total, z / total];
}

/** What is wrong with a group, in words. `nameOf(end)` gives "Room · Door". */
export function problemsOf(group, titleOf, nameOf) {
  return [
    ...group.overlaps.map(({ rooms: [a, b], area }) => `${titleOf(a)} and ${titleOf(b)} overlap by about ${area < 10 ? area.toFixed(1) : Math.round(area)} m². A link between them, or a door’s position, is probably wrong.`),
    ...group.loops.filter(loop => !loop.closes).map(({ link: [a, b], gap, twist }) =>
      `A loop of doors does not close: ${nameOf(a)} and ${nameOf(b)} should be one door, but the other links put them ${gap.toFixed(1)} m apart${twist > TWIST ? ` and turned by ${Math.round(twist * 180 / Math.PI)}°` : ''}.`),
  ];
}
