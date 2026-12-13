// Evaluated by ar-browser.py inside the local fixture page.
async ref=>{
  const three=await import('/node_modules/three/build/three.module.js');
  const {createAR}=await import('/aholo/wayfinding/ar.js');
  await import('/aholo/wayfinding/wayfinding.css');
  const gray=new Uint8Array(await (await fetch('/pixels')).arrayBuffer());
  const rgba=new Uint8Array(448*252*4);
  gray.forEach((v,i)=>{const j=((251-Math.floor(i/448))*448+i%448)*4;rgba.set([v,v,v,255],j);});
  const nav=([x,y,z])=>[x,-y,-z], P=nav(ref.position), R=ref.rotation.map(nav);
  const transform=new three.Matrix4().makeBasis(...R.map((v,i)=>new three.Vector3(...v).multiplyScalar(i?-1:1)));
  transform.setPosition(...P);
  const proj=new three.PerspectiveCamera(Math.atan(126/ref.focal)*360/Math.PI,448/252,.02,100);
  const view={transform:{matrix:transform.elements},projectionMatrix:proj.projectionMatrix.elements,camera:{width:448,height:252}};
  window.advance=()=>{
    view.camera=null;
    view.transform.matrix[12]+=R[2][0];view.transform.matrix[14]+=R[2][2];
  };
  // Only the extra, downward ray sees the test floor.
  window.XRRay=class {};
  const plane=new three.Matrix4().setPosition(P[0],P[1]-1.5,P[2]-1);
  class XR extends EventTarget {
    visibilityState='visible';enabledFeatures=['camera-access'];renderState={};
    async requestHitTestSource({offsetRay}){return {low:!!offsetRay,cancel(){}}}
    requestReferenceSpace(){return new EventTarget()}
    updateRenderState(obj){Object.assign(this.renderState,obj)}
    requestAnimationFrame(f){return requestAnimationFrame(t=>f(t,{getViewerPose:()=>window.xrPaused?null:({views:[view]}),getHitTestResults:source=>source.low?[{getPose:()=>({transform:{matrix:plane.elements}})}]:[]}))}
    cancelAnimationFrame(i){cancelAnimationFrame(i)}
    async end(){window.busy=true;await new Promise(r=>setTimeout(r,250));window.busy=false;this.dispatchEvent(new Event('end'))}
  }
  Object.defineProperty(navigator,'xr',{value:{requestSession:async()=>new XR()},configurable:true});
  WebGL2RenderingContext.prototype.makeXRCompatible=async()=>{};
  window.XRWebGLLayer=class {
    framebufferWidth=800;framebufferHeight=450;framebuffer=null;
    getViewport(){return {x:0,y:0,width:800,height:450}}
  };
  window.XRWebGLBinding=class {
    constructor(session,gl){
      const t=gl.createTexture();gl.bindTexture(gl.TEXTURE_2D,t);
      gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,448,252,0,gl.RGBA,gl.UNSIGNED_BYTE,rgba);
      gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR);this.t=t;
    }
    getCameraImage(){return this.t}
  };
  const floor=p=>({...p,y:P[1]-1.5});
  // The test supplies the floor and navigation bridge. The viewer owns the
  // texture read, matching, anchoring, drawing, UI and room transition.
  const walk={toNav:v=>new three.Vector3(...nav(v)),axisToNav:nav,eyeHeight:()=>1.5,occluded:()=>false,
    navigation:()=>({nearest:p=>({point:floor(p)}),route:(a,b)=>[a,b]}),toRaw:({x,y,z})=>[x,-y,-z]};
  const entries=new Map(['Display','Door 1'].map((name,i)=>{
    const p=new three.Vector3(...P).addScaledVector(new three.Vector3(...R[2]),2.6).addScaledVector(new three.Vector3(...R[0]),i?.38:-.38);
    return [name,{nav:p,raw:walk.toRaw(p),place:{name,id:name,category:'door'},target:{point:floor(p)}}];
  }));
  const search={search:q=>[...entries.values()].filter(e=>e.place.name.toLowerCase().includes(q)).map(e=>({entry:e.place}))};
  const map={url:'/ar.json',sha256:Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',await(await fetch('/ar.json')).arrayBuffer())),v=>v.toString(16).padStart(2,'0')).join('')};
  const ar=createAR({app:document.body,toast:console.log});
  const args={walk,map,entries,search,startNav:floor({x:0,z:0}),startYaw:0};
  walk.pickFrom=(pos,d)=>({raw:nav(pos.map((v,i)=>v+d[i]*2)),distance:2});
  args.saveTag=async (name,raw)=>{
    window.testTag={name,raw};
    entries.set(name,{raw,nav:walk.toNav(raw),place:{name,id:name,category:'info'}});
    return {entries,search};
  };
  const door={name:'Gate',door:'a',to:{room:'b'},title:'Room B',centre:{x:P[0]+1.5*R[2][0],z:P[2]+1.5*R[2][2]},
    doorway:{spot:floor({x:P[0]+1.5*R[2][0],z:P[2]+1.5*R[2][2]}),outward:{x:R[2][0],z:R[2][2]}}};
  args.exits=()=>window.showDoor?[{...door,mapped:window.hasMap}]:[];
  args.exitFor=()=>door;
  args.searchNow=()=>({search:q=>q==='reception'?[{entry:{id:'b/desk',name:'Reception',roomTitle:'Room B',category:'info'}}]:search.search(q)});
  args.cross=async()=>{
    const entriesB=new Map([['desk',{...entries.get('Door 1'),place:{name:'Reception',id:'desk',category:'info'}}]]);
    window.crossed=true;
    return {map,entries:entriesB,searchNow:()=>null,exits:()=>[],roomName:'Room B'};
  };
  window.resume=()=>{view.camera={width:448,height:252}};
  window.manualStart=()=>{window.xrPaused=false;return ar.open({...args,map:null,saveTag:null})};
  // Simulated rear camera. Reject access while the XR session is ending.
  window.prepareCamera=()=>{
    const canvas=document.createElement('canvas');canvas.width=448;canvas.height=252;
    const ctx=canvas.getContext('2d'),pixels=ctx.createImageData(448,252);
    gray.forEach((v,i)=>pixels.data.set([v,v,v,255],4*i));
    ctx.putImageData(pixels,0,0);
    const stream=canvas.captureStream(10);
    const handle=setInterval(()=>ctx.putImageData(pixels,0,0),100);
    window.streamEnded=()=>{if(stream.getTracks()[0].readyState==='ended'){clearInterval(handle);return true;}return false;};
    navigator.mediaDevices.getUserMedia=async()=>{
      if(window.busy) {window.raced=true; throw Error('XR is still releasing the camera');}
      return stream;
    };
  };
  window.cameraStart=async(refused)=>{
    prepareCamera();
    history.replaceState(null,'','/fixture');
    Object.defineProperty(navigator,'xr',{value:refused?{isSessionSupported:async()=>true,requestSession:async()=>{throw Error('No immersive session')}}:undefined,configurable:true});
    const query=window.matchMedia.bind(window);
    window.matchMedia=q=>q==='(pointer: coarse)'?{matches:true}:query(q);
    const sensor=createAR({app:document.body,toast:console.log});
    if(await sensor.mode!==(refused?'xr':'sensor')) throw Error('sensor not selected');
    return sensor.open({walk,map,entries,search,startNav:floor({x:0,z:0}),startYaw:0});
  };
  await ar.open(args);
}
