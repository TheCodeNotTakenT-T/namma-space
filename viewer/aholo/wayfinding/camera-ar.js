import {cameraProjector, floorArrow, orientation} from '../../src/ar-camera.js';
import {cameraFloor,createTracker} from '../../src/ar-track.js';
import {approach,canStandBeside,floorMarkers} from '../../src/approach.js';
import {createStepCounter} from '../../src/ar-guide.js';
import {liveDirection,routeDistance} from '../../src/ar-live.js';
import {doorTracker,nextGoal} from '../../src/ar-door.js';
import {h, icon} from './dom.js';
import './camera-ar.css';
import {startXR} from './xr.js';
import {tagEditor} from './ar-editor.js';
import {inNavigation} from '../../src/xr-anchor.js';

const label = (element, text) => { if (element.textContent !== text) element.textContent = text; };

export function cameraAR(root, route, close, fallback=null) {
  const xr=Boolean(fallback);
  const {walk}=route;
  let {entries,search,map}=route;
  let navigation=walk.navigation(), eyeHeight=walk.eyeHeight();
  let tracker=createTracker({...route,eyeHeight,navigation});
  const layer=h('section',{class:'cam', 'aria-label':'Camera directions'});
  const video=h('video',{class:'wf-ar-video',playsinline:true,autoplay:true,muted:true});
  video.muted=true;
  const canvas=h('canvas',{class:'cam-floor','aria-hidden':'true'});
  const context=canvas.getContext('2d');
  const input=h('input',{type:'search',placeholder:'Find a place',autocomplete:'off','aria-label':'Find a place'});
  const results=h('div',{class:'cam-results',hidden:true});
  const end=h('button',{type:'button',onclick:()=>choose(null)},'End');
  const instruction=h('strong'), distance=h('span'), turn=h('span',{class:'cam-turn',html:icon('straight',24)});
  const sign=h('div',{class:'cam-sign',hidden:true},turn,h('div',{},instruction,distance),end);
  const status=h('span',{class:'cam-status',role:'status'},'Starting camera…');
  const note=h('p',{},'Allow access to the rear camera.');
  const align=h('button',{type:'button',hidden:true},'Match view');
  const leave=h('button',{type:'button',onclick:close},'Exit AR');
  const pins=h('div',{class:'cam-pins'});
  const header=h('header',{},h('div',{class:'cam-search'},h('span',{html:icon('search',18)}),input,leave),results,sign);
  const doorText=h('span');
  const enter=h('button',{type:'button',hidden:true,onclick:()=>changeRoom(nearDoor)},'Enter');
  const doorway=h('div',{class:'cam-door',hidden:true},doorText,enter);
  header.append(doorway);
  const footer=h('footer',{},h('div',{},status,note),align);
  if(!xr) layer.append(video,canvas);
  layer.append(pins,header,footer);
  root.append(layer);

  let done=false, stream, worker, frame, sensor=null, latestSensor=0, sample=null, ready=false;
  let lastSample=-Infinity, lastDraw=-Infinity, lastRoute=-Infinity, lastVideo=-1;
  let goal=route.goal, path=null, height=0, width=0, visual=Boolean(map), started=0, manual=false;
  let destination=null, onFloor=false, markers=[];
  let detectDoor=doorTracker(), nearDoor=null, crossing=false, until=0, exit=null, waiting=false, failedDoor=null;
  const counter=createStepCounter();
  const sampling=document.createElement('canvas');
  const pixels=sampling.getContext('2d',{willReadFrequently:true});
  const buttons=new Map();
  const editor=route.saveTag && tagEditor(layer,header,route,updated=>{
    if(done) return;
    entries=route.entries=updated.entries;
    search=route.search=updated.search;
    pins.replaceChildren();buttons.clear();
  });
  const currentSensor=()=>performance.now()-latestSensor<1500 ? sensor : null;
  function choose(next) {
    goal=route.goal=next; exit=null;
    input.value='';
    input.blur();
    results.hidden=true;
    sign.hidden=!goal;
    lastRoute=-Infinity; path=destination=null;
  }
  function select(entry) {
    if(!entry) return;
    choose({id:entry.place.id,name:entry.place.name,point:entry.target?.point});
  }
  function find() {
    const matches=(route.searchNow?.()??search).search(input.value,{limit:30});
    results.replaceChildren(...matches.map(({entry})=>h('button',{type:'button',onclick:()=>{
      if(entries.has(entry.id)) select(entries.get(entry.id));
      else choose({id:entry.id,name:entry.name});
    }},h('span',{html:icon(entry.category,18)}),entry.roomTitle?entry.name+' · '+entry.roomTitle:entry.name)));
    if(!matches.length) results.append(h('p',{},input.value?'No matching places':'No places tagged yet'));
    results.hidden=false;
    sign.hidden=true;
  }
  input.onfocus=find;
  input.oninput=find;
  input.onkeydown=event=>{
    event.stopPropagation();
    if(event.key==='Enter') results.querySelector('button')?.click();
    if(event.key==='Escape') input.blur();
  };
  input.onblur=()=>setTimeout(()=>{if(!done && !crossing && !results.contains(document.activeElement)) {
    results.hidden=true; sign.hidden=!goal;
  }},180);
  layer.addEventListener('keydown',event=>{event.stopPropagation(); if(event.key==='Escape') close();});
  layer.addEventListener('pointerdown',event=>{
    if(!crossing && !header.contains(event.target)) { input.blur(); results.hidden=true; sign.hidden=!goal; }
  });

  if(xr) {
    const switcher=h('button',{type:'button',hidden:true,onclick:fallback},'Camera AR');
    const actions=h('div',{class:'cam-xr-actions'},align,switcher);
    header.insertBefore(actions,results);
    const report=(title,hint,action,offer=false)=>{
      label(status,title==='True AR'?title:'True AR · '+title);label(note,hint);
      switcher.hidden=!offer;
      actions.hidden=!offer && !action;
      align.hidden=!action;
      if(action) label(align,action);
    };
    const stop=startXR({root,route,draw,report,align,close,fallback});
    return ()=>{done=true;editor?.dispose();layer.remove();return stop();};
  }

  // Relative deviceorientation is enough. Never switch between north and
  // relative frames halfway through a walk.
  function onOrientation(event) {
    if(![event.alpha,event.beta,event.gamma].every(Number.isFinite)) return;
    sensor=orientation(event.alpha,event.beta,event.gamma,window.screen.orientation?.angle ?? window.orientation ?? 0);
    latestSensor=performance.now();
  }
  function onMotion(event) {
    const a=event.accelerationIncludingGravity;
    if (a && [a.x,a.y,a.z].every(Number.isFinite) && counter.push(Math.hypot(a.x,a.y,a.z),event.timeStamp/1000))
      tracker.step(currentSensor(),performance.now());
  }
  for(const Event of [window.DeviceOrientationEvent,window.DeviceMotionEvent]) {
    try { Event?.requestPermission?.().catch(()=>{}); } catch { /* visual positioning works without motion */ }
  }
  window.addEventListener('deviceorientation',onOrientation);
  window.addEventListener('devicemotion',onMotion);

  function unavailable() {
    visual=false; ready=false; worker?.terminate(); sample=null;
  }
  function loadMap() {
    try {
      worker=new Worker(new URL('./ar-worker.js',import.meta.url),{type:'module'});
      const owner=worker;
      worker.onerror=()=>{if(worker===owner) unavailable();};
      worker.onmessage=({data})=>{
        if(worker!==owner || crossing) return;
        if(done || data.failed) { unavailable(); return; }
        if(data.ready) {ready=true; return;}
        const at=sample;
        sample=null;
        if (!at || at.invalid || document.hidden) return;
        const pose=data.pose && performance.now()-at.time<=1100 && {...inNavigation(data.pose,walk),...at};
        if(tracker.observe(pose)) manual=false;
        // The next animation frame can be later than a sensor-free
        // fix's lifetime on a busy phone. Present the fresh pose now.
        draw(performance.now());
      };
      worker.postMessage({map});
    } catch { unavailable(); }
  }

  function capture(now) {
    if(crossing || !ready || sample || now-lastSample<240 || video.readyState<2 || video.currentTime===lastVideo) return;
    const scale=448/Math.max(video.videoWidth,video.videoHeight);
    const w=Math.round(video.videoWidth*scale), h=Math.round(video.videoHeight*scale);
    if(!w || !h) return;
    if(sampling.width!==w || sampling.height!==h) {sampling.width=w; sampling.height=h;}
    lastSample=now; lastVideo=video.currentTime;
    pixels.drawImage(video,0,0,w,h);
    const rgba=pixels.getImageData(0,0,w,h).data;
    sample={sensor:currentSensor(),time:now};
    worker.postMessage({rgba,width:w,height:h},[rgba.buffer]);
  }

  align.onclick=()=>{
    if(manual) { tracker.reset(); manual=false; return; }
    manual=tracker.align(currentSensor(),performance.now(),video.videoWidth,video.videoHeight);
    if(!manual) label(note,'Hold the phone upright and allow motion access.');
  };

  function drawPins(pose,project,origin) {
    const occupied=[];
    const candidates=[];
    for(const entry of entries.values()) {
      const at=project(entry.nav);
      if(!at?.visible || at.depth>18 || at.y<header.offsetHeight+64 || at.y>height-footer.offsetHeight-12) continue;
      candidates.push({entry,at,selected:goal?.id===entry.place.id});
    }
    candidates.sort((a,b)=>b.selected-a.selected || a.at.depth-b.at.depth);
    const used=new Set();
    for(const {entry,at,selected} of candidates.slice(0,24)) {
      const {place}=entry;
      if(walk.occluded(entry.raw,.25,origin)) continue;
      let button=buttons.get(place.id);
      if(!button) {
        button=h('button',{type:'button',onclick:()=>select(entry)},h('span',{},place.name));
        pins.append(button); buttons.set(place.id,button);
      }
      button.hidden=false;
      const half=button.offsetWidth/2;
      const x=Math.max(half+8,Math.min(width-half-8,at.x));
      if(occupied.some(other=>Math.abs(x-other.x)<half+other.half+6 && Math.abs(at.y-other.y)<56)) {
        button.hidden=true; continue;
      }
      button.classList.toggle('selected',selected);
      button.style.transform=`translate(${Math.round(x-half)}px,${Math.round(at.y-52)}px)`;
      button.style.setProperty('--pin',`${at.x-x+half}px`);
      occupied.push({x,half,y:at.y}); used.add(place.id);
      if(used.size===9) break;
    }
    for(const [id,button] of buttons) button.hidden=!used.has(id);
  }

  function drawRing(beacon,project) {
    const ring=Array.from({length:32},(_,i)=>project({x:beacon.x+.28*Math.cos(i*Math.PI/16),
      y:beacon.y+.03,z:beacon.z+.28*Math.sin(i*Math.PI/16)}));
    if(ring.some(p=>!p) || !ring.some(p=>p.visible)) return;
    context.beginPath();
    ring.forEach(({x,y},i)=>i?context.lineTo(x,y):context.moveTo(x,y));
    context.closePath();
    context.lineWidth=7;context.strokeStyle='#15140d';context.stroke();
    context.lineWidth=4;context.strokeStyle='#ffd400';context.stroke();
  }

  function drawRoute(pose,project,eye,origin,now) {
    if(!goal) return;
    const entry=entries.get(goal.id);
    if(now-lastRoute>=200) {
      lastRoute=now;
      const foot=cameraFloor(navigation,eye,eyeHeight);
      onFloor=Boolean(foot);
      if(foot && entry && canStandBeside(entry.place) && !destination) {
        // The physical visitor can start on a different side from the 3D entrance.
        const plan=approach(navigation,foot.point,entry.nav,{allowBeside:true,canSee:walk.canSee});
        if(plan) destination=plan.target.point;
      }
      const remote=!entry && goal.id?.includes('/');
      if(remote) {
        exit=foot && route.exitFor?.(foot.point,goal.id);
        destination=exit?.doorway.spot;
      }
      const endPoint=remote?destination:destination??goal.point;
      path=foot && endPoint && navigation.route(foot.point,endPoint);
      markers=path ? floorMarkers(navigation,path) : [];
      if(!path) destination=null;
    }
    turn.hidden=!path;
    if(!path) {label(distance,goal.name); label(instruction,onFloor?'No connected path here':'Move to a mapped aisle'); return;}
    const target=destination??goal.point;
    const blocked=walk.occluded(entry?.raw??walk.toRaw(target),.25,origin);
    const [x,,z]=pose.rotation[2];
    const {angle,cue,remaining,near,arrived}=liveDirection(path,eye,{x,z},entry?.nav,blocked);
    turn.style.transform=`rotate(${angle}rad)`;
    turn.hidden=arrived && cue==='Near destination' || near && blocked;
    label(instruction,exit && near?'Go through '+exit.name:cue);
    label(distance,(exit?exit.name:goal.name)+' · '+routeDistance(remaining));
    const beacon=!blocked && (!pose.estimated || pose.manual)
      ? {x:entry?.nav.x??target.x,y:target.y,z:entry?.nav.z??target.z} : null;
    const visible=near?[]:markers.filter(m=>!walk.occluded(walk.toRaw(m.point),.18,origin));
    if(xr) return {beacon,markers:visible};
    if(beacon && !pose.estimated) drawRing(beacon,project);
    if(near) return;
    let drawn=0;
    for(const marker of visible) {
      const polygon=floorArrow(marker,project);
      if(!polygon || !polygon.some(p=>p.visible && p.y>header.offsetHeight+12 && p.y<height-footer.offsetHeight-12)) continue;
      context.beginPath();
      polygon.forEach(({x,y},i)=>i?context.lineTo(x,y):context.moveTo(x,y));
      context.closePath();
      context.lineWidth=3; context.strokeStyle='#171610'; context.stroke();
      context.fillStyle='#ffd400'; context.fill(); drawn++;
    }
    if(!drawn && Math.abs(angle)<=.55) label(instruction,'Tilt down to see the path');
  }

  // A room change invalidates every pose, pending image and local place id.
  // Keep the session running, but require new evidence before showing anything.
  async function changeRoom(door) {
    if(!door?.mapped || crossing || editor?.active || done) return;
    crossing=true;
    layer.classList.add('changing-room');
    input.disabled=align.disabled=true;
    input.blur();
    results.hidden=pins.hidden=sign.hidden=enter.hidden=true;
    editor?.update(null,performance.now());
    label(doorText,'Opening '+door.title+'…');
    try {
      const updated=await route.cross(door);
      if(done) return;
      const next=nextGoal(goal,door.to.room,updated.entries);
      Object.assign(route,updated);
      ({entries,search,map}=updated);
      navigation=walk.navigation();
      eyeHeight=walk.eyeHeight();
      tracker=createTracker({...route,eyeHeight,navigation});
      detectDoor=doorTracker();
      pins.replaceChildren();buttons.clear();
      choose(next);
      sign.hidden=true;
      route.epoch=(route.epoch??0)+1;
      manual=false;
      if(!xr) {
        worker?.terminate(); worker=null;
        sample=null; ready=false; visual=!!map; started=performance.now();
        if(map) loadMap();
      }
      waiting=true;
      label(doorText,'In '+door.title+' · face details to match');
    } catch {
      failedDoor=door.door;
      label(doorText,'AR stops here. Could not open '+door.title+'.');
    } finally {
      nearDoor=null;
      until=performance.now()+4500;
      crossing=false;input.disabled=align.disabled=false;
      layer.classList.remove('changing-room');
    }
  }

  function atDoor(pose,now) {
    if(!route.exits) return;
    const seen=pose && (!pose.estimated || pose.manual);
    if(waiting && seen) {waiting=false;doorway.hidden=true;}
    const [x,y,z]=seen?pose.position:[];
    const near=detectDoor(route.exits(),seen?{x,y,z}:null,now,xr && !pose?.manual);
    if(!near) {
      if(seen) failedDoor=null;
      if(now>until || (seen && nearDoor)) {doorway.hidden=true;nearDoor=null;}
      return;
    }
    if(failedDoor===near.door.door) return;
    nearDoor=near.door;
    until=now+3500;
    doorway.hidden=false;
    enter.hidden=!nearDoor.mapped || !!pose.manual;
    label(doorText,!nearDoor.mapped?'AR ends here. No camera map for '+nearDoor.title+'.':
      pose.manual?'Match the room before crossing into '+nearDoor.title+'.':nearDoor.title+' · '+nearDoor.name);
    if(near.crossed && !enter.hidden) changeRoom(nearDoor);
  }

  function clearPosition() {
    if(sample) sample.invalid=true;
    tracker.reset();
    manual=false; lastRoute=-Infinity; destination=null;
    pins.hidden=sign.hidden=true;
    context.clearRect(0,0,width,height);
  }
  video.addEventListener('resize',clearPosition);
  document.addEventListener('visibilitychange',clearPosition);

  function tick(now) {
    if(done) return;
    frame=requestAnimationFrame(tick);
    if(document.hidden || now-lastDraw<33) return;
    lastDraw=now;
    if(width!==layer.clientWidth || height!==layer.clientHeight) {
      width=canvas.width=layer.clientWidth; height=canvas.height=layer.clientHeight;
    }
    try { capture(now); } catch { unavailable(); }
    draw(now);
  }

  function draw(now,pose=tracker.current(currentSensor(),now)) {
    if(xr) {width=layer.clientWidth;height=layer.clientHeight;}
    else context.clearRect(0,0,width,height);
    if(crossing) return;
    editor?.update(pose,now);
    if(editor?.active) {pins.hidden=sign.hidden=doorway.hidden=true;return;}
    if(results.hidden) atDoor(pose,now);
    else doorway.hidden=true;
    if(crossing) return;
    if(!pose) {
      pins.hidden=true;
      if(xr) {sign.hidden=true;lastRoute=-Infinity;destination=null;return;}
      if(manual) manual=false;
      align.hidden=!currentSensor() || (visual && now-started<6000);
      label(align,'Match view');
      label(status,visual?(ready?'Looking for a match':'Loading camera map'):'Manual alignment');
      label(note,!align.hidden?'For an estimate, stand at your last 3D position, face the same way and tap Match view.':
        !visual?'No usable camera map. Allow motion access and hold the phone upright.':
        ready && now-started>6000?'Try another view with distinct details. Hold still, or turn the phone sideways.':
        'Hold still facing a distinctive part of the room.');
      if(goal) {
        sign.hidden=!results.hidden; turn.hidden=true;
        label(instruction,'Finding your position'); label(distance,goal.name);
      }
      return;
    }
    pins.hidden=!!(pose.estimated || pose.manual);
    if(!xr) {
      align.hidden=!manual;
      label(align,'Reset');
      label(status,pose.manual?'Manual estimate':pose.estimated?'Position estimated':'Visual match');
      label(note,pose.manual?'Based on your last 3D view. Reset if arrows drift.':pose.estimated?'Hold still to check your position.':
        goal?'':!entries.size?'No places tagged yet.':'Tap a label or search for directions.');
    }
    const [x,y,z]=pose.position, eye={x,y,z};
    const project=cameraProjector(pose,width,height), origin=walk.toRaw(eye);
    if(results.hidden) {
      sign.hidden=!goal;
      const routeLayer=drawRoute(pose,project,eye,origin,now);
      if(!pins.hidden) drawPins(pose,project,origin);
      return routeLayer;
    } else pins.hidden=true;
  }

  function cameraStopped() {
    if(done) return;
    clearPosition();
    cancelAnimationFrame(frame);
    unavailable();
    align.hidden=true;
    label(status,'Camera unavailable');
    label(note,'Allow the camera in your browser, close other camera apps and reopen AR.');
  }
  async function begin() {
    try {
      const media=await navigator.mediaDevices.getUserMedia({video:{facingMode:{ideal:'environment'},width:{ideal:1280},height:{ideal:720}},audio:false});
      if(done) {media.getTracks().forEach(track=>track.stop()); return;}
      stream=media;
      stream.getVideoTracks()[0]?.addEventListener('ended',cameraStopped);
      video.srcObject=stream;
      await video.play();
      if(done) return;
      started=performance.now();
      if(map) loadMap();
      frame=requestAnimationFrame(tick);
    } catch {
      if(done) return;
      stream?.getTracks().forEach(track=>track.stop());
      cameraStopped();
    }
  }
  begin();
  return ()=>{
    done=true;
    editor?.dispose();
    cancelAnimationFrame(frame);
    worker?.terminate();
    document.removeEventListener('visibilitychange',clearPosition);
    video.removeEventListener('resize',clearPosition);
    stream?.getTracks().forEach(track=>track.stop());
    video.srcObject=null;
    window.removeEventListener('deviceorientation',onOrientation);
    window.removeEventListener('devicemotion',onMotion);
    layer.remove();
  };
}
