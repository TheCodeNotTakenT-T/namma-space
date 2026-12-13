/**
 * Wayfinding: turns a walkable reconstruction into a space you can search and be guided through.
 *
 * This controller owns the venue (places and zones), the indexes built from it, the selected place and the
 * active route. It listens to the walker, asks the navmesh for paths and drives four views: the search
 * column, the labels in the 3D view, the route drawn on the floor and the minimap.
 *
 * Frames: places are stored in reconstruction coordinates ("raw", arrays). Everything spatial here works in
 * the walking frame (metres, +y up), obtained through walk.toNav / walk.toRaw.
 */
import { validateVenue, emptyVenue, upsertPoi, upsertZone, removePlace, anchorOf, places as placesOf } from '../../src/venue.js';
import { createSearchIndex } from '../../src/search.js';
import { SpatialIndex } from '../../src/spatial-index.js';
import { describeRoute, faceRoute, progressAlong, pathLength, pointAt } from '../../src/route.js';
import { createPathLayer } from './path-layer.js';
import { createLabels } from './labels.js';
import { createMinimap } from './minimap.js';
import { createPanel } from './panel.js';
import { createStudio } from './studio.js';
import { createEffects } from './effects.js';
import { createDollhouse } from './dollhouse.js';
import { createAR } from './ar.js';
import { canTag, saveARTag } from '../../src/ar-tag.js';
import { h, icon, formatDistance } from './dom.js';
import { createJoystick } from './joystick.js';
import { boundaryEdges } from '../../src/route.js';
import { dominantAngle, roomBox } from '../../src/room.js';
import { bestOrder, tourLength } from '../../src/tour.js';
import { approach, arrivalView, canStandBeside } from '../../src/approach.js';
import { explore, tripTo, lengthOf } from '../../src/building-route.js';
import { relative, toBuilding } from '../../src/floor-plan.js';

const OFF_ROUTE = 1.2;      // metres off the line before the route is recalculated
const ARRIVED = 0.75;       // metres from the destination that count as arriving
const GUIDE_SPEED = 1.5;    // metres per second when the viewer walks you there
const LOOK_AHEAD = 1.5;     // metres ahead on the route that the guided camera faces
const CLICK_REACH = 0.8;    // metres around a click in which a tagged place is picked
const JUMP_STANDOFF = 1.8;  // metres short of a place at which "Jump there" sets you down
const POI_LABEL_LIFT = 0.12;
const ZONE_LABEL_HEIGHT = 1.35;
const PROGRESS_BACK = 2;    // metres: how far back along the route the walker is looked for
const PROGRESS_AHEAD = 4;   // metres: and how far ahead (keeps a route that doubles back in order)
const THROUGH = 0.6;        // metres the line runs on through a door, and a guided walk gets to it before it is opened
const DWELL = 1.4;          // seconds a guided visit pauses at each stop, facing it


export function createWayfinding({ app, container, viewer, camera, control, walk, dirty, toast, getSplat = () => null, getSplatSample = () => null, studioAllowed = false }) {
  let venue = emptyVenue();
  let scene = null;        // {identity, title, saveUrl, saveKey}
  let studioMode = false;
  let runtime = null;      // indexes and per-place geometry, rebuilt when the venue or the walkable area changes
  let selected = null;     // id of the selected place
  let active = null;       // {place, target, points, description, guiding, arrived}
  let distances = { origin: null, values: new Map() };
  let rerouteAfter = 0, lastPose = '', fade = null;
  let visit = [], visitPlan = null;   // place ids of a visit with several stops, and its plan
  let spotlightTimer = 0;
  // In a building (see building/walk.js): the other rooms, and the way to a place in one of them.
  let building = null;     // {links, plans, group, current, titleOf, doorName, venueOf, exits, through}
  let remote = new Map();  // "room/place" => {place, room, id}: what can be searched in the other rooms
  let trip = null;         // {id, guiding}: a place in another room being walked to; it outlives the rooms on the way

  // Controls reminder: shown on arrival, steps back once you have walked a few metres.
  const hint = app.appendChild(Object.assign(document.createElement('div'), { className: 'wf-hint', hidden: true }));
  hint.innerHTML = '<span><kbd>W</kbd><kbd>A</kbd><kbd>S</kbd><kbd>D</kbd> walk</span><span><kbd>drag</kbd> look around</span><span><kbd>click</kbd> a place</span><span><kbd>/</kbd> search</span><span><kbd>M</kbd> bird\u2019s-eye</span>';
  let walked = 0, lastStep = null;
  // Phones: a thumb stick to walk, and a reminder that says so instead of W A S D.
  const joystick = createJoystick({ app, walk });
  if (window.matchMedia?.('(pointer: coarse)').matches) {
    hint.innerHTML = '<span><kbd>stick</kbd> walk</span><span><kbd>drag</kbd> look around</span><span><kbd>tap</kbd> a place</span>';
  }

  // Corner tools: tagging (when allowed) and display settings. Everything else is in the view itself.
  const tools = app.appendChild(Object.assign(document.createElement('div'), { className: 'wf-tools', hidden: true }));
  const toolButton = (label, title, onclick, role = '') => {
    const button = Object.assign(document.createElement('button'), { className: 'wf-tool', type: 'button', textContent: label, title, onclick });
    if (role) button.dataset.role = role;
    tools.append(button);
    return button;
  };
  // Always offered, so visitors know places can be tagged. Without the editor key it first explains how saving works
  // (openTagSheet), and can still let them try the tools in this browser.
  let tryTagging = false;
  const tagButton = toolButton('Tag places', 'Add and edit places and zones', () => {
    if (studioAllowed || tryTagging || studioMode) api.setStudio(!studioMode);
    else openTagSheet();
  }, 'tag');
  // Display settings and the tagging plate share the right side: opening one closes the other.
  const sidebar = document.getElementById('sidebar');
  const displayButton = toolButton('Display', 'Display quality and view settings', () => {
    const opening = sidebar?.classList.contains('hidden');
    if (opening && studioMode) api.setStudio(false);
    sidebar?.classList.toggle('hidden', !opening);
    displayButton.classList.toggle('active', Boolean(opening));
  });
  document.getElementById('btn-close-sidebar')?.addEventListener('click', () => displayButton.classList.remove('active'));
  const credit = app.appendChild(Object.assign(document.createElement('p'), { className: 'wf-credit', hidden: true }));
  tools.hidden = false; credit.hidden = false;
  // Floor, scale and entrance setup: in the left column before walking, inside the tagging plate while walking.
  const setupPanel = app.querySelector('.namma-walking');
  credit.textContent = 'Team ruakpeedkahem (rpk) · NIT Goa · rendered with Aholo';

  const effects = createEffects({ getSplat, walk, dirty });
  // Bird's-eye view of the scan itself (M), also used for the flight of "Jump there".
  const overhead = app.appendChild(Object.assign(document.createElement('div'), { className: 'wf-overhead', hidden: true }));
  overhead.innerHTML = '<strong>Bird\u2019s-eye view</strong><span><kbd>drag</kbd> turn</span><span><kbd>scroll</kbd> zoom</span><span><kbd>click</kbd> the floor or a place to land there</span>';
  overhead.append(Object.assign(document.createElement('button'), { className: 'wf-overhead-back', type: 'button', textContent: 'Back to walking', onclick: () => dollhouse.close() }));
  const dollhouse = createDollhouse({
    app, container, camera, control, walk, effects, dirty,
    getRoomBox: () => runtime?.room ?? null,
    onPickFloor: point => { const target = walk.navigation()?.target(point); if (target) dollhouse.diveTo(target.point); },
    onClose: () => { overhead.hidden = true; labels.setSeeThrough(false); labels.setYou(null); lastPose = ''; if (selected && !active?.live) select(selected); updatePlayer(); },
  });
  function openOverhead() {
    if (!runtime || dollhouse.isActive()) return;
    if (active) active.guiding = false;
    const player = walk.player();
    if (!dollhouse.open()) return;
    overhead.hidden = false; labels.setSeeThrough(true);
    labels.setYou(walk.toRaw({ x: player.point.x, y: player.point.y + 0.1, z: player.point.z }));
  }

  const path = createPathLayer({ scene: viewer.getScene(), walk, dirty });
  const labels = createLabels({ app, container, camera, walk, onSelect: place => select(place.id) });
  const minimap = createMinimap({ app, onPickPlace: id => select(id), onPickFloor: point => walkTo({ x: point.x, y: 0, z: point.z }),
    onPickRoom: id => select(`${id}/`) });
  const panel = createPanel({
    app,
    actions: {
      search: (query, category) => runtime ? runtime.search.search(query, { category, limit: 30, distanceOf: entry => distanceTo(entry.id) }) : [],
      select: place => select(place.id),
      clearSelection: () => clearSelection(),
      directions: place => startDirections(place.id),
      toggleVisit: place => toggleVisit(place.id),
      clearVisit: () => setVisit([]),
      startVisit: () => startVisit(),
      jump: place => jumpTo(place.id),
      endRoute: () => clearSelection(),
      toggleGuide: () => setGuiding(!active?.guiding),
      arMode: () => arMode,
      startAR: () => startAR(),
      edit: place => studio.edit(place),
      remove: place => { commit(removePlace(venue, place.id)); clearSelection(); toast(`Deleted ${place.name}`); },
    },
  });
  // Directions via camera matching or WebXR, according to the phone.
  const ar = createAR({ app, toast: message => toast(message, 'error') });
  let arMode = null;
  ar.mode.then(mode => { arMode = mode; if (mode && active?.live) panel.showDirections(active.place, active.description); });
  /** The virtual walker supplies a starting pose only for manual alignment. */
  function startAR() {
    if (!walk.player() || !runtime) return;
    setGuiding(false);
    ar.open({...arRoom(),goal: active && {id:active.place.id,name:active.place.name,point:active.target}});
  }

  function arRoom() {
    const player=walk.player(), heading=walk.heading(), opened=scene;
    return {
      walk, entries:runtime.entries, search:runtime.search, map:scene?.arMap,
      // Plans can arrive after AR opens. Resolve searches and doors against
      // the currently active room without ever projecting its neighbours' tags.
      searchNow:()=>runtime?.search,
      exits:()=>building?.exits().map(exit=>({...exit,centre:runtime.entries.get(exit.door)?.nav,
        title:building.titleOf(exit.to.room),mapped:building.hasAR(exit.to.room)}))??[],
      exitFor:(point,id)=>{
        const goal=remote.get(id);
        if(!goal || !building) return null;
        const way=tripTo(exploreFrom(point),building.plans,{room:goal.room,place:goal.id});
        return way && building.exits().find(exit=>exit.door===way.doors[0]?.door);
      },
      cross:async exit=>{
        if(!building || scene!==opened || !await building.crossInAR(exit) || building?.current!==exit.to.room)
          throw Error('Could not open the next room.');
        return arRoom();
      },
      saveTag: canTag(opened,location.origin) ? async (name,raw)=>{
        if(opened!==scene) throw Error('This room has changed. Reopen AR.');
        const next=await saveARTag(opened,venue,name,raw,location.origin);
        if(opened!==scene) throw Error('Saved in the previous room.');
        commit(next);
        return runtime;
      } : null,
      startNav: { x: player.point.x, y: player.point.y, z: player.point.z }, startYaw: Math.atan2(heading.x, heading.z),
    };
  }

  // ---- AR, always on show (user, 10 Dec: "give an ar button so that people at least know the existence of AR") --
  // One button in view at all times. It opens a sheet that says what this device can do, lists where to go and
  // starts AR straight to the chosen place; on a laptop it says to open the page on a phone.
  const AR_TEXT = {
    xr: ['True AR', 'Yellow arrows are laid on the real floor and stay in place as you walk, with a beacon over the place you are going to.'],
    sensor: ['Camera AR', 'Find places through your camera.'],
  };
  const arLaunch = h('button', { class: 'wf-ar-launch', type: 'button', title: 'Directions in AR', onclick: () => openARSheet() },
    h('span', { class: 'wf-ar-launch-mark' }, 'AR'), h('span', { class: 'wf-ar-launch-text' }, 'Directions in AR'));
  const arSheet = h('section', { class: 'wf-ar-sheet', hidden: true, role: 'dialog', 'aria-label': 'Directions in AR' });
  app.append(arLaunch, arSheet);
  const closeARSheet = () => { arSheet.hidden = true; };
  let arAfterPick = false;   // the next spot picked on the map starts AR to it
  async function openARSheet() {
    tagSheet.hidden = true;
    const mode = await ar.mode;
    arAfterPick = false;
    if (!mode && !window.isSecureContext) {
      toast('Camera access requires HTTPS or localhost. Open a secure link on your phone.', 'error');
      return;
    }
    if (mode) {
      if (runtime) startAR();
      else toast('Open a space with a walking entrance to use camera directions.', 'error');
      return;
    }
    const header = h('header', { class: 'wf-ar-sheet-head' },
      h('div', {}, h('span', { class: 'wf-ar-sheet-kicker' }, 'Directions in AR'),
        h('strong', { class: 'wf-ar-sheet-title' }, mode ? AR_TEXT[mode][0] : 'Open on your phone')),
      h('button', { class: 'wf-icon-button', type: 'button', title: 'Close', html: icon('close', 16), onclick: closeARSheet }));
    const about = h('p', { class: 'wf-ar-sheet-about' }, mode ? AR_TEXT[mode][1]
      : 'Open this link in your phone’s browser in the room. Camera directions use the rear camera and work without ARCore.');
    const parts = [header, about];
    if (!mode) {
      const link = location.href.split('#')[0];
      parts.push(h('div', { class: 'wf-ar-sheet-link' }, h('code', {}, link),
        h('button', { class: 'wf-ar-button primary', type: 'button', onclick: async event => {
          try { await navigator.clipboard.writeText(link); event.target.textContent = 'Copied'; } catch { event.target.textContent = 'Copy it from the address bar'; }
        } }, 'Copy link')));
    }
    const places = runtime ? [...runtime.entries.values()].filter(entry => entry.target)
      .map(entry => ({ entry, distance: distanceTo(entry.place.id) })).sort((a, b) => a.distance - b.distance) : [];
    parts.push(h('span', { class: 'wf-ar-sheet-kicker' }, mode ? 'Where to?' : 'Places you could be guided to'));
    parts.push(places.length ? h('ul', { class: 'wf-ar-sheet-list' }, places.map(({ entry, distance }) => h('li', {},
      h('button', { type: 'button', class: 'wf-ar-sheet-place', disabled: !mode, onclick: () => {
        closeARSheet();
        if (startDirections(entry.place.id)) startAR();
      } }, h('span', { html: icon('pin', 16) }), h('span', { class: 'wf-ar-sheet-name' }, entry.place.name),
        Number.isFinite(distance) ? h('span', { class: 'wf-ar-sheet-distance' }, formatDistance(distance)) : null))))
      : h('p', { class: 'wf-ar-sheet-about' }, 'No places are tagged in this space yet: pick any spot on the map instead.'));
    if (mode) parts.push(h('button', { class: places.length ? 'wf-ar-button' : 'wf-ar-button primary', type: 'button', onclick: () => {
      closeARSheet(); arAfterPick = true;
      if (!minimap.isOpen()) minimap.toggleSize();
      toast('Tap the spot you want to go to on the map.');
    } }, 'Pick a spot on the map'));
    arSheet.replaceChildren(...parts);
    arSheet.hidden = false;
  }

  // The tagging sheet for visitors: what places are for, how to unlock saving, or a try in this browser only.
  const tagSheet = h('section', { class: 'wf-ar-sheet wf-tag-sheet', hidden: true, role: 'dialog', 'aria-label': 'Tag places' });
  app.append(tagSheet);
  const closeTagSheet = () => { tagSheet.hidden = true; };
  function editorKey(text) {  // the key from a pasted editor link (…#key=…) or the key itself
    const value = text.trim();
    const match = value.match(/[#&]key=([^&\s]+)/);
    return match ? decodeURIComponent(match[1]) : (/^[\w-]{8,}$/.test(value) ? value : null);
  }
  function openTagSheet() {
    closeARSheet();
    const field = h('input', { class: 'wf-tag-sheet-input', type: 'password', autocomplete: 'off', spellcheck: 'false',
      placeholder: 'Paste the editor link or its key', 'aria-label': 'Editor link or key' });
    const problem = h('p', { class: 'wf-ar-sheet-tip', role: 'status' });
    const unlock = () => {
      const key = editorKey(field.value);
      if (!key) { problem.textContent = 'That is not an editor link: it ends in #key= followed by the key.'; return; }
      location.hash = `key=${encodeURIComponent(key)}`;   // after #: never sent to a server or kept in its logs
      location.reload();
    };
    field.addEventListener('keydown', event => { if (event.key === 'Enter') unlock(); });
    tagSheet.replaceChildren(
      h('header', { class: 'wf-ar-sheet-head' },
        h('div', {}, h('span', { class: 'wf-ar-sheet-kicker' }, 'Tag places'),
          h('strong', { class: 'wf-ar-sheet-title' }, 'Points of interest')),
        h('button', { class: 'wf-icon-button', type: 'button', title: 'Close', html: icon('close', 16), onclick: closeTagSheet })),
      h('p', { class: 'wf-ar-sheet-about' }, 'Tagged places appear in search, on the map, as labels in the room, and in walking and AR directions. Click a spot to add a place, or the corners of an area for a zone.'),
      h('span', { class: 'wf-ar-sheet-kicker' }, 'Save them for every visitor'),
      h('p', { class: 'wf-ar-sheet-tip' }, 'Saving needs this space’s editor link, which the studio gives with the live link.'),
      h('div', { class: 'wf-ar-sheet-link' }, field,
        h('button', { class: 'wf-ar-button primary', type: 'button', onclick: unlock }, 'Unlock tagging')),
      problem,
      h('button', { class: 'wf-ar-button', type: 'button', onclick: () => {
        closeTagSheet(); tryTagging = true; api.setStudio(true);
        toast('Tagging in this browser only: Export downloads the places as venue.json.');
      } }, 'Try it in this browser'));
    tagSheet.hidden = false;
    field.focus();
  }

  function setupMode() {
    panel.setMode('setup'); panel.show();
    if (setupPanel) { panel.dock(setupPanel); setupPanel.open = true; }
  }

  const studio = createStudio({
    app,
    actions: {
      savePoi: poi => attempt(() => commit(upsertPoi(venue, strip(poi)))),
      saveZone: zone => attempt(() => commit(upsertZone(venue, strip(zone)))),
      draftChanged: corners => {
        labels.setMarkers(corners);
        minimap.setDraft(corners.map(corner => { const p = walk.toNav(corner); return [p.x, p.z]; }));
        dirty();
      },
      exportVenue: () => download(`${JSON.stringify(venue, null, 2)}\n`, 'venue.json'),
      importVenue: async file => {
        try {
          if (file.size > 2 * 1024 ** 2) throw Error('That file is too large to be a venue.');
          commit(validateVenue(JSON.parse(await file.text())));
          return `Loaded ${venue.pois.length} places and ${venue.zones.length} zones.`;
        } catch (error) { return error.message; }
      },
      saveToLibrary,
    },
  });

  // ---- venue state ---------------------------------------------------------------------------------

  const storageKey = () => (scene?.identity ? `namma:venue:v1:${scene.identity}` : null);
  const strip = ({ kind, zoneName, levelName, reachable, beside, ...place }) => place;
  const attempt = action => { try { action(); return null; } catch (error) { return error.message; } };

  /** Adopt a changed venue: keep a draft in this browser, rebuild the indexes and refresh every view. */
  function commit(next) {
    venue = next;
    if (studioMode && storageKey()) { try { localStorage.setItem(storageKey(), JSON.stringify(venue)); } catch { /* private window */ } }
    rebuild();
  }

  /** Save the places: into the local scene library while developing, or onto the live site with its edit key. */
  async function saveToLibrary() {
    if (!scene?.saveUrl) return 'This copy cannot save places: open the editor link from the studio, or use Export.';
    const headers = { 'Content-Type': 'application/json', ...(scene.saveKey ? { Authorization: `Bearer ${scene.saveKey}` } : {}) };
    try {
      const response = await fetch(scene.saveUrl, { method: 'PUT', headers, body: JSON.stringify(venue) });
      if (!response.ok) throw Error((await response.text()) || 'The site refused the file.');
      try { localStorage.removeItem(storageKey()); } catch { /* private window */ }
      return scene.saveKey ? 'Saved. Everyone who opens the site sees these places (within a minute).'
        : 'Saved into the scene. It will be included when you package the site.';
    } catch (error) { return `Could not save: ${error.message}`; }
  }

  function download(text, name) {
    const url = URL.createObjectURL(new Blob([text], { type: 'application/json' }));
    const link = document.createElement('a');
    link.href = url; link.download = name; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  /**
   * Point the layer at a loaded scene.
   * @param {{identity: string|null, title: string, venueUrl?: string, saveUrl?: string, saveKey?: string, drafts?: boolean}} next
   *   `saveKey`: the published site's edit key (saves go to its live places)
   *   `drafts`: this browser may hold unsaved tagging work for the scene (studio sessions only)
   * @param known  its places, when they have been loaded already (loadVenue)
   */
  async function setScene(next, known = null) {
    scene = next;
    const going = known && trip;                           // through a door, on the way to another room
    clearSelection();
    trip = going || null;
    // Everything seen from the room before is gone; rebuild and setBuilding follow with this one.
    building = null; remote = new Map(); runtime = null;
    panel.reset();
    clearTimeout(spotlightTimer); effects.reset();
    visit = []; visitPlan = null;                          // place ids belong to the room they were picked in
    venue = known ?? await loadVenue(next);
    panel.setTitle(next.title);
    studio.setVisible(studioMode && walk.ready());
    rebuild();
  }

  /** The places of a scene (see setScene). */
  async function loadVenue(next) {
    let loaded = emptyVenue(next.title);
    if (next.venueUrl) {
      try {
        const response = await fetch(next.venueUrl);
        if (response.ok) loaded = validateVenue(await response.json());
      } catch (error) { toast(`Places could not be loaded: ${error.message}`, 'error'); }
    }
    if (next.drafts && storageKey()) {
      // An unsaved draft from this browser wins over the packaged file, so tagging survives a reload.
      try { const draft = localStorage.getItem(storageKey()); if (draft) loaded = validateVenue(JSON.parse(draft)); } catch { /* damaged draft: ignore */ }
    }
    return loaded;
  }

  // ---- indexes -------------------------------------------------------------------------------------

  function rebuild() {
    runtime = null;
    if (!walk.ready()) return;
    const navigation = walk.navigation(), scale = walk.metresPerUnit(), up = walk.upRaw();
    const lifted = (raw, metres) => raw.map((value, axis) => value + up[axis] * metres / scale);
    const levelName = new Map(venue.levels.map(level => [level.id, level.name]));
    const spatial = new SpatialIndex();
    const entries = new Map();

    for (const zone of venue.zones) {
      const polygon = zone.polygon.map(corner => { const p = walk.toNav(corner); return [p.x, p.z]; });
      spatial.insertZone(zone.id, polygon, zone.level, zone);
      const floor = zone.polygon.reduce((sum, corner) => sum + walk.toNav(corner).y / zone.polygon.length, 0);
      const raw = anchorOf(zone), nav = walk.toNav(raw);
      entries.set(zone.id, {
        place: { ...zone, kind: 'zone' }, raw, nav, polygon,
        labelRaw: walk.toRaw({ x: nav.x, y: floor + ZONE_LABEL_HEIGHT, z: nav.z }),
      });
    }
    for (const poi of venue.pois) {
      const nav = walk.toNav(poi.position);
      const zone = spatial.zoneAt(nav.x, nav.z, poi.level);
      spatial.insertPoint(poi.id, nav.x, nav.z, poi.level, poi);
      entries.set(poi.id, { place: { ...poi, kind: 'poi', zoneName: zone?.name }, raw: poi.position, nav, labelRaw: lifted(poi.position, POI_LABEL_LIFT) });
    }
    for (const entry of entries.values()) {
      entry.place.levelName = venue.levels.length > 1 ? levelName.get(entry.place.level) : undefined;
      const allowBeside = canStandBeside(entry.place);
      const route = allowBeside && approach(navigation, walk.player().point, entry.nav, { canSee: walk.canSee, allowBeside });
      entry.target = route?.target ?? navigation.reachableTarget(entry.nav, walk.player().point);
      entry.place.beside = Boolean(route?.beside);
      entry.place.reachable = Boolean(entry.target);       // some walkable floor lies beside the place
    }

    runtime = { entries, spatial, search: null, room: measureRoom(navigation) };
    indexPlaces();

    labels.setPlaces([...entries.values()].map(entry => ({ place: entry.place, raw: entry.labelRaw, sight: entry.raw })));
    minimap.setWalkable(navigation.walkableMesh());
    minimap.setPlaces(
      venue.zones.map(zone => ({ name: zone.name, polygon: entries.get(zone.id).polygon })),
      venue.pois.map(poi => ({ id: poi.id, name: poi.name, x: entries.get(poi.id).nav.x, z: entries.get(poi.id).nav.z })));
    minimap.setCaption(venue.name);
    panel.show();
    visit = visit.filter(id => entries.has(id));
    renderVisit();
    studio.setCounts(venue.pois.length, venue.zones.length);
    studio.setVisible(studioMode);
    if (selected && !entries.has(selected) && !remote.has(selected)) clearSelection();
    else if (selected) select(selected);
    updatePlayer();
    lastPose = '';
    dirty();
  }

  /** What can be searched: the places of this room and, in a building, the other rooms and their places. */
  function indexPlaces() {
    remote = new Map();
    const synonyms = { ...venue.synonyms };
    for (const room of building?.group.places.keys() ?? []) {
      if (room === building.current) continue;
      const roomTitle = building.titleOf(room), other = building.venueOf(room);
      remote.set(`${room}/`, { room, id: null, place: { id: `${room}/`, name: roomTitle, category: 'room', kind: 'room', aliases: [], reachable: true } });
      for (const place of placesOf(other)) remote.set(`${room}/${place.id}`, { room, id: place.id, place: { ...place, id: `${room}/${place.id}`, roomTitle, reachable: true } });
      for (const [word, others] of Object.entries(other.synonyms)) synonyms[word] = [...(synonyms[word] ?? []), ...others];
    }
    const list = [...runtime.entries.values(), ...remote.values()].map(entry => entry.place);
    runtime.search = createSearchIndex(list, { synonyms });
    distances = { origin: null, values: new Map() };
    panel.setCategories(new Set(list.map(place => place.category)));
    panel.refresh();
  }

  /** The other rooms of the building, or null. Called again in each room. */
  function setBuilding(next) {
    building = next;
    minimap.setBuilding(next);
    if (runtime) indexPlaces();
  }

  /** Where the walls are, from a sample of the splat centres: the bird's-eye view draws only what is inside. */
  function measureRoom(navigation) {
    const sample = getSplatSample();
    if (!sample) return null;
    const points = new Float32Array(sample.length);
    for (let i = 0; i < sample.length; i += 3) { const p = walk.toNav([sample[i], sample[i + 1], sample[i + 2]]); points[i] = p.x; points[i + 1] = p.y; points[i + 2] = p.z; }
    const mesh = navigation.walkableMesh();
    return roomBox(points, dominantAngle(boundaryEdges(mesh.positions, mesh.indices)));
  }

  /** Walking distance in metres from the walker to a place; Infinity when no route exists. Cached while standing still. */
  function distanceTo(id) {
    const player = walk.player(), entry = runtime?.entries.get(id), other = remote.get(id);
    if (!player || !(entry?.target || other)) return Infinity;
    const origin = distances.origin;
    if (!origin || Math.hypot(origin.x - player.point.x, origin.z - player.point.z) > 0.4) {
      distances = { origin: { x: player.point.x, z: player.point.z }, values: new Map() };
    }
    if (!distances.values.has(id) && other) {
      distances.reach ??= exploreFrom(player.point);
      distances.values.set(id, tripTo(distances.reach, building.plans, { room: other.room, place: other.id })?.metres ?? Infinity);
    }
    if (!distances.values.has(id)) {
      const points = walk.navigation().route(player.point, entry.target.point);
      distances.values.set(id, points ? pathLength(points) : Infinity);
    }
    return distances.values.get(id);
  }

  /** How far every door of the building is from a point in this room. */
  function exploreFrom(point) {
    const starts = new Map(building.exits().map(({ door, doorway }) => {
      const points = walk.navigation().route(point, doorway.spot);
      return [door, points ? pathLength(points) : Infinity];
    }));
    return explore(building.links, building.plans, building.current, starts);
  }

  // ---- selection and routes ------------------------------------------------------------------------

  function select(id) {
    if (runtime && remote.has(id)) { selectElsewhere(id); return; }
    const entry = runtime?.entries.get(id);
    if (!entry) return;
    trip = null;
    selected = id; lastPose = '';
    labels.select(id); minimap.select(id);
    const shown = startRoute(id, { panel: false });
    if (!dollhouse.isFlying()) pingFrom(entry.target?.point ?? entry.nav, 6);
    panel.showPlace(entry.place, { distance: shown ? active.description.length : Infinity, blocked: active?.view?.blocked, studio: studioMode, inVisit: visit.includes(id) });
    dirty();
  }

  /** A place in another room: its card says which room and which door, and the line shows the way there. */
  function selectElsewhere(id) {
    const { place } = remote.get(id);
    selected = id; lastPose = '';
    minimap.select(null);
    const shown = startTrip(id, { panel: false });
    labels.select(shown ? active.exit.door : null);
    if (shown && !dollhouse.isFlying()) pingFrom(active.exit.doorway.spot, 6);
    const names = shown ? active.doors.map(door => building.doorName(door)) : [];
    panel.showPlace(place, { distance: shown ? active.description.length : Infinity, studio: false,
      way: !shown ? 'No way there was found through the linked doors' : names.length === 1 ? `Through ${names[0]}` : `Through ${names[0]}, then ${names.length - 1} more door${names.length > 2 ? 's' : ''}` });
    dirty();
  }

  /** A ring of light across the room from a point: "here", or "this way". */
  function pingFrom(point, reach = 14) { effects.pulse({ x: point.x, y: point.y + 0.6, z: point.z }, reach); }

  function clearSelection() {
    selected = null; active = null; trip = null; lastPose = '';
    path.clear(); labels.select(null); minimap.select(null); minimap.setRoute(null); minimap.setStatus('');
    panel.closeCard(); panel.closeDirections();
    dirty();
  }

  /** Directions to a place: route, sign and a ring of light from you. */
  function startDirections(id) {
    if (dollhouse.isActive()) dollhouse.close();
    if (remote.has(id) ? !startTrip(id, { panel: true }) : !startRoute(id, { panel: true })) return false;
    pingFrom(walk.player().point);
    return true;
  }

  /** Compute and draw the route to a place. With `panel` the live directions replace the place card. */
  function startRoute(id, { panel: openPanel }) {
    const entry = runtime?.entries.get(id), player = walk.player();
    if (!entry?.target || !player) { path.clear(); minimap.setRoute(null); active = null; return false; }
    const points = walk.navigation().route(player.point, entry.target.point);
    if (!points) { path.clear(); minimap.setRoute(null); active = null; return false; }
    const description = describeRoute(points, { destination: entry.place.name });
    active = { place: entry.place, target: entry.target.point, points, description, travelled: 0, guiding: active?.guiding && active.place.id === id, arrived: false, live: openPanel || Boolean(active?.live && active.place.id === id) };
    if (entry.place.kind === 'poi' && !entry.place.beside) active.view = arrivalView(points, entry.nav, walk.canSee);
    path.show(points);
    minimap.setRoute(points);
    if (openPanel) panel.showDirections(entry.place, description);
    updateProgress();
    return true;
  }

  /**
   * The way to a place in another room: the line runs through the first door on the way. `continueTrip` carries on from there
   * in each room, so leaving through another door only finds a new way.
   */
  function startTrip(id, { panel: openPanel }) {
    const goal = remote.get(id), player = walk.player(), navigation = walk.navigation();
    const before = active;
    const fail = () => { path.clear(); minimap.setRoute(null); active = null; trip = null; return false; };
    if (!goal || !player) return fail();
    const way = tripTo(exploreFrom(player.point), building.plans, { room: goal.room, place: goal.id });
    const exit = way && building.exits().find(({ door }) => door === way.doors[0].door);
    const local = exit && navigation.route(player.point, exit.doorway.spot);
    if (!local) return fail();
    const { spot, outward } = exit.doorway;
    const points = [...local, { x: spot.x + outward.x * THROUGH, y: spot.y, z: spot.z + outward.z * THROUGH }];
    // Steps: to the door, through it, and on in every room after it. A leg's own last step becomes the next door.
    const description = { length: way.metres, seconds: way.metres / 1.3, steps: [] };
    const addLeg = (leg, at, door) => {
      const { steps, length } = describeRoute(leg, { destination: goal.place.name });
      if (door) {
        const to = building.titleOf(door.to.room);
        steps.splice(-1, 1, { type: 'entrance', at: at === 0 ? length + 1 : length, distance: 0, text: `Go through ${building.doorName(door)} to ${to}`, sign: `Go through ${building.doorName(door)}` });
      }
      for (const step of steps) description.steps.push({ ...step, at: at + step.at });
    };
    addLeg(points, 0, way.doors[0]);
    let at = pathLength(points) + 1;
    way.legs.forEach((leg, i) => { addLeg(leg.points.map(([x, z]) => ({ x, y: 0, z })), at, leg.door ? way.doors[i + 1] : null); at += lengthOf(leg.points); });
    const same = before?.place.id === id;
    active = { place: goal.place, target: spot, points, description, travelled: 0, guiding: Boolean(same && before.guiding), arrived: false,
      live: openPanel || Boolean(same && before.live), exit, doors: way.doors, rest: Math.max(0, way.metres - pathLength(local)) };
    trip = { id, guiding: active.guiding, live: active.live };
    path.show(points);
    const here = building.group.places.get(building.current);
    minimap.setRoute([...points, ...way.legs.flatMap(leg => leg.points.map(point => {
      const [x, z] = toBuilding(relative(here, building.group.places.get(leg.room)), point);
      return { x, z };
    }))]);
    if (openPanel) panel.showDirections({ name: goal.place.roomTitle ? `${goal.place.name} in ${goal.place.roomTitle}` : goal.place.name }, description);
    updateProgress();
    return true;
  }

  /** In a new room: carry on to the place being walked to, through the next door or to the place itself. */
  function continueTrip() {
    if (!trip || !building || !runtime) return;
    const { id, guiding, live } = trip, slash = id.indexOf('/'), room = id.slice(0, slash), place = id.slice(slash + 1);
    if (room !== building.current) {
      if (startTrip(id, { panel: live })) { selected = id; labels.select(active.exit.door); if (guiding) setGuiding(true); }
      return;
    }
    trip = null;
    if (!place) { if (live) toast(`You have arrived at ${building.titleOf(room)}`); return; }
    if (!live) { select(place); return; }
    if (!startRoute(place, { panel: true })) { toast('The last part of the way could not be found.', 'error'); select(place); return; }
    selected = place; labels.select(place); minimap.select(place);
    if (guiding) setGuiding(true);
  }

  /** Route to an untagged spot on the floor (a click on the minimap or a double click in the room). */
  function walkTo(point) {
    const player = walk.player(), target = walk.navigation()?.target(point);
    if (!player || !target) { toast('That spot cannot be reached on foot.', 'error'); return; }
    const points = walk.navigation().route(player.point, target.point);
    if (!points) { toast('That spot cannot be reached on foot.', 'error'); return; }
    const place = { id: '', name: 'Dropped pin', category: 'info', kind: 'pin' };
    trip = null;
    selected = null; labels.select(null); minimap.select(null);
    active = { place, target: target.point, points, description: describeRoute(points, { destination: 'the pin' }), travelled: 0, guiding: false, arrived: false, live: true };
    path.show(points); minimap.setRoute(points);
    panel.showDirections(place, active.description);
    setGuiding(true);
    if (arAfterPick) { arAfterPick = false; startAR(); }   // chosen from the AR sheet's "Pick a spot"
  }

  function setGuiding(on) {
    if (!active) return;
    if (on && active.arrived) return;
    active.guiding = on;
    if (trip) trip.guiding = on;
    updateProgress();
    dirty();
  }

  /**
   * "Jump there": the camera lifts off, crosses above the room with the ceiling cut away and comes down a
   * couple of steps short of the place, facing it. Standing back keeps the place in view.
   */
  function jumpTo(id) {
    const entry = runtime?.entries.get(id), player = walk.player();
    if (!entry?.target || !player || dollhouse.isFlying()) return;
    const points = walk.navigation().route(player.point, entry.target.point);
    const length = points ? pathLength(points) : 0;
    const vantage = length > JUMP_STANDOFF ? pointAt(points, length - JUMP_STANDOFF).point : length > 0 ? player.point : entry.target.point;
    if (active) active.guiding = false;
    selected = id;                                           // the landing refreshes the card and the short route
    if (dollhouse.isActive()) dollhouse.diveTo(vantage, { toward: entry.nav });
    else { labels.setSeeThrough(true); dollhouse.jump(vantage, entry.nav); }
  }

  /** Progress along the active route, searched near the last known position so a route that doubles back is followed in order. */
  function progressNow(point, { keep = true } = {}) {
    const travelled = active.travelled ?? 0;
    const progress = progressAlong(active.points, point, { from: travelled - PROGRESS_BACK, to: travelled + PROGRESS_AHEAD });
    if (keep) active.travelled = progress.travelled;
    return progress;
  }

  /** For a moment everything but the place loses its colour: "this is it". */
  function spotlight(point) {
    clearTimeout(spotlightTimer);
    effects.focus({ x: point.x, y: point.y, z: point.z }, 2.4, 0.45);
    spotlightTimer = setTimeout(() => effects.focus(null, undefined, 0.8), 2200);
  }

  function updateProgress() {
    const player = walk.player();
    if (!active || !player) return;
    const progress = progressNow(player.point);
    path.setProgress(progress.travelled);
    const visiting = active.visit;

    // A visit passes its stops in order: each one is announced, lit up and, on a guided walk, faced for a moment.
    while (visiting && !active.arrived && visiting.next < visiting.stops.length - 1 && progress.travelled >= visiting.ends[visiting.next] - ARRIVED && progress.offRoute < OFF_ROUTE) {
      const stop = visiting.stops[visiting.next], number = visiting.done + visiting.next + 1;
      visiting.next++;
      toast(`Stop ${number} of ${visiting.total}: ${stop.place.name}`);
      spotlight(stop.nav);
      if (active.guiding) { active.dwell = DWELL; active.dwellAt = stop.nav; }
    }

    const atView = !active.exit && active.guiding && active.view && progress.remaining <= active.view.distance
      && progress.offRoute < 0.3 && walk.canSee(player.point, runtime.entries.get(active.place.id).nav);
    // At a door on the way to another room: a guided walk goes through it, otherwise you do.
    if (active.exit) {
      if (active.guiding && progress.remaining < THROUGH * 1.7) building.through(active.exit);
    } else if (!active.arrived && (atView || (progress.remaining < ARRIVED && progress.offRoute < OFF_ROUTE))) {
      const guided = active.guiding;
      active.arrived = true; active.guiding = false;
      const name = visiting ? visiting.stops.at(-1).place.name : active.place.name;
      toast(visiting ? `Visit complete: ${name} was the last stop` : `You have arrived at ${name}`);
      const place = visiting ? visiting.stops.at(-1) : runtime?.entries.get(active.place.id);
      if (guided && place?.place.kind === 'poi') active.faceTime = 0.7;
      if (place) spotlight(place.nav);
      path.clear();                                       // the beacon would fill the view at arrival
    }
    const goal = visiting ? visiting.stops[visiting.next].place.name : active.place.name;
    const left = active.exit ? Math.max(0, progress.remaining - THROUGH) + active.rest : progress.remaining;
    minimap.setStatus(`${goal} \u00b7 ${active.arrived ? 'here' : Math.max(1, Math.round(left)) + ' m'}`);
    // Instructions for a stop already reached are behind you, even if its exact point is a few steps ahead.
    const reached = visiting && visiting.next > 0 ? visiting.ends[visiting.next - 1] + 0.01 : -Infinity;
    const step = active.description.steps.find(candidate => candidate.at > Math.max(progress.travelled + 0.3, reached)) ?? active.description.steps.at(-1);
    const untilTurn = Math.max(0, step.at - progress.travelled - (step.type === 'entrance' ? 1 + THROUGH : 0));
    const base = (step.sign ?? step.text).replace(/ in \d+ m$| for \d+ m$/, '');
    const text = step.type === 'arrive' || step.type === 'entrance' ? base + (untilTurn >= 2 ? ` in ${Math.round(untilTurn)} m` : '') : base + (untilTurn >= 1 ? ` in ${Math.round(untilTurn)} m` : ' now');
    const destination = visiting ? `${goal} \u00b7 ${visiting.done + visiting.next + 1} of ${visiting.total}` : undefined;
    if (active.live) {
      const face = !active.guiding && !active.arrived && faceRoute(active.points, progress.travelled, player.point, walk.heading());
      panel.updateDirections({ remaining: left, step: face || { ...step, text }, guiding: active.guiding, arrived: active.arrived, destination });
    }
    return progress;
  }

  // ---- visits with several stops -----------------------------------------------------------------

  function renderVisit() {
    if (!runtime) return;
    panel.showVisit(visit.map(id => runtime.entries.get(id).place), visitPlan);
    labels.setOrder(new Map(visit.map((id, i) => [id, i + 1])));
  }

  function setVisit(next) {
    visit = next.filter(id => runtime?.entries.has(id));
    visitPlan = null;
    renderVisit();
  }

  function toggleVisit(id) {
    setVisit(visit.includes(id) ? visit.filter(other => other !== id) : [...visit, id]);
    const entry = selected === id && runtime?.entries.get(id);
    if (entry && !active?.live) panel.showPlace(entry.place, { distance: active?.place.id === id ? active.description.length : distanceTo(id), blocked: active?.view?.blocked, studio: studioMode, inVisit: visit.includes(id) });
  }

  /**
   * The best order: walking distances from you to every stop and between every pair of stops come from
   * the navmesh, then the shortest open tour over them is solved exactly (up to 12 stops).
   */
  function planVisit() {
    const player = walk.player(), navigation = walk.navigation();
    const stops = visit.map(id => runtime.entries.get(id)).filter(entry => entry?.target);
    const measure = (from, to) => { const points = navigation.route(from, to); return points ? pathLength(points) : Infinity; };
    const fromStart = stops.map(stop => measure(player.point, stop.target.point));
    const between = stops.map((a, i) => stops.map((b, j) => (i === j ? 0 : measure(a.target.point, b.target.point))));
    const best = bestOrder(fromStart, between);
    const picked = stops.map((_, i) => i).filter(i => Number.isFinite(fromStart[i]));
    return { stops: best.order.map(i => stops[i]), length: best.length, saved: Math.max(0, tourLength(picked, fromStart, between) - best.length) };
  }

  /** One route through stops in the given order: points, the distance at which each stop is reached, and steps. */
  function visitRoute(start, stops) {
    const navigation = walk.navigation(), points = [], ends = [], steps = [];
    let at = 0, from = start;
    for (const stop of stops) {
      const leg = navigation.route(from, stop.target.point);
      if (!leg) return null;
      for (const step of describeRoute(leg, { destination: stop.place.name }).steps) steps.push({ ...step, at: step.at + at });
      points.push(...(points.length ? leg.slice(1) : leg));
      at += pathLength(leg);
      ends.push(at);
      from = stop.target.point;
    }
    return { points, ends, steps, length: at };
  }

  function startVisit() {
    if (!runtime || visit.length < 2 || !walk.player()) return;
    if (dollhouse.isActive()) dollhouse.close();
    const plan = planVisit();
    const route = plan.stops.length ? visitRoute(walk.player().point, plan.stops) : null;
    if (!route) { toast('These places cannot all be reached on foot from here.', 'error'); return; }
    visit = plan.stops.map(stop => stop.place.id);
    visitPlan = { length: plan.length, saved: plan.saved };
    renderVisit();
    selected = null; trip = null; labels.select(null); minimap.select(null);
    const last = plan.stops.at(-1);
    active = {
      place: { id: '', name: last.place.name, category: 'info', kind: 'visit' }, target: last.target.point,
      points: route.points, description: { length: route.length, seconds: route.length / 1.3, steps: route.steps }, travelled: 0,
      guiding: false, arrived: false, live: true,
      visit: { stops: plan.stops, ends: route.ends, next: 0, done: 0, total: plan.stops.length },
    };
    path.show(route.points); minimap.setRoute(route.points);
    panel.showDirections({ name: plan.stops[0].place.name }, active.description);
    pingFrom(walk.player().point);
    updateProgress();
  }

  /** Off the line during a visit: a new route from here through the stops not yet reached, in the same order. */
  function rerouteVisit() {
    const v = active.visit, remaining = v.stops.slice(v.next);
    const route = visitRoute(walk.player().point, remaining);
    if (!route) return;
    Object.assign(active, { points: route.points, travelled: 0, description: { length: route.length, seconds: route.length / 1.3, steps: route.steps } });
    active.visit = { stops: remaining, ends: route.ends, next: 0, done: v.done + v.next, total: v.total };
    path.show(route.points); minimap.setRoute(route.points);
  }

  function updatePlayer() {
    const player = walk.player();
    if (player) minimap.setPlayer(player.point, walk.heading());
  }

  function onMove() {
    updatePlayer();
    const here = walk.player()?.point;
    if (here && lastStep && walked < 4) {
      walked += Math.hypot(here.x - lastStep.x, here.z - lastStep.z);
      if (walked >= 4) hint.classList.add('seen');
    }
    if (here) lastStep = { x: here.x, z: here.z };
    if (!active) return;
    const progress = updateProgress();
    // Wandering off the line recalculates it from where you are, at most a few times a second.
    if (progress && !active.arrived && progress.offRoute > OFF_ROUTE && performance.now() > rerouteAfter) {
      rerouteAfter = performance.now() + 350;
      const { place, guiding, live } = active;
      if (active.visit) rerouteVisit();
      else if (active.exit) startTrip(place.id, { panel: false });
      else if (place.id) { startRoute(place.id, { panel: false }); if (active) { active.guiding = guiding; active.live = live; } } else {
        const points = walk.navigation().route(walk.player().point, active.target);
        if (points) { active.points = points; active.travelled = 0; active.description = describeRoute(points, { destination: 'the pin' }); path.show(points); minimap.setRoute(points); }
      }
      updateProgress();
    }
  }

  // ---- walker events and frames --------------------------------------------------------------------

  walk.on(type => {
    if (type === 'walk-start') {
      app.classList.add('wf-on'); hint.hidden = false; joystick.show();
      panel.setMode('walk');
      if (setupPanel) { studio.dock(setupPanel); setupPanel.open = false; }
      document.getElementById('sidebar')?.classList.add('hidden');   // display settings stay one click away
      rebuild();
      container.focus({ preventScroll: true });           // so W A S D work without a first click
    } else if (type === 'walk-stop') {
      clearSelection(); runtime = null;
      labels.setPlaces([]); minimap.hide(); studio.setVisible(false);
      app.classList.remove('wf-on'); hint.hidden = true; joystick.hide();
      setupMode();
    } else if (type === 'move') onMove();
  });

  /**
   * Once per animation frame. Advances the guided walk and the route animation and keeps the labels on
   * their places. Returns true when the 3D view must be redrawn.
   */
  function frame(seconds) {
    if (!runtime) return false;
    let redraw = false;
    if (dollhouse.frame(seconds)) redraw = true;
    if (active?.guiding && !dollhouse.isActive()) {
      if (control.getState().moving) setGuiding(false);       // taking the controls ends the guided walk
      else if (active.dwell > 0) {
        active.dwell -= seconds;
        const player = walk.player().point;
        walk.setHeading({ x: active.dwellAt.x - player.x, z: active.dwellAt.z - player.z }, 1 - Math.exp(-seconds * 4));
        redraw = true;
      } else {
        const player = walk.player(), progress = progressNow(player.point);
        const aim = pointAt(active.points, progress.travelled + 0.5).point;
        const dx = aim.x - player.point.x, dz = aim.z - player.point.z, gap = Math.hypot(dx, dz);
        const step = Math.min(GUIDE_SPEED * seconds, progress.remaining);
        if (gap > 1e-4 && step > 0) {
          const from = { x: player.point.x, z: player.point.z };
          walk.advance({ x: dx / gap * step, z: dz / gap * step }, false);
          const now = walk.player()?.point, corner = active?.guiding && Math.hypot(now.x - from.x, now.z - from.z) < step * 0.3
            ? walk.navigation().route(now, aim)?.find(point => Math.hypot(point.x - now.x, point.z - now.z) > 0.02) : null;
          // Aiming a little ahead cuts corners; where the edge of the floor stops that, go to the corner itself first.
          if (corner) {
            const cx = corner.x - now.x, cz = corner.z - now.z, length = Math.hypot(cx, cz), short = Math.min(step, length);
            walk.advance({ x: cx / length * short, z: cz / length * short }, false);
          }
          if (!active?.guiding) return true;                   // that step arrived, or went through a door
        }
        const ahead = pointAt(active.points, progress.travelled + LOOK_AHEAD);
        const look = progress.remaining > 0.6 ? { x: ahead.point.x - player.point.x, z: ahead.point.z - player.point.z } : ahead.direction;
        if (active?.guiding) walk.setHeading(look, 1 - Math.exp(-seconds * 5));
        redraw = true;
      }
    }
    if (active?.faceTime > 0) {
      const { moving, interacting } = control.getState();
      if (moving || interacting || dollhouse.isActive()) active.faceTime = 0;
      else {
        const here = walk.player().point;
        const target = active.visit?.stops.at(-1).nav ?? runtime.entries.get(active.place.id).nav;
        walk.setHeading({ x: target.x - here.x, y: target.y - here.y - walk.eyeHeight(), z: target.z - here.z },
          Math.min(1, 4 * seconds / active.faceTime));
        active.faceTime -= seconds;
        redraw = true;
      }
    }
    if (path.tick(seconds)) redraw = true;
    if (effects.frame(seconds)) redraw = true;
    const direction = walk.heading(), p = camera.position;
    const pose = `${p.x.toFixed(3)},${p.y.toFixed(3)},${p.z.toFixed(3)},${direction.x.toFixed(3)},${direction.z.toFixed(3)},${camera.fov},${container.clientWidth},${container.clientHeight}`;
    if (pose !== lastPose) {
      lastPose = pose; labels.update(); updatePlayer();
      if (active?.live && !active.guiding && !active.arrived) updateProgress();
    }
    return redraw;
  }

  // ---- pointer and keyboard ------------------------------------------------------------------------

  let press = null;
  container.addEventListener('pointerdown', event => { press = event.button === 0 ? { x: event.clientX, y: event.clientY, at: performance.now() } : null; });
  container.addEventListener('pointerup', event => {
    if (!press || !runtime) return;
    const still = Math.hypot(event.clientX - press.x, event.clientY - press.y) < 5 && performance.now() - press.at < 450;
    press = null;
    if (!still || !control.enabled) return;                    // a drag looks around; only a clean click picks
    const hit = walk.pickSurface(event.clientX, event.clientY);
    if (!hit) {
      if (studio.isPicking()) studio.say('No solid surface was reconstructed there. Click a wall, the floor or furniture nearby.');
      return;
    }
    if (studio.isPicking()) { studio.pick(hit.raw); return; }
    const point = walk.toNav(hit.raw);
    let best = null;
    for (const entry of runtime.entries.values()) {
      if (entry.place.kind !== 'poi') continue;
      const distance = Math.hypot(entry.nav.x - point.x, entry.nav.y - point.y, entry.nav.z - point.z);
      if (distance < CLICK_REACH && (!best || distance < best.distance)) best = { id: entry.place.id, distance };
    }
    const zone = best ? null : runtime.spatial.zoneAt(point.x, point.z, venue.levels[0].id);
    if (best) select(best.id); else if (zone) select(zone.id); else if (selected && !active?.live) clearSelection();
  });
  container.addEventListener('dblclick', event => {
    if (!runtime || studio.isPicking() || dollhouse.isActive()) return;
    const hit = walk.pickSurface(event.clientX, event.clientY);
    if (hit) walkTo(walk.toNav(hit.raw));
  });
  window.addEventListener('keydown', event => {
    if (!runtime || event.ctrlKey || event.metaKey || event.altKey) return;
    const typing = event.target instanceof HTMLInputElement || event.target instanceof HTMLSelectElement || event.target instanceof HTMLTextAreaElement;
    if (event.key === 'Escape' && !typing) { if (minimap.isOpen()) minimap.close(); else if (dollhouse.isActive()) dollhouse.close(); else if (active || selected) clearSelection(); }
    else if (typing) return;
    else if (event.key === '/') { event.preventDefault(); panel.focus(); }
    else if (event.key === 'm' || event.key === 'M') { if (dollhouse.isActive()) dollhouse.close(); else openOverhead(); }
  });

  setupMode();

  const api = {
    setScene, loadVenue, frame,
    /** Show the whole building on the map (see minimap.js). */
    setBuilding, continueTrip, stopGuiding: () => setGuiding(false),
    /** Move one of the viewer's own controls (scene list, open file) into the corner tools. */
    adoptTool(element) { element.classList.add('wf-tool'); element.classList.remove('btn'); tools.prepend(element); },
    setStudio(on) {
      studioMode = on;
      app.classList.toggle('wf-studio-on', on);
      tagButton?.classList.toggle('active', on);
      tagButton?.setAttribute('aria-pressed', String(on));
      if (on) { sidebar?.classList.add('hidden'); displayButton.classList.remove('active'); }
      studio.setVisible(on && Boolean(runtime));
      if (selected) select(selected);
    },
    studio: () => studioMode,
    effects, dollhouse, openOverhead,
    /** Called once the loading screen has lifted: the room assembles around the visitor. */
    arrive() {
      const player = walk.player();
      if (!player || !runtime) return;
      const { positions } = walk.navigation().walkableMesh();
      let reach = 6;
      for (let i = 0; i < positions.length; i += 3) reach = Math.max(reach, Math.hypot(positions[i] - player.point.x, positions[i + 2] - player.point.z));
      effects.reveal({ x: player.point.x, y: player.point.y + 1, z: player.point.z }, reach + 4);
    },
    /** For tests and deep links. */
    select, clearSelection, jumpTo, startVisit, toggleVisit, venue: () => venue,
    visit: () => ({ stops: [...visit], plan: visitPlan }),
    state: () => ({ selected, routing: Boolean(active), guiding: Boolean(active?.guiding), arrived: Boolean(active?.arrived),
      remaining: active ? progressNow(walk.player().point, { keep: false }).remaining : null, places: runtime?.entries.size ?? 0,
      stop: active?.visit ? active.visit.done + active.visit.next + 1 : null }),
  };
  return api;
}
