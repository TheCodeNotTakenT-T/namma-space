import * as THREE from 'three';
import {BufferGeometry, BufferAttribute, Mesh, MeshBasicMaterial, Color, Raycaster, Vector2, Vector3 as ViewVector3} from '@manycore/aholo-viewer';
import {buildNavigation, unpackNavigation} from '../src/navigation.js';
import {floorAlignment, walkingFrame} from '../src/scene-alignment.js';
import {TriangleBVH} from '../src/bvh.js';
import {cameraBasis, screenRay} from '../src/projection.js';
import {findDoorway, doorFacing, measureWalls} from '../src/doorway.js';
import {readCollision} from './collision.js';
import {WALK_PROFILE, sceneIdentity, validateWalk, loadWalk, saveWalk} from './saved-walk.js';

const VIEW_LIMIT=12; // metres: a farther view counts as this

const pointsForMap=aligned=>{const points=[];aligned.traverse(o=>{if(!o.isMesh)return;const a=o.geometry.attributes.position;for(let i=0;i<a.count;i+=12)points.push(new THREE.Vector3().fromBufferAttribute(a,i).applyMatrix4(o.matrixWorld));});return points;};
const alignmentOf=saved=>({origin:new THREE.Vector3().fromArray(saved.floor.origin),quaternion:new THREE.Quaternion().fromArray(saved.floor.quaternion)});
const disposeRoot=root=>root?.traverse(o=>{o.geometry?.dispose();if(o.material){for(const m of [o.material].flat())m.dispose?.();}});

// Render in raw reconstruction coordinates; transform only navigation queries to metres/Y-up.
// This keeps appearance, pick geometry and player position in the same source frame.
export function createWalkingTools({viewer,camera,control,container,dirty,onWalkingStart=()=>{}}) {
  const panel=document.createElement('details');panel.className='namma-walking glass-panel';
  panel.innerHTML=`<summary>Walking setup · experimental</summary>
    <button data-action="resume" disabled>Enter saved walking setup</button>
    <p>Reconstructed surfaces are not yet validated room geometry. Inspect floor coverage and obstacles before walking.</p>
    <button data-action="load">Load matching collision estimate</button>
    <label><input type="checkbox" data-field="overlay" checked> Show estimated surfaces</label>
    <button data-action="floor" disabled>1. Pick three floor points</button>
    <label>Measured distance (metres)<input data-field="distance" type="number" value="" min="0.01" step="0.01"></label>
    <button data-action="measure" disabled>2. Pick measurement endpoints</button>
    <button data-action="build" disabled>3. Build walking surfaces</button>
    <label><input data-field="review" type="checkbox"> I reviewed the surfaces and want to test experimental walking</label>
    <button data-action="spawn" disabled>4. Pick a walking start</button>
    <label>Eye height above floor (metres)<input data-field="eye" type="number" value="1.65" min="0.9" max="2.0" step="0.05"></label>
    <button data-action="level" disabled>Look straight ahead</button>
    <button data-action="pause" disabled>Pause walking</button>
    <button data-action="save" disabled>Save this walking entrance</button>
    <button data-action="export" disabled>Download walking setup</button>
    <button data-action="import">Load a saved setup file</button>
    <input data-field="import" type="file" accept=".json" hidden>
    <p data-field="saved" role="status">Setup is saved on this browser after you choose a walking start. Download it to carry it to another browser or demo package.</p>
    <p data-field="status" role="status">Load a supported scene. Gaps in the filmed floor are filled for walking; walls and furniture still block.</p>
    <canvas width="240" height="180" aria-label="Top-down estimated geometry and player position"></canvas>`;
  document.getElementById('app').append(panel);
  const button=name=>panel.querySelector(`[data-action="${name}"]`);
  const field=name=>panel.querySelector(`[data-field="${name}"]`);
  const say=message=>{field('status').textContent=message;};
  let root=null,parts=[],drawables=[],navigation=null,alignment=null,scale=null,mode=null,picks=[],state=null;
  let rawToNav=new THREE.Matrix4(),navToRaw=new THREE.Matrix4(),bounds=null,mapPoints=[];
  let generation=0, recovered=false, savedControls=null, eyeHeight=1.65;
  let measurement=null, savedSetup=null, restoring=false;
  let previousCameraMode=null;
  let surface=null; // TriangleBVH over the collision mesh (reconstruction coordinates) for fast ray queries
  // Observers (the wayfinding layer) hear 'walk-start', 'walk-stop', 'move' and 'surfaces'.
  const listeners=new Set();
  // A 'move' also carries the step {x, z} the walker tried to take (metres), even where a wall stopped it.
  const emit=(type,step)=>{for(const listener of listeners)listener(type,step);};
  let held=false; // no walking while the view changes rooms
  const raycaster=new Raycaster();
  const canvas=panel.querySelector('canvas'),ctx=canvas.getContext('2d');
  const mapBase=document.createElement('canvas');mapBase.width=240;mapBase.height=180;
  const mapCtx=mapBase.getContext('2d');let mapDirty=true,lastMapTime=0;
  function pause(){const wasWalking=Boolean(state);if(wasWalking)emit('walk-stop');state=null;button('pause').disabled=true;button('level').disabled=true;button('save').disabled=true;control.stop();if(savedControls){Object.assign(control,savedControls);savedControls=null;}if(previousCameraMode!==null){document.getElementById('select-camera-mode').value=previousCameraMode;previousCameraMode=null;}setWalkStatus(false);}
  function setWalkStatus(active){const label=document.getElementById('walk-status');if(label)label.textContent=active?'Experimental walking · Scale uses the supplied measurement.':'Explore the reconstruction · Open Walking setup to enter.';}
  function invalidate(){generation++;pause();navigation?.dispose();navigation=null;button('spawn').disabled=true;field('review').checked=false;}
  function clear(){generation++;invalidate();for(const mesh of drawables){viewer.getScene().remove(mesh);mesh.freeAllGpuResourceOwned?.();}drawables=[];
    disposeRoot(root);
    control.enabled=true;root=null;parts=[];surface=null;alignment=null;scale=null;measurement=null;mode=null;picks=[];mapPoints=[];bounds=null;mapDirty=true;drawMap();
    for(const name of ['floor','measure','build'])button(name).disabled=true;dirty();}
  function setSource(scene){clear();recovered=scene;button('load').disabled=!scene;
    field('distance').value='';
    savedSetup=null;button('resume').disabled=true;button('export').disabled=true;
    let savedOrigin='this browser',savedError='';
    try{savedSetup=loadWalk(localStorage,scene);}catch(e){savedError='Browser setup could not be restored: '+e.message+' ';}
    if(!savedSetup)savedOrigin='the scene package';
    if(!savedSetup&&scene?.walkingSetup){try{savedSetup=validateWalk(scene.walkingSetup,scene);}catch(e){field('saved').textContent=e.message;}}
    button('resume').disabled=!savedSetup;button('export').disabled=!savedSetup;
    field('saved').textContent=savedError+(savedSetup?`Saved setup found in ${savedOrigin} for these exact files. Enter it without picking the floor and measurement again. Physical scale still depends on the supplied measurement.`:'Choose a walking start to save setup on this browser. Existing sessions from older versions cannot be recovered after refresh.');
    say(scene?`${typeof scene==='object'?scene.title:scene} selected. Load its matching surfaces. Scale is unverified.`:'No paired collision estimate for this file.');}

  /** The collision mesh as a layer that can be shown over the scan. */
  function addDrawables(){
    for(const {positions,index} of parts){
      const geometry=new BufferGeometry();geometry.setAttribute('position',new BufferAttribute(positions,3));
      if(index)geometry.setIndex(index);
      const material=new MeshBasicMaterial({color:new Color(0.15,0.85,0.65),side:2});
      const mesh=new Mesh(geometry,material);mesh.visible=field('overlay').checked;viewer.getScene().add(mesh);drawables.push(mesh);
    }
  }
  async function load(){
    if(!recovered)return;clear();const token=generation;say('Loading estimated surfaces…');
    try{
      const solid=await readCollision(recovered);
      if(token!==generation)return false;
      ({root,parts,surface}=solid);addDrawables();
      button('floor').disabled=false;button('measure').disabled=false;dirty();say('Green surfaces are estimates. Pick three widely spaced points on the actual floor.');
      emit('surfaces');
      return true;
    }catch(e){say(e.message);return false;}
  }
  button('load').onclick=load;
  field('overlay').onchange=()=>{drawables.forEach(m=>m.visible=field('overlay').checked);dirty();};
  for(const name of ['floor','measure','spawn'])button(name).onclick=()=>{
    pause();mode=name;picks=[];control.enabled=false;
    say(name==='floor'?'Click three floor points, spread apart.':name==='measure'?'Click the two exact endpoints of your tape measurement.':'Click a verified floor location. Escape cancels.');
  };
  container.addEventListener('click',event=>{
    if(!mode||!root)return;
    const box=container.getBoundingClientRect();camera.updateMatrixWorld(true);
    // Pick against the same mesh used for navigation, even when the overlay is hidden.
    drawables.forEach(m=>{m.visible=true;m.updateMatrixWorld(true);});
    raycaster.setFromCamera(new Vector2((event.clientX-box.left)/box.width*2-1,1-(event.clientY-box.top)/box.height*2),camera);
    const hit=raycaster.intersectObjects(drawables,true)[0];
    drawables.forEach(m=>m.visible=field('overlay').checked);
    if(!hit){say('No estimated surface here. Choose an observed surface; missing floor cannot be walked on.');return;}
    const point=new THREE.Vector3(hit.point.x,hit.point.y,hit.point.z);picks.push(point);
    try{
      if(mode==='floor'&&picks.length===3){invalidate();const roomUp=recovered?.initialView?.up;alignment=floorAlignment(picks,new THREE.Vector3(camera.up.x,camera.up.y,camera.up.z),roomUp&&new THREE.Vector3(...roomUp));finish(scale?'Floor reference selected. You can now build walking surfaces; scale still needs verification.':'Floor reference selected. Now pick the measured endpoints.');}
      else if(mode==='measure'&&picks.length===2){
        const metres=Number(field('distance').value),distance=picks[0].distanceTo(picks[1]);
        if(!(metres>0&&metres<=40&&distance>0.001))throw Error('Use a valid measurement and distinct endpoints.');
        invalidate();scale=metres/distance;measurement={metres,endpoints:picks.map(p=>p.toArray())};finish(`Scale estimate: ${scale.toFixed(4)} metres/unit. ${alignment ? "Floor reference is set; you can build walking surfaces." : "Floor reference is missing: choose Pick three floor points and click three separated floor locations."} An assumed distance is not verified scale.`);
      }else if(mode==='spawn'){
        if(!navigation||!field('review').checked)throw Error('Review the geometry and scale first.');
        const nearest=navigation.nearest(point.applyMatrix4(rawToNav));if(!nearest)throw Error('No walkable surface near that point.');
        beginWalk(nearest);
        finish('Experimental walking: WASD; drag to look. Escape pauses. Test walls and furniture before relying on it.');
        persist();
      }else say(`${picks.length} point(s) selected.`);
      button('build').disabled=!(alignment&&scale);
    }catch(e){finish(e.message);}
  });
  function finish(message){mode=null;picks=[];control.enabled=true;say(message);dirty();}
  button('pause').onclick=()=>{pause();say('Walking paused.');};
  button('level').onclick=()=>{upright(true);dirty();};
  field('eye').onchange=()=>{const value=Number(field('eye').value);if(!Number.isFinite(value)||value<0.9||value>2.0){field('eye').value=String(eyeHeight);say('Choose an eye height between 0.9 and 2.0 metres. Check measured scale if furniture still looks too large.');return;}eyeHeight=value;placeCamera();if(state)persist();dirty();};
  // Escape cancels a pick in progress. Walking itself is paused only with its button, so a visitor who
  // presses Escape to close a panel is not dropped out of the room.
  window.addEventListener('keydown',event=>{if(event.key==='Escape'&&mode)finish('Selection cancelled.');});
  field('distance').oninput=()=>{scale=null;measurement=null;invalidate();button('build').disabled=true;};
  field('review').onchange=()=>{if(!field('review').checked)pause();button('spawn').disabled=!navigation||!field('review').checked;};
  async function build(){
    invalidate();const token=generation;button('build').disabled=true;say('Building constrained walking surfaces…');
    try{
      const frame=walkingFrame(root,alignment,scale),aligned=frame.aligned;
      rawToNav=frame.rawToNav;navToRaw=frame.navToRaw;
      const nav=await buildNavigation(aligned);if(token!==generation){nav.dispose();return false;}navigation=nav;bounds=frame.bounds;
      mapPoints=pointsForMap(aligned);
      mapDirty=true;drawMap();say('Walking surfaces generated, not validated. Inspect coverage, check the review box, then choose a start.');
      return true;
    }catch(e){say(e.message);return false;}finally{button('build').disabled=!(alignment&&scale);}
  }
  button('build').onclick=build;
  // The renderer re-sorts splats by depth when the camera has moved far enough or the scene is marked
  // changed, but drops the request while a sort is already running. After the camera is placed somewhere
  // new in one step (entering, jumping to a place) that can leave the old order on screen as a dark smear
  // until the next movement (seen in 3 of 5 loads). Marking the scene changed a few more times closes the gap.
  function resort(){for(const ms of [120,400,900,1800])setTimeout(dirty,ms);}
  function beginWalk(nearest, forward=null){
    // Keep the collision geometry for navigation, but do not draw its debug layer while walking.
    field('overlay').checked=false;drawables.forEach(m=>m.visible=false);
    pause();state=nearest;savedControls={useOrbit:control.useOrbit,moveSpeed:control.moveSpeed,wheelSpeed:control.wheelSpeed};
    const modeSelect=document.getElementById('select-camera-mode');previousCameraMode=modeSelect.value;modeSelect.value='flight';onWalkingStart();
    control.useOrbit=false;control.moveSpeed=1.2/scale;control.wheelSpeed=0;control.enabled=true;
    const up=new THREE.Vector3(0,1,0).transformDirection(navToRaw);camera.up.set(up.x,up.y,up.z);
    placeCamera();
    if(forward)camera.lookAt(new ViewVector3(camera.position.x+forward[0],camera.position.y+forward[1],camera.position.z+forward[2]));
    upright(!forward);button('pause').disabled=false;button('level').disabled=false;button('save').disabled=!sceneIdentity(recovered);
    drawMap();setWalkStatus(true);dirty();resort();emit('walk-start');
  }
  function persist(){
    if(!state||!sceneIdentity(recovered))return;
    const direction=camera.getWorldDirection(new ViewVector3());
    const raw=new THREE.Vector3().copy(state.point).applyMatrix4(navToRaw);
    try{
      savedSetup=validateWalk({version:1,type:'namma-aholo-walk',profile:WALK_PROFILE,coordinateSpace:'raw-ply-v1',
        sceneIdentity:sceneIdentity(recovered),floor:{origin:alignment.origin.toArray(),quaternion:alignment.quaternion.toArray()},
        metresPerUnit:scale,measurement,eyeHeight,entrance:raw.toArray(),forward:[direction.x,direction.y,direction.z],reviewed:field('review').checked},recovered);
      button('resume').disabled=false;button('export').disabled=false;
      saveWalk(localStorage,recovered,savedSetup);
      field('saved').textContent='Walking entrance saved on this browser. Download setup for a portable backup. This does not certify physical dimensions.';
    }catch(e){field('saved').textContent='Could not save on this browser: '+e.message+(savedSetup?' Download the setup to preserve it.':'');}
  }
  button('save').onclick=persist;
  button('export').onclick=()=>{
    if(!savedSetup)return;
    const blob=new Blob([JSON.stringify(validateWalk(savedSetup,recovered),null,2)],{type:'application/json'});
    const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='namma-walking-setup.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  };
  button('import').onclick=()=>field('import').click();
  field('import').onchange=async()=>{
    const file=field('import').files?.[0],scene=recovered,token=generation;field('import').value='';if(!file)return;
    try{
      if(file.size>65536)throw Error('Walking setup file is too large.');
      const checked=validateWalk(JSON.parse(await file.text()),scene);
      if(token!==generation||scene!==recovered)return;
      savedSetup=checked;button('resume').disabled=false;button('export').disabled=false;
      try{saveWalk(localStorage,recovered,savedSetup);}catch{/* Keep the imported setup usable in this session. */}
      field('saved').textContent='Matching setup loaded. Choose Enter saved walking setup to rebuild and check the entrance.';
    }catch(e){say(e.message);}
  };
  const resume=async()=>{
    if(!savedSetup||restoring)return;
    const saved=validateWalk(savedSetup,recovered);restoring=true;button('resume').disabled=true;
    try{
      if(!await load())return;
      const token=generation;
      alignment=alignmentOf(saved);
      scale=saved.metresPerUnit;measurement=saved.measurement;eyeHeight=saved.eyeHeight;
      field('distance').value=String(measurement.metres);field('eye').value=String(eyeHeight);
      if(!await build())return;
      // build() increments generation; a source switch during its async work is rejected by build itself.
      if(generation!==token+1)return;
      const nearest=navigation.nearest(new THREE.Vector3().fromArray(saved.entrance).applyMatrix4(rawToNav));
      if(!nearest)throw Error('Saved entrance is no longer walkable. Inspect the surfaces and choose a new start.');
      field('review').checked=true;button('spawn').disabled=false;
      field('overlay').checked=false;drawables.forEach(m=>m.visible=false);
      beginWalk(nearest,saved.forward);say('Saved walking setup restored. WASD to walk; drag to look; Escape pauses.');
    }catch(e){say(e.message);}finally{restoring=false;button('resume').disabled=!savedSetup;}
  };
  button('resume').onclick=resume;
  function upright(level=false){
    if(!state)return;
    const up=new THREE.Vector3(0,1,0).transformDirection(navToRaw);
    const direction=camera.getWorldDirection(new ViewVector3());
    const forward=new THREE.Vector3(direction.x,direction.y,direction.z);
    const pitch=forward.dot(up);
    const horizontal=forward.clone().addScaledVector(up,-pitch);
    if(horizontal.lengthSq()<1e-8)horizontal.set(0,0,-1).transformDirection(navToRaw);
    horizontal.normalize();
    // Keep mouse-look pitch, but remove roll; avoid a singular look-at at the poles.
    const angle=level?0:Math.asin(THREE.MathUtils.clamp(pitch,-0.996,0.996));
    forward.copy(horizontal).multiplyScalar(Math.cos(angle)).addScaledVector(up,Math.sin(angle));
    camera.up.set(up.x,up.y,up.z);
    camera.lookAt(new ViewVector3(camera.position.x+forward.x,camera.position.y+forward.y,camera.position.z+forward.z));
  }
  function placeCamera(){if(!state)return;const raw=new THREE.Vector3().copy(state.point).add(new THREE.Vector3(0,eyeHeight,0)).applyMatrix4(navToRaw);camera.position.set(raw.x,raw.y,raw.z);}
  function tick(cameraMoved=false){if(!state||!cameraMoved||held)return false;
    const proposed=new THREE.Vector3(camera.position.x,camera.position.y,camera.position.z).applyMatrix4(rawToNav);
    const delta=proposed.sub(new THREE.Vector3().copy(state.point).add(new THREE.Vector3(0,eyeHeight,0)));delta.y=0;
    const step={x:delta.x,z:delta.z};
    // Cap accidental teleports from nonwalking controls, then constrain all motion to the navmesh.
    if(delta.length()>0.3)delta.setLength(0.3);if(delta.lengthSq()>1e-12)navigation.move(state,delta);placeCamera();upright();
    const now=performance.now();if(now-lastMapTime>=100){drawMap();lastMapTime=now;}emit('move',step);return true;
  }

  // ---- Interface for the wayfinding layer (places, search, routes). Positions are walking-frame metres
  // ({x, y, z}, +y up, floor near y = 0) unless a name says raw (reconstruction coordinates, as arrays).
  /** Ray-pick the collision surface under a screen position. Returns {raw: [x, y, z], distance} or null. */
  function pickSurface(clientX,clientY){
    if(!surface)return null;
    const box=container.getBoundingClientRect();camera.updateMatrixWorld(true);
    const basis=cameraBasis(camera.matrixWorld.elements);
    const direction=screenRay(basis,camera.fov,box.width/box.height,(clientX-box.left)/box.width,(clientY-box.top)/box.height);
    const hit=surface.raycast(basis.position,direction);
    return hit?{raw:hit.point,distance:hit.distance}:null;
  }
  /** Is a reconstruction-space point hidden from the camera by the collision surface (a wall, a bench)? */
  function occluded(raw,margin=0.3,from=null){
    if(!surface||!scale)return false;
    const o=camera.position;
    return surface.blocked(from ?? [o.x,o.y,o.z],raw,margin/scale);
  }
  function canSee(foot,anchor){
    if(!surface||!scale)return false;
    const eye=new THREE.Vector3(foot.x,foot.y+eyeHeight,foot.z).applyMatrix4(navToRaw);
    const end=new THREE.Vector3().copy(anchor).applyMatrix4(navToRaw);
    return !surface.blocked(eye.toArray(),end.toArray(),0.15/scale);
  }
  /** A tap in AR starts at the real phone, independent of the desktop walker. */
  function pickFrom(eye,direction){
    if(!surface||!scale)return null;
    const origin=new THREE.Vector3(...eye).applyMatrix4(navToRaw).toArray();
    const ray=new THREE.Vector3(...direction).transformDirection(navToRaw).toArray();
    const hit=surface.raycast(origin,ray,12/scale);
    return hit?{raw:hit.point,distance:hit.distance*scale}:null;
  }
  /** Put the walker on the walkable spot nearest to a point and, optionally, face another point. */
  function teleport(point,toward=null){
    if(!state)return false;
    const target=navigation.target(point);if(!target)return false;
    state={point:target.point,polyRef:target.polyRef};placeCamera();
    if(toward)setHeading({x:toward.x-target.point.x,z:toward.z-target.point.z});else upright();
    drawMap();dirty();resort();emit('move');return true;
  }
  /** Move the walker by a floor offset, constrained to the walkable area. `own`: the visitor steers (a guided walk does not open doors). */
  function advance(delta,own=true){
    if(!state||held)return;
    navigation.move(state,new THREE.Vector3(delta.x,0,delta.z));placeCamera();dirty();emit('move',own?delta:undefined);
  }
  /** Current view direction on the floor plane, as a unit {x, z}. */
  function heading(){
    const d=camera.getWorldDirection(new ViewVector3());
    const v=new THREE.Vector3(d.x,d.y,d.z).transformDirection(rawToNav);const n=Math.hypot(v.x,v.z)||1;
    return{x:v.x/n,z:v.z/n};
  }
  /** Face a floor direction or, with y supplied, a point above or below eye level. */
  function setHeading(direction,blend=1){
    if(!state||Math.hypot(direction.x,direction.z)<1e-6)return;
    const now=heading(),from=Math.atan2(now.x,now.z),to=Math.atan2(direction.x,direction.z);
    let turn=to-from;while(turn>Math.PI)turn-=2*Math.PI;while(turn<-Math.PI)turn+=2*Math.PI;
    const angle=from+turn*Math.min(1,Math.max(0,blend));
    const current=camera.getWorldDirection(new ViewVector3());
    const pitch=Math.asin(THREE.MathUtils.clamp(new THREE.Vector3().copy(current).transformDirection(rawToNav).y,-0.996,0.996));
    const tilt=Math.atan2(direction.y ?? 0,Math.hypot(direction.x,direction.z));
    const forward=new THREE.Vector3(Math.sin(angle),Math.tan(pitch+(tilt-pitch)*blend),Math.cos(angle)).transformDirection(navToRaw);
    const up=new THREE.Vector3(0,1,0).transformDirection(navToRaw);camera.up.set(up.x,up.y,up.z);
    camera.lookAt(new ViewVector3(camera.position.x+forward.x,camera.position.y+forward.y,camera.position.z+forward.z));dirty();
  }

  // ---- Changing rooms without leaving the walk (building mode). A prepared room is everything `resume` works out.
  /**
   * Get another scene ready to walk in, beside the one being walked. Throws when it cannot be walked.
   * `compute` does the heavy work off this thread (building/solid.js), so the walk does not stutter.
   */
  async function prepare(scene,compute){
    let saved=null;try{saved=loadWalk(localStorage,scene);}catch{/* damaged browser copy: the packaged one */}
    if(!saved&&scene.walkingSetup)saved=validateWalk(scene.walkingSetup,scene);
    if(!saved)throw Error('it has no walking setup yet.');
    const {parts,surface,navmesh}=await compute({scene,floor:saved.floor,metresPerUnit:saved.metresPerUnit});
    const root=new THREE.Group();
    for(const {positions,index} of parts){const g=new THREE.BufferGeometry();g.setAttribute('position',new THREE.BufferAttribute(positions,3));if(index)g.setIndex(new THREE.BufferAttribute(index,1));root.add(new THREE.Mesh(g));}
    const room={root,parts,surface:TriangleBVH.unpack(surface),recovered:scene,savedSetup:saved,drawables:[],alignment:alignmentOf(saved),scale:saved.metresPerUnit,measurement:saved.measurement,eyeHeight:saved.eyeHeight};
    const frame=walkingFrame(room.root,room.alignment,room.scale);
    Object.assign(room,{rawToNav:frame.rawToNav,navToRaw:frame.navToRaw,bounds:frame.bounds,mapPoints:pointsForMap(frame.aligned),
      navigation:await unpackNavigation(navmesh)});
    return room;
  }
  const current=()=>({root,parts,surface,recovered,savedSetup,drawables,alignment,scale,measurement,eyeHeight,rawToNav,navToRaw,bounds,mapPoints,navigation});
  /**
   * Where a door of a room (the one being walked by default) is stood in and faced from; see src/doorway.js.
   * `saved`: {at, facing} of the door in the room's plan (src/floor-plan.js). Without it, or when the door has been moved
   * since, the way it faces is worked out here, by the same code.
   */
  function doorway(raw,{room=current(),saved=null}={}){
    const nav=p=>new THREE.Vector3().fromArray(p).applyMatrix4(room.rawToNav);
    const entrance=room.navigation.nearest(nav(room.savedSetup.entrance));
    if(!entrance)return null;
    const view=(spot,direction)=>{
      const eye=new THREE.Vector3(spot.x,spot.y+room.eyeHeight,spot.z).applyMatrix4(room.navToRaw);
      const along=new THREE.Vector3(direction.x,0,direction.z).transformDirection(room.navToRaw);
      const hit=room.surface.raycast(eye.toArray(),along.toArray(),VIEW_LIMIT/room.scale);
      return hit?hit.distance*room.scale:VIEW_LIMIT;
    };
    const door=nav(raw),known=saved&&Math.hypot(saved.at[0]-door.x,saved.at[1]-door.z)<0.02;
    const facing=known?{x:saved.facing[0],z:saved.facing[1]}:doorFacing(room.navigation,nav(raw),entrance.point,measureWalls(room.surface.corners,room.rawToNav.elements));
    return facing&&findDoorway(room.navigation,nav(raw),entrance.point,view,facing);
  }
  /** Stand in a doorway of a prepared room. Returns the room left behind, still prepared. */
  function enter(room,{stand,polyRef,facing}){
    const left=current();
    generation++;drawables.forEach(m=>{m.visible=false;});
    ({root,parts,surface,recovered,savedSetup,drawables,alignment,scale,measurement,eyeHeight,rawToNav,navToRaw,bounds,mapPoints,navigation}=room);
    if(!drawables.length)addDrawables();
    state={point:stand.clone(),polyRef};
    field('distance').value=String(measurement.metres);field('eye').value=String(eyeHeight);
    field('saved').textContent='Walking setup loaded with the room.';say(`Walking in ${recovered.title}.`);
    control.moveSpeed=1.2/scale;
    placeCamera();setHeading(facing);
    mapDirty=true;drawMap();dirty();resort();
    return left;
  }
  /** Free a prepared room that is not being walked. */
  function release(room){
    for(const mesh of room.drawables){viewer.getScene().remove(mesh);mesh.freeAllGpuResourceOwned?.();}
    disposeRoot(room.root);room.navigation.dispose();
  }
  /** Stop or allow walking; keys stay pressed through it, a drag does not. */
  function hold(on){held=on;control.releasePointers();control.enabled=!on;}

  const bridge={
    on(listener){listeners.add(listener);return()=>listeners.delete(listener);},
    ready:()=>Boolean(navigation&&state),
    navigation:()=>navigation,
    player:()=>state,
    toNav:raw=>new THREE.Vector3(raw[0],raw[1],raw[2]).applyMatrix4(rawToNav),
    axisToNav:raw=>new THREE.Vector3(...raw).transformDirection(rawToNav).toArray(),
    toRaw:point=>new THREE.Vector3(point.x,point.y,point.z).applyMatrix4(navToRaw).toArray(),
    upRaw:()=>new THREE.Vector3(0,1,0).transformDirection(navToRaw).toArray(),
    metresPerUnit:()=>scale,eyeHeight:()=>eyeHeight,hasSurfaces:()=>drawables.length>0,
    pickSurface,pickFrom,occluded,canSee,teleport,advance,heading,setHeading,
    prepare,doorway,enter,release,hold,
  };
  function drawMap(){ctx.clearRect(0,0,240,180);if(!bounds)return;const size=bounds.getSize(new THREE.Vector3());const k=Math.min(220/Math.max(size.x,.1),160/Math.max(size.z,.1));
    const xy=p=>[10+(p.x-bounds.min.x)*k,10+(p.z-bounds.min.z)*k];
    if(mapDirty){mapCtx.clearRect(0,0,240,180);mapCtx.fillStyle='#667c86';for(const p of mapPoints){const[x,y]=xy(p);mapCtx.fillRect(x,y,1,1);}mapDirty=false;}
    ctx.drawImage(mapBase,0,0);if(state){const[x,y]=xy(state.point);ctx.fillStyle='#39e6b4';ctx.beginPath();ctx.arc(x,y,4,0,Math.PI*2);ctx.fill();}}
  return {setSource,tick,pause,isWalking:()=>Boolean(state),hasSavedSetup:()=>Boolean(savedSetup),resumeSaved:resume,...bridge};
}
