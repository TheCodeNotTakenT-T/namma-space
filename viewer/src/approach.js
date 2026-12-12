import { markersAlong, pathLength, pointAt } from './route.js';

const gap = (p, q) => Math.hypot(p.x - q.x, p.z - q.z);

export const canStandBeside = place => place.kind === 'poi' &&
  ['info', 'desk', 'item', 'seating', 'display', 'utility'].includes(place.category);

// Detour's straight segments interpolate between corner heights, which can
// put a chevron under a bump. Sample the floor at each actual marker centre.
export function floorMarkers(navigation, points) {
  const markers = [];
  for (const marker of markersAlong(points, {spacing:.62, phase:.42})) {
    if (marker.distance > 9) break;
    const floor = navigation.nearest(marker.point);
    if (!floor || gap(floor.point, marker.point) > .08) continue;
    markers.push({...marker, point:floor.point});
  }
  return markers;
}

/**
 * Keep a place's real position for the pin. Its nearest polygon can be a separate
 * tabletop island. In that case only offer a *view* beside an elevated object,
 * never substitute a nearby floor for an unreachable floor pin, zone or door.
 * The last sight line is checked against the original collision triangles.
 */
export function approach(navigation, start, anchor, { canSee, allowBeside }) {
  const target = navigation.target(anchor);
  if (!target) return null;
  const direct = navigation.route(start, target.point);
  if (direct) return { target, points: direct };
  if (!allowBeside || !canSee || Math.abs(target.point.y - anchor.y) > 0.35) return null;

  let best = null;
  for (let i = 0; i < 16; i++) {
    const angle = i * Math.PI / 8;
    const probe = { x: anchor.x + 1.5 * Math.cos(angle), y: anchor.y - 0.8, z: anchor.z + 1.5 * Math.sin(angle) };
    const floor = navigation.nearest(probe);
    if (!floor || anchor.y - floor.point.y < 0.4 || gap(anchor, floor.point) > 1.95) continue;
    if (!canSee(floor.point, anchor)) continue;
    const points = navigation.route(start, floor.point);
    if (!points) continue;
    const length = pathLength(points);
    if (!best || length < best.length) best = { target: floor, points, length, beside: true };
  }
  return best;
}

/**
 * Pick a stopping distance on the existing path, so the visitor has room to
 * see the destination. Step away from a blocked last metre only when the
 * destination itself is close and visible. Never skip a bend around a wall.
 */
export function arrivalView(points, anchor, canSee) {
  const length = pathLength(points);
  const first = Math.min(1.5, length * 0.55);
  for (const back of [first, first * 0.8, Math.min(length, 0.75)]) {
    const at = pointAt(points, length - back).point;
    const range = gap(at, anchor);
    if (canSee(at, anchor)) return { distance: range <= 1.95 && range >= 1 ? back : 0.75, blocked: false };
  }
  return { distance: 0.75, blocked: true };
}
