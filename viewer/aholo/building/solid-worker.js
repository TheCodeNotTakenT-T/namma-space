// The heavy part of getting a room ready to walk in: its collision mesh, ray tree and walking surfaces (about half a
// second of work for a scanned room). With `doors` it measures the room for the floor plan instead. See solid.js.
import { Quaternion, Vector3 } from 'three';
import { readCollision } from '../collision.js';
import { buildNavigation, packNavigation } from '../../src/navigation.js';
import { walkingFrame } from '../../src/scene-alignment.js';
import { measureRoom } from '../../src/floor-plan.js';

self.onmessage = async ({ data: { id, scene, floor, metresPerUnit, entrance, doors, places, key } }) => {
  try {
    const { root, parts, surface } = await readCollision(scene);
    const alignment = { origin: new Vector3().fromArray(floor.origin), quaternion: new Quaternion().fromArray(floor.quaternion) };
    const { aligned, rawToNav } = walkingFrame(root, alignment, metresPerUnit), navigation = await buildNavigation(aligned);
    if (doors) {
      try {
        const inside = navigation.nearest(new Vector3().fromArray(entrance).applyMatrix4(rawToNav));
        if (!inside) throw Error('its entrance is not on walkable floor.');
        const points = list => list.map(place => ({ id: place.id, point: new Vector3().fromArray(place.position).applyMatrix4(rawToNav) }));
        const plan = measureRoom({ navigation, corners: surface.corners, toNav: rawToNav.elements, entrance: new Vector3().copy(inside.point), key,
          doors: points(doors), places: points(places) });
        self.postMessage({ id, result: plan });
      } finally { navigation.dispose(); }
      return;
    }
    const solid = { parts, surface: surface.pack(), navmesh: packNavigation(navigation).slice() };
    navigation.dispose();
    const buffers = [...parts.flatMap(part => [part.positions, part.index]), ...Object.values(solid.surface), solid.navmesh]
      .filter(ArrayBuffer.isView).map(array => array.buffer);
    self.postMessage({ id, result: solid }, [...new Set(buffers)]);
  } catch (error) { self.postMessage({ id, error: error.message }); }
};
