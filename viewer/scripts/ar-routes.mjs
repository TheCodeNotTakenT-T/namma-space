// Check real packaged meshes without a renderer. Pass local scene directories.
import fs from 'node:fs';
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js';
import {Vector3, Quaternion} from 'three';
import {buildNavigation} from '../src/navigation.js';
import {walkingFrame} from '../src/scene-alignment.js';
import {TriangleBVH} from '../src/bvh.js';
import {markersAlong, pathLength} from '../src/route.js';
import {approach, arrivalView, canStandBeside, floorMarkers} from '../src/approach.js';
import {cameraFloor} from '../src/ar-track.js';

for (const dir of process.argv.slice(2)) {
  const read = name => fs.readFileSync(dir + '/' + name);
  const setup = JSON.parse(read('scene.json')).walkingSetup;
  const {pois} = JSON.parse(read('venue.json'));
  const {scene} = await new GLTFLoader().parseAsync(new Uint8Array(read('collision.glb')).buffer, '');
  const frame = walkingFrame(scene, {
    origin: new Vector3(...setup.floor.origin), quaternion: new Quaternion(...setup.floor.quaternion),
  }, setup.metresPerUnit);
  const positions = [], indices = [];
  frame.aligned.traverse(m => {
    if (!m.isMesh) return;
    const offset = positions.length / 3;
    const g = m.geometry.clone().applyMatrix4(m.matrixWorld);
    for (const value of g.attributes.position.array) positions.push(value);
    for (const index of g.index.array) indices.push(index + offset);
  });
  const bvh = new TriangleBVH(positions, indices);
  const nav = await buildNavigation(frame.aligned);
  const convert = a => new Vector3(...a).applyMatrix4(frame.rawToNav);
  const start = convert(setup.entrance);
  const canSee = (p, a) => !bvh.blocked([p.x, p.y + setup.eyeHeight, p.z], a.toArray(), .15);
  try {
    console.log(dir);
    for (const poi of pois) {
      const anchor = convert(poi.position);
      const plan = approach(nav, start, anchor, {allowBeside: canStandBeside({...poi, kind:'poi'}), canSee});
      const old = nav.routeTo(start, anchor);
      if (!plan) { console.log(poi.name, 'no route'); continue; }
      const unsnapped = markersAlong(plan.points, {spacing:.62, phase:.42}).filter(m => m.distance<=9);
      const markers = floorMarkers(nav, plan.points);
      const before = markers.filter(({point}) => nav.nearest({...point, y:point.y+1.08-setup.eyeHeight}));
      const onFloor = markers.filter(({point}) => cameraFloor(nav, {...point, y:point.y+1.08}, setup.eyeHeight));
      const view = arrivalView(plan.points, anchor, canSee);
      const correction = Math.max(0, ...markers.map(m =>
        Math.abs(m.point.y - unsnapped.find(p => p.distance===m.distance).point.y)));
      console.log(poi.name, old ? 'direct' : 'previously unreachable', pathLength(plan.points).toFixed(2),
        'm', plan.beside ? 'beside' : view.blocked ? 'obscured' : 'visible',
        before.length + ' -> ' + onFloor.length + '/' + unsnapped.length, 'at 1.08 m, max lift', correction.toFixed(3));
    }
  } finally { nav.dispose(); }
}
