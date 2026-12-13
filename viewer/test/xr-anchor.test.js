import test from 'node:test';
import assert from 'node:assert/strict';
import {createXRAnchor,navCamera,xrSample} from '../src/xr-anchor.js';
import {anchorFrames} from '../src/ar-guide.js';
import {cameraProjector} from '../src/ar-camera.js';
const rotation=[[1,0,0],[0,-1,0],[0,0,-1]];
const sample=x=>({rotation,position:[x,1.5,0]});
const fix=x=>({...sample(x),inliers:30,rms:1});
test('a delayed fix belongs to its camera exposure, and a later pair corrects drift',()=>{
  const a=createXRAnchor();
  assert.equal(a.observe(fix(7),sample(0),0),false);
  assert.equal(a.current(sample(0),100),null);
  assert.ok(a.observe(fix(8),sample(1),500));
  assert.equal(a.current(sample(1.5),900).pose.position[0],8.5);
  assert.ok(a.observe(fix(8.6),sample(1.5),1050));
  assert.ok(a.current(sample(1.5),1060).pose.position[0]>8.5);
  assert.equal(a.observe(fix(20),sample(2),1400),false);
  assert.equal(a.current(sample(2),1500),null);
  assert.ok(a.observe(fix(20.1),sample(2.1),1700));
  assert.equal(a.current(sample(2.1),1900).pose.position[0],20.1);
  assert.equal(a.current(sample(2),8000).confident,false);
  assert.equal(a.current(sample(2),17000),null);
  a.reset();assert.equal(a.current(sample(1),2000),null);
});
test('reject weak, inverted and isolated fixes, never trust manual labels',()=>{
  const a=createXRAnchor();
  for(const p of [null,{...fix(2),inliers:19},{...fix(2),rms:2},{...fix(2),rotation:rotation.map(row=>row.map(v=>-v))}])
    assert.equal(a.observe(p,sample(0),0),false);
  a.observe(fix(3),sample(0),500);
  assert.equal(a.current(sample(0),500),null);
  const nav={x:0,y:0,z:0},frames=anchorFrames({nav,ar:nav,navYaw:0,arYaw:0});
  a.manual(frames);assert.equal(a.current(sample(0),900).confident,false);
  assert.deepEqual(navCamera(frames,sample(1)).position,[1,1.5,0]);
});
test('XR camera axes and asymmetric projection reproduce the actual screen pixel',()=>{
  const projectionMatrix=[1.5,0,0,0,0,2,0,0,.1,-.2,0,0,0,0,0,0];
  const matrix=[1,0,0,0,0,1,0,0,0,0,1,0,3,4,5,1];
  const s=xrSample({projectionMatrix,transform:{matrix},camera:{width:800,height:600}});
  const p=cameraProjector(s,800,600)({x:3.5,y:4.4,z:3});
  assert.ok(Math.abs(p.x-510)<.001 && Math.abs(p.y-120)<.001);
  matrix[12]=13;
  assert.equal(s.position[0],3);
});
