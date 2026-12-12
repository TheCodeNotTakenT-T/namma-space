// Run after tests/ar_views.py. Evaluates live code, not a separate Python solver.
import fs from 'node:fs';
import {createMatcher} from '../src/ar-match.js';
import {rotate,subtract,transpose,dot} from '../src/ar-camera.js';

const dir=process.argv[2];
const read=name=>fs.readFileSync(dir+'/'+name);
const map=JSON.parse(read('ar.json')), truth=JSON.parse(read('truth.json'));
const match=createMatcher(map);
const quantile=(values,q)=>values.length?values.slice().sort((a,b)=>a-b)[Math.floor((values.length-1)*q)]:null;
const distance=(a,b)=>Math.hypot(...subtract(a,b));
const baseline=quantile(truth.flatMap(v=>map.views.map(ref=>distance(ref.position,v.position))),.5);
const times=[], stats=[], errors=[], low=[];
for(const [i,ref] of truth.entries()) {
  const t=performance.now(), pose=match(read(i+'.gray'),ref.width,ref.height);
  times.push(performance.now()-t);
  if(!pose) continue;
  const angles=[];
  // Place independent test markers on the known view rays at two scene
  // depths, then compare where the estimated pose draws them in that image.
  for(const depth of [.5*baseline,baseline]) for(const x of [-.25,0,.25]) for(const y of [-.15,0,.21,.29]) {
    const ray=[x*ref.width/ref.focal,y*ref.height/ref.focal,1];
    const p=rotate(transpose(ref.rotation),ray).map((v,k)=>ref.position[k]+depth*v);
    const after=rotate(pose.rotation,subtract(p,pose.position));
    const projected=[after[0]*pose.focal/ref.focal,after[1]*pose.focal/ref.focal,after[2]];
    const cos=dot(ray,projected)/Math.hypot(...ray)/Math.hypot(...projected);
    const error=Math.acos(Math.min(1,Math.max(-1,cos)))*180/Math.PI;
    (y>.2?low:errors).push(error);
    angles.push(error);
  }
  stats.push([i,pose.inliers,pose.rms.toFixed(2),pose.focal.toFixed(1),quantile(angles,.5).toFixed(2),Math.max(...angles).toFixed(2)]);
}
console.log('frame / inliers / rms / focal / median and worst degrees',stats);
const summary=a=>[.5,.9,1].map(q=>quantile(a,q));
console.log({accepted:stats.length,total:truth.length,baseline,labels:summary(errors),lower:summary(low),ms:summary(times),bytes:read('ar.json').length});
