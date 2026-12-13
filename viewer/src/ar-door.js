// Crossing requires signed motion through the doorway, not just proximity,
// turning around, walking past the wall, or matching the room on the far side.
export function doorTracker() {
  let armed=null, lastSeen=-Infinity;
  return (doors,eye,time,automatic)=>{
    if(!eye || time-lastSeen>1400) armed=null;
    if(!eye) return null;
    lastSeen=time;
    let near=null;
    for(const door of doors) {
      const {spot,outward}=door.doorway, centre=door.centre??spot;
      const x=eye.x-centre.x,z=eye.z-centre.z;
      const d=Math.hypot(x,z);
      if(d>1.45 || Math.abs(x*outward.z-z*outward.x)>.73 ||
          eye.y-spot.y<.65 || eye.y-spot.y>2.25 || d>= (near?.d??Infinity)) continue;
      near={door,d,along:x*outward.x+z*outward.z};
    }
    if(!near) {armed=null;return null;}
    const {door,along}=near;
    if(!automatic || door.door!==armed) armed=null;
    if(automatic && along<-.28) armed=door.door;
    return {door,crossed:armed===door.door && along>.12};
  };
}

// A remote id stays qualified while crossing intermediate rooms. A room
// destination is complete at entry. Don't reuse an old room's local id.
export function nextGoal(goal,room,entries) {
  if(!goal?.id?.includes('/')) return null;
  const prefix=room+'/';
  if(!goal.id.startsWith(prefix)) return {name:goal.name,id:goal.id};
  const entry=entries.get(goal.id.slice(prefix.length));
  return entry?{name:entry.place.name,id:entry.place.id,point:entry.target?.point}:null;
}
