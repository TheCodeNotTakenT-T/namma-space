/**
 * Doorways: a tagged door is only a point on a wall. From that wall and the walkable floor around it this works out which
 * way the door faces (`doorFacing`; the floor plan and the walk both use it), where you stand in it and look on arrival,
 * and when a step goes through it.
 *
 * Everything is in the walking frame: metres, {x, y, z}, +y up.
 */

const SEARCH = 3.5;          // metres around the door in which floor to stand on is looked for (as Navigation.target)
const CELL = 0.2;            // metres between the floor samples
const ROOM = 5;              // metres around the doorway whose floor says where the room is
const AT_DOOR = 1.5;         // metres around the door whose wall surfaces say which wall it is in
const SNAP = 20 * Math.PI / 180; // a door's wall this close to the direction of the room's walls runs along them
const LEAN = 25 * Math.PI / 180; // a door in a corner: you look this far towards the middle of the floor
const FAN = 75;              // degrees either side of "into the room" that you may face on arrival
const VIEW = 3;              // metres of clear view that are enough to face straight into the room
const INSIDE = 0.6;          // metres from the door at which you arrive at the least: closer by, its own splats blur the view
const OPEN = 1.2;            // metres of straight walking into the room that are worth arriving a little farther in for
const REACH = 0.75;          // metres around the doorway within which a step towards the door goes through it
const TOWARDS = 0.5;         // cosine: the step points within 60 degrees of straight out through the door
const PAUSE = 0.25;          // seconds without a step that end the movement which took you through

const unit = (x, z) => { const n = Math.hypot(x, z); return n > 1e-6 ? { x: x / n, z: z / n } : null; };
const turned = (d, angle) => ({ x: d.x * Math.cos(angle) + d.z * Math.sin(angle), z: d.z * Math.cos(angle) - d.x * Math.sin(angle) });

/** Walkable floor on a grid around a point, from `below` metres under it to `above` over it. */
function floorAround(navigation, centre, radius, below, above) {
  const found = [], n = Math.floor(radius / CELL), halfExtents = { x: CELL / 2, y: (above + below) / 2, z: CELL / 2 };
  for (let i = -n; i <= n; i++) for (let k = -n; k <= n; k++) {
    if (Math.hypot(i, k) > n) continue;
    const x = centre.x + i * CELL, z = centre.z + k * CELL;
    const hit = navigation.floorNear({ x, y: centre.y + (above - below) / 2, z }, halfExtents);
    if (hit) found.push({ i, k, point: hit.point, polyRef: hit.polyRef });
  }
  return found;
}

/**
 * The upright surfaces of a room and the direction its walls run in.
 * @param corners  triangles of the collision mesh: 9 numbers each, in reconstruction coordinates (TriangleBVH.corners)
 * @param toNav    elements of the matrix into the walking frame
 * @returns {{angle: number, surfaces: Array<{x, z, angle, area}>}} `angle`: 0..90 degrees in radians; the walls face it and
 *   its quarter turns. Surfaces face `angle` or the opposite way (meshes do not say which side is the room).
 */
export function measureWalls(corners, toNav) {
  const surfaces = [], m = toNav, bins = new Float64Array(90), quarter = Math.PI / 2;
  const p = [0, 0, 0, 0, 0, 0, 0, 0, 0];
  for (let t = 0; t < corners.length; t += 9) {
    for (let c = 0; c < 9; c += 3) {
      const x = corners[t + c], y = corners[t + c + 1], z = corners[t + c + 2];
      for (let r = 0; r < 3; r++) p[c + r] = m[r] * x + m[4 + r] * y + m[8 + r] * z + m[12 + r];
    }
    const ux = p[3] - p[0], uy = p[4] - p[1], uz = p[5] - p[2], vx = p[6] - p[0], vy = p[7] - p[1], vz = p[8] - p[2];
    const nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx, length = Math.hypot(nx, ny, nz);
    if (!length || Math.abs(ny) > 0.35 * length || (p[1] + p[4] + p[7]) / 3 < 0.4) continue;   // floors, tables, low clutter
    const angle = ((Math.atan2(nx, nz) % Math.PI) + Math.PI) % Math.PI;
    surfaces.push({ x: (p[0] + p[3] + p[6]) / 3, z: (p[2] + p[5] + p[8]) / 3, angle, area: length / 2 });
    bins[Math.min(89, Math.floor((angle % quarter) * 180 / Math.PI))] += length / 2;
  }
  // The strongest direction, then the mean of the surfaces within 12 degrees of it.
  let peak = 0, most = -1;
  for (let i = 0; i < 90; i++) {
    let sum = 0;
    for (let d = -3; d <= 3; d++) sum += bins[(i + d + 90) % 90];
    if (sum > most) { most = sum; peak = (i + 0.5) * Math.PI / 180; }
  }
  let offset = 0, weight = 0;
  for (const surface of surfaces) {
    const d = wrap(surface.angle - peak, quarter);
    if (Math.abs(d) < 0.21) { offset += d * surface.area; weight += surface.area; }
  }
  return { angle: ((peak + (weight ? offset / weight : 0)) % quarter + quarter) % quarter, surfaces };
}

/** An angle as the smallest one that differs by whole periods. */
export const wrap = (angle, period = 2 * Math.PI) => angle - period * Math.round(angle / period);

/**
 * Which way a door faces: the unit {x, z} straight out of its wall into the room.
 * The wall surfaces around the door say which wall it is in; scanned surfaces are noisy, so that wall is taken to run like
 * the room's walls when it nearly does. The walkable floor says which side of it is the room.
 * @param walls  from measureWalls
 */
export function doorFacing(navigation, door, entrance, walls) {
  const spot = spotsAt(navigation, door, entrance)?.chosen.point;
  if (!spot) return null;
  const floor = floorFrom(navigation, spot) ?? unit(spot.x - door.x, spot.z - door.z) ?? { x: 0, z: 1 };
  if (!walls.surfaces.length) return floor;
  // Doubled angles average directions that count both ways round.
  let c = 0, s = 0, area = 0;
  for (const surface of walls.surfaces) {
    if (Math.hypot(surface.x - door.x, surface.z - door.z) > AT_DOOR) continue;
    c += surface.area * Math.cos(2 * surface.angle); s += surface.area * Math.sin(2 * surface.angle); area += surface.area;
  }
  const clear = area > 0.3 && Math.hypot(c, s) > 0.3 * area;
  let angle = clear ? Math.atan2(s, c) / 2 : Math.atan2(floor.x, floor.z);
  const off = wrap(angle - walls.angle, Math.PI / 2);
  if (!clear || Math.abs(off) < SNAP) angle -= off;
  const facing = { x: Math.sin(angle), z: Math.cos(angle) };
  return facing.x * floor.x + facing.z * floor.z < 0 ? { x: -facing.x, z: -facing.z } : facing;
}

/** Where most of the floor around a spot lies, as a direction. */
function floorFrom(navigation, spot) {
  let sumX = 0, sumZ = 0;
  for (const { point } of floorAround(navigation, { x: spot.x, y: spot.y, z: spot.z }, ROOM, 1.5, 1.5)) {
    const d = Math.hypot(point.x - spot.x, point.z - spot.z);
    if (d > CELL) { sumX += (point.x - spot.x) / d; sumZ += (point.z - spot.z) / d; }
  }
  return unit(sumX, sumZ);
}

/** The floor you stand on in a door. */
export const doorSpot = (navigation, door, entrance) => spotsAt(navigation, door, entrance)?.chosen.point ?? null;

/** The walkable spots around a door, best first, and the one to stand on: the nearest that can be reached. */
function spotsAt(navigation, door, entrance) {
  const floor = floorAround(navigation, door, SEARCH, 3, 0.2);
  const taken = new Set(floor.map(cell => `${cell.i},${cell.k}`));
  const spots = floor.map(cell => {
    let cramped = 0;
    for (let i = -1; i <= 1; i++) for (let k = -1; k <= 1; k++) if (!taken.has(`${cell.i + i},${cell.k + k}`)) cramped++;
    return { ...cell, cost: Math.hypot(cell.point.x - door.x, cell.point.z - door.z) + cramped * 0.08 };
  }).sort((a, b) => a.cost - b.cost);
  // Table tops and the floor behind the wall cannot be reached; heights say nothing (a scanned floor may slope).
  const chosen = spots.find(cell => navigation.route(entrance, cell.point));
  return chosen ? { spots, chosen } : null;
}

/**
 * @param navigation  the room's Navigation
 * @param door        the tagged point {x, y, z}
 * @param entrance    a point on the room's walkable floor: floor that cannot be reached from it is not used
 * @param view        (point, direction) => metres of clear view at eye height from a spot on the floor
 * @param inward      the way the door faces, from doorFacing
 * @returns {{spot, outward, stand, polyRef, facing} | null} `spot`: the floor at the door; `stand` and `polyRef`:
 *   where you come out, a step inside. null when no walkable floor lies by the door
 */
export function findDoorway(navigation, door, entrance, view, inward) {
  const found = spotsAt(navigation, door, entrance);
  if (!found) return null;
  const { spots, chosen } = found, spot = chosen.point, away = unit(spot.x - door.x, spot.z - door.z);
  // Out through the door: away from the room and, when the door is a step away from the floor, towards it.
  const gap = Math.hypot(spot.x - door.x, spot.z - door.z);
  const outward = (gap > 0.3 && unit(-inward.x - away.x, -inward.z - away.z)) || { x: -inward.x, z: -inward.z };

  // Come out close to the door, but where a step into the room is possible: scanned floors have bumps that stop you.
  const roomy = spots.map(cell => {
    const x = cell.point.x - door.x, z = cell.point.z - door.z, away = Math.hypot(x, z);
    if (away < INSIDE || away > gap + OPEN || x * inward.x + z * inward.z < away / 2) return null;
    return { ...cell, score: straight(navigation, cell, inward) - away * 0.7 };
  }).filter(Boolean).sort((a, b) => b.score - a.score);
  const stand = roomy.find(cell => navigation.route(spot, cell.point)) ?? chosen;

  // Face the room, turned a little when a wall or a cupboard fills part of the view.
  const floor = floorFrom(navigation, spot) ?? inward;
  const lean = wrap(Math.atan2(floor.x, floor.z) - Math.atan2(inward.x, inward.z));
  const into = turned(inward, Math.max(-LEAN, Math.min(LEAN, lean)));
  let facing = into, best = -Infinity;
  for (let degrees = -FAN; degrees <= FAN; degrees += 7.5) {
    const heading = turned(into, degrees * Math.PI / 180);
    let clear = 0;
    for (let side = -3; side <= 3; side++) clear += Math.min(VIEW, view(stand.point, turned(heading, side * 10 * Math.PI / 180))) / VIEW / 7;
    const score = clear - Math.abs(degrees) / 180;
    if (score > best) { best = score; facing = heading; }
  }
  return { spot, outward, stand: stand.point, polyRef: stand.polyRef, facing };
}

/** How far you get from a spot by walking straight along a heading (up to OPEN metres). */
function straight(navigation, { point, polyRef }, heading) {
  const end = navigation.move({ point: point.clone(), polyRef }, point.clone().set(heading.x * OPEN, 0, heading.z * OPEN));
  return (end.point.x - point.x) * heading.x + (end.point.z - point.z) * heading.z;
}

const towards = ({ outward }, step) => {
  const direction = unit(step.x, step.z);
  return Boolean(direction) && direction.x * outward.x + direction.z * outward.z > TOWARDS;
};

/** Does a step `{x, z}` (what the walker tries to do, even when the wall stops it) from `point` go through the door? */
export function goesThrough(doorway, point, step) {
  const { spot } = doorway;
  return Math.hypot(point.x - spot.x, point.z - spot.z) < REACH && Math.abs(point.y - spot.y) < 1 && towards(doorway, step);
}

/**
 * Keeps you from bouncing: you come out standing in a door, and when you backed through it the key still held would
 * take you straight out again. The door opens once that movement ends: a step that is not towards it, or a short pause.
 */
export function createLatch(doorway) {
  let last = null;
  return {
    /** Report a step at `time` (seconds). Returns true when the door can be used. */
    step(step, time) {
      const rested = last !== null && time - last > PAUSE;
      last = time;
      return rested || !towards(doorway, step);
    },
  };
}
