import {rotate,transpose} from './ar-camera.js';
import {validateVenue,upsertPoi} from './venue.js';

// Inverse of cameraProjector, including cover cropping and asymmetric XR optics.
// Use the room's first actual surface along this ray. A floor guess is not a tag.
export function pickTag(walk,pose,width,height,x,y) {
  if(!pose || pose.manual || pose.estimated || !width || !height) return null;
  const scale=Math.max(width/pose.width,height/pose.height);
  const u=(x-width/2)/scale+pose.width/2-(pose.cx??pose.width/2);
  const v=(y-height/2)/scale+pose.height/2-(pose.cy??pose.height/2);
  const direction=rotate(transpose(pose.rotation),[u,v*(pose.aspect??1),pose.focal]);
  const norm=Math.hypot(...direction);
  if(!norm) return null;
  const hit=walk.pickFrom(pose.position,direction.map(d=>d/norm));
  return hit && hit.distance>=.2 && hit.distance<=12 ? hit:null;
}

export function canTag(scene,origin) {
  if(!scene?.saveKey || !scene.saveUrl) return false;
  const url=new URL(scene.saveUrl,origin);
  return url.origin===origin && url.pathname==='/scene/venue.json';
}

// The server authorises the write. Never cache or expose the key in the AR layer.
// Refuse a stale whole-file replacement, including delayed reads after a recent save.
export async function saveARTag(scene,current,name,position,origin,send=fetch) {
  if(!canTag(scene,origin)) throw Error('Open the editor link to save places.');
  const url=new URL(scene.saveUrl,origin);
  const latest=await send(url,{cache:'no-store',redirect:'error'});
  if(!latest.ok) throw Error('Could not check the current places. Try again.');
  const venue=validateVenue(await latest.json());
  if(JSON.stringify(venue)!==JSON.stringify(validateVenue(current)))
    throw Error('Places have changed. Reload the editor before adding another tag.');
  const next=upsertPoi(venue,{name:name.trim(),position,level:venue.levels[0].id,category:'info'});
  const response=await send(url,{method:'PUT',redirect:'error',headers:{
    'Content-Type':'application/json',Authorization:'Bearer '+scene.saveKey,
  },body:JSON.stringify(next)});
  if(response.status===403) throw Error('The editor key was refused. Open the current editor link.');
  if(!response.ok || !(await response.text()).startsWith('Saved ')) throw Error('Could not save this tag. Check the connection and try again.');
  return next;
}
