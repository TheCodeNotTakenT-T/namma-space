# Namma Space viewer

Browser viewer for reconstructed rooms: Gaussian splat rendering (Aholo Viewer) with first-person walking on
the matching collision mesh (Recast/Detour). It also imports pipeline results and packages a room as a static
website.

Requirements: Node.js 18 or newer and Python 3.9 or newer (with tkinter for the desktop launcher).

```bash
cd viewer
npm ci          # installs Three.js, recast-navigation, Vite, splat-transform and the vendored Aholo package
```

## 1. Import a trained result

A finished Molab run leaves `result-<id>.zip.part001…` and `result-<id>.zip.parts.json` in
`DOWNLOAD_THIS/result-<id>/` (also on Google Drive). Keep the parts next to the `.parts.json`.

- **Windows:** double-click `Namma Pipeline.cmd` in the repository root and choose **1. Import a trained result**.
- **Any OS:** `python3 viewer/scripts/namma-pipeline.py` opens the same window, or import from the command line:

```bash
python3 viewer/scripts/scene-pipeline.py --geometry path/to/result-<id>.zip.parts.json --title "My room"
python3 viewer/scripts/namma-pipeline.py --open <scene id printed above>
```

The importer checks every part's size and SHA-256, converts the trained PLY to a compressed web model
(`preview.spz`), checks the collision mesh and writes the room to `data/scene-library/<id>/` (ignored by Git).
Google Drive sometimes renames `…part001` to `…part001.zip` when it downloads a folder; the importer accepts
either name (the SHA-256 check still applies).

## 2. Look around and walk

Run `npm run dev` and open `http://127.0.0.1:5173/aholo/?scene=<id>`. If that port is busy, use the port Vite prints.
The launcher starts the server for you. Use **WASD** to move and drag to look. For collisions, open **Walking setup**.

1. **Load matching collision estimate**, then **Pick three floor points** on the floor.
2. Enter one real distance in metres and **Pick measurement endpoints** for it.
3. **Build walking surfaces**, tick the review box, **Pick a walking start**, and walk with **WASD** and the mouse.
4. **Download walking setup** saves the floor, scale and entrance for packaging.

For smooth playback on laptops with two GPUs, run the browser on the dedicated GPU (Windows: Settings > System >
Display > Graphics > your browser > High performance) and set **Display quality** to **Balanced**.

A room that has a saved walking setup opens straight into the walk. **Tag places** (top right) shows the
setup panel again.

## 3. Tag places, search and get directions

Once you are walking, the room is a searchable venue:

- **Tag places** (local development, `?studio=1` on a hosted room, or the studio's editor link) opens the
  tagging tools. **Add place**, then click the spot in the room; **Add zone**, then click the corners of a floor
  area and **Finish zone**. Give each a name, a kind and other names people might search for. **Save** writes
  `venue.json` next to the scene in `data/scene-library/<id>/` while developing (the packager includes it), or,
  on a site published by the studio and opened with its editor link (`/?studio=1#key=…`), stores the places on
  the live site through `functions/scene/venue.json.js` (Cloudflare Pages Function + Workers KV; the key is
  checked against its SHA-256, the file with `src/venue.js`). **Export** / **Import** move it as a file.
- **Search** (press `/`): results appear while typing, tolerate typos (`projecter`), understand other words
  (`toilet` finds a washroom, `where can I sit` finds seating) and are listed nearest first by walking
  distance. `nearest exit` sorts by distance.
- **Click** a label, a tagged spot or a zone in the room to see its name and the route to it. **Directions**
  gives turn-by-turn steps that update as you walk; **Walk me there** walks the route for you; **Jump there**
  sets you down two steps short of the place, facing it. Double-click the floor, or click the map, to be
  walked to that spot.
- The **radar** (bottom left) is drawn from the walkable area itself, turns with you and shows places, the
  route and the destination; click it for the whole floor.
- **Bird's-eye view** (press `M`): the camera lifts out of the room while the ceiling is cut away, so the real
  scan is seen from above as a dollhouse. Drag to turn, scroll to zoom, click the floor or a place to land
  there. **Jump there** uses the same flight: up over the room and down in front of the place.
- **Visits with several stops:** add places with **Add to a visit**, then **Walk the shortest route**. Walking
  distances between every pair of stops come from the navmesh and the order is solved exactly (Held-Karp, up
  to 12 stops). The plan says how much shorter it is than the order you picked; the guided walk pauses at
  each stop, shows its name and lights it up.
- **Arrival:** the room assembles outwards from where you stand when it opens, and a ring of light runs out
  from you when directions start.

How it works, in `src/` (plain modules with unit tests in `test/`):

| Module | Role |
| --- | --- |
| `venue.js` | The venue document: places, zones, levels; validation of untrusted files |
| `search.js` | In-memory search: prefix, synonym and edit-distance matching, ranking, "nearest" intent |
| `spatial-index.js` | Uniform-grid index: zone containing a point, nearest places |
| `navigation.js` | Recast/Detour navmesh: walkable area, unreachable islands removed, routes, movement |
| `route.js` | Route length and time, turn-by-turn steps, progress, clearance from obstacles |
| `bvh.js` | Ray queries against the collision mesh (clicks, labels hidden behind walls) |
| `projection.js` | Camera projection for labels and the map transform |
| `tour.js` | Shortest order for a visit with several stops (exact up to 12 stops, 2-opt beyond) |
| `room.js` | Wall direction and a wall-aligned box around the scan, used by the bird's-eye view |

Routes are checked in tests against an exhaustive grid search (within 2% of the shortest path) and for
clearance from the edge of the walkable area.

## 4. Link rooms into a building

With `npm run dev` running, open `http://127.0.0.1:5174/building/`. It lists every imported room with its doors
(places of the kind *Entrances & exits*, without exit signs). Pick a door, then the door of another room it leads to;
the link works both ways and is saved at once in `data/building.json` (ignored by Git, like the rooms). Rooms are only
read: no retraining, no change to their files. Links name the room and the door's id, so renaming or moving a door
keeps its link; a deleted door, or a room imported again under a new id, shows as missing until it is unlinked.

Importing a result does not bring the places found automatically. For a room that is already online, open
`https://<its address>/scene/venue.json`, save it, then **Tag places** > **Import** > **Save** in the local room.

**Walk from here** opens a room with its doors working (`/aholo/?scene=<id>&building=1`; without `building=1` a room
opens on its own, as before). Walk into a linked door: the screen fades, and you stand in the other door, facing the
room, with its name on screen. A door without a link is part of the wall.

- `src/building.js` holds the links: `leadsTo(building, {room, door})` gives the door you come out of, or null.
- `src/doorway.js` works out a doorway from the door's position, its wall and the floor around it: you
  arrive at least 0.6 m inside where a step forward is possible, and you face into the room: straight in, leaning up to 25°
  towards the middle of the floor, and turned further only when something within 3 m blocks the view. A step towards the door within 0.75 m of it goes through. The movement that took you through never
  takes you back; a new one does.
- `aholo/building/walk.js` gets the room behind a linked door ready within 6 m of the door and drops it beyond 8 m, so
  at most two rooms are in memory. The heavy work runs in a worker (`solid-worker.js`). The fade lifts when the renderer
  has sorted the new room.

**Floor plan.** The Building page places linked rooms side by side, and the minimap shows that plan while you walk, with the
room you are in lit. Only the walkable floor and the collision mesh are used, never the splats.

- `src/floor-plan.js`: a link is one real door seen from two sides, so the two door points are put together and the second
  room is turned to face the other way. Further rooms follow from link to link. Rooms that overlap (over 0.3 m²) and loops
  of doors that do not close (over 0.5 m or 10°) are drawn in red and said in words; rooms without a link are drawn apart.
- The way a door faces comes from the wall it is in (`doorFacing` in `src/doorway.js`): the mesh around the door, lined up
  with the room's walls, with the floor saying which side is the room. Walking through the door uses the same direction.
- Floors and door directions are saved in `data/floor-plan.json` and measured again (in the worker) only when a room's
  mesh, walking setup or doors change.

**Search across rooms.** Search covers every linked room and says which one a place is in. Directions lead to the door, through
it and on to the place; **Walk me there** goes through the doors by itself.

- `src/building-route.js` finds the doors to take. Only the room you are in is loaded, so the paths in the others come from
  their saved plans: from every door to every other place. The way is found again in each room, so a wrong turn only costs
  the detour.

**AR across doors.** For a geometry-only import, copy just `scene/scene.json` and `scene/ar.json` from that
room’s original `site.zip` to `data/scene-library/<id>/camera-map/`. Keep the library’s own `scene.json`.
The local preview and building package check the splat, collision and camera map hashes. A mismatch leaves
the room without visual positioning. True AR can follow a confirmed crossing. Camera AR offers **Enter** at
the door. Both hide the previous labels until the next room matches. A missing map ends AR guidance there.

**One website.** `npm run build`, then

```bash
node scripts/package-building.mjs --title "My building" --start ROOM_ID --output ../output/my-building
```

writes the linked rooms, the door links and the floor plan as one static site (rooms without a link stay out). Host it
anywhere; on Cloudflare Pages: `npx wrangler pages project create NAME --production-branch main` once, then
`npx wrangler pages deploy ../output/my-building --project-name NAME --branch main`. Places are
as packaged: tagging on the live site is not saved for buildings yet, so edit locally, package and deploy again.

## 5. Package a browser demo

The studio notebook's website stage does this by itself: it imports the result, derives the walking setup
(`scripts/walking-setup.mjs`: floor from the pipeline's estimate, scale from the depth model or the phone's
height, entrance under the first camera, using the viewer's own `src/scene-alignment.js` and
`src/navigation.js`) and packages the site. By hand, after tagging places or walking setup locally:

Choose **3. Package a browser demo** in the launcher (or run `npm run build`, then
`node scripts/package-aholo-scene.mjs --scene ../data/scene-library/<id>/scene.json --setup namma-walking-setup.json --output ../output/demo`).
The output folder is a static website: the viewer, `scene/{scene.json,preview.spz,collision.glb}`, the walking
setup and licence files. Host it on any static host (GitHub Pages, Netlify, Vercel); visitors click **Enter room**.

## Tests

```bash
npm test                                   # viewer, walking, packaging (Node test runner)
python3 test/scene-pipeline.test.py        # importer: part checks, unsafe archives, wrong model
```
