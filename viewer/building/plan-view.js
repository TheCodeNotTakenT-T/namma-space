/** The floor plan drawn on the Building page, from src/floor-plan.js. One scale for everything, so rooms can be compared. */
import { layOut, problemsOf, floorPath, outlinePath, cellsPath, matrixOf, extentOf, middleOf, toBuilding } from '../src/floor-plan.js';
import { wrap } from '../src/doorway.js';
import { h } from '../aholo/wayfinding/dom.js';

const MARGIN = 1.6;          // metres around a plan, for names at its edge
const DOOR = 0.9;            // metres: how wide a door is drawn
const TALLEST = 560;         // pixels

function s(tag, attributes = {}, ...children) {
  const element = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [name, value] of Object.entries(attributes)) if (value !== undefined) element.setAttribute(name, value);
  element.append(...children.filter(Boolean));
  return element;
}

/**
 * @param places  Map of room id => place   @param group  from layOut, or null for a room on its own
 */
function drawGroup({ places, group, plans, titleOf, doorName, box, scale }) {
  const [width, height] = [box.maxX - box.minX + 2 * MARGIN, box.maxZ - box.minZ + 2 * MARGIN], px = 1 / scale;
  const text = (x, z, size, name, content) => s('text', { x, y: z, 'font-size': size * px, 'stroke-width': 4 * px, class: name }, content);
  const bar = ({ x, z, heading }, name) => {
    const [dx, dz] = [Math.cos(heading) * DOOR / 2, -Math.sin(heading) * DOOR / 2];
    return s('line', { x1: x - dx, y1: z - dz, x2: x + dx, y2: z + dz, class: name, 'stroke-width': 5 * px });
  };
  const svg = s('svg', { viewBox: `${box.minX - MARGIN} ${box.minZ - MARGIN} ${width} ${height}`, width: width * scale, height: height * scale, role: 'img',
    'aria-label': `Floor plan of ${[...places.keys()].map(titleOf).join(', ')}` });
  for (const [id, place] of places) {
    const { floor } = plans.get(id), transform = `matrix(${matrixOf(place).join(' ')})`;
    svg.append(s('g', { transform }, s('path', { d: floorPath(floor), class: 'floor', 'stroke-width': px }), s('path', { d: outlinePath(floor), class: 'outline', 'stroke-width': 1.2 * px })));
  }
  for (const { cells } of group?.overlaps ?? []) svg.append(s('path', { d: cellsPath(cells), class: 'overlap' }));
  // Doors: yellow where two rooms meet, red where a loop does not close, grey with an arrow into the room when not linked.
  const linked = new Set([...(group?.doors ?? []), ...(group?.loops ?? [])].flatMap(({ link }) => link.map(end => `${end.room}/${end.door}`)));
  for (const [id, place] of places) for (const [door, { at, facing }] of Object.entries(plans.get(id).doors)) {
    if (linked.has(`${id}/${door}`)) continue;
    const [x, z] = toBuilding(place, at), heading = Math.atan2(...facing) + place.turn, dx = Math.sin(heading), dz = Math.cos(heading);
    svg.append(bar({ x, z, heading }, 'door'), s('path', { class: 'door-way', 'stroke-width': 1.5 * px,
      d: `M${x} ${z}l${dx * 0.6} ${dz * 0.6}m${-dx * 0.2 - dz * 0.15} ${-dz * 0.2 + dx * 0.15}l${dx * 0.2 + dz * 0.15} ${dz * 0.2 - dx * 0.15}l${-dx * 0.2 + dz * 0.15} ${-dz * 0.2 - dx * 0.15}` }),
    text(x - dx * 0.5, z - dz * 0.5, 11, 'door-name', doorName({ room: id, door })));
  }
  for (const door of group?.doors ?? []) svg.append(bar(door, 'door linked'));
  for (const { a, b, closes } of group?.loops ?? []) {
    if (closes) { svg.append(bar(a, 'door linked')); continue; }
    svg.append(s('line', { x1: a.x, y1: a.z, x2: b.x, y2: b.z, class: 'open-loop', 'stroke-width': 2.5 * px, 'stroke-dasharray': `${7 * px} ${5 * px}` }), bar(a, 'door wrong'), bar(b, 'door wrong'));
  }
  for (const [id, place] of places) svg.append(text(...toBuilding(place, middleOf(plans.get(id).floor)), 17, 'room-name', titleOf(id)));
  return svg;
}

/**
 * Fill `root` with the plan of the building.
 * @param known  Map of room id => {title, plan} or {title, problem}   @param nameOf end => "Room · Door"  @param doorName end => "Door"
 */
export function drawPlan(root, { links, known, waiting, nameOf, doorName }) {
  const plans = new Map([...known].filter(([, room]) => room.plan).map(([id, room]) => [id, room.plan]));
  const titleOf = id => known.get(id)?.title ?? id;
  const { groups, alone } = layOut(links, plans);
  // A room on its own has no place relative to the others: it is drawn beside the plan, square to the page.
  const single = alone.map(id => ({ places: new Map([[id, { turn: -wrap(plans.get(id).walls, Math.PI / 2), x: 0, z: 0 }]]), group: null }));
  const figures = [...groups.map(group => ({ places: group.places, group })), ...single].map(figure => ({ ...figure, box: extentOf(figure.places, plans) }));
  const room = Math.max(280, root.clientWidth);
  const scale = Math.min(34, ...figures.map(({ box }) => Math.min(room / (box.maxX - box.minX + 2 * MARGIN), TALLEST / (box.maxZ - box.minZ + 2 * MARGIN))));
  const draw = figure => h('figure', {}, drawGroup({ ...figure, plans, titleOf, doorName, scale }));
  const joined = figures.filter(figure => figure.group), apart = figures.filter(figure => !figure.group);
  const problems = groups.flatMap(group => problemsOf(group, titleOf, nameOf));
  const unmeasured = [...known].filter(([, entry]) => entry.problem);
  root.replaceChildren(...[
    h('h2', {}, 'Floor plan'),
    waiting ? h('p', { class: 'quiet' }, 'Measuring the rooms…') : null,
    problems.length ? h('ul', { class: 'problems', role: 'alert' }, problems.map(problem => h('li', {}, problem))) : null,
    ...joined.flatMap((figure, i) => [i ? h('h3', {}, 'Linked to each other, but not to the rooms above') : null, draw(figure)]),
    !joined.length && !waiting && plans.size ? h('p', { class: 'quiet' }, 'No rooms are linked yet. Link two doors below and they are placed side by side.') : null,
    apart.length ? h('h3', {}, 'Not linked yet') : null,
    apart.length ? h('div', { class: 'apart' }, apart.map(draw)) : null,
    unmeasured.length ? h('ul', { class: 'quiet' }, unmeasured.map(([, { title, problem }]) => h('li', {}, `${title} is not on the plan: ${problem}`))) : null,
    figures.length ? h('p', { class: 'scale' }, h('span', { style: { width: `${5 * scale}px` } }), '5 m') : null].filter(Boolean));
}
