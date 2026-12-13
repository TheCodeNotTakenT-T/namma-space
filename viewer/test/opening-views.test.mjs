import {test} from 'node:test';
import assert from 'node:assert/strict';
import {Matrix4, Vector3} from 'three';
import {candidates} from '../scripts/opening-views.mjs';

test('proposed starts share the original eye height and have a short, connected route', () => {
  const setup = {entrance: [0, 0, 0], forward: [0, 0, 1], eyeHeight: 1.4};
  const frame = {rawToNav: new Matrix4(), navToRaw: new Matrix4()};
  const nav = {nearest: point => ({point}), route: (a, b) => b.x < 0 ? null
    : b.z < 0 ? [a, new Vector3(12, 0, 0), b] : [a, b]};
  const samples = candidates(setup, frame, nav);
  assert.deepEqual(samples[0].entrance, setup.entrance);
  assert.deepEqual(samples[0].forward, setup.forward);
  assert.ok(samples.length > 8);
  for (const p of samples) {
    assert.ok(p.entrance[0] >= 0 && p.entrance[2] >= 0);
    assert.equal(p.position[1], setup.eyeHeight);
    assert.ok(Math.abs(Math.hypot(...p.forward) - 1) < 1e-6);
  }
});
