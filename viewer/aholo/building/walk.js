/**
 * Walking through linked doors. Only the room you are in is on screen; the room behind a linked door is made ready as
 * you come near that door and dropped again when you walk away from it, so at most two rooms are in memory.
 * A door without a link does nothing: it is part of the wall. The map shows all the rooms the links lead to.
 */
import { leadsTo, validateBuilding, doorsOf } from '../../src/building.js';
import { goesThrough, createLatch } from '../../src/doorway.js';
import { layOut, problemsOf } from '../../src/floor-plan.js';
import { loadPlans } from './plans.js';
import './walk.css';

const NEAR = 6;       // metres from a linked door at which the room behind it is made ready (5 s of walking)
const FAR = 8;        // and at which it is dropped
const CLOSER = 1;     // metres by which another door must be nearer before its room is made ready instead
const DARK = 300;     // milliseconds until the screen is dark (walk.css)
const PATIENCE = 500; // milliseconds in the dark before it says what it is waiting for

const pause = ms => new Promise(resolve => setTimeout(resolve, ms));

/**
 * @param source       where the rooms come from (source.js)
 * @param start        {id, title} of the room being walked
 * @param prepareRoom  (id) => Promise<room>: {id, scene: {title}, venue, solid, ...}
 * @param showRoom     (room, doorway) => Promise<room left behind, still prepared>
 * @param releaseRoom  (room) => void
 */
export function createBuildingWalk({ app, container, source, building, start, walk, wayfinding, toast, prepareRoom, showRoom, releaseRoom }) {
  building = validateBuilding(building);
  const add = (parent, className) => parent.appendChild(Object.assign(document.createElement('div'), { className }));
  const fade = add(app, 'bw-fade'), wait = add(fade, 'bw-wait'), name = add(app, 'bw-name');
  name.setAttribute('role', 'status');
  fade.addEventListener('pointerdown', event => event.preventDefault());     // a click in the dark must not take the focus

  let current = start.id;
  let next = null;        // the room behind the door nearby: {id, ready: Promise<room>, failed}
  let latch = null;       // keeps the movement that took you through a door from taking you back
  let crossing = false;
  const measured = new Map();   // room id => {title, plan, venue} or {title, problem}
  let floor = null;       // the laid out building: {group, plans}, null while measuring or when this room is not linked
  let known = { room: null, venue: null, navigation: null, doors: [] };

  /** The linked doors of this room: [{door, name, to, doorway}]. Worked out again when its places or its floor change. */
  function doors() {
    const venue = wayfinding.venue(), navigation = walk.navigation();
    if (current !== known.room || venue !== known.venue || navigation !== known.navigation) {
      known = { room: current, venue, navigation, doors: doorsOf(venue).flatMap(door => {
        const to = leadsTo(building, { room: current, door: door.id }), doorway = to && walk.doorway(door.position, { saved: savedDoor(current, door.id) });
        return doorway ? [{ door: door.id, name: door.name, to, doorway }] : [];
      }) };
    }
    return known.doors;
  }

  const savedDoor = (room, door) => measured.get(room)?.plan?.doors[door];

  /** The rooms that can be reached through linked doors. */
  function reachable() {
    const ids = new Set([current]);
    for (const id of ids) for (const link of building.links) if (link.some(end => end.room === id)) link.forEach(end => ids.add(end.room));
    return [...ids];
  }

  /** Lay the rooms out as they are measured, always from the same room, so the map does not turn when you reload elsewhere. */
  function layOutRooms() {
    const plans = new Map([...measured].filter(([, room]) => room.plan).map(([id, room]) => [id, room.plan]));
    const group = layOut(building.links, plans).groups.find(({ places }) => places.has(current));
    floor = group ? { group, plans } : null;
    showMap();
  }

  function showMap() {
    const titleOf = id => measured.get(id)?.title ?? id;
    const doorName = end => measured.get(end.room)?.venue?.pois.find(poi => poi.id === end.door)?.name ?? end.door;
    wayfinding.setBuilding(floor && { ...floor, links: building, titleOf, doorName, current, venueOf: id => measured.get(id)?.venue, exits: doors,
      through: door => { if (!crossing) cross(door); },
      hasAR: id => measured.get(id)?.hasAR,
      crossInAR: door => !crossing && cross(door),
      problems: [
      ...problemsOf(floor.group, titleOf, end => `${titleOf(end.room)} · ${doorName(end)}`),
      ...[...measured.values()].filter(room => room.problem).map(room => `${room.title} is not on the map: ${room.problem}`)] });
  }

  function drop() {
    const gone = next;
    next = null;
    gone?.ready.then(releaseRoom, () => {});
  }

  function makeReady(id) {
    if (next?.id === id && !next.failed) return next;
    drop();
    const entry = next = { id, ready: prepareRoom(id), failed: false };
    entry.ready.catch(() => { entry.failed = true; });                       // told at the door, if you go there
    return entry;
  }

  /** Make the room behind the nearest linked door ready, or drop it when you have walked away. */
  function lookAhead(point) {
    const away = door => Math.hypot(door.doorway.spot.x - point.x, door.doorway.spot.z - point.z);
    const distanceTo = id => Math.min(...doors().filter(door => door.to.room === id).map(away));
    const nearest = doors().reduce((best, door) => (!best || away(door) < away(best) ? door : best), null);
    if (next && distanceTo(next.id) > FAR) drop();
    if (nearest && away(nearest) < NEAR && (!next || (next.id !== nearest.to.room && away(nearest) < distanceTo(next.id) - CLOSER))) makeReady(nearest.to.room);
  }

  function announce(title) {
    name.textContent = title;
    name.classList.remove('on');
    void name.offsetWidth;                                                   // restarts the animation
    name.classList.add('on');
  }

  async function cross({ to, doorway: from }) {
    crossing = true;
    walk.hold(true);
    name.classList.remove('on');
    fade.classList.add('on');
    const waiting = setTimeout(() => { wait.textContent = 'Opening the next room…'; wait.classList.add('on'); }, DARK + PATIENCE);
    try {
      const [room] = await Promise.all([makeReady(to.room).ready, pause(DARK)]);
      const door = doorsOf(room.venue).find(candidate => candidate.id === to.door);
      const doorway = door && walk.doorway(door.position, { room: room.solid, saved: savedDoor(room.id, door.id) });
      if (!doorway) throw Error(door ? `no floor was found at ${door.name} of ${room.scene.title}.` : `its door in ${room.scene.title} is gone.`);
      const left = await showRoom(room, doorway);
      current = room.id;
      next = { id: left.id, ready: Promise.resolve(left), failed: false };   // you stand at its door, so it stays ready
      latch = createLatch(doorway);
      showMap();
      announce(room.scene.title);
      wayfinding.continueTrip();
      return true;
    } catch (error) {
      latch = createLatch(from);
      wayfinding.stopGuiding();                                              // or it would try the same door again
      toast(`This door does not open: ${error.message}`, 'error');
      return false;
    } finally {
      clearTimeout(waiting);
      wait.classList.remove('on'); fade.classList.remove('on');
      walk.hold(false);
      container.focus({ preventScroll: true });
      crossing = false;
    }
  }

  walk.on((type, step) => {
    if (crossing || !walk.ready() || (type !== 'move' && type !== 'walk-start')) return;
    const { point } = walk.player();
    lookAhead(point);
    if (!step || Math.hypot(step.x, step.z) < 1e-4) return;                  // looking around, and being guided, is not walking
    if (latch) { if (!latch.step(step, performance.now() / 1000)) return; latch = null; }
    const door = doors().find(({ doorway }) => goesThrough(doorway, point, step));
    if (door) cross(door);
  });
  // While the screen is dark, keys must not open the map or the search behind it.
  window.addEventListener('keydown', event => { if (crossing) { event.stopPropagation(); event.preventDefault(); } }, true);

  const rooms = reachable();
  if (rooms.length > 1) loadPlans(source, rooms, (id, room) => {
    measured.set(id, room);
    if (measured.size === rooms.length) layOutRooms();
  });
  if (walk.ready()) { lookAhead(walk.player().point); announce(start.title); }
  if (import.meta.env?.DEV) window.__building = { doors, floor: () => floor, state: () => ({ current, next: next?.id ?? null, crossing, latched: Boolean(latch) }) };
}
