import test from 'node:test';
import assert from 'node:assert/strict';
import {floorFinder,floorCue} from '../src/xr-floor.js';
const m=(y,up=1,z=-1)=>Object.assign(Array(16).fill(0),{5:up,13:y,14:z});
const eye=[0,1.45,0];
test('the lower ray finds stable floor while the centre sees a wall or tabletop',()=>{
  const f=floorFinder();
  for(const t of [0,80,160]) assert.equal(f.update([m(0,0),m(.84),m(0,1,-5)],eye,t),null);
  const hit=m(.01);
  for(const t of [200,250]) assert.equal(f.update([m(.9),hit],eye,t),null);
  assert.equal(f.update([m(0,0),hit],eye,310),hit);
  assert.equal(f.update([],eye,330),null);
  assert.equal(f.update([m(.2)],eye,400),null);
  assert.equal(f.update([m(.2)],eye,750),null);
});
test('floor suggestions advance without making a plane a prerequisite for visual matching',()=>{
  const cue=(elapsed,extra={})=>floorCue({elapsed,map:true,noImage:false,failed:false,ready:false,...extra});
  assert.equal(cue(1000,{ready:true}).place,false);
  assert.match(cue(3000).hint,/angle/);
  assert.match(cue(3500,{noImage:true}).hint,/sideways/);
  assert.match(cue(11000).hint,/Camera AR/);
  assert.equal(cue(7000,{ready:true}).place,true);
  assert.equal(cue(0,{failed:true,ready:true}).place,true);
});
