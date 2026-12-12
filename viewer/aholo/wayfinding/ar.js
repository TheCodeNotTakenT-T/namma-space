// WebXR uses hit tests. The ordinary camera path uses the site's visual map.
import {cameraAR} from './camera-ar.js';
import * as THREE from 'three';
import {
  anchorFrames, guidance, rotateYaw, travelledAt,
} from '../../src/ar-guide.js';
import { markersAlong } from '../../src/route.js';
import { h, icon, formatDistance } from './dom.js';

const CHEVRON_SPACING = 0.6;
const CHEVRONS_AHEAD = 14;  // metres of route drawn ahead of you in true AR
const FLOW_SPEED = 0.8;     // metres per second the chevrons flow towards the destination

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

const stepLabel = step => !step ? 'Follow the arrow' : step.type === 'arrive' ? 'Arrive' : step.text.replace(/ in .*$/, '');

/**
 * @param {{app: HTMLElement, toast: Function, onClose?: Function}} options
 * @returns {{mode: Promise<string|null>, open: Function, close: Function, isOpen: Function}}
 */
export function createAR({ app, toast, onClose = () => {} }) {
  const mode = detectAR();
  let session = null;   // the running mode's teardown, or null

  // One plate for both modes, in the viewer's sign style: the next instruction on top, controls below.
  const root = h('div', { class: 'wf-ar', hidden: true });
  const signIcon = h('span', { class: 'wf-sign-arrow' });
  const signStep = h('strong', { class: 'wf-sign-step' });
  const signLeft = h('span', { class: 'wf-sign-to' });
  const sign = h('div', { class: 'wf-sign wf-ar-sign' }, signIcon, h('div', { class: 'wf-sign-text' }, signStep, signLeft));
  const note = h('p', { class: 'wf-ar-note' });
  const primary = h('button', { class: 'wf-ar-button primary', type: 'button' });
  const realign = h('button', { class: 'wf-ar-button', type: 'button', hidden: true }, 'Re-align');
  const exit = h('button', { class: 'wf-ar-button', type: 'button', onclick: () => close() }, 'Exit AR');
  const badge = h('span', { class: 'wf-ar-badge' });
  root.append(sign, h('div', { class: 'wf-ar-bottom' }, note, h('div', { class: 'wf-ar-actions' }, primary, realign, exit), badge));
  app.append(root);

  // Called every frame: touch the DOM only when the sign's text changes (rebuilding it each frame cost a slow phone).
  let shown = '';
  function showSign(g, destination) {
    const kind = g.arrived ? 'arrive' : g.next?.type ?? 'straight';
    const step = g.arrived ? 'You have arrived' : `${stepLabel(g.next)}${g.next && g.next.type !== 'arrive' ? ` in ${formatDistance(g.toNext)}` : ''}`;
    const left = g.arrived ? destination : `to ${destination} · ${formatDistance(g.remaining)}`;
    const key = `${kind}|${step}|${left}`;
    if (key === shown) return;
    shown = key;
    signIcon.innerHTML = icon(kind, 34);
    signStep.textContent = step;
    signLeft.textContent = left;
  }

  /**
   * Start AR on a route. `route` = {points, steps, destination, startNav, startYaw}: the route in the walking
   * frame, its describeRoute steps, the place name, and the walker's floor point and heading in the viewer.
   */
  async function open(route) {
    const which = await mode;
    if (!which) { toast('This device cannot show directions in AR.'); return false; }
    close();
    root.hidden = false; root.dataset.mode = which; shown = '';
    document.documentElement.classList.add('ar-active');   // the viewer stops drawing the scan (index.ts)
    if (which === 'sensor') {
      session = cameraAR(root, route, close);
      return true;
    }
    badge.textContent = 'True AR · arrows on the floor';
    showSign(guidance(route.points, route.steps, 0), route.destination);
    primary.hidden = true;
    note.textContent = 'Starting AR…';
    try {
      session = await startXR(route);
      return true;
    } catch (error) {
      close();
      toast(`AR could not start: ${error?.message ?? error}`);
      return false;
    }
  }

  function close() {
    const end = session; session = null;
    if (end) end();
    root.hidden = true;
    document.documentElement.classList.remove('ar-active');
    realign.hidden = true;
    onClose();
  }

  // ---- true AR: WebXR with floor hit tests ------------------------------------------------------------
  async function startXR(route) {
    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setPixelRatio(window.devicePixelRatio);
    renderer.setSize(window.innerWidth, window.innerHeight);
    renderer.xr.enabled = true;
    renderer.xr.setReferenceSpaceType('local');
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(70, window.innerWidth / window.innerHeight, 0.01, 100);
    scene.add(new THREE.HemisphereLight(0xffffff, 0x444444, 2.5));

    // Floor reticle while aligning, chevrons and a destination beacon once placed (the sign's yellow).
    const signal = 0xffd400;
    const reticle = new THREE.Mesh(new THREE.RingGeometry(0.16, 0.22, 40).rotateX(-Math.PI / 2), new THREE.MeshBasicMaterial({ color: signal }));
    reticle.matrixAutoUpdate = false; reticle.visible = false; scene.add(reticle);
    const chevronShape = new THREE.Shape([new THREE.Vector2(-0.16, -0.1), new THREE.Vector2(0, 0.08), new THREE.Vector2(0.16, -0.1),
      new THREE.Vector2(0.16, -0.02), new THREE.Vector2(0, 0.16), new THREE.Vector2(-0.16, -0.02)]);
    const chevronGeometry = new THREE.ShapeGeometry(chevronShape).rotateX(-Math.PI / 2);   // points along -z after rotation
    chevronGeometry.rotateY(Math.PI);                                                         // now along +z, yaw 0
    const chevronMaterial = new THREE.MeshBasicMaterial({ color: signal, transparent: true, opacity: 0.92, side: THREE.DoubleSide, depthWrite: false });
    const chevrons = Array.from({ length: Math.ceil(CHEVRONS_AHEAD / CHEVRON_SPACING) + 2 }, () => {
      const mesh = new THREE.Mesh(chevronGeometry, chevronMaterial); mesh.visible = false; scene.add(mesh); return mesh;
    });
    const beacon = new THREE.Group();
    beacon.add(new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.05, 2.2, 16).translate(0, 1.1, 0), new THREE.MeshBasicMaterial({ color: signal, transparent: true, opacity: 0.75 })));
    beacon.add(new THREE.Mesh(new THREE.RingGeometry(0.3, 0.4, 48).rotateX(-Math.PI / 2), new THREE.MeshBasicMaterial({ color: signal, side: THREE.DoubleSide })));
    // The place's name on a small sign above the beacon (a sprite: always faces you), in the sign's style.
    const label = document.createElement('canvas');
    label.width = 512; label.height = 128;
    const pen = label.getContext('2d');
    pen.fillStyle = '#ffd400'; pen.beginPath(); pen.roundRect(4, 4, 504, 120, 18); pen.fill();
    pen.fillStyle = '#15140d'; pen.font = '700 64px "Barlow Condensed", "Arial Narrow", sans-serif'; pen.textAlign = 'center'; pen.textBaseline = 'middle';
    let name = route.destination;
    while (name.length > 4 && pen.measureText(name).width > 470) name = `${name.slice(0, -2)}…`;
    pen.fillText(name, 256, 66);
    const labelTexture = new THREE.CanvasTexture(label);
    labelTexture.colorSpace = THREE.SRGBColorSpace;
    const sign3d = new THREE.Sprite(new THREE.SpriteMaterial({ map: labelTexture, depthTest: false }));
    sign3d.scale.set(0.8, 0.2, 1); sign3d.position.set(0, 2.45, 0);
    beacon.add(sign3d);
    beacon.visible = false; scene.add(beacon);

    const xrSession = await navigator.xr.requestSession('immersive-ar', {
      requiredFeatures: ['hit-test'], optionalFeatures: ['dom-overlay'], domOverlay: { root },
    });
    await renderer.xr.setSession(xrSession);
    const viewerSpace = await xrSession.requestReferenceSpace('viewer');
    const hitSource = await xrSession.requestHitTestSource({ space: viewerSpace });

    let frames = null, travelled = 0, floorY = 0, started = performance.now();
    const align = () => {
      frames = null; beacon.visible = false; for (const c of chevrons) c.visible = false;
      realign.hidden = true; primary.hidden = false; primary.textContent = 'Place';
      note.textContent = 'Stand where the 3D view showed you, face the same way, aim at the floor near your feet and tap Place.';
    };
    primary.onclick = () => {
      if (!reticle.visible) { note.textContent = 'Move the phone slowly over the floor until the yellow ring appears.'; return; }
      const xrCamera = renderer.xr.getCamera();
      const position = new THREE.Vector3().setFromMatrixPosition(xrCamera.matrixWorld);
      const forward = new THREE.Vector3(); xrCamera.getWorldDirection(forward);
      floorY = new THREE.Vector3().setFromMatrixPosition(reticle.matrix).y;
      frames = anchorFrames({ nav: route.startNav, navYaw: route.startYaw, ar: { x: position.x, y: floorY, z: position.z }, arYaw: Math.atan2(forward.x, forward.z) });
      const end = frames.toAR(route.points.at(-1)); beacon.position.set(end.x, floorY, end.z); beacon.visible = true;
      travelled = 0; started = performance.now();
      primary.hidden = true; realign.hidden = false; reticle.visible = false;
      note.textContent = 'Follow the arrows on the floor.';
    };
    realign.onclick = align;
    align();

    renderer.setAnimationLoop((time, frame) => {
      if (!frame) return;
      const reference = renderer.xr.getReferenceSpace();
      if (!frames) {
        const hit = frame.getHitTestResults(hitSource)[0];
        const pose = hit?.getPose(reference);
        reticle.visible = Boolean(pose);
        if (pose) reticle.matrix.fromArray(pose.transform.matrix);
      } else {
        const xrCamera = renderer.xr.getCamera();
        const position = new THREE.Vector3().setFromMatrixPosition(xrCamera.matrixWorld);
        travelled = travelledAt(route.points, frames.toNav({ x: position.x, y: floorY, z: position.z }), travelled).travelled;
        const phase = ((performance.now() - started) / 1000 * FLOW_SPEED) % CHEVRON_SPACING;
        const markers = markersAlong(route.points, { spacing: CHEVRON_SPACING, phase, from: travelled }).filter(m => m.distance < travelled + CHEVRONS_AHEAD);
        chevrons.forEach((mesh, i) => {
          const marker = markers[i];
          mesh.visible = Boolean(marker);
          if (!marker) return;
          const at = frames.toAR(marker.point), along = rotateYaw(marker.direction, frames.turn);
          mesh.position.set(at.x, floorY + 0.01, at.z);
          mesh.rotation.set(0, Math.atan2(along.x, along.z), 0);
        });
        const g = guidance(route.points, route.steps, travelled);
        showSign(g, route.destination);
        if (g.arrived) note.textContent = `You have arrived at ${route.destination}.`;
      }
      renderer.render(scene, camera);
    });

    let ended = false;
    const teardown = () => {
      if (ended) return; ended = true;
      renderer.setAnimationLoop(null);
      hitSource.cancel?.();
      renderer.dispose(); chevronGeometry.dispose(); chevronMaterial.dispose(); labelTexture.dispose();
    };
    xrSession.addEventListener('end', () => { teardown(); if (session) { session = null; close(); } });
    return () => { teardown(); xrSession.end().catch(() => {}); };
  }

  return { mode, open, close, isOpen: () => !root.hidden };
}
