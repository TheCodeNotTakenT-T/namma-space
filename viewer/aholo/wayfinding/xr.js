import * as THREE from 'three';
import {createXRAnchor,xrSample} from '../../src/xr-anchor.js';
import {anchorFrames,rotateYaw} from '../../src/ar-guide.js';
import {floorFinder,floorCue} from '../../src/xr-floor.js';
import {visualUpdates} from './xr-image.js';

// Labels, controls and search live in the DOM overlay. Only the actual
// world-space markers are drawn in the immersive framebuffer.
function world(scene) {
  const signal = 0xffd400;
  const reticle = new THREE.Mesh(new THREE.RingGeometry(0.16, 0.22, 40).rotateX(-Math.PI / 2), new THREE.MeshBasicMaterial({ color: signal }));
  reticle.matrixAutoUpdate = false; reticle.visible = false; scene.add(reticle);
  const chevronShape = new THREE.Shape([new THREE.Vector2(-0.16, -0.1), new THREE.Vector2(0, 0.08), new THREE.Vector2(0.16, -0.1),
      new THREE.Vector2(0.16, -0.02), new THREE.Vector2(0, 0.16), new THREE.Vector2(-0.16, -0.02)]);
  const chevronGeometry = new THREE.ShapeGeometry(chevronShape).rotateX(-Math.PI / 2);   // points along -z after rotation
  chevronGeometry.rotateY(Math.PI); // now along +z, yaw 0
  const chevronMaterial = new THREE.MeshBasicMaterial({ color: signal, transparent: true, opacity: 0.92, side: THREE.DoubleSide, depthWrite: false });
  const chevrons = Array.from({ length: 16 }, () => {
    const mesh = new THREE.Mesh(chevronGeometry, chevronMaterial); mesh.visible = false; scene.add(mesh); return mesh;
  });
  const beacon = new THREE.Group();
  beacon.add(new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.05, 2.2, 16).translate(0, 1.1, 0), new THREE.MeshBasicMaterial({ color: signal, transparent: true, opacity: 0.75 })));
  beacon.add(new THREE.Mesh(new THREE.RingGeometry(0.3, 0.4, 48).rotateX(-Math.PI / 2), new THREE.MeshBasicMaterial({ color: signal, side: THREE.DoubleSide })));
  beacon.visible=false; scene.add(beacon);
  return {reticle,paint(frames,route) {
    beacon.visible=!!route?.beacon;
    if(beacon.visible) beacon.position.copy(frames.toAR(route.beacon));
    chevrons.forEach((mesh,i)=>{
      const marker=route?.markers[i];
      mesh.visible=!!marker;
      if(!marker) return;
      mesh.position.copy(frames.toAR(marker.point));
      mesh.position.y+=.035;
      const d=rotateYaw(marker.direction,frames.turn);
      mesh.rotation.set(0,Math.atan2(d.x,d.z),0);
    });
  }};
}

export function startXR({root,route,draw,report,align,close,fallback}) {
  const anchor=createXRAnchor();
  const scene=new THREE.Scene(), layer=world(scene);
  const camera=new THREE.PerspectiveCamera(70,1,.02,100);
  const finder=floorFinder(), sources=[];
  let session,renderer,updates,reference,ended=false,manual=false;
  let epoch=route.epoch, started, latest=null, floor=null;
  function reset() {
    finder.reset();anchor.reset();updates?.invalidate();manual=false;floor=latest=null;
    layer.reticle.visible=false;
    layer.paint(null,null);
    draw(performance.now(),null);
  }
  function onEnd() {session=null;close();}
  async function dispose() {
    if(ended) return;
    ended=true;
    session?.removeEventListener('end',onEnd);
    session?.removeEventListener('visibilitychange',reset);
    reference?.removeEventListener('reset',reset);
    renderer?.setAnimationLoop(null);
    try { for(const source of sources) source.cancel(); } catch { /* already ended */ }
    updates?.dispose();
    scene.traverse(o=>{o.geometry?.dispose();o.material?.dispose();});
    try {await session?.end();} catch { /* already ended */ }
    renderer?.dispose();
  }
  align.onclick=()=>{
    if(manual) {reset();return;}
    if(!floor || !latest || performance.now()-latest.time>250) return;
    const {position:[x,,z],rotation:[,,[dx,,dz]]}=latest.sample;
    if(Math.hypot(dx,dz)<.28) return;
    anchor.manual(anchorFrames({nav:route.startNav,navYaw:route.startYaw,ar:{x,y:floor[13],z},arYaw:Math.atan2(dx,dz)}));
    manual=true;layer.reticle.visible=false;
  };

  function tick(_,frame) {
    if(ended || !frame) return;
    if(epoch!==route.epoch) {
      epoch=route.epoch;
      updates.dispose();
      reset();
      updates=visualUpdates(renderer,route.walk,route.map,anchor);
      started=performance.now();
    }
    const now=performance.now(),elapsed=now-started;
    const tracked=frame.getViewerPose(reference);
    const view=tracked?.views[0];
    if(!view || tracked.emulatedPosition || session.visibilityState==='hidden') {
      reset();report('Tracking paused','Hold still facing a detailed surface.');renderer.render(scene,camera);return;
    }
    const sample=xrSample(view);
    latest={sample,time:now};
    updates.sample(view,sample,now);
    const located=anchor.current(sample,now);
    let routeLayer=null;
    layer.reticle.visible=false;
    if(located) {
      manual=!!located.pose.manual;
      report(manual?'Manual estimate':located.confident?'Visual match':'Tracking only',
        manual?'Approximate arrows. Reset if they drift.':located.confident?'':'Face a detailed part of the room to check alignment.',
        manual?'Reset':null);
      routeLayer=draw(now,located.pose);
    } else {
      draw(now,null);
      const hits=[];
      for(const source of sources) {
        for(const hit of frame.getHitTestResults(source)) hits.push(hit.getPose(reference)?.transform.matrix);
      }
      floor=finder.update(hits,sample.position,now);
      const ready=!!floor && Math.abs(sample.rotation[2][1])<.95;
      const cue=floorCue({elapsed,failed:updates.failed,noImage:!view.camera || updates.lastImage===-Infinity,
        ready,map:route.map});
      if(cue.place) {
        layer.reticle.visible=true;
        layer.reticle.matrix.fromArray(floor);
      }
      report(cue.title,cue.hint,cue.place?'Place':null,cue.offer);
    }
    layer.paint(located?.frames,routeLayer);
    renderer.render(scene,camera);
  }

  async function run() {
    const active=await navigator.xr.requestSession('immersive-ar',{
      requiredFeatures:['dom-overlay'],optionalFeatures:['camera-access','hit-test'],domOverlay:{root},
    });
    if(ended) {await active.end();return;}
    session=active;
    session.addEventListener('end',onEnd);
    session.addEventListener('visibilitychange',reset);
    renderer=new THREE.WebGLRenderer({antialias:true,alpha:true});
    renderer.xr.enabled=true;
    renderer.xr.setReferenceSpaceType('local');
    await renderer.xr.setSession(session);
    if(ended) return;
    reference=renderer.xr.getReferenceSpace();
    reference.addEventListener('reset',reset);
    updates=visualUpdates(renderer,route.walk,route.map,anchor);
    started=performance.now();
    renderer.setAnimationLoop(tick);
    // A visual match already locates the model floor. Never block it on a plane.
    try {
      const space=await session.requestReferenceSpace('viewer');
      const add=async options=>{
        const source=await session.requestHitTestSource({space,...options});
        if(ended) source.cancel(); else sources.push(source);
      };
      add({}).catch(()=>{});
      if(globalThis.XRRay) add({offsetRay:new XRRay({x:0,y:0,z:0,w:1},{x:0,y:-.6,z:-.8,w:0})}).catch(()=>{});
    } catch { /* hit testing is optional */ }
  }
  report('True AR','Starting camera…');
  run().catch(()=>{if(!ended) fallback();});
  return dispose;
}
