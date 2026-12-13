import { init, NavMeshQuery, getNavMeshPositionsAndIndices, exportNavMesh, importNavMesh } from 'recast-navigation';
import { generateSoloNavMesh } from 'recast-navigation/generators';
import { Vector3 } from 'three';

// Search boxes (half-width, half-height, half-depth in metres) tried in turn to bring a tagged place to the
// floor: a point on the floor first, then one on a desk or wall, then one above furniture.
const REACH = [{ x: 0.4, y: 0.35, z: 0.4 }, { x: 0.9, y: 1.2, z: 0.9 }, { x: 1.8, y: 2.4, z: 1.8 }, { x: 3.5, y: 3, z: 3.5 }];

export async function buildNavigation(root, {fillHoles = true} = {}) {
  await init();
  root.updateMatrixWorld(true);
  const positions = [], indices = [];
  const p = new Vector3();
  root.traverse(mesh => {
    if (!mesh.isMesh) return;
    const attr = mesh.geometry.attributes.position;
    const offset = positions.length / 3;
    for (let i = 0; i < attr.count; i++) {
      p.fromBufferAttribute(attr, i).applyMatrix4(mesh.matrixWorld);
      positions.push(p.x, p.y, p.z);
    }
    const index = mesh.geometry.index;
    for (let i = 0; i < (index?.count ?? attr.count); i++) indices.push(offset + (index ? index.getX(i) : i));
  });
  if (indices.length / 3 > 250000) throw new Error('Simplify the walking mesh to 250,000 triangles or fewer before importing.');
  if (fillHoles) fillFloor(positions, indices);
  // Forgiving walker for reconstructed rooms, whose noise (small floating blobs, floor bumps) is not furniture:
  // 1.2 m clearance ignores blobs above chest height, a 30 cm step crosses low bumps but not bench seats
  // (~45 cm) or desks, and a 15 cm radius fits between benches. Recast height, climb and radius are in voxels.
  const result = generateSoloNavMesh(positions, indices, {
    cs: 0.05, ch: 0.04, walkableSlopeAngle: 45,
    walkableHeight: Math.ceil(1.2 / 0.04), walkableClimb: Math.floor(0.3 / 0.04),
    walkableRadius: Math.ceil(0.15 / 0.05), minRegionArea: 8, mergeRegionArea: 20,
  });
  if (!result.success) throw new Error('Could not build walking surfaces. Check scale, orientation and floor coverage.');
  removeIslands(result.navMesh);
  return new Navigation(result.navMesh);
}

/**
 * Flat tops of desks, benches and shelves, and specks of reconstruction noise, also come out of Recast as
 * walkable patches that nobody can reach. Left in, they capture clicks and tagged places ("nearest walkable
 * point" lands on a desk) and routes to them fail. Keep each connected area that is at least `keepFraction`
 * of the largest one (so a second storey or a second room survives) and switch the rest off: Detour's
 * default filter skips polygons whose flags are zero.
 * Works on single-tile (solo) navmeshes, where a polygon's neighbours are listed in the polygon itself.
 * @returns {{kept: number, removed: number}} polygon counts
 */
export function removeIslands(navMesh, keepFraction = 0.25) {
  let kept = 0, removed = 0;
  for (let t = 0; t < navMesh.getMaxTiles(); t++) {
    const tile = navMesh.getTile(t), count = tile?.header()?.polyCount() ?? 0;
    if (!count) continue;
    const component = new Int32Array(count).fill(-1), areas = [];
    for (let seed = 0; seed < count; seed++) {
      if (component[seed] !== -1) continue;
      const id = areas.length, stack = [seed];
      let area = 0;
      component[seed] = id;
      while (stack.length) {
        const poly = tile.polys(stack.pop()), corners = poly.vertCount();
        const xs = [], zs = [];
        for (let c = 0; c < corners; c++) { const v = poly.verts(c) * 3; xs.push(tile.verts(v)); zs.push(tile.verts(v + 2)); }
        for (let c = 1; c < corners - 1; c++) area += Math.abs((xs[c] - xs[0]) * (zs[c + 1] - zs[0]) - (xs[c + 1] - xs[0]) * (zs[c] - zs[0])) / 2;
        for (let c = 0; c < corners; c++) {
          const neighbour = poly.neis(c);
          if (!neighbour || neighbour & 0x8000) continue;        // 0: outer edge; 0x8000: link to another tile
          if (component[neighbour - 1] === -1) { component[neighbour - 1] = id; stack.push(neighbour - 1); }
        }
      }
      areas.push(area);
    }
    const threshold = Math.max(...areas) * keepFraction, base = navMesh.getPolyRefBase(tile);
    for (let i = 0; i < count; i++) {
      if (areas[component[i]] >= threshold) { kept++; continue; }
      navMesh.setPolyFlags(base | i, 0);
      removed++;
    }
  }
  return { kept, removed };
}

// Reconstructions leave holes in the floor where it was poorly filmed, and a hole stops the walker. Patch the
// holes of the observed floor (the picked floor, |y| < 0.25 m; positions are metres with it at y = 0): a patch at
// its height over the cells of a 10 cm grid that a closing of the observed floor's footprint covers. A cell is left
// open when any other upward-facing surface lies within 3 m above or below it (a tier or platform overhead,
// stairs or a lower level underneath, a table top): the hole is then something real, and a patch there would be
// a floor that does not exist, such as walkable space under the tiers of a sloped lecture hall (7 Dec). Until then
// one flat rectangle spanned the floor's whole extent. Walls and furniture still block: they stand on the patch.
export function fillFloor(positions, indices, {cell = 0.1, close = 1.25} = {}) {
  const floors = [], others = [];
  let area = 0;
  for (let t = 0; t < indices.length; t += 3) {
    const [a, b, c] = [indices[t], indices[t + 1], indices[t + 2]].map(i => i * 3);
    const ux = positions[b] - positions[a], uy = positions[b + 1] - positions[a + 1], uz = positions[b + 2] - positions[a + 2];
    const vx = positions[c] - positions[a], vy = positions[c + 1] - positions[a + 1], vz = positions[c + 2] - positions[a + 2];
    const nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
    const length = Math.hypot(nx, ny, nz);
    if (!(Math.abs(ny) > 0.9 * length)) continue;
    const y = (positions[a + 1] + positions[b + 1] + positions[c + 1]) / 3;
    const box = [Math.min(positions[a], positions[b], positions[c]), Math.max(positions[a], positions[b], positions[c]),
      Math.min(positions[a + 2], positions[b + 2], positions[c + 2]), Math.max(positions[a + 2], positions[b + 2], positions[c + 2])];
    if (Math.abs(y) < 0.25) { floors.push([...box, y]); area += length / 2; }
    else if (ny > 0 && Math.abs(y) < 3) others.push(box);
  }
  if (area < 1) return false;  // under 1 m² of observed floor: too little to trust its extent
  const pad = close + cell;
  const x0 = Math.min(...floors.map(f => f[0])) - pad, z0 = Math.min(...floors.map(f => f[2])) - pad;
  const nx = Math.ceil((Math.max(...floors.map(f => f[1])) + pad - x0) / cell);
  const nz = Math.ceil((Math.max(...floors.map(f => f[3])) + pad - z0) / cell);
  const mark = (grid, [xa, xb, za, zb]) => {
    for (let k = Math.max(0, Math.floor((za - z0) / cell)); k <= Math.min(nz - 1, Math.floor((zb - z0) / cell)); k++)
      for (let i = Math.max(0, Math.floor((xa - x0) / cell)); i <= Math.min(nx - 1, Math.floor((xb - x0) / cell)); i++) grid[k * nx + i] = 1;
  };
  const floor = new Uint8Array(nx * nz), blocked = new Uint8Array(nx * nz);
  floors.forEach(f => mark(floor, f));
  others.forEach(o => mark(blocked, o));
  const r = Math.round(close / cell);
  const pass = (src, keep, alongX) => {  // a square window of radius r along one axis: any (dilate) or all (erode)
    const out = new Uint8Array(src.length);
    for (let k = 0; k < nz; k++) for (let i = 0; i < nx; i++) {
      let hit = !keep;
      for (let d = -r; d <= r; d++) {
        const ii = alongX ? i + d : i, kk = alongX ? k : k + d;
        const v = ii >= 0 && ii < nx && kk >= 0 && kk < nz ? src[kk * nx + ii] : 0;
        if (keep ? v : !v) { hit = keep; break; }
      }
      out[k * nx + i] = hit ? 1 : 0;
    }
    return out;
  };
  const closed = pass(pass(pass(pass(floor, true, true), true, false), false, true), false, false);
  const y = floors.map(f => f[4]).sort((u, v) => u - v)[floors.length >> 1];
  let patched = 0;
  for (let k = 0; k < nz; k++) {
    for (let i = 0; i < nx;) {  // one quad per run of patch cells along x
      const want = c => closed[k * nx + c] && !blocked[k * nx + c];  // over the observed floor too: no seams at its edges
      if (!want(i)) { i++; continue; }
      let j = i;
      while (j < nx && want(j)) j++;
      const xa = x0 + i * cell, xb = x0 + j * cell, za = z0 + k * cell, zb = za + cell;
      const base = positions.length / 3;
      positions.push(xa, y, za, xb, y, za, xb, y, zb, xa, y, zb);
      indices.push(base, base + 2, base + 1, base, base + 3, base + 2);  // counter-clockwise seen from above (+y)
      patched += j - i;
      i = j;
    }
  }
  return patched > 0;
}

/** A navigation as bytes, to hand it to another thread, and back. */
export const packNavigation = navigation => exportNavMesh(navigation.mesh);
export async function unpackNavigation(bytes) {
  await init();
  return new Navigation(importNavMesh(bytes).navMesh);
}

export class Navigation {
  constructor(mesh) { this.mesh = mesh; this.query = new NavMeshQuery(mesh); }
  nearest(point) {
    const r = this.query.findClosestPoint(point, { halfExtents: { x: 0.4, y: 0.35, z: 0.4 } });
    return r.success && r.polyRef && new Vector3().copy(r.point).distanceTo(point) < 0.45 ? r : null;
  }
  /** Walkable floor inside a box around a point: {point, polyRef}, or null. */
  floorNear(centre, halfExtents) {
    const r = this.query.findClosestPoint(centre, { halfExtents });
    // Detour takes every polygon whose own box touches the search box, so check the point it found.
    if (!r.success || !r.polyRef || Math.abs(r.point.x - centre.x) > halfExtents.x || Math.abs(r.point.z - centre.z) > halfExtents.z ||
      Math.abs(r.point.y - centre.y) > halfExtents.y) return null;
    return { point: new Vector3().copy(r.point), polyRef: r.polyRef };
  }
  route(start, end) {
    const target = this.nearest(end);
    if (!target) return null;
    const r = this.query.computePath(start, target.point, { halfExtents: { x: 0.4, y: 0.35, z: 0.4 }, maxPathPolys: 2048 });
    // Detour may return a partial path to an unreachable island. Never present that as success.
    if (!r.success || !r.path.length || new Vector3().copy(r.path.at(-1)).distanceTo(target.point) > 0.12) return null;
    return r.path.map(p => new Vector3().copy(p));
  }
  /**
   * The walkable spot from which a tagged place is reached: the place itself when it lies on the floor,
   * otherwise the nearest floor beside it (a whiteboard on a wall, a projector above the desks).
   * Returns {point, polyRef} or null when no floor lies within 3.5 m.
   */
  target(point) {
    for (const halfExtents of REACH) {
      const r = this.query.findClosestPoint(point, { halfExtents });
      if (r.success && r.polyRef) return { point: new Vector3().copy(r.point), polyRef: r.polyRef };
    }
    return null;
  }
  /**
   * As `target`, but a spot that can be walked to from `from`: a large table top is a walkable patch of its own, and a place
   * tagged on it would otherwise be "reached" up there. Falls back to `target` when nothing around can be reached.
   */
  reachableTarget(point, from) {
    const nearest = this.target(point);
    if (!nearest || this.route(from, nearest.point)) return nearest;
    const step = 0.2, reach = 3.5, n = Math.round(reach / step), cells = [];
    for (let i = -n; i <= n; i++) for (let k = -n; k <= n; k++) if (Math.hypot(i, k) <= n) cells.push([i * step, k * step]);
    cells.sort((a, b) => Math.hypot(...a) - Math.hypot(...b));
    for (const [x, z] of cells) {
      const floor = this.floorNear({ x: point.x + x, y: point.y - 1, z: point.z + z }, { x: step / 2, y: 2, z: step / 2 });
      if (floor && this.route(from, floor.point)) return floor;
    }
    return nearest;
  }
  /** Route from a walkable start to a tagged place. Returns the path points, or null when unreachable. */
  routeTo(start, place) {
    const target = this.target(place);
    return target ? this.route(start, target.point) : null;
  }
  /** Triangles of the reachable walkable area {positions, indices}, for the minimap and clearance measurements. */
  walkableMesh() {
    const [positions, indices] = getNavMeshPositionsAndIndices(this.mesh, 1);
    return { positions, indices };
  }
  move(state, delta) {
    // Small local steps keep moveAlongSurface from bridging disconnected surfaces.
    const steps = Math.max(1, Math.ceil(delta.length() / 0.08));
    const step = delta.clone().divideScalar(steps);
    for (let i = 0; i < steps; i++) {
      const r = this.query.moveAlongSurface(state.polyRef, state.point, new Vector3().copy(state.point).add(step));
      if (!r.success || !r.visited.length) break;
      state.polyRef = r.visited.at(-1);
      state.point = r.resultPosition;
      const h = this.query.getPolyHeight(state.polyRef, state.point);
      if (h.success) state.point.y = h.height;
    }
    return state;
  }
  dispose() { this.query.destroy(); this.mesh.destroy(); }
}
