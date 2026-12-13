// Run after tests/ar_views.py. Evaluates live code, not a separate Python solver.
import fs from 'node:fs';
import {createMatcher} from '../src/ar-match.js';
import {rotate,subtract,transpose,dot,cameraProjector,floorArrow} from '../src/ar-camera.js';
import {createTracker} from '../src/ar-track.js';

const dir=process.argv[2];
const read=name=>fs.readFileSync(dir+'/'+name);
const map=JSON.parse(read('ar.json')), truth=JSON.parse(read('truth.json'));
const match=createMatcher(map);
const quantile=(values,q)=>values.length?values.slice().sort((a,b)=>a-b)[Math.floor((values.length-1)*q)]:null;
const distance=(a,b)=>Math.hypot(...subtract(a,b));
const baseline=quantile(truth.flatMap(v=>map.views.map(ref=>distance(ref.position,v.position))),.5);
const times=[], stats=[], errors=[], low=[], arrows=[];
const nav = ([x,y,z])=>[x,-y,-z];
const camera = p=>({...p, rotation:p.rotation.map(nav),position:nav(p.position)});
const stress=process.argv.includes('--stress');
const portrait=process.argv.includes('--portrait');
const other=process.argv.find(a=>a.startsWith('--other='))?.slice(8);
const queries=other?JSON.parse(fs.readFileSync(other+'/truth.json')):truth;
const tracker=createTracker({});
let carried=0, missedArrows=0;
for(const [i,original] of queries.entries()) {
  const ref={...original};
  let pixels=fs.readFileSync((other??dir)+'/'+i+'.gray');
  if(portrait) {
    // Approximate overlap with a wider upright lens. Outside the real
    // capture repeat the border pixel, which carries no new scene detail.
    const width=252,height=448,focal=360;
    const sample=(x,y)=>pixels[Math.max(0,Math.min(ref.height-1,y))*ref.width+
      Math.max(0,Math.min(ref.width-1,x))];
    pixels=Uint8Array.from({length:width*height},(_,j)=>{
      const x=(j%width+.5-width/2)*ref.focal/focal+ref.width/2-.5;
      const y=(Math.floor(j/width)+.5-height/2)*ref.focal/focal+ref.height/2-.5;
      const u=Math.floor(x),v=Math.floor(y),dx=x-u,dy=y-v;
      return Math.round((1-dy)*((1-dx)*sample(u,v)+dx*sample(u+1,v))+
        dy*((1-dx)*sample(u,v+1)+dx*sample(u+1,v+1)));
    });
    Object.assign(ref,{width,height,focal});
  }
  if(stress) {
    const cut=Math.round(ref.width*.1);
    const w=ref.width-2*cut;
    pixels=Uint8Array.from({length:w*ref.height},(_,j)=>{
      const src=Math.floor(j/w)*ref.width+j%w+cut;
      return Math.min(255,Math.round(pixels[src]*1.2+15));
    });
    ref.width=w;
  }
  const t=performance.now();
  let pose=match(pixels,ref.width,ref.height);
  times.push(performance.now()-t);
  if(ref.frame!==undefined) {
    // Replay successive video frames at 3 Hz, with no inertial readings.
    if(ref.frame!==queries[i-1]?.frame+1) tracker.reset();
    const time=ref.frame*1000/3;
    const fresh=tracker.observe(pose && {...camera(pose),time});
    const shown=tracker.current(null,time);
    if(!shown) continue;
    if(!fresh) carried++;
    pose=camera(shown); // navigation back to raw
  } else {
    if(!pose) continue;
    tracker.reset();
    // A stationary pair tests acceptance and projection, not tracking latency.
    tracker.observe({...camera(pose),time:0});
    if(!tracker.observe({...camera(pose),time:300})) continue;
  }
  if(other) {stats.push(i); continue;}
  const angles=[];
  const actual=camera(pose), expected=camera(ref);
  const project=cameraProjector(actual,ref.width,ref.height);
  const rayAt=p=>[p.x-ref.width/2,p.y-ref.height/2,ref.focal];
  const separation=(a,b)=>Math.acos(Math.min(1,Math.max(-1,
    dot(a,b)/Math.hypot(...a)/Math.hypot(...b))))*180/Math.PI;
  // Place independent test markers on the known view rays at two scene
  // depths, then compare where the estimated pose draws them in that image.
  for(const depth of [.5*baseline,baseline]) for(const x of [-.25,0,.25]) for(const y of [-.15,0,.21,.29]) {
    const ray=[x*ref.width/ref.focal,y*ref.height/ref.focal,1];
    const p=rotate(transpose(ref.rotation),ray).map((v,k)=>ref.position[k]+depth*v);
    const [nx,ny,nz]=nav(p);
    const projected=project({x:nx,y:ny,z:nz});
    const error=projected ? separation(ray,rayAt(projected)) : 180;
    (y>.2?low:errors).push(error);
    angles.push(error);
  }
  // Compare the actual six projected vertices, using a level floor test
  // plane below the known lens. The offset is relative to scene scale.
  const [x,y,z]=expected.position, [dx,,dz]=expected.rotation[2], len=Math.hypot(dx,dz);
  const direction={x:dx/len,z:dz/len};
  // Reference independently projected from the solve in raw coordinates.
  // A sign or focal-length regression in the viewer must not affect truth.
  const ideal=point=>{
    const [u,v,z]=rotate(ref.rotation,subtract(nav([point.x,point.y,point.z]),ref.position));
    if(z<.15) return null;
    const x=ref.width/2+ref.focal*u/z,y=ref.height/2+ref.focal*v/z;
    return {x,y,visible:x>=0 && y>=0 && x<ref.width && y<ref.height};
  };
  for(const d of [.5,.75,1,1.5]) {
    const point={x:x+direction.x*d*baseline,y:y-.18*baseline,z:z+direction.z*d*baseline};
    const marker={point,direction};
    const a=floorArrow(marker,project), b=floorArrow(marker,ideal);
    if(!b) continue;
    if(!a) {missedArrows++;continue;}
    for(let j=0;j<a.length;j++) {
      arrows.push(separation(rayAt(a[j]),rayAt(b[j])));
    }
  }
  stats.push([i,pose.inliers,pose.rms.toFixed(2),pose.focal.toFixed(1),quantile(angles,.5).toFixed(2),Math.max(...angles).toFixed(2)]);
}
console.log('frame / inliers / rms / focal / median and worst degrees',stats);
const summary=a=>[.5,.9,1].map(q=>quantile(a,q));
console.log({accepted:stats.length,total:queries.length,carried,baseline,labels:summary(errors),lower:summary(low),
  vertices:arrows.length,missedArrows,arrows:summary(arrows),ms:summary(times),bytes:read('ar.json').length});
