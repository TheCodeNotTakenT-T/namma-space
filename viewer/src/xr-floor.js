// Floor-only fallback. Ignore walls, raised furniture, unstable hits and
// hits that have gone stale since the user last saw the ring.
export function floorFinder() {
  let last=-Infinity, since=0, level;
  return {
    reset(){level=undefined;last=-Infinity;},
    update(hits,eye,now) {
      const floor=hits.filter(m=>m && m[5]>.94 && eye[1]-m[13]>=.85 && eye[1]-m[13]<=2.15 &&
        Math.hypot(eye[0]-m[12],eye[2]-m[14])<=3).sort((a,b)=>a[13]-b[13])[0];
      if(!floor) return null;
      if(now-last>220 || Math.abs(level-floor[13])>.065 || level===undefined) {
        since=now;level=floor[13];
      }
      last=now;
      return now-since>=100?floor:null;
    },
  };
}

export function floorCue({elapsed,failed,noImage,ready,map}) {
  const manual=failed || elapsed>=6500 || (noImage && elapsed>=2500);
  const title=!map?'No camera map':failed?'Map unavailable':noImage && manual?'Camera image unavailable':
    manual?'No visual match':'Finding your position';
  const hint=!manual ? elapsed<2800?'Face a doorway or furniture. Hold still.':'Try a different angle with detail on both sides.':
    ready?'Manual estimate only. Stand at the 3D start, face the same way and tap Place.':
    elapsed<10000?'Move sideways slowly. Aim at the floor near a wall.':
    'Try a textured floor edge or switch to Camera AR.';
  return {title,hint,offer:manual,place:manual && ready};
}
