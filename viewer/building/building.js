/**
 * Building page: link the doors of finished rooms. Pick a door, then the door of another room it leads to; every
 * change is saved at once (data/building.json). Rooms and their doors are only read, from the scene library. Above them the
 * floor plan shows where the links put the rooms.
 */
import { validateBuilding, linkDoors, unlinkDoor, leadsTo, doorsOf, sameDoor } from '../src/building.js';
import { validateVenue } from '../src/venue.js';
import { loadPlans } from '../aholo/building/plans.js';
import { librarySource } from '../aholo/building/source.js';
import { drawPlan } from './plan-view.js';
import { h } from '../aholo/wayfinding/dom.js';

const list = document.getElementById('rooms'), status = document.getElementById('status');
let rooms = [];        // [{id, title, doors: [{id, name}], problem}]
let building = null;
let picked = null;     // the first door of a new link: {room, door}
let busy = false;
let measured = new Map(), measuring = 0;   // room id => {title, plan} or {title, problem}; counts loads so an older one is ignored

const say = (text, error = false) => { status.textContent = text; status.classList.toggle('error', error); };
const roomOf = end => rooms.find(room => room.id === end.room);
const doorOf = end => roomOf(end)?.doors.find(door => door.id === end.door);
const nameOf = end => `${roomOf(end)?.title ?? `Missing room (${end.room})`} · ${doorOf(end)?.name ?? `missing door (${end.door})`}`;

async function get(url) {
  const response = await fetch(url);
  if (!response.ok) throw Error((await response.text()) || `${url} is unavailable.`);
  return response.json();
}

async function loadRoom({ id, title }) {
  try {
    const response = await fetch(`/__scenes/${encodeURIComponent(id)}/venue.json`);
    if (response.status === 404) return { id, title, doors: [] };   // no places tagged yet
    if (!response.ok) throw Error(await response.text());
    return { id, title, doors: doorsOf(validateVenue(await response.json())) };
  } catch (error) { return { id, title, doors: [], problem: `Its places could not be read: ${error.message}` }; }
}

function guide() {
  if (picked) say(`Where does ${nameOf(picked)} lead? Pick a door in another room.`);
  else if (!rooms.length) say('No rooms yet. Import a finished room first (viewer/README.md, step 1).');
  else say('Pick a door, then the door it leads to.');
}

/** Save first, show after: what the page shows is always what is remembered. */
async function change(edit, done) {
  if (busy) return;
  busy = true; render();
  try {
    // From the saved links, not this page's copy: another tab may have changed them.
    const next = edit(validateBuilding(await get('/__building')));
    const response = await fetch('/__building', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(next) });
    if (!response.ok) throw Error(await response.text());
    building = next; picked = null;
    say(done); showPlan();
  } catch (error) { say(`Not saved: ${error.message}`, true); }
  busy = false; render();
}

function pick(end) {
  if (picked && !sameDoor(picked, end)) {
    const from = picked;
    change(saved => linkDoors(saved, from, end), `Saved: ${nameOf(from)} and ${nameOf(end)} lead to each other.`);
    return;
  }
  picked = picked ? null : end;
  guide(); render();
}

function doorRow(end, name) {
  const other = leadsTo(building, end), label = name ?? nameOf(end);
  const broken = other && !doorOf(other), isPicked = Boolean(picked && sameDoor(picked, end));
  const unavailable = busy || Boolean(other) || Boolean(picked && !isPicked && picked.room === end.room);
  return h('li', {},
    h('button', { type: 'button', class: `door${other ? ' linked' : ''}${broken ? ' broken' : ''}`, disabled: unavailable,
      'data-key': `${end.room}/${end.door}`, 'aria-pressed': other ? false : String(isPicked), onclick: () => pick(end) },
      h('strong', {}, label), h('span', {}, other ? `leads to ${nameOf(other)}` : 'not linked')),
    other && h('button', { type: 'button', disabled: busy, 'aria-label': `Unlink ${nameOf(end)}`,
      onclick: () => change(saved => unlinkDoor(saved, end), `Unlinked ${nameOf(end)}.`) }, 'Unlink'));
}

const showPlan = () => drawPlan(document.getElementById('plan'), { links: building.links, known: measured, waiting: measured.size < rooms.length, nameOf, doorName: end => doorOf(end)?.name ?? end.door });

/** Measure rooms that are new or have changed (the others were saved), showing the plan as they come in. */
async function measure() {
  const turn = ++measuring, ids = rooms.map(room => room.id);
  measured = new Map([...measured].filter(([id]) => ids.includes(id)));
  showPlan();
  await loadPlans(librarySource, ids, (id, room) => { if (turn === measuring) { measured.set(id, room); showPlan(); } });
}
let resized = 0;
window.addEventListener('resize', () => { clearTimeout(resized); resized = setTimeout(() => { if (building) showPlan(); }, 150); });

function render() {
  const focused = document.activeElement?.dataset.key;
  const cards = rooms.map(room => h('section', { class: 'room' },
    h('div', { class: 'room-head' }, h('h2', {}, room.title),
      h('a', { href: `/aholo/?scene=${encodeURIComponent(room.id)}&building=1`, target: '_blank', rel: 'noopener' }, 'Walk from here')),
    room.doors.length ? h('ul', {}, room.doors.map(door => doorRow({ room: room.id, door: door.id }, door.name)))
      : h('p', {}, room.problem ?? 'No doors tagged. Choose Walk from here, then Tag places, add each door with the kind “Entrances & exits” (or Import the room’s venue.json) and save.')));
  // Links whose both doors are gone would otherwise be remembered without showing anywhere.
  const lost = building.links.filter(link => !link.some(doorOf));
  if (lost.length) cards.push(h('section', { class: 'room' }, h('div', { class: 'room-head' }, h('h2', {}, 'Links to missing doors')),
    h('ul', {}, lost.map(([end]) => doorRow(end)))));
  list.replaceChildren(...cards);
  if (focused) [...list.querySelectorAll('[data-key]')].find(button => button.dataset.key === focused)?.focus({ preventScroll: true });
}

async function load() {
  if (busy) return;
  busy = true;
  try {
    const [scenes, saved] = await Promise.all([get('/__scenes'), get('/__building')]);
    rooms = await Promise.all(scenes.map(loadRoom));
    building = validateBuilding(saved);
    if (picked && (!doorOf(picked) || leadsTo(building, picked))) picked = null;
    guide();
  } catch (error) { say(error.message, true); }
  busy = false;
  if (building) { render(); measure(); }
}

load();
// Back from tagging doors in another tab: show them.
document.addEventListener('visibilitychange', () => { if (!document.hidden) load(); });
