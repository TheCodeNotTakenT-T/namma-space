import {
    createViewer,
    Events,
    setViewerConfig,
    PerspectiveCamera,
    BackgroundMode,
    Vector3,
    Color,
    SplatLoader,
    SplatUtils,
    Events,
    ToneMapping,
} from '@manycore/aholo-viewer';
import { CameraControl } from './camera-control.js';
import {createWalkingTools} from './walking-tools.js';
import {ResolutionBudget} from './performance.js';
import {watchOpening} from './opening.js';
import {validateViewerManifest, sceneIdentity} from './saved-walk.js';
import {createWayfinding} from './wayfinding/index.js';

// DOM Elements
const container = document.getElementById('viewer-container') as HTMLElement;
const loadingOverlay = document.getElementById('loading-overlay') as HTMLElement;
const loadingTitle = document.getElementById('loading-title') as HTMLElement;
const loadingSubtitle = document.getElementById('loading-subtitle') as HTMLElement;
const fileStatusDot = document.getElementById('file-status-dot') as HTMLElement;
const fileNameEl = document.getElementById('file-name') as HTMLElement;
const splatCountEl = document.getElementById('splat-count') as HTMLElement;
const statFps = document.getElementById('stat-fps') as HTMLElement;
const statMs = document.getElementById('stat-ms') as HTMLElement;
const btnUpload = document.getElementById('btn-upload') as HTMLButtonElement;
const fileInput = document.getElementById('file-input') as HTMLInputElement;
const btnReset = document.getElementById('btn-reset') as HTMLButtonElement;
const btnAutoRotate = document.getElementById('btn-auto-rotate') as HTMLButtonElement;
const btnSettings = document.getElementById('btn-settings') as HTMLButtonElement;
const btnCloseSidebar = document.getElementById('btn-close-sidebar') as HTMLButtonElement;
const sidebar = document.getElementById('sidebar') as HTMLElement;
const selectCoord = document.getElementById('select-coord') as HTMLSelectElement;
const selectCameraMode = document.getElementById('select-camera-mode') as HTMLSelectElement;
const rangeFov = document.getElementById('range-fov') as HTMLInputElement;
const valFov = document.getElementById('val-fov') as HTMLElement;
const rangeSpeed = document.getElementById('range-speed') as HTMLInputElement;
const valSpeed = document.getElementById('val-speed') as HTMLElement;
const colorBtns = document.querySelectorAll<HTMLButtonElement>('.color-btn');
const toggleSplatting = document.getElementById('toggle-splatting') as HTMLInputElement;
const togglePrecalculate = document.getElementById('toggle-precalculate') as HTMLInputElement;
const selectTone = document.getElementById('select-tone') as HTMLSelectElement;
const rangeExposure = document.getElementById('range-exposure') as HTMLInputElement;
const valExposure = document.getElementById('val-exposure') as HTMLElement;
const infoSplats = document.getElementById('info-splats') as HTMLElement;
const infoFormat = document.getElementById('info-format') as HTMLElement;
const infoSize = document.getElementById('info-size') as HTMLElement;
const dragOverlay = document.getElementById('drag-overlay') as HTMLElement;
const toastEl = document.getElementById('toast') as HTMLElement;

// State
let viewer: ReturnType<typeof createViewer>;
let camera: PerspectiveCamera;
let control: CameraControl;
let currentSplat: any = null;
let opening: ReturnType<typeof watchOpening> | null = null;
let currentCentroid = new Vector3(0, 0, 0);
let currentBoundingDim = 2.0;
// Up to 200,000 splat centres (x, y, z triples), kept to work out where the walls are.
let splatSample: Float32Array | null = null;
let currentMeasures: any = null;
let needsRender = true;
let currentBgColor = new Color(0.043, 0.059, 0.09); // #0b0f17
let baseSpeed = 0.5;
let autoRotate = false;
let walkingTools: ReturnType<typeof createWalkingTools>;
let wayfinding: ReturnType<typeof createWayfinding>;
// Tagging tools are offered while developing locally, or on a hosted space opened with ?studio=1. The studio's
// editor link also carries the space's edit key after # (never sent to a server), which lets Save store places
// on the live site (functions/scene/venue.json.js).
const editKey = new URLSearchParams(location.hash.slice(1)).get('key');
const studioAllowed = import.meta.env.DEV || new URLSearchParams(location.search).has('studio') || Boolean(editKey);
const resolutionBudget = new ResolutionBudget();
// Phones: splats at the full device pixel ratio (often 3x) made a 1.5M-splat scan crawl on a phone browser (10 Dec), so
// touch devices start in Auto (CSS-pixel resolution, lowered further when frames run late).
const touchDevice = typeof matchMedia === 'function' && matchMedia('(pointer: coarse)').matches;
let performanceMode = touchDevice ? 'auto' : 'native';
if (touchDevice) resolutionBudget.reset(.75);
const motionSamples: number[] = [];
const submitSamples: number[] = [];
function applyResolution() {
    if (!viewer) return;
    // Aholo multiplies this setting by devicePixelRatio internally.
    const scale = performanceMode === 'native' ? window.devicePixelRatio || 1 :
        performanceMode === 'performance' ? .7 : performanceMode === 'auto' ? resolutionBudget.scale : 1;
    viewer.renderPixelRatio = scale / (window.devicePixelRatio || 1);
    const label = document.getElementById('resolution-status');
    if (label) label.textContent = `${Math.round(scale * 100)}% of CSS resolution`;
    needsRender = true;
}

function showToast(message: string, type: 'success' | 'error' = 'success') {
    toastEl.textContent = message;
    toastEl.className = `toast show ${type}`;
    setTimeout(() => {
        toastEl.className = 'toast';
    }, 3500);
}

/** Fill of the loading bar, 0..1. Downloading takes it to 85%; parsing and preparing the floor finish it. */
function setLoadingProgress(fraction: number) {
    const bar = document.getElementById('loading-progress');
    if (bar) bar.style.width = `${Math.round(Math.min(1, Math.max(0, fraction)) * 100)}%`;
}

function updateLoadingState(show: boolean, title = '', subtitle = '') {
    if (show) {
        loadingOverlay.classList.remove('hidden');
        if (title) loadingTitle.textContent = title;
        if (subtitle) loadingSubtitle.textContent = subtitle;
        fileStatusDot.className = 'file-status-dot loading';
    } else {
        loadingOverlay.classList.add('hidden');
        fileStatusDot.className = 'file-status-dot';
    }
}

function applyViewerPipeline() {
    if (!viewer) return;
    const toneMappingMap: Record<string, ToneMapping> = {
        linear: ToneMapping.Linear,
        reinhard: ToneMapping.Reinhard,
        neutral: ToneMapping.Neutral,
        aces: ToneMapping.ACES,
        acesFilmic: ToneMapping.ACESFilmic,
    };

    setViewerConfig(viewer, {
        pipeline: {
            Background: {
                background: {
                    active: BackgroundMode.BasicBackground,
                    basic: { color: currentBgColor, alpha: 1 },
                },
                ground: { enabled: false },
            },
            Splatting: {
                enabled: toggleSplatting.checked,
                pack: {
                    precalculateEnabled: togglePrecalculate.checked,
                },
                toneMapping: {
                    enabled: selectTone.value !== 'linear',
                    toneMapping: toneMappingMap[selectTone.value] ?? ToneMapping.Linear,
                    exposure: Number(rangeExposure.value),
                },
            },
            TAA: { enabled: false },
        },
    });
    needsRender = true;
}

function resetCameraView() {
    if (!camera || !control) return;
    walkingTools?.pause();
    const coord = selectCoord.value;
    const cx = currentCentroid.x;
    const cy = currentCentroid.y;
    const cz = currentCentroid.z;
    // Calibrated framing distance inside the room interior
    const dist = Math.max(2.0, currentBoundingDim * 0.38);

    switch (coord) {
        case 'aholo':
            // +Z Up
            camera.up.set(0, 0, 1);
            camera.position.set(cx, cy - dist * 0.9, cz + dist * 0.3);
            break;
        case 'opengl':
            // +Y Up
            camera.up.set(0, 1, 0);
            camera.position.set(cx, cy + dist * 0.25, cz + dist);
            break;
        case 'opencv':
        default:
            // -Y Up (standard Gaussian Splatting) - angled to face room interior
            camera.up.set(0, -1, 0);
            camera.position.set(cx + dist * 0.65, cy - dist * 0.2, cz + dist * 0.65);
            break;
    }

    camera.lookAt(new Vector3(cx, cy, cz));
    camera.far = Math.max(5000, dist * 30);
    camera.updateProjectionMatrix();

    control.setOrbitCenter({ x: cx, y: cy, z: cz });
    control.stop();
    needsRender = true;
}

// A room is tens of megabytes: show how much has arrived so a slow connection does not look frozen.
async function downloadWithProgress(response: Response, onProgress: (received: number) => void): Promise<ArrayBuffer> {
    const reader = response.body?.getReader();
    if (!reader) return response.arrayBuffer();
    const chunks: Uint8Array[] = [];
    let received = 0;
    for (;;) {
        const {done, value} = await reader.read();
        if (done) break;
        chunks.push(value);
        received += value.length;
        onProgress(received);
    }
    const bytes = new Uint8Array(received);
    let offset = 0;
    for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.length; }
    return bytes.buffer;
}

/** Download a room's splat file (in parts when it was split for hosting) and check it against the manifest. */
async function downloadRoomSplat(source: string, displayName: string, pairing: any, onProgress: (received: number) => void = () => {}) {
    const urls = pairing.splatParts
        ? Array.from({length: pairing.splatParts}, (_, i) => `${source}.${String(i).padStart(3, '0')}`) : [source];
    const pieces: Uint8Array[] = [];
    let received = 0;
    for (const url of urls) {
        const response = await fetch(url);
        if (!response.ok) throw Error('Room visual file is unavailable.');
        const piece = new Uint8Array(await downloadWithProgress(response, now => onProgress(received + now)));
        pieces.push(piece);
        received += piece.byteLength;
    }
    const bytes = pieces.length === 1 ? pieces[0] : new Uint8Array(received);
    if (pieces.length > 1) { let offset = 0; for (const piece of pieces) { bytes.set(piece, offset); offset += piece.byteLength; } }
    if (bytes.byteLength !== pairing.splatBytes) throw Error('Room visual file is incomplete.');
    const digest = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)), b => b.toString(16).padStart(2, '0')).join('');
    if (digest !== pairing.splatHash) throw Error('Room visual file changed. Re-import the matching result.');
    return new File([bytes], displayName);
}

/** What the viewer needs to know about a splat besides drawing it: its extent and a sample of its centres. */
function measureSplat(data: any) {
    const count = data.counts;
    const centers = new Float32Array(count * 3);
    data.fillCenters(centers);

    let minX = Infinity, minY = Infinity, minZ = Infinity;
    let maxX = -Infinity, maxY = -Infinity, maxZ = -Infinity;
    let sumX = 0, sumY = 0, sumZ = 0;

    for (let i = 0; i < count; i++) {
        const x = centers[i * 3];
        const y = centers[i * 3 + 1];
        const z = centers[i * 3 + 2];
        if (x < minX) minX = x; if (x > maxX) maxX = x;
        if (y < minY) minY = y; if (y > maxY) maxY = y;
        if (z < minZ) minZ = z; if (z > maxZ) maxZ = z;
        sumX += x; sumY += y; sumZ += z;
    }

    const stride = Math.max(1, Math.ceil(count / 200000));
    const sample = new Float32Array(Math.floor(count / stride) * 3);
    for (let i = 0, j = 0; j + 2 < sample.length; i += stride, j += 3) { sample[j] = centers[i * 3]; sample[j + 1] = centers[i * 3 + 1]; sample[j + 2] = centers[i * 3 + 2]; }
    return {count, sample, centroid: new Vector3(sumX / count, sumY / count, sumZ / count),
        size: Math.max(maxX - minX, maxY - minY, maxZ - minZ) || 2.0};
}

function useMeasures({count, sample, centroid, size}: ReturnType<typeof measureSplat>) {
    splatCountEl.textContent = `(${count.toLocaleString()} splats)`;
    infoSplats.textContent = count.toLocaleString();
    splatSample = sample;
    currentCentroid = centroid;
    currentBoundingDim = size;
    baseSpeed = Math.max(0.1, size * 0.15);
}

function freeSplat(splat: any) {
    viewer.getScene().remove(splat);
    if (typeof splat.freeAllGpuResourceOwned === 'function') splat.freeAllGpuResourceOwned();
    else if (typeof splat.freeGPU === 'function') splat.freeGPU();
}

async function loadSplatSource(source: string | File, displayName: string, fileSizeStr: string, pairing: any = null) {
    updateLoadingState(true, displayName.replace(/\.spz$/, ''), 'Starting');
    setLoadingProgress(0.02);
    fileNameEl.textContent = displayName;
    infoSize.textContent = fileSizeStr;

    try {
        let input = source;
        if (typeof source === 'string' && pairing?.splatHash) {
            const expected = pairing.splatBytes;
            input = await downloadRoomSplat(source, displayName, pairing, received => {
                loadingSubtitle.textContent = received < expected
                    ? `Downloading ${(received / 1e6).toFixed(1)} of ${(expected / 1e6).toFixed(1)} MB` : 'Checking the download';
                setLoadingProgress(received / expected * 0.85);
            });
        }
        let fileType = SplatLoader.SplatFileType.PLY;
        const nameLower = displayName.toLowerCase();
        if (nameLower.endsWith('.sog')) fileType = SplatLoader.SplatFileType.SOG;
        else if (nameLower.endsWith('.spz')) fileType = SplatLoader.SplatFileType.SPZ;
        else if (nameLower.endsWith('.splat')) fileType = SplatLoader.SplatFileType.SPLAT;
        else if (nameLower.endsWith('.ksplat')) fileType = SplatLoader.SplatFileType.KSPLAT;

        loadingSubtitle.textContent = 'Unpacking the 3D model';
        setLoadingProgress(0.9);
        const data = await SplatLoader.parseSplatData(
            fileType,
            input,
            SplatLoader.SplatPackType.Compressed,
        );

        loadingSubtitle.textContent = 'Handing it to your graphics card';
        setLoadingProgress(0.95);

        // Remove old splat if exists
        if (currentSplat) {
            freeSplat(currentSplat);
            currentSplat = null;
        }

        const splat = await SplatUtils.createSplat(data);
        if (pairing?.walkingSetup) opening = watchOpening(splat, Events);
        viewer.getScene().add(splat);
        currentSplat = splat;
        walkingTools?.setSource(pairing || null);

        const measures = measureSplat(data), count = measures.count;
        useMeasures(measures);
        currentMeasures = measures;
        infoFormat.textContent = fileType === SplatLoader.SplatFileType.PLY ? 'PLY (3D Gaussian Splat)' : '3DGS Format';
        control.moveSpeed = baseSpeed * Number(rangeSpeed.value);

        resetCameraView();
        if (pairing?.initialView) {
            const v = pairing.initialView, p = v.position, r = v.rotation;
            if (p?.length === 3 && r?.length === 3 &&
                [...p, ...r.flat(), v.height, v.fy].every(Number.isFinite) && v.fy > 0) {
                camera.position.set(...p);
                // Turning happens around camera.up: the room's up keeps the horizon level; one frame's up is tilted.
                const up = v.up ?? [-r[0][1], -r[1][1], -r[2][1]];
                camera.up.set(up[0], up[1], up[2]);
                const target = {x:p[0]+r[0][2]*3, y:p[1]+r[1][2]*3, z:p[2]+r[2][2]*3};
                camera.lookAt(new Vector3(target.x, target.y, target.z));
                // A walkthrough reads best near a human field of view, not the camera's narrow one.
                camera.fov = Number(rangeFov.value);
                camera.updateProjectionMatrix();
                control.setOrbitCenter(target); control.stop();
            }
        }
        applyViewerPipeline();
        // Keep the same loading frame through the handoff to walking. Otherwise
        // the first, partially sorted splats flash through while venue.json loads.
        if (!pairing?.walkingSetup) updateLoadingState(false);
        if (!pairing) showToast(`Loaded ${displayName} (${count.toLocaleString()} splats)`, 'success');
    } catch (err: any) {
        console.error('Failed to load splat:', err);
        updateLoadingState(false);
        fileStatusDot.className = 'file-status-dot error';
        splatCountEl.textContent = '(Error)';
        if (pairing) throw err;
        showToast(err?.message || 'Failed to load point cloud', 'error');
    }
}

function setupViewer() {
    const width = container.clientWidth || window.innerWidth;
    const height = container.clientHeight || window.innerHeight;

    viewer = createViewer('ply-viewer', container, { antialiasing: false });
    applyResolution();
    camera = new PerspectiveCamera(Number(rangeFov.value), width / height, 0.05, 2000);
    viewer.setCamera(camera);

    control = new CameraControl(camera, container, {
        enabled: true,
        useOrbit: selectCameraMode.value === 'orbit',
        orbitMinDistance: 0.01,
        moveSpeed: baseSpeed,
        lookSpeed: 0.004,
        wheelSpeed: 0.006,
        panSpeed: 0.006,
    });

    applyViewerPipeline();

    // Resize handler
    const onResize = () => {
        const w = container.clientWidth || window.innerWidth;
        const h = container.clientHeight || window.innerHeight;
        if (w > 0 && h > 0) {
            camera.aspect = w / h;
            camera.updateProjectionMatrix();
            applyResolution();
            needsRender = true;
        }
    };
    window.addEventListener('resize', onResize);

    // Frame rendering & FPS loop
    let lastTime = performance.now();
    let frameCount = 0;
    let submissionMs = 0;
    let fpsTimer = performance.now();
    let previousActive = false;
    let frameIntervals: number[] = [];

    function renderLoop(now: number) {
        // While AR directions are open the camera view covers the scan: drawing millions of splats behind it froze a
        // phone (10 Dec). Skip all scene work until AR closes.
        if (document.documentElement.classList.contains('ar-active')) {
            lastTime = now; needsRender = true;
            requestAnimationFrame(renderLoop);
            return;
        }
        const interval = now - lastTime;
        const delta = Math.min(interval / 1000, 0.1);
        lastTime = now;

        if (autoRotate && !walkingTools?.isWalking() && control && !control.getState().interacting) {
            const angle = delta * 0.35;
            const x = camera.position.x - currentCentroid.x;
            const z = camera.position.z - currentCentroid.z;
            const cosA = Math.cos(angle);
            const sinA = Math.sin(angle);
            camera.position.x = currentCentroid.x + (x * cosA - z * sinA);
            camera.position.z = currentCentroid.z + (x * sinA + z * cosA);
            camera.lookAt(currentCentroid);
            needsRender = true;
        }

        const moved = control.update(delta);
        const walkingMoved = walkingTools?.tick(moved);
        // Guided walking and the flowing route arrows also need fresh frames.
        const guided = wayfinding?.frame(delta);
        if (guided) needsRender = true;
        const active = Boolean(moved || walkingMoved || autoRotate);
        if (active && previousActive && !document.hidden && interval > 0 && interval < 2000) {
            frameIntervals.push(interval);
            motionSamples.push(interval);
            if (motionSamples.length > 3600) motionSamples.shift();
        }
        if (performanceMode === 'auto' && resolutionBudget.sample(interval, active && previousActive && !document.hidden)) applyResolution();
        previousActive = active;
        if (moved || walkingMoved || autoRotate || needsRender) {
            const submitStart = performance.now();
            viewer.render();
            const submittedMs = performance.now() - submitStart;
            submissionMs += submittedMs;
            if (active && !document.hidden) {
                submitSamples.push(submittedMs);
                if (submitSamples.length > 3600) submitSamples.shift();
            }
            frameCount++;
            needsRender = false;
        }

        if (now - fpsTimer >= 500) {
            const fps = Math.round((frameCount * 1000) / (now - fpsTimer));
            statFps.textContent = String(fps);
            statMs.textContent = frameCount ? (submissionMs / frameCount).toFixed(1) + ' ms CPU' : 'idle';
            const pacing = document.getElementById('frame-pacing');
            if (pacing) {
                const sorted = frameIntervals.slice().sort((a,b)=>a-b);
                pacing.textContent = sorted.length ? `Motion p90: ${sorted[Math.floor((sorted.length-1)*.9)].toFixed(1)} ms (60 FPS budget: 16.7 ms)` : 'Move to measure frame pacing; idle is not low FPS.';
            }
            frameIntervals = [];
            submissionMs = 0;
            frameCount = 0;
            fpsTimer = now;
        }

        requestAnimationFrame(renderLoop);
    }

    viewer.requestRenderHandler = () => {
        needsRender = true;
    };

    requestAnimationFrame(renderLoop);
}

function setupUI() {
    document.getElementById('download-performance')?.addEventListener('click', () => {
        const summary = (samples: number[]) => {
            const sorted = samples.slice().sort((a,b)=>a-b);
            const mean = samples.reduce((a,b)=>a+b,0) / samples.length;
            return samples.length ? {samples:samples.length,meanMs:mean,
                p50Ms:sorted[Math.floor((sorted.length-1)*.5)],p90Ms:sorted[Math.floor((sorted.length-1)*.9)],
                p99Ms:sorted[Math.floor((sorted.length-1)*.99)],over33ms:samples.filter(x=>x>33.3).length} : null;
        };
        const report = {version:1,createdAt:new Date().toISOString(),viewer:'aholo',mode:performanceMode,
            viewport:{width:innerWidth,height:innerHeight,devicePixelRatio},renderPixelRatio:viewer.renderPixelRatio,
            splats:infoSplats.textContent,motion:summary(motionSamples),cpuSubmission:summary(submitSamples),
            note:'Foreground moving-frame intervals; not GPU timer measurements. No capture images or file paths included.'};
        const url=URL.createObjectURL(new Blob([JSON.stringify(report,null,2)],{type:'application/json'}));
        const link=document.createElement('a');link.href=url;link.download='namma-performance.json';link.click();
        setTimeout(()=>URL.revokeObjectURL(url),1000);
    });
    const modeSelect = document.getElementById('performance-mode') as HTMLSelectElement | null;
    if (modeSelect) modeSelect.value = performanceMode;   // phones start in Auto
    modeSelect?.addEventListener('change', (event) => {
        performanceMode = (event.target as HTMLSelectElement).value;
        motionSamples.length=0;submitSamples.length=0;
        resolutionBudget.reset(); applyResolution();
    });
    // Open File button
    btnUpload.addEventListener('click', () => {
        fileInput.click();
    });

    fileInput.addEventListener('change', () => {
        const file = fileInput.files?.[0];
        if (file) {
            const sizeMb = (file.size / (1024 * 1024)).toFixed(1) + ' MB';
            loadSplatSource(file, file.name, sizeMb);
        }
        fileInput.value = '';
    });

    // Reset button
    btnReset.addEventListener('click', resetCameraView);

    // Auto rotate turntable button
    btnAutoRotate.addEventListener('click', () => {
        autoRotate = !autoRotate;
        if (autoRotate) {
            walkingTools?.pause();
            btnAutoRotate.classList.add('btn-primary');
            showToast('Turntable auto-rotation active', 'success');
        } else {
            btnAutoRotate.classList.remove('btn-primary');
            showToast('Turntable stopped', 'success');
        }
        needsRender = true;
    });

    // Sidebar toggle
    btnSettings.addEventListener('click', () => {
        sidebar.classList.toggle('hidden');
    });

    btnCloseSidebar.addEventListener('click', () => {
        sidebar.classList.add('hidden');
    });

    // Coordinate system change
    selectCoord.addEventListener('change', () => {
        resetCameraView();
    });

    // Camera mode change
    selectCameraMode.addEventListener('change', () => {
        const selectedMode = selectCameraMode.value;
        walkingTools?.pause();
        selectCameraMode.value = selectedMode;
        const isOrbit = selectCameraMode.value === 'orbit';
        control.setOptions({ useOrbit: isOrbit });
        needsRender = true;
    });

    // FOV slider
    rangeFov.addEventListener('input', () => {
        const fov = Number(rangeFov.value);
        valFov.textContent = `${fov}°`;
        camera.fov = fov;
        camera.updateProjectionMatrix();
        needsRender = true;
    });

    // Speed slider
    rangeSpeed.addEventListener('input', () => {
        const mult = Number(rangeSpeed.value);
        valSpeed.textContent = `${mult.toFixed(2)}x`;
        control.moveSpeed = baseSpeed * mult;
    });

    // Background color buttons
    colorBtns.forEach(btn => {
        btn.addEventListener('click', () => {
            colorBtns.forEach(b => b.classList.remove('active'));
            btn.classList.add('active');
            const hex = btn.dataset.color || '#0b0f17';
            // Parse hex to 0..1 RGB
            const r = parseInt(hex.slice(1, 3), 16) / 255;
            const g = parseInt(hex.slice(3, 5), 16) / 255;
            const b = parseInt(hex.slice(5, 7), 16) / 255;
            currentBgColor = new Color(r, g, b);
            applyViewerPipeline();
        });
    });

    // Pipeline toggles
    toggleSplatting.addEventListener('change', applyViewerPipeline);
    togglePrecalculate.addEventListener('change', applyViewerPipeline);
    selectTone.addEventListener('change', applyViewerPipeline);
    rangeExposure.addEventListener('input', () => {
        valExposure.textContent = Number(rangeExposure.value).toFixed(1);
        applyViewerPipeline();
    });

    // Keyboard shortcuts
    window.addEventListener('keydown', (e) => {
        if (e.target instanceof HTMLInputElement || e.target instanceof HTMLSelectElement) return;
        if (e.key === 'r' || e.key === 'R') {
            resetCameraView();
        }
    });

    // Drag and Drop
    let dragDepth = 0;
    window.addEventListener('dragenter', (e) => {
        e.preventDefault();
        dragDepth++;
        dragOverlay.classList.add('active');
    });

    window.addEventListener('dragover', (e) => {
        e.preventDefault();
    });

    window.addEventListener('dragleave', (e) => {
        e.preventDefault();
        dragDepth--;
        if (dragDepth <= 0) {
            dragDepth = 0;
            dragOverlay.classList.remove('active');
        }
    });

    window.addEventListener('drop', (e) => {
        e.preventDefault();
        dragDepth = 0;
        dragOverlay.classList.remove('active');

        const file = e.dataTransfer?.files?.[0];
        if (file) {
            const sizeMb = (file.size / (1024 * 1024)).toFixed(1) + ' MB';
            loadSplatSource(file, file.name, sizeMb);
        }
    });
}

// Bootstrap
/** Read and check a room's manifest: what to download, how to walk it and where its places are. */
async function readRoomManifest(url: URL, {library = false} = {}) {
    if (url.origin !== location.origin) throw Error('Room manifest must be hosted with this viewer.');
    const response = await fetch(url);
    if (!response.ok) throw Error('Room manifest is unavailable.');
    const manifest = validateViewerManifest(await response.json());
    const pairing = {title: manifest.title, splatHash: manifest.splat.sha256, splatBytes: manifest.splat.bytes, splatParts: manifest.splat.parts,
         collisionUrl: new URL(manifest.collision.file, url).href,
         collisionHash: manifest.collision.sha256, initialView: manifest.initialView,
         walkingSetup: manifest.walkingSetup};
    // Places and zones travel with the scene as venue.json. The local scene library always answers for it
    // (and accepts saves); a packaged site lists it in the manifest when it exists, and a published one
    // accepts saves made with its edit key.
    const venueUrl = library || manifest.venue ? new URL('venue.json', url).href : undefined;
    const scene = {identity: sceneIdentity(pairing), title: manifest.title, venueUrl,
        arMap: manifest.arMap ? {url: new URL(manifest.arMap.file, url).href, sha256:manifest.arMap.sha256} : null,
        saveUrl: library || editKey ? venueUrl : undefined, saveKey: library ? undefined : editKey ?? undefined,
        drafts: studioAllowed};
    return {pairing, scene, splatUrl: new URL(manifest.splat.file, url).href, fileName: manifest.title + '.spz',
        fileSize: (manifest.splat.bytes / 1024 / 1024).toFixed(1) + ' MB',
        opening: manifest.opening ? new URL('opening.jpg', url).href : null};
}

/** Open a room as the first thing on screen, showing its opening picture until the walk is ready. */
async function loadRoomManifest(url: URL, options = {}) {
    try {
        return await openRoom(url, options);
    } finally {
        opening?.dispose();
        opening = null;
        updateLoadingState(false);
        const poster = loadingOverlay.querySelector('.opening-frame');
        if (poster) setTimeout(() => poster.remove(), 450); // let the overlay fade out
    }
}

async function openRoom(url: URL, options = {}) {
    const room = await readRoomManifest(url, options);
    if (room.opening) {
        const image = new Image();
        image.alt = '';
        image.className = 'opening-frame';
        image.fetchPriority = 'high';
        image.src = room.opening;
        loadingOverlay.prepend(image);
    }
    await loadSplatSource(room.splatUrl, room.fileName, room.fileSize, room.pairing);
    await wayfinding.setScene(room.scene);
    // A scene with a saved walking setup opens straight into the walk: no setup panel, no extra click.
    if (walkingTools.hasSavedSetup()) {
        updateLoadingState(true, room.scene.title, 'Working out where you can walk');
        setLoadingProgress(0.98);
        await walkingTools.resumeSaved();
        needsRender = true;
        if (opening) await opening.presented();
        else await new Promise(resolve => setTimeout(resolve, 1000));
        // Crossfade directly to the complete model. The old radial reveal
        // hid the far wall for up to 2.8 s after the entrance was ready.
    }
    // Without a saved walking setup the setup tools are needed; with one, the wayfinding view has taken over.
    document.getElementById('app')?.classList.remove('wf-boot');
    return room;
}

// ---- Building mode: walking through linked doors into other rooms. ?scene=<id>&building=1 for the scene library while
// developing, ?building=<building.json>&room=<id> for a published building ----

/** Get a room ready beside the one on screen, without showing it. */
async function prepareRoom(id: string, source: any, computeSolid: any) {
    const room = await readRoomManifest(source.manifest(id), {library: source.library});
    const [venue, file] = await Promise.all([wayfinding.loadVenue(room.scene), downloadRoomSplat(room.splatUrl, room.fileName, room.pairing)]);
    const solid = await walkingTools.prepare(room.pairing, computeSolid);
    try {
        const data = await SplatLoader.parseSplatData(SplatLoader.SplatFileType.SPZ, file, SplatLoader.SplatPackType.Compressed);
        const measures = measureSplat(data);
        return {...room, id, venue, solid, measures, splat: await SplatUtils.createSplat(data) as any};
    } catch (error) { walkingTools.release(solid); throw error; }
}

/**
 * Put a prepared room on screen, standing in one of its doorways. Returns the room left behind, still prepared.
 * Resolves once the new room can be looked at: its splats are sorted for this viewpoint and drawn.
 */
async function showRoom(room: any, doorway: any, leaving: any) {
    const {room: manifest, id} = leaving;
    const left = {...manifest, id, venue: wayfinding.venue(), splat: currentSplat, measures: currentMeasures, solid: null as any};
    left.solid = walkingTools.enter(room.solid, doorway);          // the camera first, so the first sort is the right one
    viewer.getScene().remove(currentSplat);
    const sorted = new Promise<void>(resolve => {
        const late = setTimeout(resolve, 2500);
        room.splat.once(Events.SplatSortedEvent, () => { clearTimeout(late); resolve(); });
    });
    viewer.getScene().add(room.splat);
    currentSplat = room.splat; currentMeasures = room.measures;
    useMeasures(room.measures);
    fileNameEl.textContent = room.fileName; infoSize.textContent = room.fileSize;
    await wayfinding.setScene(room.scene, room.venue);
    viewer.getScene().notifySceneChange(); needsRender = true;
    // Immersive sessions can suspend window frames. AR has its own render loop.
    if (!document.documentElement.classList.contains('ar-active')) {
        await sorted;
        for (let i = 0; i < 2; i++) { needsRender = true; await new Promise(resolve => requestAnimationFrame(resolve)); }
    }
    return left;
}

function releaseRoom(room: any) {
    freeSplat(room.splat);
    walkingTools.release(room.solid);
}

async function readBuilding(source: any) {
    const response = await fetch(source.building);
    if (!response.ok) throw Error((await response.text()) || 'The building is unavailable.');
    return response.json();
}

async function startBuilding(source: any, building: any, id: string, room: any, onRoom: (id: string) => void) {
    const [{createBuildingWalk}, {computeSolid}] = await Promise.all([import('./building/walk.js'), import('./building/solid.js')]);
    const current = {id, room};
    createBuildingWalk({
        app: document.getElementById('app') as HTMLElement, container, source, building, start: {id, title: room.scene.title},
        walk: walkingTools, wayfinding, toast: showToast, releaseRoom,
        prepareRoom: (next: string) => prepareRoom(next, source, computeSolid),
        async showRoom(next: any, doorway: any) {
            const left = await showRoom(next, doorway, current);
            current.id = next.id; current.room = next;
            onRoom(next.id);
            return left;
        },
    });
}

async function init() {
    setupViewer();
    setupUI();
    const dirty = () => { viewer.getScene().notifySceneChange(); needsRender = true; };
    walkingTools=createWalkingTools({viewer,camera,control,container,dirty,
        onWalkingStart:()=>{autoRotate=false;btnAutoRotate.classList.remove('btn-primary');}});
    wayfinding = createWayfinding({app: document.getElementById('app') as HTMLElement, container, viewer, camera, control,
        walk: walkingTools, dirty, toast: showToast, studioAllowed, getSplat: () => currentSplat, getSplatSample: () => splatSample});
    // Opening a splat file from disk is a development tool; it lives with the corner tools.
    if (import.meta.env.DEV) { btnUpload.querySelector('svg')?.remove(); wayfinding.adoptTool(btnUpload); }
    // Local development only: lets browser checks drive the app.
    if (import.meta.env.DEV) (window as any).__namma = {wayfinding, walkingTools, camera, viewer};

    // Load local point_cloud.ply
    updateLoadingState(false);
    fileNameEl.textContent = 'Choose a room file';
    splatCountEl.textContent = '';
    const portable = new URLSearchParams(location.search).get('manifest');
    const published = new URLSearchParams(location.search).get('building');
    const opening = portable || (published && published !== '1') || (import.meta.env.DEV && new URLSearchParams(location.search).get('scene'));
    if (!opening) document.getElementById('app')?.classList.remove('wf-boot');
    if (portable) {
        const roomTools = document.querySelector('.namma-status a') as HTMLElement;
        if (roomTools) roomTools.hidden = true;
        sidebar.classList.add('hidden');
        try {
            await loadRoomManifest(new URL(portable, location.href));
        }
        catch (error: any) { document.getElementById('app')?.classList.remove('wf-boot'); showToast(error.message, 'error'); }
        return;
    }
    if (published && published !== '1') {
        sidebar.classList.add('hidden');
        try {
            const {publishedSource} = await import('./building/source.js');
            const source = publishedSource(new URL(published, location.href)), building = await readBuilding(source);
            const params = new URLSearchParams(location.search), asked = params.get('room') ?? '';
            const id = building.rooms.includes(asked) ? asked : building.rooms[0];
            const room = await loadRoomManifest(source.manifest(id));
            await startBuilding(source, building, id, room, next => { params.set('room', next); history.replaceState(null, '', `?${params}${location.hash}`); });
        } catch (error: any) { updateLoadingState(false); document.getElementById('app')?.classList.remove('wf-boot'); showToast(error.message, 'error'); }
        return;
    }
    if (import.meta.env.DEV) {
        const selected = new URLSearchParams(location.search).get('scene');
        const list = document.createElement('select');
        list.className = 'btn'; list.setAttribute('aria-label', 'Scene library');
        list.innerHTML = '<option value="">Scene library…</option>';
        wayfinding.adoptTool(list);
        try {
            const response = await fetch('/__scenes');
            if (!response.ok) throw Error('Scene library is unavailable.');
            const scenes = await response.json();
            for (const item of scenes) {
                const option = document.createElement('option');
                option.value = item.id; option.textContent = item.title; list.append(option);
            }
            list.value = selected || '';
        } catch (error: any) { showToast(error.message, 'error'); }
        const {librarySource} = await import('./building/source.js');
        const inBuilding = new URLSearchParams(location.search).has('building');
        const address = (id: string) => '/aholo/?scene=' + encodeURIComponent(id) + (inBuilding ? '&building=1' : '');
        list.onchange = () => { if (list.value) location.href = address(list.value); };
        if (selected) {
            try {
                const room = await loadRoomManifest(librarySource.manifest(selected), {library: true});
                // Reloading the page opens the room you are in, not the one you started from.
                if (inBuilding) await startBuilding(librarySource, await readBuilding(librarySource), selected, room, id => { list.value = id; history.replaceState(null, '', address(id)); });
            } catch (error: any) { document.getElementById('app')?.classList.remove('wf-boot'); showToast(error.message, 'error'); }
        } else if (!list.options.length) {
            showToast('No rooms imported yet. Import a trained result first (see viewer/README.md), or use Open File.', 'success');
        }
    }
}

init();
