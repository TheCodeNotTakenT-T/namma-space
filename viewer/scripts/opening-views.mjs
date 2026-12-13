// Propose actual walking poses. The old opening is always the control. No
// new island, stairs, change of eye height, free-flight camera, or new geometry.
import {Vector3, Quaternion} from 'three';
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js';
import {readFile, writeFile} from 'node:fs/promises';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import {walkingFrame} from '../src/scene-alignment.js';
import {buildNavigation} from '../src/navigation.js';

export function candidates(setup, frame, nav) {
  const origin = new Vector3(...setup.entrance).applyMatrix4(frame.rawToNav);
  const base = new Vector3(...setup.forward).transformDirection(frame.rawToNav);
  const up = new Vector3(0, 1, 0);
  const toRaw = v => v.clone().applyMatrix4(frame.navToRaw).toArray();
  const poses = [];
  const seen = [];
  function propose(foot) {
    if (seen.some(p => p.distanceTo(foot) < .55)) return;
    seen.push(foot);
    const eye = foot.clone().addScaledVector(up, setup.eyeHeight);
    for (let turn = 0; turn < 8; turn++) {
      const heading = base.clone().applyAxisAngle(up, turn * Math.PI / 4);
      poses.push({entrance: toRaw(foot), position: toRaw(eye),
        forward: heading.transformDirection(frame.navToRaw).toArray(),
        up: up.clone().transformDirection(frame.navToRaw).toArray(),
        distance: origin.distanceTo(foot)});
    }
  }
  propose(origin);
  for (const radius of [1.5, 3, 5, 7]) {
    for (let i = 0; i < 12; i++) {
      const target = origin.clone().addScaledVector(base.clone().applyAxisAngle(up, i * Math.PI / 6), radius);
      const near = nav.nearest(target);
      if (!near) continue;
      const foot = new Vector3().copy(near.point);
      if (Math.abs(foot.y - origin.y) > .25) continue;
      const route = nav.route(origin, foot);
      if (!route || route.slice(1).reduce((sum, p, j) => sum + p.distanceTo(route[j]), 0) > 8) continue;
      propose(foot);
    }
  }
  return poses;
}

async function main([setupFile, meshFile, output]) {
  const setup = JSON.parse(await readFile(setupFile, 'utf8'));
  const bytes = await readFile(meshFile);
  const {scene} = await new GLTFLoader().parseAsync(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength), '');
  const frame = walkingFrame(scene, {quaternion: new Quaternion(...setup.floor.quaternion),
    origin: new Vector3(...setup.floor.origin)}, setup.metresPerUnit);
  const nav = await buildNavigation(frame.aligned);
  try {
    await writeFile(output, JSON.stringify(candidates(setup, frame, nav)));
  } finally {
    nav.dispose();
  }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main(process.argv.slice(2)).catch(e => { console.error(e.message); process.exitCode = 1; });
}
