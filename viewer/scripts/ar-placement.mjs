// node viewer/scripts/ar-placement.mjs output/ar-walk [--before] [--other=output/ar-room] [--portrait] [--focal=420] [--drift] [--single]
// Known cameras from tests/ar_views.py. No network, scene contents or photos in the log.
import {upright} from './ar-upright.mjs';
import fs from 'node:fs';
import {createMatcher} from '../src/ar-match.js';
import {cameraProjector, multiply, rotate, subtract, yawMatrix, xyz} from '../src/ar-camera.js';
import {createTracker} from '../src/ar-track.js';
import {anchorFrames, yawOf, rotateYaw} from '../src/ar-guide.js';

const root=process.argv[2], before=process.argv.includes('--before');
const other=process.argv.find(x=>x.startsWith('--other='))?.slice(8);
const read=(name,dir=other??root)=>fs.readFileSync(dir+'/'+name);
const refs=JSON.parse(read('truth.json')), map=JSON.parse(read('ar.json',root));
const match=createMatcher(map,{useNeighbours:!before && !process.argv.includes('--single')});
const focal=Number(process.argv.find(x=>x.startsWith('--focal='))?.slice(8)??360);
const xr=before?null:(await import('../src/xr-anchor.js')).createXRAnchor();
const tracker=createTracker({});
const nav=([x,y,z])=>[x,-y,-z];
const inRoom=p=>p && {...p,position:nav(p.position),rotation:p.rotation.map(nav)};
const vec=([x,y,z])=>({x,y,z});
const cm=(a,b)=>100*Math.hypot(...subtract(xyz(a),xyz(b)));
const summary=a=>[.5,.9,1].map(q=>a.length?+a.sort((a,b)=>a-b)[Math.floor((a.length-1)*q)].toFixed(2):null);
const data={xr:{shown:0,beacon:[],pins:[]},camera:{shown:0,beacon:[],pins:[]}};
const drift=[], frozen=[], times=[];
let actual, manual, pins, beacon;
for(const [i,original] of refs.entries()) {
  let ref=original,pixels=read(i+'.gray');
  if(process.argv.includes('--portrait')) ({ref,pixels}=upright(ref,pixels,focal));
  const now=(ref.frame??i)*1000/3;
  const ideal=inRoom(ref), eye=vec(ideal.position), yaw=yawOf(vec(ideal.rotation[2]));
  const first=ref.frame==null || ref.frame!==refs[i-1]?.frame+1;
  if(first) {
    tracker.reset(); xr?.reset();
    // A fixed destination and three tags for each uninterrupted walk.
    const at=(x,y,z)=>{const d=rotateYaw({x,y,z},yaw);return {x:eye.x+d.x,y:eye.y+y,z:eye.z+d.z};};
    beacon=at(0,-1.5,2.6);
    pins=[at(-.35,.05,2),at(0,-.15,2.6),at(.6,-.25,3.5)];
    actual=anchorFrames({nav:eye,navYaw:yaw,ar:{x:2,y:.2,z:-3},arYaw:.73});
    // The 3D entrance is one metre ahead of the real eye, turned 20 degrees.
    manual=anchorFrames({nav:at(0,0,1),navYaw:yaw+Math.PI/9,ar:actual.toAR(eye),arYaw:.73});
  }
  const pose=inRoom(match(pixels,ref.width,ref.height));
  const lens={width:ref.width,height:ref.height,focal:ref.focal,cx:ref.width/2,cy:ref.height/2};
  const start=performance.now();
  const fixed=xr && inRoom(match(pixels,ref.width,ref.height,lens));
  if(xr) times.push(performance.now()-start);
  const sample={...lens,position:xyz(actual.toAR(eye)),rotation:multiply(ideal.rotation,yawMatrix(-actual.turn))};
  for(const t of ref.frame==null?[now-260,now]:[now]){
    tracker.observe(pose && {...pose,time:t});
    xr?.observe(fixed,sample,t);
  }
  const camera=tracker.current(null,now);
  const result=xr?.current(sample,now);
  const frames=before?manual:result?.confident?result.frames:null;
  if(frames) {
    data.xr.shown++;
    data.xr.beacon.push(cm(frames.toAR(beacon),actual.toAR(beacon)));
    if(!before) for(const p of pins) data.xr.pins.push(cm(frames.toAR(p),actual.toAR(p)));
  }
  // Repeat the last image of a stationary pair while the tracking frame
  // slowly drifts. Compare the same visual fixes with and without updates.
  if(process.argv.includes('--drift') && frames && !before && ref.frame==null) {
    for(let k=1;k<=12;k++) {
      const origin=actual.toAR(eye);
      origin.x+=k*.02;
      const shifted=anchorFrames({nav:eye,navYaw:yaw,ar:origin,arYaw:.73+k*Math.PI/720});
      const current={...sample,position:xyz(origin),rotation:multiply(ideal.rotation,yawMatrix(-shifted.turn))};
      const t=now+k*330;
      xr.observe(fixed,current,t);
      const corrected=xr.current(current,t);
      if(!corrected?.confident) throw Error('Lost a previously fixed camera');
      if(k===12) {
        drift.push(cm(corrected.frames.toAR(beacon),shifted.toAR(beacon)));
        frozen.push(cm(frames.toAR(beacon),shifted.toAR(beacon)));
      }
    }
  }
  if(camera && (before || !camera.estimated)) {
    data.camera.shown++;
    const project=cameraProjector(camera,ref.width,ref.height);
    // Miss in the plane through each target perpendicular to the true optical axis.
    for(const p of [beacon,...pins]) {
      const [u,v,d]=rotate(ideal.rotation,subtract(xyz(p),ideal.position));
      if(d<=.15) continue;
      const hit=project(p);
      if(!hit) continue;
      data.camera[p===beacon?'beacon':'pins'].push(100*Math.hypot(
        (hit.x-ref.width/2)*d/ref.focal-u,(hit.y-ref.height/2)*d/ref.focal-v));
    }
  }
}
console.log('queries',refs.length,'cm median / p90 / worst',before?'before':'after');
for(const [mode,row] of Object.entries(data)) console.log(mode,row.shown,summary(row.beacon),summary(row.pins));
if(times.length) console.log('XR match ms',summary(times));
if(drift.length) console.log('drift trials',drift.length,'frozen',summary(frozen),'corrected',summary(drift));
if(other && !before && (data.xr.shown || data.camera.shown)) process.exitCode=1;
