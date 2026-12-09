import { test } from 'node:test';
import assert from 'node:assert/strict';
import { describeRoute } from '../src/route.js';
import {
  wrapAngle, yawOf, rotateYaw, anchorFrames, cameraBearing, compassCalibration, turnTo, createStepCounter, guidance, travelledAt,
} from '../src/ar-guide.js';

const p = (x, z, y = 0) => ({ x, y, z });
const near = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) < eps, `${a} != ${b}`);
const deg = d => d * Math.PI / 180;
// Walk 4 m along +x, turn left (towards -z with +y up), walk 3 m (the same route as route.test.js).
const leftTurn = [p(0, 0), p(4, 0), p(4, -3)];

test('angles wrap into (-pi, pi]', () => {
  near(wrapAngle(3 * Math.PI), Math.PI);
  near(wrapAngle(-Math.PI), Math.PI);
  near(wrapAngle(deg(370)), deg(10));
});

test('yaw convention matches the walker: +z is 0, +x is +90 degrees, rotation keeps that', () => {
  near(yawOf({ x: 0, z: 1 }), 0);
  near(yawOf({ x: 1, z: 0 }), deg(90));
  const v = rotateYaw({ x: 0, z: 1 }, deg(90));
  near(v.x, 1); near(v.z, 0);
});

test('anchoring maps the start pose and keeps the route shape, both ways', () => {
  const frames = anchorFrames({ nav: p(0, 0), navYaw: yawOf({ x: 1, z: 0 }), ar: p(10, 5, -1.4), arYaw: 0 });
  const start = frames.toAR(p(0, 0));
  near(start.x, 10); near(start.z, 5); near(start.y, -1.4);
  // 4 m ahead in the reconstruction is 4 m ahead of the phone (+z in this AR frame).
  const ahead = frames.toAR(p(4, 0));
  near(ahead.x, 10); near(ahead.z, 9);
  // The left turn stays a left turn: +x in AR is yaw +90 from +z... ahead then towards AR +x.
  const corner = frames.toAR(p(4, -3));
  near(corner.x, 13); near(corner.z, 9);
  const back = frames.toNav(corner);
  near(back.x, 4); near(back.z, -3);
});

test('camera bearing from device orientation: upright phone facing north, west, east', () => {
  near(cameraBearing(0, 90, 0), 0, 1e-9);
  near(cameraBearing(90, 90, 0), deg(-90), 1e-9);   // alpha grows counter-clockwise: top towards west
  near(cameraBearing(270, 90, 0), deg(90), 1e-9);
  near(cameraBearing(0, 60, 0), 0, 1e-9);           // tilt does not change the bearing
});

test('compass calibration: turning right on the compass turns right in the walking frame', () => {
  const navYaw = deg(30);
  const cal = compassCalibration(navYaw, deg(100));
  near(cal.yawFromBearing(deg(100)), navYaw);
  near(cal.yawFromBearing(deg(190)), wrapAngle(navYaw - deg(90)));   // 90 degrees clockwise
  // Facing +x (yaw 90) with the target towards -z (yaw 180): the target is on the left, so turn left (< 0).
  assert.ok(turnTo(deg(180), deg(90)) < 0);
  assert.ok(turnTo(deg(0), deg(90)) > 0);
});

test('step counter counts walking bounces, not noise, and keeps a minimum gap', () => {
  const counter = createStepCounter();
  let t = 0, counted = 0;
  for (let i = 0; i < 400; i++, t += 0.02) {       // 8 s at 50 Hz, 2 bounces per second
    const magnitude = 9.81 + 3 * Math.sin(2 * Math.PI * 2 * t);
    if (counter.push(magnitude, t)) counted++;
  }
  assert.ok(counted >= 14 && counted <= 17, `counted ${counted}`);
  const still = createStepCounter();
  for (let i = 0; i < 200; i++) assert.equal(still.push(9.81 + 0.2 * Math.sin(i), i * 0.02), false);
});

test('guidance gives the next turn and arrival along the route', () => {
  const { steps } = describeRoute(leftTurn);
  const start = guidance(leftTurn, steps, 0);
  assert.equal(start.next.type, 'left');
  near(start.toNext, 4, 1e-6);
  near(start.remaining, 7, 1e-6);
  assert.equal(start.arrived, false);
  const after = guidance(leftTurn, steps, 5);
  assert.equal(after.next.type, 'arrive');
  near(after.target.z, -3, 1e-6);   // look-ahead clamps at the destination
  assert.equal(guidance(leftTurn, steps, 6.5).arrived, true);
  near(travelledAt(leftTurn, p(4.2, -1), 4).travelled, 5, 1e-6);
});
