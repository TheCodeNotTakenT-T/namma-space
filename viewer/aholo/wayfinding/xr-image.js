import * as THREE from 'three';
import {inNavigation} from '../../src/xr-anchor.js';

// An XR camera texture is opaque. Sample it during the XR frame, never attach
// it to a framebuffer. Only a small, top-down copy goes to the matching worker.
export function imageReader(renderer) {
  const target=new THREE.WebGLRenderTarget(1,1,{depthBuffer:false});
  const camera=new THREE.OrthographicCamera(-1,1,1,-1,0,1);
  const quad=new THREE.Mesh(new THREE.PlaneGeometry(2,2),new THREE.ShaderMaterial({
    uniforms:{image:{value:null}}, depthTest:false, depthWrite:false,
    vertexShader:`varying vec2 sampleUV;
      void main(){ sampleUV=vec2(uv.x,1.-uv.y); gl_Position=vec4(position.xy,0.,1.); }`,
    fragmentShader:`uniform sampler2D image; varying vec2 sampleUV;
      void main(){ gl_FragColor=texture2D(image,sampleUV); }`,
  }));
  quad.frustumCulled=false;
  return {
    read(texture,{width,height}) {
      target.setSize(width,height);
      const old=renderer.getRenderTarget(), enabled=renderer.xr.enabled;
      const rgba=new Uint8Array(width*height*4);
      try {
        renderer.xr.enabled=false;
        quad.material.uniforms.image.value=texture;
        renderer.setRenderTarget(target);
        renderer.render(quad,camera);
        // Submit the copy in-frame, but keep drawing while the GPU finishes.
        return renderer.readRenderTargetPixelsAsync(target,0,0,width,height,rgba);
      } finally {
        quad.material.uniforms.image.value=null;
        renderer.setRenderTarget(old);
        renderer.xr.enabled=enabled;
      }
    },
    dispose(){target.dispose();quad.geometry.dispose();quad.material.dispose();},
  };
}

export function visualUpdates(renderer,walk,map,anchor) {
  let worker, reader, ready=false, pending=null, last=-Infinity, failed=!map;
  const unavailable=()=>{failed=true;worker?.terminate();pending=null;};
  if(map) try {
    worker=new Worker(new URL('./ar-worker.js',import.meta.url),{type:'module'});
    worker.onerror=unavailable;
    worker.onmessage=({data})=>{
      if(data.failed) return unavailable();
      if(data.ready) {ready=true;return;}
      const exposure=pending;
      pending=null;
      if(!exposure || exposure.invalid || performance.now()-exposure.time>1300) return;
      const pose=data.pose;
      if(pose) anchor.observe(inNavigation(pose,walk),exposure.sample,exposure.time);
    };
    worker.postMessage({map});
  } catch { unavailable(); }
  return {
    sample(view,sample,time) {
      if(failed || !ready || pending || time-last<260 || !view.camera) return;
      try {
        const texture=renderer.xr.getCameraTexture(view.camera);
        if(!texture?.sourceTexture) return;
        reader??=imageReader(renderer);
        const result=reader.read(texture,sample);
        const {width,height,focal,cx,cy,aspect}=sample;
        last=time;
        pending={time,sample};
        result.then(rgba=>{
          if(pending && !failed) worker.postMessage({rgba,width,height,lens:{focal,cx,cy,aspect}},[rgba.buffer]);
        }).catch(unavailable);
      } catch { unavailable(); }
    },
    get lastImage(){return last;},
    get failed(){return failed;},
    invalidate(){if(pending) pending.invalid=true;},
    dispose(){unavailable();reader?.dispose();},
  };
}
