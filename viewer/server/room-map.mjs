import fs from 'node:fs';
import path from 'node:path';
import {createHash} from 'node:crypto';

// Public landmark format emitted by namma/ar_map.py. Do not pass through
// pictures, paths or additional metadata when packaging a building.
const vector=(v,n)=>Array.isArray(v) && v.length===n && v.every(Number.isFinite);
function landmarks(map) {
  return map?.version===1 && Object.keys(map).length===3 &&
    Array.isArray(map.pairs) && map.pairs.length===192 &&
    map.pairs.every(pair=>vector(pair,4) && pair.every(n=>Number.isInteger(n) && Math.abs(n)<=19)) &&
    Array.isArray(map.views) && map.views.length>0 && map.views.length<=128 &&
    map.views.every(v=>Object.keys(v).length===4 && vector(v.position,3) &&
      Array.isArray(v.rotation) && v.rotation.length===3 && v.rotation.every(row=>vector(row,3)) &&
      v.points.length>0 && v.points.length<=720 && v.points.length%3===0 &&
      vector(v.points,v.points.length) && vector(v.codes,v.points.length*2) &&
      v.codes.every(n=>Number.isInteger(n) && n>=0 && n<=0xffffffff));
}

// Both the local library and the offline packager read this same pair.
// Geometry-only imports can use the scene.json and ar.json from their
// original site without overwriting the library manifest or local edits.
export function roomMap(folder,room) {
  if(!room.arMap && !fs.existsSync(path.join(folder,'camera-map'))) return null;
  try {
    const root=fs.realpathSync(folder);
    const read=file=>{
      const dest=fs.realpathSync(path.join(root,room.arMap?'':'camera-map',file));
      const relative=path.relative(root,dest);
      if(relative.startsWith('..') || path.isAbsolute(relative) || fs.statSync(dest).size>8*1024*1024)
        throw Error('Invalid camera map path or size');
      return fs.readFileSync(dest);
    };
    const source=room.arMap?room:JSON.parse(read('scene.json'));
    if(source.coordinateSpace!==room.coordinateSpace || source.splat.sha256!==room.splat.sha256 ||
      source.collision.sha256!==room.collision.sha256 || source.arMap?.file!=='ar.json') return null;
    const bytes=read('ar.json');
    const sha256=createHash('sha256').update(bytes).digest('hex');
    if(sha256!==source.arMap.sha256 || !landmarks(JSON.parse(bytes))) return null;
    return {manifest:{file:'ar.json',sha256},bytes};
  } catch {
    return null; // The optional map must never prevent walking in 3D.
  }
}
