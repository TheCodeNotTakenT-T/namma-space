import { test } from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { buildNavigation } from '../src/navigation.js';
import { layOut, measureRoom, problemsOf, relative, toBuilding, validatePlan, extentOf, PLAN_TYPE, PLAN_VERSION } from '../src/floor-plan.js';

/** A w x d metre room as its own scan sees it: turned by `turn` and moved. Doors: name => [x, z, facing in degrees] in the unturned room. */
function room(w, d, doors, { turn = 0, x = 0, z = 0 } = {}) {
  const t = turn * Math.PI / 180, put = p => toBuilding({ turn: t, x, z }, p), quarter = Math.PI / 2;
  const corners = [[0, 0], [w, 0], [w, d], [0, d]].map(put);
  return validatePlan({
    type: PLAN_TYPE, version: PLAN_VERSION, key: 'test', walls: ((t % quarter) + quarter) % quarter,
    floor: { positions: corners.flat(), indices: [0, 1, 2, 0, 2, 3], edges: corners.map((c, i) => [...c, ...corners[(i + 1) % 4]]) },
    paths: {},
    doors: Object.fromEntries(Object.entries(doors).map(([id, [dx, dz, facing]]) => [id, { at: put([dx, dz]), facing: [Math.sin(facing * Math.PI / 180 + t), Math.cos(facing * Math.PI / 180 + t)] }])),
  });
}
// Facing, as degrees: 0 down the page (+z), 90 right, 180 up, 270 left. A door in the left wall faces 90, into the room.
const link = (a, b) => [a, b].map(end => { const [r, door] = end.split('/'); return { room: r, door }; });
const near = (a, b, within = 1e-6) => assert.ok(a.every((v, i) => Math.abs(v - b[i]) < within), `${a} is not ${b}`);
const centre = (group, plans, id) => { const { positions: p } = plans.get(id).floor; return toBuilding(group.places.get(id), [0, 1].map(k => (p[k] + p[2 + k] + p[4 + k] + p[6 + k]) / 4)); };

test('two rooms meet at their door, each on its own side, however each was scanned', () => {
  for (const [first, second] of [[0, 0], [37, -120], [200, 85]]) {
    const plans = new Map([
      ['hall', room(6, 4, { east: [6, 2, 270] }, { turn: first, x: 3, z: -8 })],
      ['lab', room(5, 3, { north: [1, 0, 0] }, { turn: second, x: -20, z: 4 })]]);
    const { groups: [group], alone } = layOut([link('hall/east', 'lab/north')], plans);
    assert.deepEqual(alone, []);
    const [a, b] = [['hall', 'east'], ['lab', 'north']].map(([id, door]) => toBuilding(group.places.get(id), plans.get(id).doors[door].at));
    near(a, b);
    const way = (id, door) => { const [x, z] = plans.get(id).doors[door].facing, p = toBuilding({ ...group.places.get(id), x: 0, z: 0 }, [x, z]); return p; };
    near(way('hall', 'east'), way('lab', 'north').map(v => -v));
    assert.equal(group.overlaps.length, 0);
    assert.equal(group.doors.length, 1);
    // Walls of the first room are square to the page.
    const [p, q] = [0, 1].map(i => toBuilding(group.places.get('hall'), plans.get('hall').floor.positions.slice(i * 2, i * 2 + 2)));
    assert.ok(Math.min(Math.abs(p[0] - q[0]), Math.abs(p[1] - q[1])) < 1e-6);
  }
});

/** Four 4 x 4 m rooms around a point, a door in each shared wall. */
const square = () => new Map([
  ['a', room(4, 4, { right: [4, 2, 270], down: [2, 4, 180] })], ['b', room(4, 4, { left: [0, 2, 90], down: [2, 4, 180] }, { turn: 70, x: 9 })],
  ['c', room(4, 4, { up: [2, 0, 0], left: [0, 2, 90] }, { turn: -35 })], ['d', room(4, 4, { up: [2, 0, 0], right: [4, 2, 270] }, { turn: 160, z: 5 })]]);
const round = [link('a/right', 'b/left'), link('b/down', 'c/up'), link('c/left', 'd/right'), link('d/up', 'a/down')];

test('further rooms are placed one after another, and a loop that fits closes', () => {
  const plans = square(), { groups: [group] } = layOut(round, plans);
  const a = centre(group, plans, 'a');
  near(centre(group, plans, 'b').map((v, i) => v - a[i]), [4, 0]);
  near(centre(group, plans, 'c').map((v, i) => v - a[i]), [4, 4]);
  near(centre(group, plans, 'd').map((v, i) => v - a[i]), [0, 4]);
  assert.equal(group.doors.length, 3);
  assert.equal(group.loops.length, 1);
  assert.ok(group.loops[0].closes && group.loops[0].gap < 1e-6);
  assert.deepEqual(problemsOf(group, id => id, end => end.door), []);
  // Starting elsewhere gives the same building, turned or not.
  const other = layOut(round, plans, 'c').groups[0];
  assert.equal(other.places.keys().next().value, 'c');
  const apart = (g, p, q) => Math.hypot(...centre(g, plans, p).map((v, i) => v - centre(g, plans, q)[i]));
  for (const [p, q] of [['a', 'c'], ['b', 'd'], ['a', 'd']]) assert.ok(Math.abs(apart(group, p, q) - apart(other, p, q)) < 1e-6);
});

test('a loop that does not close is reported with how far it is off', () => {
  const plans = square();
  plans.set('d', room(4, 4, { up: [2, 0, 0], right: [4, 0.6, 270] }));                       // one door 1.4 m along its wall
  const { groups: [shifted] } = layOut(round, plans);
  const open = shifted.loops.filter(loop => !loop.closes);
  assert.equal(open.length, 1);
  assert.ok(Math.abs(open[0].gap - 1.4) < 0.05, `${open[0].gap}`);
  assert.match(problemsOf(shifted, id => id, end => `${end.room} ${end.door}`)[0], /loop of doors does not close.*1\.4 m apart/);
});

test('rooms that end up on top of each other are reported, with where', () => {
  const plans = new Map([['a', room(6, 4, { one: [1, 0, 0], two: [3, 0, 0] })], ['b', room(5, 5, { door: [2.5, 5, 180] })], ['c', room(5, 5, { door: [2.5, 5, 180] })]]);
  const { groups: [group] } = layOut([link('a/one', 'b/door'), link('a/two', 'c/door')], plans);
  assert.equal(group.overlaps.length, 1);
  const [{ rooms, area, cells }] = group.overlaps;
  assert.deepEqual(rooms, ['b', 'c']);
  assert.ok(Math.abs(area - 15) < 1.5, `${area}`);
  assert.ok(Math.abs(cells.length * 0.04 - area) < 1e-9);
  assert.match(problemsOf(group, id => id.toUpperCase(), () => '')[0], /^B and C overlap by about 1\d m²/);
});

test('rooms without a link, and links without a door, are set apart instead of placed', () => {
  const plans = new Map([...square(), ['lone', room(3, 3, { door: [0, 1, 90] })], ['x', room(3, 3, { door: [0, 1, 90] })], ['y', room(3, 3, { door: [0, 1, 90] })]]);
  const gone = [link('lone/removed', 'a/down'), link('a/right', 'missing/door')];
  const { groups, alone, unused } = layOut([round[0], link('x/door', 'y/door'), ...gone], plans);
  assert.deepEqual(groups.map(group => [...group.places.keys()]), [['a', 'b'], ['x', 'y']]);
  assert.deepEqual(alone, ['c', 'd', 'lone']);
  assert.deepEqual(unused, gone);
  assert.deepEqual(layOut([], plans).groups, []);
});

test('the building seen from a room: its own floor stays where it is', () => {
  const plans = square(), { groups: [{ places }] } = layOut(round, plans);
  const [b, c] = [places.get('b'), places.get('c')], point = [1.2, 3.4];
  near(toBuilding(b, toBuilding(relative(b, c), point)), toBuilding(c, point));
  near(toBuilding(relative(b, b), point), point);
  const box = extentOf(places, plans);
  assert.ok(Math.abs(box.maxX - box.minX - 8) < 1e-6 && Math.abs(box.maxZ - box.minZ - 8) < 1e-6);
});

test('a scanned room is measured: walls, reachable floor and the way its doors face', async () => {
  const root = new THREE.Group(), turn = 0.5;
  for (const [x0, x1, y0, y1, z0, z1] of [[0, 8, -0.1, 0, 0, 6], [-0.1, 0, 0, 2.6, 0, 6], [8, 8.1, 0, 2.6, 0, 6], [0, 8, 0, 2.6, -0.1, 0], [0, 8, 0, 2.6, 6, 6.1], [2.5, 5.5, 0, 0.8, 2, 4.5]]) {
    const mesh = new THREE.Mesh(new THREE.BoxGeometry(x1 - x0, y1 - y0, z1 - z0)); mesh.position.set((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2); root.add(mesh);
  }
  root.rotation.y = turn; root.updateMatrixWorld(true);
  const corners = [], p = new THREE.Vector3();
  root.traverse(o => { if (o.isMesh) for (let i = 0; i < o.geometry.index.count; i++) corners.push(...p.fromBufferAttribute(o.geometry.attributes.position, o.geometry.index.getX(i)).applyMatrix4(o.matrixWorld)); });
  const at = (x, y, z) => new THREE.Vector3(x, y, z).applyMatrix4(root.matrixWorld);
  const plan = measureRoom({ navigation: await buildNavigation(root, { fillHoles: false }), corners, toNav: new THREE.Matrix4().elements, entrance: at(1, 0, 1), key: 'k',
    doors: [{ id: 'corner', point: at(0.6, 1.2, 0) }, { id: 'side', point: at(8, 1.2, 3) }, { id: 'nowhere', point: at(50, 1, 50) }],
    places: [{ id: 'corner', point: at(0.6, 1.2, 0) }, { id: 'side', point: at(8, 1.2, 3) }, { id: 'board', point: at(4, 1.5, 6) }, { id: 'moon', point: at(0, 1, 90) }] });
  const degrees = ([x, z], heading) => Math.abs(((Math.atan2(x, z) - heading) * 180 / Math.PI + 540) % 360 - 180);
  assert.ok(Math.abs(plan.walls - turn) < 0.01);
  assert.deepEqual(Object.keys(plan.doors), ['corner', 'side']);
  assert.ok(degrees(plan.doors.corner.facing, turn) < 1, 'a door in a corner faces straight out of its own wall');
  assert.ok(degrees(plan.doors.side.facing, turn - Math.PI / 2) < 1);
  // Paths from every door to every place that can be reached, around the table.
  assert.deepEqual(Object.keys(plan.paths), ['corner', 'side']);
  assert.deepEqual(Object.keys(plan.paths.corner), ['side', 'board']);
  const length = path => path.reduce((sum, p, i) => (i ? sum + Math.hypot(p[0] - path[i - 1][0], p[1] - path[i - 1][1]) : 0), 0);
  assert.ok(length(plan.paths.corner.board) > 6.3 && length(plan.paths.corner.board) < 8, `${length(plan.paths.corner.board)}`);
  const { positions, indices } = plan.floor;
  let area = 0;
  for (let t = 0; t < indices.length; t += 3) { const [a, b, c] = [0, 1, 2].map(k => indices[t + k] * 2); area += Math.abs((positions[b] - positions[a]) * (positions[c + 1] - positions[a + 1]) - (positions[c] - positions[a]) * (positions[b + 1] - positions[a + 1])) / 2; }
  assert.ok(area > 33 && area < 41, `the floor without the table top: ${area}`);
  assert.throws(() => validatePlan({ ...plan, version: 99 }), /Unsupported/);
  assert.throws(() => validatePlan({ ...plan, floor: { ...plan.floor, indices: [0, 1, 9999] } }), /Invalid floor/);
});
