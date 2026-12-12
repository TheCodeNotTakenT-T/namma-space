import test from 'node:test';
import assert from 'node:assert/strict';
import {orientation} from '../src/ar-camera.js';
import {cameraFloor,createTracker} from '../src/ar-track.js';

const upright=orientation(0,90,0);
const fix=(time,x=0)=>({rotation:upright,position:[x,1.5,0],inliers:24,rms:1,time,focal:402,width:448,height:252,sensor:upright});
const init=()=>createTracker({startNav:{x:0,y:0,z:0},startYaw:Math.PI,eyeHeight:1.5});

test('a phone held at chest height snaps to the aisle, not a raised table',()=>{
  const eye={x:2,y:1.12,z:1};
  const nav={nearest: p=>Math.abs(p.y)<.35?{point:{...p,y:0}}:null};
  assert.equal(nav.nearest({...eye,y:eye.y-1.65}),null);
  assert.equal(cameraFloor(nav,eye,1.65).point.y,0);
  assert.equal(cameraFloor({nearest:()=>({point:{y:.78}})},eye,1.65),null);
});

test('wait for agreement, reject a jump and expire stale labels',()=>{
  const tracker=init();
  assert.equal(tracker.observe(fix(0)),false);
  assert.equal(tracker.current(upright,100),null);
  assert.equal(tracker.observe(fix(250,.05)),true);
  assert.equal(tracker.observe(fix(500,4)),false);
  assert.equal(tracker.current(upright,510).position[0],.05);
  assert.equal(tracker.current(upright,1000).estimated,true);
  assert.equal(tracker.current(upright,1660),null);
  assert.equal(tracker.observe({...fix(1800,4),inliers:8}),false);
  assert.equal(tracker.observe(fix(2600,4)),false);
  assert.equal(tracker.observe(fix(2900,4)),true);
  assert.equal(tracker.current(upright,3000).position[0],4);
});

test('relative motion carries the visual heading through a turn without a compass',()=>{
  const tracker=init();
  tracker.observe(fix(0)); tracker.observe(fix(200));
  const facing=tracker.current(orientation(-90,90,0),250).rotation[2];
  assert.ok(facing[0]>.9999);
  assert.equal(tracker.current(null,800),null);
});

test('manual mode is always marked as an estimate, and reset removes it',()=>{
  const tracker=init();
  assert.equal(tracker.align(null,0,480,640),false);
  assert.ok(tracker.align(upright,0,480,640));
  assert.ok(tracker.current(upright,300).estimated);
  tracker.reset();
  assert.equal(tracker.current(upright,350),null);
});

test('weak geometry and late motion permission cannot keep a stale label on screen',()=>{
  const tracker=init();
  for (const t of [0,300]) {
    assert.equal(tracker.observe({...fix(t),inliers:15,rms:1.36}),false);
    assert.equal(tracker.observe({...fix(t),rms:1.9}),false);
  }
  tracker.observe({...fix(600),sensor:null});
  assert.ok(tracker.observe({...fix(900),sensor:null}));
  assert.ok(tracker.current(null,1100));
  assert.equal(tracker.current(upright,1401),null);
});

test('hide a failed sensor-free fix at once and reject a large change of lens',()=>{
  const tracker=init();
  tracker.observe(fix(0));
  tracker.observe(fix(240));
  assert.equal(tracker.observe({...fix(480),focal:460}),false);
  assert.equal(tracker.current(null,490),null);
  assert.equal(tracker.current(upright,490).estimated,true);
  assert.ok(tracker.observe(fix(720)));
  tracker.observe(null);
  assert.equal(tracker.current(null,790),null);
});
