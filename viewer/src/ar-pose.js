// Robustly fit a calibrated SfM view to the current camera. All fitting is in
// the local coordinates of that view. No north, step count or entrance prior.
import { multiply, rotate, subtract, transpose } from './ar-camera.js';

function solve(rows) {
  const n = rows.length;
  for (let i=0; i<n; i++) {
    let pivot=i;
    for (let k=i+1; k<n; k++) if (Math.abs(rows[k][i])>Math.abs(rows[pivot][i])) pivot=k;
    [rows[pivot],rows[i]]=[rows[i],rows[pivot]];
    const diag=rows[i][i];
    if (Math.abs(diag)<1e-10) return null;
    for (let j=i;j<=n;j++) rows[i][j]/=diag;
    for (let k=0;k<n;k++) if (k!==i) {
      const f=rows[k][i];
      for (let j=i;j<=n;j++) rows[k][j]-=f*rows[i][j];
    }
  }
  return rows.map(row=>row[n]);
}

function rotationStep(x,y,z) {
  const c=Math.cos, s=Math.sin;
  return multiply([[c(z),-s(z),0],[s(z),c(z),0],[0,0,1]],multiply(
    [[c(y),0,s(y)],[0,1,0],[-s(y),0,c(y)]], [[1,0,0],[0,c(x),-s(x)],[0,s(x),c(x)]]));
}

function project(pose,m) {
  const [x,y,z]=rotate(pose.rotation,subtract(m.point,pose.position));
  return [x/z,y/z,z];
}

// Gauss-Newton on reprojection error. The optional seventh term estimates
// the phone's focal length, which getUserMedia does not report.
function refine(initial,matches,iterations,lens=false) {
  let pose=initial;
  const n=lens?7:6;
  for (let k=0;k<iterations;k++) {
    const rows=Array.from({length:n},()=>new Float64Array(n+1));
    for (const m of matches) {
      const [u,v,z]=project(pose,m);
      if (!(z>0)) continue;
      const dx=m.u/pose.focal-u, dy=m.v/pose.focal-v;
      const weight=Math.min(1,(k<2 ? .04 : .01)/Math.max(1e-6,Math.hypot(dx,dy)));
      const a=[1/z,0,-u/z,-u*v,1+u*u,-v,u];
      const b=[0,1/z,-v/z,-1-v*v,u*v,u,v];
      for(let i=0;i<n;i++) {
        for(let j=0;j<n;j++) rows[i][j]+=weight*(a[i]*a[j]+b[i]*b[j]);
        rows[i][n]+=weight*(a[i]*dx+b[i]*dy);
      }
    }
    if(lens) rows[6][6]+=.002;
    const delta=solve(rows);
    if (!delta || Math.hypot(...delta.slice(3,6))>0.65) return null;
    const move=rotate(transpose(pose.rotation),delta.slice(0,3));
    pose={position:subtract(pose.position,move),rotation:multiply(rotationStep(...delta.slice(3,6)),pose.rotation),
      focal:pose.focal*Math.exp(delta[6]??0)};
    if (!Number.isFinite(pose.focal)) return null;
    if(Math.hypot(...delta)<1e-6) break;
  }
  return pose;
}

export function consensus(pose, matches, threshold) {
  const good=[];
  for (const m of matches) {
    const [u,v,z]=project(pose,m);
    const error=Math.hypot(u*pose.focal-m.u,v*pose.focal-m.v);
    if (z>0 && error<threshold) good.push({...m,error});
  }
  return good;
}

export function estimatePose(view,matches,width,height,lens=null) {
  if (matches.length<10) return null;
  const size=Math.max(width,height);
  let seed=31847, best=null, group=[];
  const random=()=>((seed=Math.imul(1664525,seed)+1013904223>>>0)/4294967296);
  // Draw from the strongest matches first, widening to include the tail.
  for (let i=0;i<64;i++) {
    const sample=new Set(), pool=Math.min(matches.length,10+i);
    while (sample.size<5) sample.add(matches[Math.floor(random()*pool)]);
    const initial={rotation:view.rotation,position:view.position,focal:lens?.focal ?? size*[.91,1.06,.76][i%3]};
    const pose=refine(initial,sample,5);
    if(!pose) continue;
    const agree=consensus(pose,matches,6);
    if(agree.length>group.length) {best=pose; group=agree;}
    if(group.length>=24 && group.length>matches.length*.6) break;
  }
  if(group.length<9) return null;
  for(const tolerance of [4.5,3.5,3]) {
    best=refine(best,group,6,!lens);
    if (!best || (!lens && (best.focal<size*.58 || best.focal>size*1.5))) return null;
    group=consensus(best,matches,tolerance);
    if(group.length<9) return null;
  }
  // Lots of features on a single repeated texture are not a reliable fix.
  const tiles=new Set(group.map(m=>Math.floor((m.u/width+.5)*4)+4*Math.floor((m.v/height+.5)*4)));
  const span=axis=>Math.max(...group.map(m=>m[axis]))-Math.min(...group.map(m=>m[axis]));
  if(tiles.size<4 || span('u')<width*.28 || span('v')<height*.25) return null;
  const rms=Math.sqrt(group.reduce((sum,m)=>sum+m.error**2,0)/group.length);
  return {...best,width,height,inliers:group.length,rms};
}
