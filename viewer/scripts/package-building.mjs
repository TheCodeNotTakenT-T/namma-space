// Package the linked rooms of the building as one static website: the viewer once, every room, the door links and the
// floor plan. Run `npm run build` first, then
//   node scripts/package-building.mjs --title "My building" [--start ROOM_ID] [--output DIR]
// Packaging only: it never uploads anything. The rooms' files are copied as they are.
import fs from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {Quaternion, Vector3} from 'three';
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js';
import {validateViewerManifest, validateWalk} from '../aholo/saved-walk.js';
import {doorsOf, validateBuilding} from '../src/building.js';
import {anchorOf, places} from '../src/venue.js';
import {layOut, measureRoom, planKey, problemsOf} from '../src/floor-plan.js';
import {buildNavigation} from '../src/navigation.js';
import {walkingFrame} from '../src/scene-alignment.js';
import {meshSurface} from '../aholo/collision.js';
import {existingInside, newOutputInside} from './package-scene.mjs';
import {frontDoor, roomFiles, viewerFiles, writeSite} from './package-aholo-scene.mjs';

const workspace = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const readJSON = async file => JSON.parse(await fs.readFile(file, 'utf8'));

/** The room's plan, measured from its mesh with the setup it is packaged with. */
async function plan(title, {manifest, venue, collision}) {
  const walk = manifest.walkingSetup, bytes = collision;
  const {scene} = await new GLTFLoader().parseAsync(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength), '');
  const {surface} = meshSurface(scene);
  const {aligned, rawToNav} = walkingFrame(scene, {origin: new Vector3().fromArray(walk.floor.origin), quaternion: new Quaternion().fromArray(walk.floor.quaternion)}, walk.metresPerUnit);
  const navigation = await buildNavigation(aligned);
  try {
    const inside = navigation.nearest(new Vector3().fromArray(walk.entrance).applyMatrix4(rawToNav));
    if (!inside) throw Error(`The entrance of ${title} is not on walkable floor.`);
    const all = places(venue).map(place => ({id: place.id, position: anchorOf(place)})), doors = doorsOf(venue).map(({id, position}) => ({id, position}));
    const points = list => list.map(place => ({id: place.id, point: new Vector3().fromArray(place.position).applyMatrix4(rawToNav)}));
    return measureRoom({navigation, corners: surface.corners, toNav: rawToNav.elements, entrance: new Vector3().copy(inside.point), doors: points(doors), places: points(all),
      key: planKey({collisionHash: manifest.collision.sha256, walk, doors, places: all})});
  } finally { navigation.dispose(); }
}

export async function packageBuilding({title = 'Building', start, output, root = workspace}) {
  root = await fs.realpath(root);
  const library = await existingInside(root, path.join(root, 'data/scene-library'), 'Scene library');
  const building = validateBuilding(await readJSON(path.join(root, 'data/building.json')));
  start ??= building.links[0]?.[0].room;
  if (!start || !building.links.some(link => link.some(end => end.room === start))) throw Error('Link two doors on the Building page first' + (start ? `: ${start} has no link.` : '.'));
  // The rooms that can be walked to from the first one, and the links between them.
  const rooms = new Set([start]);
  for (const id of rooms) for (const link of building.links) if (link.some(end => end.room === id)) link.forEach(end => rooms.add(end.room));
  building.links = building.links.filter(link => rooms.has(link[0].room));
  output = path.resolve(output ?? path.join(root, 'output', 'building-' + new Date().toISOString().replace(/[:.]/g, '-')));
  await newOutputInside(root, output);
  const viewer = await viewerFiles(root), contents = [], plans = new Map(), titles = new Map(), venues = new Map();
  for (const id of rooms) {
    const input = await existingInside(library, path.join(library, id, 'scene.json'), `Room ${id}`);
    const m = validateViewerManifest(await readJSON(input));
    let setup = m.walkingSetup;
    if (!setup) try { setup = validateWalk(await readJSON(path.join(library, id, 'walking-setup.json')), {splatHash: m.splat.sha256, collisionHash: m.collision.sha256}); }
    catch (error) { throw Error(error.code === 'ENOENT' ? `${m.title} has no walking setup. Download it from the room (Walking setup) and put it next to the room as ${id}/walking-setup.json.` : `${m.title}: ${error.message}`); }
    const room = await roomFiles(input, m, setup);
    for (const [name, bytes] of room.files) contents.push([`rooms/${id}/${name}`, bytes]);
    titles.set(id, m.title); venues.set(id, room.venue);
    plans.set(id, await plan(m.title, room));
  }
  const nameOf = end => `${titles.get(end.room)} · ${venues.get(end.room)?.pois.find(poi => poi.id === end.door)?.name ?? end.door}`;
  const {groups, unused} = layOut(building.links, plans);
  if (unused.length) throw Error(`These doors are gone or have no floor: ${unused.map(link => link.map(nameOf).join(' and ')).join('; ')}. Fix or unlink them on the Building page.`);
  await writeSite(output, viewer, [
    ['index.html', frontDoor(title, './aholo/?building=../building.json')],
    ['building.json', JSON.stringify({...building, title, rooms: [...rooms]}, null, 2) + '\n'],
    ['floor-plan.json', JSON.stringify(Object.fromEntries(plans)) + '\n'],
    ...contents,
    ['README.md', `# Portable Namma Space building\n\nBy team ruakpeedkahem (rpk), NIT Goa · https://github.com/TheCodeNotTakenT-T/namma-space\n\nRooms: ${[...titles.values()].join(', ')}. Serve this folder over HTTPS (or http://localhost) and start at index.html. It contains visible room details; review the rooms before sharing. Keep licenses/ and THIRD_PARTY_NOTICES.md with redistribution.\n`],
  ]);
  return {output, title, rooms: Object.fromEntries(titles), problems: groups.flatMap(group => problemsOf(group, id => titles.get(id), nameOf)), published: false};
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const args = process.argv.slice(2), options = {}, names = {'--title': 'title', '--start': 'start', '--output': 'output'};
  try {
    for (let i = 0; i < args.length; i += 2) {
      if (!names[args[i]] || !args[i + 1]) throw Error('Use [--title TEXT] [--start ROOM_ID] [--output DIR].');
      options[names[args[i]]] = args[i + 1];
    }
    console.log(JSON.stringify(await packageBuilding(options), null, 2));
  } catch (error) { console.error(error.message); process.exitCode = 1; }
}
