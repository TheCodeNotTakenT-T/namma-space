import test from 'node:test';
import assert from 'node:assert/strict';
import { orientation, alignYaw, cameraProjector, floorArrow } from '../src/ar-camera.js';

const near = (a,b) => assert.ok(Math.abs(a-b)<1e-6, `${a} vs ${b}`);
const view = (rotation,w=360,h=640) => cameraProjector({position:[0,1.5,0], rotation, focal:500,width:480,height:640},w,h);

test('a cropped portrait camera puts the right-hand landmark and floor at the correct pixels',()=>{
  const project = view(orientation(0,90,0));
  const p = project({x:1,y:1.5,z:-4});
  near(p.x,305); near(p.y,320);
  near(project({x:0,y:0,z:-4}).y,507.5);
  assert.equal(project({x:0,y:0,z:4}),null);
  assert.equal(project({x:2,y:1,z:-4}).visible,false);
  const arrow = floorArrow({point:{x:0,y:0,z:-4},direction:{x:0,z:-1}},project);
  near(arrow[0].x,180);
  assert.ok(arrow[0].y<arrow[3].y);
});

test('pitch, relative yaw and screen rotation do not become lateral drift',()=>{
  const tilted = view(orientation(0,60,0));
  near(tilted({x:0,y:0,z:-1.5*Math.sqrt(3)}).y,320);
  const east = view(alignYaw(orientation(73,90,0),Math.PI/2));
  near(east({x:3,y:1.5,z:0}).x,180);
  const landscape = view(orientation(90,0,-90,90),640,480);
  near(landscape({x:0,y:1.5,z:-4}).x,320);
  assert.ok(landscape({x:0,y:0,z:-4}).y>240);
});
