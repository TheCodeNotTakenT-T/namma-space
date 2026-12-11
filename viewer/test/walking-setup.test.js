import test from 'node:test';
import assert from 'node:assert/strict';
import {Matrix4, Quaternion, Vector3} from 'three';
import {makeDemo} from '../src/demo.js';
import {buildNavigation} from '../src/navigation.js';
import {walkingFrame} from '../src/scene-alignment.js';
import {deriveWalkingSetup, upOf} from '../scripts/walking-setup.mjs';

// The demo room (metres, +Y up, floor top at y = 0) as the pipeline would write it: up is -Y after its
// levelling, and the units are half metres (an unknown scale).
const toRaw = new Matrix4().makeScale(0.5, -0.5, -0.5);
const scene = {splatHash: 'a'.repeat(64), collisionHash: 'b'.repeat(64)};
// A phone 1.5 m up, walking along +X and looking that way (OpenCV camera: x right, y down, z forward).
const camera = (x, z) => ({
  position: new Vector3(x, 1.5, z).applyMatrix4(toRaw).toArray(),
  rotation: [[0, 0, 1], [0, -1, 0], [1, 0, 0]].map(([a, b, c], row) => [a, b, c].map((v, col) => v * [1, -1, -1][row])),
});
function rawDemo() {
  const root = makeDemo();
  root.applyMatrix4(toRaw);
  root.updateMatrixWorld(true);
  return root;
}

test('a derived setup stands at the filmed start, facing the way the phone looked, at the right scale', async () => {
  const cameras = [camera(-3, 2), camera(-2, 2), camera(-1, 2.5)];
  assert.ok(upOf(cameras).distanceTo(new Vector3(0, -1, 0)) < 1e-9);
  const {setup, summary} = await deriveWalkingSetup({root: rawDemo(), cameras, scene, floor: {y: 0}, metric: false});
  // Without metric depth the phone height sets the scale: 1.45 m over 0.75 units.
  assert.ok(Math.abs(setup.metresPerUnit - 1.45 / 0.75) < 1e-9);
  assert.equal(summary.scaleSource, 'camera height');
  assert.equal(setup.eyeHeight, 1.45);
  assert.equal(summary.entranceCamera, 0);
  const alignment = {origin: new Vector3(...setup.floor.origin), quaternion: new Quaternion().fromArray(setup.floor.quaternion)};
  const frame = walkingFrame(rawDemo(), alignment, setup.metresPerUnit);
  const nav = p => new Vector3(...p).applyMatrix4(frame.rawToNav);
  const entrance = nav(setup.entrance), filmed = nav(cameras[0].position);
  assert.ok(Math.abs(entrance.y) < 0.1, 'entrance on the floor');
  assert.ok(Math.hypot(entrance.x - filmed.x, entrance.z - filmed.z) < 0.3, 'entrance under the first camera');
  const forward = new Vector3(...setup.forward).transformDirection(frame.rawToNav);
  const walked = nav(cameras[1].position).sub(filmed).normalize();
  assert.ok(Math.abs(forward.y) < 1e-6 && forward.dot(walked) > 0.999, 'level, facing the way the phone looked');
  // The viewer rebuilds the same navigation from the setup and finds the entrance walkable.
  const navigation = await buildNavigation(frame.aligned);
  assert.ok(navigation.nearest(entrance));
  navigation.dispose();
  assert.ok(summary.walkableSquareMetres > 40 && summary.walkableSquareMetres < 80, `walkable ${summary.walkableSquareMetres} m²`);
});

test('a depth scale that puts the phone at an impossible height is replaced by the camera height', async () => {
  const {setup, summary} = await deriveWalkingSetup({root: rawDemo(), cameras: [camera(-3, 2)], scene, floor: {y: 0}, metric: true});
  assert.ok(Math.abs(setup.metresPerUnit - 1.45 / 0.75) < 1e-9);  // metric units would put the phone 0.75 m up
  assert.match(summary.scaleSource, /camera height/);
});

test('the first camera with floor beneath it is the entrance; none at all is an error', async () => {
  const outside = camera(-30, 2);
  const {summary} = await deriveWalkingSetup({root: rawDemo(), cameras: [outside, camera(-3, 2)], scene, floor: {y: 0}});
  assert.equal(summary.entranceCamera, 1);
  await assert.rejects(deriveWalkingSetup({root: rawDemo(), cameras: [outside], scene, floor: {y: 0}}), /No walkable floor/);
  await assert.rejects(deriveWalkingSetup({root: rawDemo(), cameras: [camera(-3, 2)], scene, floor: null}), /No floor/);
});

test('the walking eye goes where the phone was, even when it was held low (10 Dec: 1.09 m)', async () => {
  // Metric units: the demo room in metres (up -Y), a phone held 1.0 m above its floor.
  const metres = new Matrix4().makeScale(1, -1, -1);
  const root = makeDemo(); root.applyMatrix4(metres); root.updateMatrixWorld(true);
  const low = (x, z) => ({...camera(x, z), position: new Vector3(x, 1.0, z).applyMatrix4(metres).toArray()});
  const {setup, summary} = await deriveWalkingSetup({root, cameras: [low(-3, 2), low(-2, 2)], scene, floor: {y: 0}, metric: true});
  assert.equal(setup.metresPerUnit, 1);
  assert.equal(setup.eyeHeight, 1.0);
  assert.ok(Math.abs(summary.phoneHeight - 1.0) < 1e-9);
});

test('a first frame facing a wall close up opens facing the room instead (12 Dec: both rebuilt sites)', async () => {
  // 0.7 m from the left wall, the phone looking straight at it (-X); the room is open behind.
  const atWall = {...camera(-4.2, 2), rotation: [[0, 0, -1], [0, -1, 0], [-1, 0, 0]].map(([a, b, c], row) => [a, b, c].map((v, col) => v * [1, -1, -1][row]))};
  const {setup, summary} = await deriveWalkingSetup({root: rawDemo(), cameras: [atWall, camera(-3, 2)], scene, floor: {y: 0}});
  assert.equal(summary.entranceCamera, 0);
  assert.equal(summary.turnedFromFilmed, true);
  assert.ok(summary.filmedView < 1, `filmed view ${summary.filmedView} m`);
  assert.ok(summary.openView >= 2.5, `open view ${summary.openView} m`);
  const alignment = {origin: new Vector3(...setup.floor.origin), quaternion: new Quaternion().fromArray(setup.floor.quaternion)};
  const frame = walkingFrame(rawDemo(), alignment, setup.metresPerUnit);
  const forward = new Vector3(...setup.forward).transformDirection(frame.rawToNav);
  const nav = p => new Vector3(...p).applyMatrix4(frame.rawToNav);
  const wall = nav(new Vector3(-5, 1.5, 2).applyMatrix4(toRaw).toArray()).sub(nav(atWall.position)).setY(0).normalize();
  assert.ok(Math.abs(forward.y) < 1e-6 && forward.dot(wall) < 0, 'level, facing away from the wall');
  // A filmed view that is clear enough is kept (the first test: along the room).
  const {summary: kept} = await deriveWalkingSetup({root: rawDemo(), cameras: [camera(-3, 2)], scene, floor: {y: 0}});
  assert.equal(kept.turnedFromFilmed, false);
});
