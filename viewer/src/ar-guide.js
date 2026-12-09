/**
 * AR guidance maths, shared by both AR modes (no DOM, no WebXR: tested with node --test).
 *
 * Frames. The walking frame ("nav") is the reconstruction's: metres, +y up, floor near y = 0. A heading there is
 * yaw = atan2(x, z) (walking-tools.js uses the same convention). The AR frame is the phone's world: WebXR's
 * local space in true AR, or only a compass bearing in sensor AR. The user starts AR standing where the viewer
 * shows them and facing the way the viewer looks; that one pose ties the two frames together (`anchorFrames`).
 */
import { pointAt, progressAlong } from './route.js';

const TAU = Math.PI * 2;

/** An angle folded into (-pi, pi]. */
export function wrapAngle(angle) {
  let a = angle % TAU;
  if (a <= -Math.PI) a += TAU;
  if (a > Math.PI) a -= TAU;
  return a;
}

/** Floor yaw of a direction {x, z}, in the walking-frame convention. */
export const yawOf = direction => Math.atan2(direction.x, direction.z);

/** Turn a floor vector by `angle` (yaw grows from +z towards +x). */
export function rotateYaw(v, angle) {
  const c = Math.cos(angle), s = Math.sin(angle);
  return { x: v.x * c + v.z * s, y: v.y ?? 0, z: -v.x * s + v.z * c };
}

/**
 * The transform between the walking frame and an AR frame, from one shared pose: the user stands at `nav`
 * facing `navYaw` in the reconstruction, which is `ar` facing `arYaw` in the AR world. `ar.y` is the real
 * floor height there (true AR: from a floor hit test).
 */
export function anchorFrames({ nav, navYaw, ar, arYaw }) {
  const turn = wrapAngle(arYaw - navYaw);
  return {
    turn,
    toAR(p) {
      const v = rotateYaw({ x: p.x - nav.x, z: p.z - nav.z }, turn);
      return { x: ar.x + v.x, y: ar.y + ((p.y ?? nav.y) - nav.y), z: ar.z + v.z };
    },
    toNav(p) {
      const v = rotateYaw({ x: p.x - ar.x, z: p.z - ar.z }, -turn);
      return { x: nav.x + v.x, y: nav.y + ((p.y ?? ar.y) - ar.y), z: nav.z + v.z };
    },
  };
}

/**
 * Compass bearing (radians clockwise from north) of the phone's camera, from W3C device orientation angles in
 * degrees (alpha about the screen normal, beta front-back tilt, gamma left-right tilt; alpha absolute). Uses
 * the whole rotation, so it holds whether the phone lies flat or is held upright to film.
 */
export function cameraBearing(alpha, beta, gamma) {
  const r = Math.PI / 180;
  const a = alpha * r, b = beta * r, g = gamma * r;
  // The back camera looks along the device's -z axis; rotate it by Rz(alpha) Rx(beta) Ry(gamma) into
  // east-north-up and read its horizontal direction.
  const east = -Math.sin(g) * Math.cos(a) - Math.cos(g) * Math.sin(b) * Math.sin(a);
  const north = -Math.sin(g) * Math.sin(a) + Math.cos(g) * Math.sin(b) * Math.cos(a);
  return wrapAngle(Math.atan2(east, north));
}

/**
 * Walking-frame yaw from a compass bearing. Seen from above, compass bearings turn clockwise and walking-frame
 * yaws counter-clockwise, so the offset is fixed by one calibration pose (`navYaw` faced at `bearing`).
 */
export function compassCalibration(navYaw, bearing) {
  return { yawFromBearing: b => wrapAngle(navYaw - (b - bearing)) };
}

/** Where the arrow on screen should point: radians to turn right (positive) or left to face `targetYaw`. */
export const turnTo = (targetYaw, facingYaw) => wrapAngle(facingYaw - targetYaw);

/**
 * Step counter for sensor AR: a step is a rise of the smoothed acceleration magnitude through `high` after it
 * dipped under `low`, at least `minGap` seconds after the previous one (a brisk walk is ~2 steps per second).
 */
export function createStepCounter({ low = 9.3, high = 10.8, minGap = 0.3, smoothing = 0.25 } = {}) {
  let level = 9.81, armed = false, last = -Infinity, steps = 0;
  return {
    /** Feed one sample (m/s^2 including gravity, time in seconds); returns true on a new step. */
    push(magnitude, time) {
      level += (magnitude - level) * smoothing;
      if (level < low) armed = true;
      if (armed && level > high && time - last >= minGap) {
        armed = false; last = time; steps += 1;
        return true;
      }
      return false;
    },
    get steps() { return steps; },
  };
}

/**
 * Guidance at one moment: where to look (a point `lookAhead` metres further along), the next instruction and
 * what is left. `travelled` is metres along the route; `steps` is describeRoute(...).steps.
 */
export function guidance(points, steps, travelled, { lookAhead = 2 } = {}) {
  const total = points.length > 1 ? (steps.at(-1)?.at ?? 0) : 0;
  const ahead = pointAt(points, travelled + lookAhead);
  const next = steps.find(step => step.at > travelled + 0.3) ?? steps.at(-1) ?? null;
  const remaining = Math.max(0, total - travelled);
  return {
    target: ahead.point,
    direction: ahead.direction,
    next,
    toNext: next ? Math.max(0, next.at - travelled) : 0,
    remaining,
    arrived: remaining < 0.75,
  };
}

/** Metres along the route for a position, searching only near the last known progress (keeps loops in order). */
export function travelledAt(points, position, previous = 0) {
  return progressAlong(points, position, { from: previous - 2, to: previous + 6 });
}
