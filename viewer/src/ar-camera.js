// Camera frame is right, down, forward. Navigation is Y up. R is row-major,
// mapping offsets in the world to camera axes. focal is in video pixels.
export const dot = (a, b) => a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
export const rotate = (r, p) => r.map(row => dot(row, p));
export const transpose = r => r[0].map((_, j) => r.map(row => row[j]));
export const multiply = (a, b) => {
  const columns = transpose(b);
  return a.map(row => rotate(columns, row));
};
export const subtract = (a,b) => a.map((v,i) => v-b[i]);
export const xyz = p => [p.x,p.y,p.z];

// Screen axes from W3C intrinsic Z-X'-Y'' device angles. Convert ENU to
// (east, up, south) and undo the display rotation for landscape video.
// Relative alpha works too, as only *differences* are used after a fix.
export function orientation(alpha, beta, gamma, screen = 0) {
  const [a,b,g,s] = [alpha,beta,gamma,screen].map(v => v*Math.PI/180);
  const x = v => [[1,0,0],[0,Math.cos(v),-Math.sin(v)],[0,Math.sin(v),Math.cos(v)]];
  const y = v => [[Math.cos(v),0,Math.sin(v)],[0,1,0],[-Math.sin(v),0,Math.cos(v)]];
  const z = v => [[Math.cos(v),-Math.sin(v),0],[Math.sin(v),Math.cos(v),0],[0,0,1]];
  const device = multiply(multiply(z(a),x(b)),y(g));
  const display = multiply(device,z(-s));
  return transpose(multiply(multiply(x(-Math.PI/2),display),[[1,0,0],[0,-1,0],[0,0,-1]]));
}

export function yawMatrix(angle) {
  const c = Math.cos(angle), s = Math.sin(angle);
  return [[c,0,s],[0,1,0],[-s,0,c]];
}

export function alignYaw(rotation, yaw) {
  const [x,,z] = rotation[2];
  return multiply(rotation, yawMatrix(Math.atan2(x,z)-yaw));
}

// Account for the actual crop used by object-fit:cover. Never clamp a
// behind-camera or off-screen label to the nearest object at the edge.
export function cameraProjector({position, rotation, focal, width, height, cx, cy, aspect}, w, h) {
  const scale = Math.max(w/width,h/height);
  return point => {
    const [u,v,depth] = rotate(rotation, subtract(xyz(point), position));
    if (depth < 0.15) return null;
    const x = w/2+scale*((cx??width/2)-width/2+focal*u/depth);
    const y = h/2+scale*((cy??height/2)-height/2+focal*v/depth/(aspect??1));
    return { x, y, depth, visible: x>=0 && y>=0 && x<w && y<h };
  };
}

// Each vertex lives on the route's floor, so the arrows shrink and turn
// in perspective. A near-plane crossing omits that arrow for this frame.
export function floorArrow({point, direction}, project) {
  const vertices = [[0,.21],[-.18,-.04],[-.18,-.18],[0,.055],[.18,-.18],[.18,-.04]];
  const projected = vertices.map(([side,along]) => project({
    x: point.x+direction.x*along+direction.z*side,
    y: point.y+.035,
    z: point.z+direction.z*along-direction.x*side,
  }));
  return projected.every(Boolean) && projected.some(p=>p.visible) ? projected : null;
}
