import {cameraAR} from './camera-ar.js';
import {h} from './dom.js';

/** 'xr' when the phone runs true AR, 'sensor' when it has a camera and motion sensors, otherwise null. */
export async function detectAR() {
  // ?ar=sensor or ?ar=xr forces a mode (demos, and checking the AR screens on a laptop).
  const forced = new URLSearchParams(window.location.search).get('ar');
  if (forced === 'sensor' || forced === 'xr') return forced;
  try {
    if (navigator.xr?.isSessionSupported && await navigator.xr.isSessionSupported('immersive-ar')) return 'xr';
  } catch { /* fall through to the sensor check */ }
  const phone = window.matchMedia?.('(pointer: coarse)').matches;
  const camera = Boolean(navigator.mediaDevices?.getUserMedia);
  return phone && camera ? 'sensor' : null;
}


export function createAR({app,toast,onClose=()=>{}}) {
  const mode=detectAR();
  const root=h('div',{class:'wf-ar',hidden:true});
  app.append(root);
  let dispose=null;
  function close() {
    const end=dispose;
    dispose=null;
    end?.();
    root.hidden=true;
    document.documentElement.classList.remove('ar-active');
    onClose();
  }
  async function open(route) {
    const which=await mode;
    if(!which) {toast('This device cannot show directions in AR.');return false;}
    if(dispose) close();
    root.hidden=false;
    document.documentElement.classList.add('ar-active');
    function launch(kind) {
      root.dataset.mode=kind;
      const stop=cameraAR(root,route,close,kind==='xr'?async()=>{
        if(dispose!==stop) return;
        // An immersive session can own the rear camera until end() resolves.
        // A close or new launch while waiting cancels this handoff.
        const switching=()=>{};
        dispose=switching;
        await stop();
        if(dispose===switching) launch('sensor');
      }:null);
      dispose=stop;
    }
    launch(which);
    return true;
  }
  return {mode,open,close,isOpen:()=>!root.hidden};
}
