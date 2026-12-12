import {Vector3} from 'three';
import {alignYaw, dot, multiply, subtract, transpose} from './ar-camera.js';

// A hand-held camera can be well below the eye height of the virtual walker.
// Probe vertically only, with the usual tight horizontal snap. Avoid tabletops.
export function cameraFloor(navigation,eye,eyeHeight) {
  for(const height of [eyeHeight,1.25,1.75]) {
    const floor=navigation.nearest({...eye,y:eye.y-height});
    if(!floor) continue;
    const drop=eye.y-floor.point.y;
    if(drop>=Math.min(1,eyeHeight-.1) && drop<=2.1) return floor;
  }
  return null;
}

// Orientation is sampled at exposure time. Correct for turns during the
// worker's solve as well as turns between fixes. Absolute north isn't needed.
export function followTurn(pose, sensor) {
  return pose.sensor && sensor ? multiply(multiply(sensor, transpose(pose.sensor)), pose.rotation) : pose.rotation;
}

function agrees(previous, current) {
  const elapsed = Math.max(0, current.time-previous.time)/1000;
  const delta = Math.hypot(...subtract(previous.position,current.position));
  const predicted = followTurn(previous,current.sensor);
  return delta < .3 + 1.9*elapsed && dot(predicted[2],current.rotation[2]) > Math.cos((current.sensor ? 12 : 35)*Math.PI/180)
    && Math.abs(previous.focal/current.focal-1)<.07;
}

export function createTracker({startNav,startYaw,eyeHeight,navigation}) {
  let fix=null, pending=null, steps=0, lost=false;
  return {
    reset() { fix=pending=null; steps=0; lost=false; },
    align(sensor,time,width,height) {
      if (!sensor || !height || !width || Math.abs(sensor[2][1])>.92) return false;
      fix={sensor,time,position:[startNav.x,startNav.y+eyeHeight,startNav.z],
        rotation:alignYaw(sensor,startYaw),manual:true,width,height,focal:.9*Math.max(width,height)};
      steps=0; pending=null; lost=false;
      return true;
    },
    observe(pose) {
      lost=true;
      // On the classroom replay, a 15-point fit with just 1.36 px residual
      // misplaced nearby markers by 8 degrees. Require support beyond a
      // single cluster even when the reprojection residual is small.
      if (!pose || pose.inliers<20 || pose.rms>1.8 || pose.rotation[1][1]>-.35) return false;
      // A new location requires two observations. One stray pose in a row
      // of similar doors must never teleport the visitor.
      const prior = fix && !fix.manual && pose.time-fix.time<1400 && agrees(fix,pose);
      if (!prior && !(pending && pose.time-pending.time<1500 && agrees(pending,pose))) {
        pending=pose;
        return false;
      }
      fix=pose; pending=null; steps=0; lost=false;
      return true;
    },
    step(sensor,time) {
      if (!fix || !sensor || time-fix.time<180 || (!fix.manual && time-fix.time>1200)) return;
      const [x,,z]=followTurn(fix,sensor)[2], d=Math.hypot(x,z);
      if (d<.35) return;
      const foot=cameraFloor(navigation,{x:fix.position[0],y:fix.position[1],z:fix.position[2]},eyeHeight);
      if (!foot) return;
      const oldY=foot.point.y;
      navigation.move(foot,new Vector3(.68*x/d,0,.68*z/d));
      fix.position=[foot.point.x,fix.position[1]+foot.point.y-oldY,foot.point.z];
      steps++;
    },
    current(sensor,time) {
      if (!fix) return null;
      const age=time-fix.time;
      const tracking=fix.sensor && sensor;
      if (fix.manual ? steps>8 || !sensor : tracking ? age>1400 : lost || age>500) return null;
      return {...fix,rotation:followTurn(fix,sensor),estimated:fix.manual || lost || steps>0 || age>650};
    },
  };
}
