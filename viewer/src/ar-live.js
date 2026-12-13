import {turnTo,yawOf} from './ar-guide.js';
import {pathLength,pointAt} from './route.js';

const gap=(a,b)=>Math.hypot(a.x-b.x,a.z-b.z);

// Pathfinding runs a few times per second. Recompute this first leg on
// every frame, including turns in place, backtracking and the last metre.
export function liveDirection(path,eye,forward,place,blocked=false) {
  const end=path.at(-1), target=place??end;
  const points=[eye,...path.slice(1)];
  if(points.length===1) points.push(end);
  const remaining=pathLength(points);
  const near=remaining<.75;
  const range=gap(eye,target);
  const arrived=near && !blocked && range<1.35;
  // Don't point diagonally through an obstacle just before a bend.
  const corner=points.find((p,i)=>i && gap(eye,p)>.22);
  const look=near ? target : pointAt(points,Math.min(.95,corner?gap(eye,corner):remaining)).point;
  const angle=turnTo(yawOf({x:look.x-eye.x,z:look.z-eye.z}),yawOf(forward));
  const turn=Math.abs(angle)>2.55?'Turn around':Math.abs(angle)>.55?(angle>0?'Turn right':'Turn left'):null;
  const cue=near && blocked?'Nearby · view blocked':turn && (!arrived || range>.4)?turn:
    arrived?'Near destination':near?'Look ahead':'Follow the arrows';
  return {remaining:near?range:remaining,angle,cue,near,arrived};
}

export function routeDistance(metres) {
  return metres<10?metres.toFixed(1)+' m':Math.round(metres)+' m';
}
