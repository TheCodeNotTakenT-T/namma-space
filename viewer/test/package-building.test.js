import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { createHash } from 'node:crypto';
import * as THREE from 'three';
import { packageBuilding } from '../scripts/package-building.mjs';
import { sceneLibrary } from '../server/scene-library.mjs';
import { WALK_PROFILE } from '../aholo/saved-walk.js';
import { tripTo, explore } from '../src/building-route.js';
import { emptyVenue, upsertPoi } from '../src/venue.js';

const hash = bytes => createHash('sha256').update(bytes).digest('hex');
/** A 6 x 5 m room as a binary glTF: one mesh of plain triangles, as the importer writes it. */
function roomGlb() {
  const positions = [], p = new THREE.Vector3();
  for (const [x0, x1, y0, y1, z0, z1] of [[0, 6, -0.1, 0, 0, 5], [-0.1, 0, 0, 2.6, 0, 5], [6, 6.1, 0, 2.6, 0, 5], [0, 6, 0, 2.6, -0.1, 0], [0, 6, 0, 2.6, 5, 5.1]]) {
    const g = new THREE.BoxGeometry(x1 - x0, y1 - y0, z1 - z0);
    for (let i = 0; i < g.index.count; i++) positions.push(...p.fromBufferAttribute(g.attributes.position, g.index.getX(i)).add(new THREE.Vector3((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2)));
  }
  const bin = Buffer.from(new Float32Array(positions).buffer);
  let json = Buffer.from(JSON.stringify({ asset: { version: '2.0' }, scene: 0, scenes: [{ nodes: [0] }], nodes: [{ mesh: 0 }], meshes: [{ primitives: [{ attributes: { POSITION: 0 } }] }],
    buffers: [{ byteLength: bin.length }], bufferViews: [{ buffer: 0, byteLength: bin.length }], accessors: [{ bufferView: 0, componentType: 5126, count: positions.length / 3, type: 'VEC3', min: [-0.1, -0.1, -0.1], max: [6.1, 2.6, 5.1] }] }));
  json = Buffer.concat([json, Buffer.alloc((4 - json.length % 4) % 4, 32)]);
  const words = (...values) => Buffer.from(new Uint32Array(values).buffer);
  return Buffer.concat([words(0x46546c67, 2, 28 + json.length + bin.length, json.length, 0x4e4f534a), json, words(bin.length, 0x004e4942), bin]);
}

test('a building is packaged as one site: its linked rooms, links and plan, and nothing else', async t => {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), 'namma-building-site-'));
  t.after(() => fs.rm(root, { recursive: true, force: true }));
  const write = async (name, data) => { const file = path.join(root, name); await fs.mkdir(path.dirname(file), { recursive: true }); await fs.writeFile(file, typeof data === 'string' || Buffer.isBuffer(data) ? data : JSON.stringify(data)); };
  const mesh = roomGlb();
  for (const id of ['hall', 'lab', 'spare']) {
    const splat = `splats of ${id}`, walk = { version: 1, type: 'namma-aholo-walk', profile: WALK_PROFILE, coordinateSpace: 'raw-ply-v1', sceneIdentity: `${hash(splat)}:${hash(mesh)}`,
      floor: { origin: [0, 0, 0], quaternion: [0, 0, 0, 1] }, metresPerUnit: 1, eyeHeight: 1.6, measurement: { metres: 1, endpoints: [[0, 0, 0], [1, 0, 0]] }, entrance: [3, 0, 3], forward: [0, 0, 1], reviewed: true };
    await write(`data/scene-library/${id}/scene.json`, { version: 1, id, type: 'namma-viewer-scene', coordinateSpace: 'raw-ply-v1', title: id.toUpperCase(), splat: { file: 'preview.spz', sha256: hash(splat), bytes: splat.length },
      collision: { file: 'collision.glb', sha256: hash(mesh), triangles: 60 }, provenance: { path: 'C:/private' }, ...(id === 'lab' ? {} : { walkingSetup: walk }) });
    if (id === 'lab') await write('data/scene-library/lab/walking-setup.json', walk);           // downloaded from the room
    await write(`data/scene-library/${id}/preview.spz`, splat);
    await write(`data/scene-library/${id}/collision.glb`, mesh);
    let venue = upsertPoi(emptyVenue(id), { name: 'Door', category: 'entrance', position: [3, 1.2, 0] });
    venue = upsertPoi(venue, { name: 'Board', category: 'display', position: [3, 1.4, 5] });
    await write(`data/scene-library/${id}/venue.json`, venue);
  }
  const links = [[{ room: 'hall', door: 'door' }, { room: 'lab', door: 'door' }]];
  await write('viewer/dist/aholo/index.html', '<script src="../assets/app.js"></script>');
  await write('viewer/dist/assets/app.js', 'Room manifest must be hosted with this viewer.');
  await write('viewer/package.json', { dependencies: {} });
  await write('viewer/THIRD_PARTY_NOTICES.md', 'Fixture notices');
  const output = path.join(root, 'output/site'), read = async name => JSON.parse(await fs.readFile(path.join(output, name), 'utf8'));

  await write('data/building.json', { version: 1, type: 'namma-building', links: [] });
  await assert.rejects(packageBuilding({ root, output }), /Link two doors/);
  await write('data/building.json', { version: 1, type: 'namma-building', links: [[{ room: 'hall', door: 'gone' }, { room: 'lab', door: 'door' }]] });
  await assert.rejects(packageBuilding({ root, output }), /HALL · gone/);
  await assert.rejects(fs.access(output), { code: 'ENOENT' });

  await write('data/building.json', { version: 1, type: 'namma-building', links });
  // A library import carries no camera poses. A companion from the
  // completed site is safe only for the very same splat and collision.
  const bytes = JSON.stringify({version:1, pairs:Array(192).fill([1,2,3,4]), views:[{
    rotation:[[1,0,0],[0,1,0],[0,0,1]], position:[0,0,0], points:Array(48).fill(1), codes:Array(96).fill(2),
  }]});
  const arMap = {file:'ar.json',sha256:hash(bytes)};
  const local = sceneLibrary(root);
  const get = (id,file) => {
    let answer;
    local({method:'GET',url:'/__scenes/'+id+'/'+file}, {setHeader(){},end(text){answer=text;}});
    return file==='ar.json' ? String(answer) : JSON.parse(answer);
  };
  for (const id of ['hall','lab']) {
    const base = 'data/scene-library/'+id+'/camera-map/';
    const original = await fs.readFile(path.join(root,'data/scene-library',id,'scene.json'),'utf8');
    const source = {...JSON.parse(original),arMap};
    await write(base+'scene.json',source);
    await write(base+'ar.json',bytes+' ');
    assert.equal(get(id,'scene.json').arMap,undefined,'wrong checksum');
    await write(base+'ar.json',bytes);
    await write(base+'scene.json',{...source,collision:{...source.collision,sha256:hash('other mesh')}});
    assert.equal(get(id,'scene.json').arMap,undefined,'wrong collision');
    await write(base+'scene.json',{...source,splat:{...source.splat,sha256:hash('other scan')}});
    assert.equal(get(id,'scene.json').arMap,undefined,'wrong scan');
    await write(base+'scene.json',source);
    assert.deepEqual(get(id,'scene.json').arMap,arMap);
    assert.equal(get(id,'ar.json'),bytes);
    assert.equal(await fs.readFile(path.join(root,'data/scene-library',id,'scene.json'),'utf8'),original);
  }
  const result = await packageBuilding({ root, output, title: 'Block <A>', start: 'lab' });
  assert.deepEqual(result.rooms, { lab: 'LAB', hall: 'HALL' });
  assert.equal(result.published, false);
  assert.deepEqual(await read('building.json'), { version: 1, type: 'namma-building', links, title: 'Block <A>', rooms: ['lab', 'hall'] });
  assert.match(await fs.readFile(path.join(output, 'index.html'), 'utf8'), /Block &#60;A&#62;.*\.\/aholo\/\?building=\.\.\/building\.json/);
  assert.deepEqual((await fs.readdir(path.join(output, 'rooms'))).sort(), ['hall', 'lab'], 'the room without a link stays out');
  for (const id of ['hall', 'lab']) {
    const manifest = await read(`rooms/${id}/scene.json`);
    assert.deepEqual(manifest.arMap,arMap);
    assert.equal(hash(await fs.readFile(path.join(output, 'rooms', id, 'ar.json'))), arMap.sha256);
    await assert.rejects(fs.access(path.join(output,'rooms',id,'camera-map')));
    assert.ok(manifest.walkingSetup); assert.equal(manifest.provenance, undefined);
    assert.equal(hash(await fs.readFile(path.join(output, `rooms/${id}/preview.spz`))), manifest.splat.sha256);
  }
  // The plan is complete enough to be led from one room to a place in the other.
  const plans = new Map(Object.entries(await read('floor-plan.json')));
  const trip = tripTo(explore({ links }, plans, 'lab', new Map([['door', 2]])), plans, { room: 'hall', place: 'board' });
  assert.ok(trip.metres > 6 && trip.metres < 9, `${trip.metres}`);
  await assert.rejects(packageBuilding({ root, output }), /already exists/);
});
