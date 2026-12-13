import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { emptyBuilding, validateBuilding, linkDoors, unlinkDoor, leadsTo, doorsOf } from '../src/building.js';
import { PLAN_VERSION } from '../src/floor-plan.js';
import { buildingStore } from '../server/building-store.mjs';
import { emptyVenue, upsertPoi } from '../src/venue.js';

const at = (room, door) => ({ room, door });
const classroom2 = at('classroom', 'door-2'), common1 = at('common-room', 'door-1');
const linked = () => linkDoors(emptyBuilding(), classroom2, common1);

test('a link leads both ways, and only from its own doors', () => {
  const building = linked();
  assert.deepEqual(leadsTo(building, classroom2), common1);
  assert.deepEqual(leadsTo(building, common1), classroom2);
  assert.equal(leadsTo(building, at('classroom', 'door-1')), null);
  assert.equal(leadsTo(building, at('common-room', 'door-2')), null, 'same door id in another room');
});

test('a door leads to one place, in another room', () => {
  assert.throws(() => linkDoors(linked(), classroom2, at('lab', 'door')), /already leads somewhere/);
  assert.throws(() => linkDoors(linked(), at('lab', 'door'), common1), /already leads somewhere/);
  assert.throws(() => linkDoors(emptyBuilding(), classroom2, at('classroom', 'door-1')), /different room/);
});

test('unlinking from either end frees both doors and keeps other links', () => {
  const other = [at('classroom', 'door-1'), at('lab', 'door')];
  const building = linkDoors(linked(), ...other);
  for (const end of [classroom2, common1]) assert.deepEqual(unlinkDoor(building, end).links, [other]);
});

test('untrusted building files are rejected', () => {
  const file = links => ({ ...emptyBuilding(), links });
  assert.throws(() => validateBuilding(null), /Unsupported/);
  assert.throws(() => validateBuilding({ ...emptyBuilding(), version: 2 }), /Unsupported/);
  assert.throws(() => validateBuilding(file({})), /list/);
  assert.throws(() => validateBuilding(file([[classroom2]])), /exactly two/);
  assert.throws(() => validateBuilding(file([[classroom2, null]])), /invalid room/);
  assert.throws(() => validateBuilding(file([[classroom2, at('../etc', 'door')]])), /invalid room/);
  assert.throws(() => validateBuilding(file([[classroom2, at('lab', 'Door 1')]])), /invalid door/);
});

test('doors are the entrances of a venue, without exit signs', () => {
  let venue = emptyVenue('Hall');
  for (const [name, category] of [['Door 1', 'entrance'], ['Exit sign', 'entrance'], ['Exit sign 2', 'entrance'], ['Main exit', 'entrance'], ['Desk', 'desk']])
    venue = upsertPoi(venue, { name, category, position: [0, 0, 0] });
  assert.deepEqual(doorsOf(venue).map(door => door.name), ['Door 1', 'Main exit']);
});

test('links are remembered on disk; bad, cross-origin and damaged ones never replace them', async t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'namma-building-')), file = path.join(root, 'data/building.json');
  const serve = async () => {
    const store = buildingStore(root);
    const server = http.createServer((req, res) => store(req, res, () => { res.statusCode = 404; res.end(); }));
    await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
    t.after(() => server.close());
    return `http://127.0.0.1:${server.address().port}/__building`;
  };
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const put = (url, body, headers = {}) => fetch(url, { method: 'PUT', body, headers });
  const url = await serve();
  assert.deepEqual(await (await fetch(url)).json(), emptyBuilding());
  assert.equal((await put(url, JSON.stringify(linked()))).status, 204);
  assert.equal((await put(url, '{not json')).status, 400);
  assert.equal((await put(url, JSON.stringify({ ...emptyBuilding(), links: [[classroom2, classroom2]] }))).status, 400);
  assert.equal((await put(url, JSON.stringify(emptyBuilding()), { Origin: 'https://elsewhere.example' })).status, 403);
  assert.equal((await put(url, JSON.stringify(emptyBuilding()), { Origin: 'null' })).status, 403);
  assert.deepEqual(await (await fetch(await serve())).json(), linked(), 'a restarted server still knows the link');
  fs.writeFileSync(file, '{damaged');
  assert.equal((await fetch(url)).status, 500);
});

test('room plans are kept per room, apart from the links, and replaced when damaged', async t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'namma-plans-')), file = path.join(root, 'data/floor-plan.json');
  for (const id of ['hall', 'lab']) fs.mkdirSync(path.join(root, 'data/scene-library', id), { recursive: true });
  const store = buildingStore(root), server = http.createServer((req, res) => store(req, res, () => { res.statusCode = 404; res.end(); }));
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  t.after(() => { server.close(); fs.rmSync(root, { recursive: true, force: true }); });
  const url = `http://127.0.0.1:${server.address().port}/__building/rooms`;
  const plan = key => ({ type: 'namma-room-plan', version: PLAN_VERSION, key, paths: { door: { desk: [[0, 0], [1, 1]] } }, walls: 0, floor: { positions: [0, 0, 1, 0, 0, 1], indices: [0, 1, 2], edges: [[0, 0, 1, 0]] }, doors: { door: { at: [0, 0], facing: [0, 1] } } });
  const put = (id, body, headers = {}) => fetch(`${url}/${id}`, { method: 'PUT', body: JSON.stringify(body), headers });
  const read = async () => (await fetch(url)).json();
  assert.deepEqual(await read(), {});
  assert.equal((await put('hall', plan('1'))).status, 204);
  assert.equal((await put('lab', plan('2'))).status, 204);
  assert.deepEqual(await read(), { hall: plan('1'), lab: plan('2') });
  assert.equal((await put('lab', { ...plan('3'), doors: { door: { at: [0, 0], facing: [5, 5] } } })).status, 400);
  assert.equal((await put('lab', plan('3'), { Origin: 'https://elsewhere.example' })).status, 403);
  assert.equal((await put('..%2Fx', plan('3'))).status, 404);
  fs.rmSync(path.join(root, 'data/scene-library/lab'), { recursive: true });
  await put('hall', plan('4'));
  assert.deepEqual(await read(), { hall: plan('4') }, 'a room that left the library goes');
  fs.writeFileSync(file, '{damaged');
  assert.equal((await fetch(url)).status, 500);
  assert.equal((await put('hall', plan('5'))).status, 204);
  assert.deepEqual(await read(), { hall: plan('5') });
});
