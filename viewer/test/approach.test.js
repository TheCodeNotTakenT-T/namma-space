import test from 'node:test';
import assert from 'node:assert/strict';
import { BoxGeometry, Group, Mesh, Vector3 } from 'three';
import { buildNavigation } from '../src/navigation.js';
import { approach, arrivalView, floorMarkers } from '../src/approach.js';

test('a broad disconnected tabletop gets a visible approach, never a path onto the table', async () => {
  const room = new Group();
  const floor = new Mesh(new BoxGeometry(5, 0.1, 5));
  floor.position.y = -0.05;
  const table = new Mesh(new BoxGeometry(2.6, 0.8, 2.4));
  table.position.y = 0.4;
  room.add(floor, table);
  const nav = await buildNavigation(room, {fillHoles:false});
  try {
    const start = new Vector3(0, 0.04, 2.2), anchor = new Vector3(0, 0.82, 0);
    assert.ok(nav.target(anchor).point.y > 0.7);
    assert.equal(nav.routeTo(start, anchor), null);
    const plan = approach(nav, start, anchor, {allowBeside:true, canSee: p => p.x > 1});
    assert.ok(plan.beside && plan.target.point.x > 1 && plan.target.point.y < 0.2);
    assert.ok(plan.points.every(point => point.y < 0.2));
    assert.equal(approach(nav, start, anchor, {allowBeside:true, canSee: () => false}), null);
    assert.equal(approach(nav, start, anchor, {allowBeside:false, canSee: () => true}), null);
  } finally { nav.dispose(); }
});

test('guided arrivals stand back only if the last approach has a clear view', () => {
  const end = {x:0,y:0,z:4}, path = [{x:0,y:0,z:0}, end];
  assert.equal(arrivalView(path, end, p => p.z < 2.8).distance, 1.5);
  assert.deepEqual(arrivalView(path, end, () => false), {distance:0.75, blocked:true});
  assert.equal(arrivalView(path, end, p => p.z > 3).blocked, false);
});

test('arrows follow measured floor bumps and skip a missing strip instead of moving sideways', () => {
  const path = [{x:0,y:0,z:0}, {x:0,y:0,z:4}];
  const nav = {nearest: p => ({point:{x:p.z<1?.3:0,y:.15,z:p.z}})};
  const markers = floorMarkers(nav, path);
  assert.ok(markers.length > 2);
  assert.ok(markers.every(m => m.point.y === .15 && m.point.x === 0 && m.point.z >= 1));
});
