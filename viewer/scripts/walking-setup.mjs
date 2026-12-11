// Derive a walking setup (floor, scale, entrance) from a reconstruction, so a packaged space opens straight
// into walking with no clicks. Uses the viewer's own floor alignment and navigation code, so the setup is
// exactly what the browser rebuilds.
//
//   node scripts/walking-setup.mjs --scene scene.json --cameras cameras.json --output walking-setup.json
//
// The floor comes from the pipeline's collision-mesh estimate; the scale from the monocular depth priors
// when they agree with how high the phone was held (a phone held while walking is ~1.45 m up), otherwise
// from that height. The entrance is the walkable spot under the first camera that has one, facing the way
// that camera looked, unless that view is blocked within a few metres (a video often starts pointed at a wall): then
// towards the most open view from there. Physical scale stays an estimate (metricVerified is false).
import fs from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {DoubleSide, Raycaster, Vector3} from 'three';
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js';
import {buildNavigation} from '../src/navigation.js';
import {floorAlignment, walkingFrame} from '../src/scene-alignment.js';
import {WALK_PROFILE, validateWalk} from '../aholo/saved-walk.js';

const HAND_HEIGHT = 1.45;            // metres: a phone held while walking
const PLAUSIBLE_HEIGHT = [0.9, 2.2]; // metres: depth-based scale outside this is wrong for a handheld capture
const EYE_RANGE = [0.9, 2.0];        // metres: the walking eye height follows the phone height within this
const OPEN_ENOUGH = 2.5;             // metres of clear view that keep the filmed heading at the entrance. Both rebuilt
                                     // sites (12 Dec) opened pressed against a wall or a fan: the first frame of a video
const VIEW_LIMIT = 12;               // metres: farther counts as this (so a doorway does not outvote a room)

const median = values => [...values].sort((a, b) => a - b)[values.length >> 1];
const forwardOf = camera => new Vector3(...camera.rotation.map(row => row[2]));      // camera +Z, OpenCV
/**
 * The heading to open on. The view along a heading is the median clear distance of three level rays 12 degrees
 * apart at eye height, so a post or a gap does not decide it. The filmed heading stays when its view is at least
 * OPEN_ENOUGH; otherwise the most open of `steps` headings around the entrance wins.
 * @param target   the collision surface in walking coordinates (metres, +Y up, floor at 0)
 * @param eye      Vector3 in walking coordinates
 * @param heading  level unit Vector3: the filmed heading
 */
export function openHeading(target, eye, heading, steps = 36) {
  const sides = [];
  target.traverse(o => { for (const m of [o.material].flat()) if (m && m.side !== DoubleSide) { sides.push([m, m.side]); m.side = DoubleSide; } });
  try {
    const ray = new Raycaster(); ray.near = 0.05; ray.far = VIEW_LIMIT;
    const along = angle => new Vector3(Math.cos(angle), 0, Math.sin(angle));
    const clear = angle => { ray.set(eye, along(angle)); return ray.intersectObject(target, true)[0]?.distance ?? VIEW_LIMIT; };
    const view = angle => [-0.21, 0, 0.21].map(o => clear(angle + o)).sort((a, b) => a - b)[1];
    const base = Math.atan2(heading.z, heading.x), filmed = view(base);
    if (filmed >= OPEN_ENOUGH) return {heading: heading.clone(), view: filmed, filmedView: filmed, turned: false};
    let best = {angle: base, view: filmed};
    for (let i = 1; i < steps; i++) {
      const angle = base + i * 2 * Math.PI / steps, v = view(angle);
      if (v > best.view + 1e-6) best = {angle, view: v};
    }
    return {heading: along(best.angle), view: best.view, filmedView: filmed, turned: best.angle !== base};
  } finally {
    for (const [m, side] of sides) m.side = side;
  }
}

export const upOf = cameras => cameras.reduce((sum, c) => sum.sub(new Vector3(...c.rotation.map(row => row[1]))), new Vector3()).normalize();

/**
 * @param root      collision mesh (THREE.Object3D) in reconstruction coordinates
 * @param cameras   training cameras in walking order: {position: [x, y, z], rotation: 3x3 camera-to-world rows}
 * @param scene     {splatHash, collisionHash} of the packaged files
 * @param up        the room's up in reconstruction coordinates (default: mean camera up)
 * @param floor     {y} from the pipeline (plane y = floor.y; up is -Y after its levelling), or null
 * @param metric    true when reconstruction units are metres estimated from depth
 * @returns {{setup, summary}}
 */
export async function deriveWalkingSetup({root, cameras, scene, up = upOf(cameras), floor = null, metric = false}) {
  if (!cameras.length) throw new Error('No cameras to place the entrance.');
  up = new Vector3(...up).normalize();
  const positions = cameras.map(c => new Vector3(...c.position));
  const height = median(positions.map(p => p.dot(up)));
  const middle = positions.reduce((s, p) => s.add(p), new Vector3()).divideScalar(positions.length);
  let level = floor ? new Vector3(middle.x, floor.y, middle.z).dot(up) : null;  // floor height along up
  if (level === null || height - level <= 0) {
    if (!metric) throw new Error('No floor was found and the scale is unknown.');
    level = height - HAND_HEIGHT;
  }
  const raised = height - level;
  let metresPerUnit = metric ? 1 : HAND_HEIGHT / raised, scaleSource = metric ? 'depth estimate' : 'camera height';
  if (metric && (raised < PLAUSIBLE_HEIGHT[0] || raised > PLAUSIBLE_HEIGHT[1])) {
    metresPerUnit = HAND_HEIGHT / raised;
    scaleSource = 'camera height (the depth estimate implied the phone was ' + raised.toFixed(2) + ' m up)';
  }
  const foot = p => p.clone().addScaledVector(up, level - p.dot(up));
  const across = Math.abs(up.x) < 0.9 ? new Vector3(1, 0, 0) : new Vector3(0, 1, 0);
  const e1 = across.clone().addScaledVector(up, -across.dot(up)).normalize(), e2 = up.clone().cross(e1);
  const origin = foot(positions[0]);
  const alignment = floorAlignment([origin, origin.clone().add(e1), origin.clone().add(e2)], up, up);
  const frame = walkingFrame(root, alignment, metresPerUnit);
  const navigation = await buildNavigation(frame.aligned);
  try {
    const start = cameras.findIndex((c, i) => navigation.nearest(foot(positions[i]).applyMatrix4(frame.rawToNav)));
    if (start < 0) throw new Error('No walkable floor under the filmed path; check the collision surface.');
    const entranceNav = new Vector3().copy(navigation.nearest(foot(positions[start]).applyMatrix4(frame.rawToNav)).point);
    const entrance = entranceNav.clone().applyMatrix4(frame.navToRaw);
    let forward = forwardOf(cameras[start]).addScaledVector(up, -forwardOf(cameras[start]).dot(up));
    forward = forward.lengthSq() > 1e-8 ? forward.normalize() : e1.clone();
    // The eye goes where the phone was: the splats look their best from the filmed viewpoints. Until 10 Dec the eye
    // was at least 1.3 m, and on a 33-min walk (phone 1.09 m up) the view sat well above the filmed path, near the ceiling.
    const eyeHeight = Math.min(EYE_RANGE[1], Math.max(EYE_RANGE[0], Math.round(raised * metresPerUnit * 20) / 20));
    const level = forward.clone().transformDirection(frame.rawToNav).setY(0);
    const opening = openHeading(frame.aligned, entranceNav.clone().setY(entranceNav.y + eyeHeight),
      level.lengthSq() > 1e-8 ? level.normalize() : new Vector3(1, 0, 0));
    if (opening.turned) forward = opening.heading.clone().transformDirection(frame.navToRaw);
    const setup = validateWalk({
      version: 1, type: 'namma-aholo-walk', profile: WALK_PROFILE, coordinateSpace: 'raw-ply-v1',
      sceneIdentity: `${scene.splatHash}:${scene.collisionHash}`,
      floor: {origin: alignment.origin.toArray(), quaternion: alignment.quaternion.toArray()},
      metresPerUnit, eyeHeight, entrance: entrance.toArray(), forward: forward.toArray(), reviewed: true,
      // One metre along the floor at the entrance: the scale this setup carries, as the viewer stores it.
      measurement: {metres: 1, endpoints: [entrance.toArray(), entrance.clone().addScaledVector(forward, 1 / metresPerUnit).toArray()]},
    }, scene);
    const {positions: walk, indices} = navigation.walkableMesh();
    let area = 0;
    for (let i = 0; i < indices.length; i += 3) {
      const [a, b, c] = [0, 1, 2].map(k => new Vector3().fromArray(walk, indices[i + k] * 3));
      area += new Vector3().subVectors(b, a).cross(new Vector3().subVectors(c, a)).length() / 2;
    }
    const size = frame.bounds.getSize(new Vector3());
    return {setup, summary: {scaleSource, metresPerUnit, phoneHeight: raised * metresPerUnit, eyeHeight,
      entranceCamera: start, openView: Math.round(opening.view * 10) / 10, filmedView: Math.round(opening.filmedView * 10) / 10,
      turnedFromFilmed: opening.turned, walkableSquareMetres: Math.round(area), extentMetres: [size.x, size.z].map(v => Math.round(v * 10) / 10)}};
  } finally {
    navigation.dispose();
  }
}

async function main(args) {
  const option = name => { const i = args.indexOf(name); if (i < 0 || !args[i + 1]) throw Error(`Missing ${name} PATH.`); return args[i + 1]; };
  const scenePath = path.resolve(option('--scene'));
  const manifest = JSON.parse(await fs.readFile(scenePath, 'utf8'));
  const cameras = JSON.parse(await fs.readFile(option('--cameras'), 'utf8'));
  const bytes = await fs.readFile(path.join(path.dirname(scenePath), manifest.collision.file));
  const {scene: root} = await new GLTFLoader().parseAsync(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength), '');
  const report = manifest.provenance?.report ?? {};
  const {setup, summary} = await deriveWalkingSetup({root, cameras,
    scene: {splatHash: manifest.splat.sha256, collisionHash: manifest.collision.sha256},
    up: manifest.initialView?.up, floor: report.walkingSuggestion?.floor ?? null, metric: Boolean(report.scale?.estimatedMetric)});
  await fs.writeFile(option('--output'), JSON.stringify(setup, null, 2));
  console.log(JSON.stringify(summary));
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main(process.argv.slice(2)).catch(error => { console.error(error.message); process.exitCode = 1; });
}
