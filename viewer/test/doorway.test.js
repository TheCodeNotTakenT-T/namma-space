import { test } from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { buildNavigation, packNavigation, unpackNavigation } from '../src/navigation.js';
import { TriangleBVH } from '../src/bvh.js';
import { doorFacing, findDoorway, goesThrough, createLatch, measureWalls } from '../src/doorway.js';

const slab = (x0, x1, z0, z1, y0, y1) => {
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(x1 - x0, y1 - y0, z1 - z0));
  mesh.position.set((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2);
  return mesh;
};
/** An 8 x 6 m room (x 0..8, z 0..6) with walls, a table and whatever else is given. */
async function makeRoom(...more) {
  const root = new THREE.Group();
  root.add(slab(0, 8, 0, 6, -0.1, 0), slab(-0.1, 0, 0, 6, 0, 2.6), slab(8, 8.1, 0, 6, 0, 2.6), slab(0, 8, -0.1, 0, 0, 2.6), slab(0, 8, 6, 6.1, 0, 2.6), ...more);
  root.updateMatrixWorld(true);
  const ray = new THREE.Raycaster();
  const view = (p, d) => { ray.set(new THREE.Vector3(p.x, p.y + 1.5, p.z), new THREE.Vector3(d.x, 0, d.z)); return ray.intersectObject(root, true)[0]?.distance ?? 12; };
  const navigation = await buildNavigation(root, { fillHoles: false });
  // As for a scanned room: one mesh of plain triangles.
  const corners = [], p = new THREE.Vector3();
  root.traverse(o => { if (o.isMesh) for (let i = 0; i < o.geometry.index.count; i++) corners.push(...p.fromBufferAttribute(o.geometry.attributes.position, o.geometry.index.getX(i)).applyMatrix4(o.matrixWorld)); });
  const walls = measureWalls(corners, new THREE.Matrix4().elements), from = new THREE.Vector3(4, 0, 5);
  const facing = door => doorFacing(navigation, door, from, walls);
  return { navigation, view, walls, facing, doorway: door => { const way = facing(door); return way && { ...findDoorway(navigation, door, from, view, way), inward: way }; } };
}
const at = (x, z, y = 1.2) => ({ x, y, z });
const degrees = (a, x, z) => Math.acos(Math.min(1, (a.x * x + a.z * z) / Math.hypot(x, z))) * 180 / Math.PI;

test('the room side of a door is found on every wall, from its position alone', async () => {
  const { doorway, view } = await makeRoom();
  for (const [door, x, z] of [[at(4, 0), 0, 1], [at(4, 6), 0, -1], [at(0, 3), 1, 0], [at(8, 3), -1, 0]]) {
    const d = doorway(door);
    assert.ok(degrees(d.inward, x, z) < 1, 'straight out of its wall');
    assert.ok(degrees(d.outward, -x, -z) < 15, 'out through the door');
    assert.ok(degrees(d.facing, x, z) < 15, 'facing the room');
    const inside = (d.stand.x - door.x) * x + (d.stand.z - door.z) * z;
    assert.ok(inside > 0.4 && inside < 1.6, `standing just inside, not in the wall: ${inside}`);
  }
  // A door in a corner still faces the room and not the wall beside it.
  const corner = doorway(at(0.5, 0));
  assert.ok(degrees(corner.inward, 0, 1) < 1, 'the door itself still faces straight out of its wall');
  assert.ok(corner.facing.z > 0.3 && corner.facing.x > 0 && view(corner.stand, corner.facing) >= 3);
});

test('a cupboard straight ahead turns the arrival to where there is something to see', async () => {
  const { doorway, view } = await makeRoom(slab(3.2, 4.8, 1.6, 2, 0, 2.2));
  const d = doorway(at(4, 0));
  assert.ok(view(d.stand, { x: 0, z: 1 }) < 1.5 || Math.abs(d.stand.x - 4) > 0.8);
  assert.ok(view(d.stand, d.facing) >= 3 && d.facing.z > 0);
});

test('table tops and floor behind the wall are not stood on; no floor gives no doorway', async () => {
  const { doorway } = await makeRoom(slab(3, 5, 0.1, 1.1, 0, 0.8), slab(0, 8, -4, -0.3, -0.1, 0));
  const d = doorway(at(4, 0));
  assert.ok(d.spot.y < 0.2 && d.stand.y < 0.2 && d.stand.z > 0, JSON.stringify(d.stand));
  assert.equal(doorway(at(40, 40)), null);
});

test('only a step towards the door, at the door, goes through it', async () => {
  const { doorway } = await makeRoom();
  const d = doorway(at(4, 0));
  assert.ok(goesThrough(d, d.stand, { x: 0, z: -0.02 }));
  assert.ok(goesThrough(d, d.spot, { x: 0.01, z: -0.02 }), 'at an angle');
  assert.ok(!goesThrough(d, d.spot, { x: 0.02, z: 0 }), 'walking past along the wall');
  assert.ok(!goesThrough(d, d.spot, { x: 0, z: 0.02 }), 'walking into the room');
  assert.ok(!goesThrough(d, d.spot, { x: 0, z: 0 }), 'standing');
  assert.ok(!goesThrough(d, at(4, 3, 0), { x: 0, z: -0.02 }), 'from across the room');
});

test('no bouncing: the movement that took you through does not take you back, a new one does', () => {
  const door = { outward: { x: 0, z: -1 }, spot: at(4, 0.4, 0) }, out = { x: 0, z: -0.02 }, into = { x: 0, z: 0.02 };
  const backing = createLatch(door);
  for (let t = 0; t < 3; t += 1 / 60) assert.ok(!backing.step(out, t), 'backed through with the key still held');
  assert.ok(backing.step(out, 3.4), 'let go for a moment, then back through');
  assert.ok(createLatch(door).step(into, 0), 'walked on into the room: turning round goes straight back');
});

test('walking surfaces and ray tree survive the trip between threads', async () => {
  const { navigation } = await makeRoom(slab(3, 5, 2, 4, 0, 0.8));
  const copy = await unpackNavigation(structuredClone(packNavigation(navigation).slice()));
  const a = new THREE.Vector3(1, 0, 3), b = new THREE.Vector3(7, 0, 3);
  assert.deepEqual(copy.route(a, b), navigation.route(a, b));
  assert.equal(copy.route(a, new THREE.Vector3(4, 0.8, 3)), null, 'the table top is still out of reach');
  const { attributes, index } = new THREE.TorusKnotGeometry(2, 0.5, 60, 12);
  const tree = new TriangleBVH(attributes.position.array, index.array), moved = TriangleBVH.unpack(structuredClone(tree.pack()));
  for (let i = 0; i < 40; i++) {
    const d = new THREE.Vector3(Math.sin(i), Math.cos(i * 2.1), Math.sin(i * 0.7)).normalize().toArray();
    assert.deepEqual(moved.raycast([0, 0, 6], d.map((v, k) => (k === 2 ? -Math.abs(v) : v)), 20), tree.raycast([0, 0, 6], d.map((v, k) => (k === 2 ? -Math.abs(v) : v)), 20));
  }
});
