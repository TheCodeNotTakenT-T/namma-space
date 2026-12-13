import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js';
import {TriangleBVH} from '../src/bvh.js';

/** Fetch and check a scene's collision mesh: {root, parts (raw triangles per mesh), surface (tree for ray queries)}. */
export async function readCollision(scene) {
  const response=await fetch(scene.collisionUrl);if(!response.ok)throw Error('Collision estimate unavailable.');
  const bytes=await response.arrayBuffer();
  if(typeof scene==='object'){
    const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
    if(hash!==scene.collisionHash)throw Error('Collision file changed. Re-import this scene before walking.');
  }
  return meshSurface((await new GLTFLoader().parseAsync(bytes,'')).scene);
}

/** The same from a mesh that is already loaded (a THREE.Object3D). */
export function meshSurface(root) {
  root.updateMatrixWorld(true);
  const parts=[];
  root.traverse(o=>{if(!o.isMesh)return;const g=o.geometry.clone();g.applyMatrix4(o.matrixWorld);
    parts.push({positions:new Float32Array(g.attributes.position.array),index:g.index?new Uint32Array(g.index.array):null});g.dispose();});
  // One ray-query tree over all collision triangles (clicks on places, labels hidden behind walls).
  const vertexCount=parts.reduce((n,p)=>n+p.positions.length/3,0),triangleCount=parts.reduce((n,p)=>n+(p.index?p.index.length:p.positions.length/3)/3,0);
  const merged=new Float32Array(vertexCount*3),mergedIndex=new Uint32Array(triangleCount*3);let vAt=0,iAt=0;
  for(const p of parts){const count=p.positions.length/3;merged.set(p.positions,vAt*3);
    if(p.index){for(let i=0;i<p.index.length;i++)mergedIndex[iAt++]=p.index[i]+vAt;}else{for(let i=0;i<count;i++)mergedIndex[iAt++]=i+vAt;}
    vAt+=count;}
  return {root,parts,surface:new TriangleBVH(merged,mergedIndex)};
}
