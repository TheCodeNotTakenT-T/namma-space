import {anchorFrames, wrapAngle} from './ar-guide.js';
import {dot, multiply, subtract, xyz, yawMatrix} from './ar-camera.js';

const point=([x,y,z])=>({x,y,z});
const yaw=({rotation:[,,[x,,z]]})=>Math.atan2(x,z);
const distance=(a,b)=>Math.hypot(...subtract(a,b));

// XR matrices are column-major, with up and back instead of down and forward.
// Copy the values now. XRView and the camera texture only live for this frame.
export function xrSample(view) {
  const m=view.transform.matrix, p=view.projectionMatrix;
  const camera=view.camera;
  const scale=camera ? 448/Math.max(camera.width,camera.height) : 1;
  const width=camera ? Math.round(camera.width*scale) : 448;
  const height=camera ? Math.round(camera.height*scale) : Math.round(width*p[0]/p[5]);
  const focal=p[0]*width/2;
  return {width,height,focal,aspect:focal/(p[5]*height/2),cx:width*(1-p[8])/2,cy:height*(1+p[9])/2,
    position:[m[12],m[13],m[14]], rotation:[[m[0],m[1],m[2]],[-m[4],-m[5],-m[6]],[-m[8],-m[9],-m[10]]]};
}

export function inNavigation(pose,walk) {
  return pose && {...pose,position:walk.toNav(pose.position).toArray(),rotation:pose.rotation.map(walk.axisToNav)};
}

export function navCamera(frames,sample) {
  return {...sample,position:xyz(frames.toNav(point(sample.position))),
    rotation:multiply(sample.rotation,yawMatrix(frames.turn))};
}

// The matching worker can take longer than a step. Estimate a transform
// between worlds at exposure, then apply it to the *current* XR camera.
export function createXRAnchor() {
  let anchor=null, candidate=null, uncertain=false;
  const framesAt=(position,turn,sample)=>anchorFrames({
    nav:point(position),navYaw:0,ar:point(sample.position),arYaw:turn});
  return {
    reset(){anchor=candidate=null; uncertain=false;},
    manual(frames){anchor={frames,manual:true};candidate=null;uncertain=false;},
    observe(fix,sample,time) {
      if(!fix || fix.inliers<20 || fix.rms>1.8 || Math.abs(fix.rotation[2][1])>.88 ||
          !fix.position.every(Number.isFinite)) return false;
      const turn=wrapAngle(yaw(sample)-yaw(fix));
      const frames=framesAt(fix.position,turn,sample);
      const expected=navCamera(frames,sample);
      if(!expected.rotation.every((row,i)=>dot(row,fix.rotation[i])>.988)) return false;
      const agrees=(a,age)=>a && !a.manual && time>a.time && time-a.time<=age &&
        Math.abs(wrapAngle(a.frames.turn-turn))<.105 &&
        distance(xyz(a.frames.toNav(point(sample.position))),fix.position)<.26;
      const continuous=agrees(anchor,8000);
      if(!continuous && !agrees(candidate,1550)) {
        candidate={frames,time};
        if(anchor && !anchor.manual) uncertain=true;
        return false;
      }
      const prior=continuous?anchor:candidate;
      const predicted=xyz(prior.frames.toNav(point(sample.position)));
      const weight=continuous && time-prior.time<1200 ? .38 : .65;
      const blended=predicted.map((p,i)=>p+weight*(fix.position[i]-p));
      const angle=prior.frames.turn+weight*wrapAngle(turn-prior.frames.turn);
      anchor={frames:framesAt(blended,angle,sample),time,position:sample.position};
      candidate=null; uncertain=false;
      return true;
    },
    current(sample,time) {
      if(!anchor || uncertain) return null;
      const {frames,manual}=anchor;
      const age=time-anchor.time, moved=manual?0:distance(sample.position,anchor.position);
      if(!manual && (age>15000 || moved>5)) return null;
      const confident=!manual && age<=5500 && moved<=2.5;
      return {frames,confident,pose:{...navCamera(frames,sample),manual,estimated:!confident}};
    },
  };
}
