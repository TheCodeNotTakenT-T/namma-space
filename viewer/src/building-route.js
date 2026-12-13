/**
 * Routes through a building: which doors to take from where you stand to a place in another room.
 *
 * Only the room you are in is loaded, so the paths in the other rooms come from their saved plans (src/floor-plan.js): from
 * every door to every other place of the room. Within a room the route bends around furniture as usual; between rooms the
 * shortest way is found over the doors (Dijkstra).
 */
import { leadsTo } from './building.js';

const THROUGH = 1;            // metres: stepping through a door

export const lengthOf = points => points.reduce((sum, [x, z], i) => (i ? sum + Math.hypot(x - points[i - 1][0], z - points[i - 1][1]) : 0), 0);
const key = (room, door) => `${room}/${door}`;
const pathIn = (plans, room, door, to) => plans.get(room)?.paths[door]?.[to];

/**
 * The walking distance to every door of the building.
 * @param building  the links      @param plans Map of room id => plan      @param room the room you are in
 * @param starts    Map of its linked doors => metres from you (Infinity when out of reach)
 * @returns Map of "room/door" => {room, door, metres, entered, from}: you stand at that door in that room. `entered`: you came
 *   in through it. `from`: the step before
 */
export function explore(building, plans, room, starts) {
  const open = new Map(), done = new Map();
  const offer = step => {
    const id = key(step.room, step.door), known = open.get(id);
    if (Number.isFinite(step.metres) && !done.has(id) && (!known || step.metres < known.metres)) open.set(id, step);
  };
  for (const [door, metres] of starts) offer({ room, door, metres, entered: false, from: null });
  while (open.size) {
    let next = null;
    for (const step of open.values()) if (!next || step.metres < next.metres) next = step;
    const id = key(next.room, next.door);
    open.delete(id); done.set(id, next);
    const other = leadsTo(building, next);
    if (other && plans.get(other.room)?.doors[other.door] && plans.has(next.room)) offer({ ...other, metres: next.metres + THROUGH, entered: true, from: next });
    if (!next.entered) continue;
    for (const door of Object.keys(plans.get(next.room).doors)) {
      const path = door !== next.door && pathIn(plans, next.room, next.door, door);
      if (path) offer({ room: next.room, door, metres: next.metres + lengthOf(path), entered: false, from: next });
    }
  }
  return done;
}

/**
 * The shortest way to a place in another room.
 * @param reach  from explore      @param goal {room, place}; place null: the room itself, wherever you come in
 * @returns {{metres, doors, legs} | null} `doors`: {room, door, to: {room, door}} to go through, in order; `legs`: what follows the
 *   first door, {room, points: [[x, z]] in that room's own frame, door: the one it leads to or null at the goal}
 */
export function tripTo(reach, plans, goal) {
  let best = null;
  for (const step of reach.values()) {
    if (step.room !== goal.room || !step.entered) continue;
    const points = goal.place === null || goal.place === step.door ? [plans.get(step.room).doors[step.door].at] : pathIn(plans, step.room, step.door, goal.place);
    if (!points) continue;
    const metres = step.metres + lengthOf(points);
    if (!best || metres < best.metres) best = { metres, step, points };
  }
  if (!best) return null;
  const doors = [], legs = [{ room: goal.room, points: best.points, door: null }];
  for (let step = best.step; step; step = step.from) {
    if (step.entered) doors.unshift({ room: step.from.room, door: step.from.door, to: { room: step.room, door: step.door } });
    else if (step.from) legs.unshift({ room: step.room, points: pathIn(plans, step.room, step.from.door, step.door), door: step.door });
  }
  return { metres: best.metres, doors, legs };
}
