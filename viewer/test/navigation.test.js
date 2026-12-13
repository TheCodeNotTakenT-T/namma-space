import { test } from 'node:test';
import assert from 'node:assert/strict';
import { Group, Mesh, BoxGeometry, MeshBasicMaterial, Vector3 } from 'three';
import { buildNavigation } from '../src/navigation.js';
import { makeDemo } from '../src/demo.js';

test('a 75 cm aisle remains traversable without allowing passage through walls',async()=>{
  const root=new Group();
  const floor=new Mesh(new BoxGeometry(4,.2,8),new MeshBasicMaterial());
  floor.position.y=-.1;root.add(floor);
  for(const x of [-.875,.875]){
    const wall=new Mesh(new BoxGeometry(1,2.5,8),new MeshBasicMaterial());
    wall.position.set(x,1.25,0);root.add(wall);
  }
  const nav=await buildNavigation(root);
  try{
    assert.ok(nav.route(new Vector3(0,.04,-3),new Vector3(0,.04,3)),'clear aisle should connect');
    const state=nav.nearest(new Vector3(0,.04,0));assert.ok(state);
    for(let i=0;i<40;i++)nav.move(state,new Vector3(.04,0,0));
    assert.ok(state.point.x<.375,'body must not enter wall');
  }finally{nav.dispose();}
});

test('routes around the desk and walking cannot pass through it', async () => {
  const nav = await buildNavigation(makeDemo());
  try {
    const start = new Vector3(0,0.04,2.8), end = new Vector3(0,0.04,-2.8);
    const path = nav.route(start,end);
    assert.ok(path && path.length > 2, 'route must turn around the desk');
    for (let i=1;i<path.length;i++) for(let t=0;t<=1;t+=0.02) {
      const p=path[i-1].clone().lerp(path[i],t);
      assert.ok(!(Math.abs(p.x)<1.2 && Math.abs(p.z)<0.75),'route must avoid desk footprint');
    }
    const state=nav.nearest(start); assert.ok(state);
    for(let i=0;i<150;i++)nav.move(state,new Vector3(0,0,-0.04));
    assert.ok(state.point.z>0.75,'walking must stop at desk');
    assert.equal(nav.nearest(new Vector3(100,0,100)),null);
  } finally { nav.dispose(); }
});

test('rejects a partial path to a disconnected floor',async()=>{
  const root=new Group();
  for(const x of [-4,4]){const m=new Mesh(new BoxGeometry(4,0.2,4),new MeshBasicMaterial());m.position.set(x,-0.1,0);root.add(m);}
  const nav=await buildNavigation(root,{fillHoles:false});
  try {assert.equal(nav.route(new Vector3(-4,0.04,0),new Vector3(4,0.04,0)),null);}
  finally {nav.dispose();}
});

const box=(w,h,d,x,y,z)=>{const m=new Mesh(new BoxGeometry(w,h,d),new MeshBasicMaterial());m.position.set(x,y,z);return m;};

test('a hole in the reconstructed floor is filled, a bench still blocks',async()=>{
  const root=new Group();
  root.add(box(4,.02,3,0,-.01,-2.5), box(4,.02,3,0,-.01,2.5));  // floor with a 2 m hole in the middle
  root.add(box(4,.45,.4,0,.225,3.5));                             // bench seat across the far end
  const nav=await buildNavigation(root);
  try{
    assert.ok(nav.route(new Vector3(0,0,-3),new Vector3(0,0,2.5)),'walker crosses the unfilmed floor');
    const state=nav.nearest(new Vector3(0,0,2.5));assert.ok(state);
    for(let i=0;i<60;i++)nav.move(state,new Vector3(0,0,.04));
    assert.ok(state.point.z<3.3,'a 45 cm bench seat still blocks');
  }finally{nav.dispose();}
});

test('no floor is invented under a raised tier or across a hole that has stairs in it',async()=>{
  const root=new Group();
  root.add(box(4,.02,3,0,-.01,-2.5), box(4,.02,1.5,0,-.01,3.25));  // floor in front of and behind the tier
  root.add(box(4,.1,2.4,0,1.5,0.7));                               // a tier 1.5 m up over the gap, nothing below it
  const nav=await buildNavigation(root);
  try{
    assert.equal(nav.route(new Vector3(0,0,-3),new Vector3(0,0,3.3)),null,'no walking through the space under the tier');
  }finally{nav.dispose();}
  const hall=new Group();
  hall.add(box(4,.02,3,0,-.01,-2.5), box(4,.02,3,0,-.01,2.5));      // floor with a 2 m hole...
  hall.add(box(4,.02,.5,0,-.8,-.75), box(4,.02,.5,0,-.6,-.25), box(4,.02,.5,0,-.4,.25), box(4,.02,.5,0,-.2,.75));  // ...that is a stair down
  const stairs=await buildNavigation(hall);
  try{
    const deck=stairs.nearest(new Vector3(0,0,0));
    assert.ok(!deck || deck.point.y<-0.15,'no patch at floor height over the stairwell');
  }finally{stairs.dispose();}
});

test('the corridor of square patches under a filmed path is walkable, flat and up stairs',async()=>{
  for(const rise of [0,.12]){  // namma.mesh.path_corridor: 0.7 m squares every 0.175 m; on stairs each one 12 cm higher
    const root=new Group();
    for(let k=0;k<35;k++){const y=rise*Math.floor(k/2);root.add(box(.7,.01,.7,0,y-.005,-3+k*.175));}
    const nav=await buildNavigation(root,{fillHoles:false});
    try{
      const top=rise*Math.floor(34/2);
      assert.ok(nav.route(new Vector3(0,0,-3),new Vector3(0,top,2.9)),`the corridor connects end to end (rise ${rise})`);
    }finally{nav.dispose();}
  }
});

test('floating noise above 1.2 m and bumps under 30 cm do not block walking',async()=>{
  const root=new Group();
  root.add(box(4,.02,8,0,-.01,0));
  root.add(box(4,.1,.6,0,1.45,-1));   // floating blob at head height across the room
  root.add(box(4,.25,.3,0,.125,1));   // 25 cm bump across the room
  const nav=await buildNavigation(root);
  try{assert.ok(nav.route(new Vector3(0,0,-3),new Vector3(0,0,3)),'walker passes under the blob and over the bump');}
  finally{nav.dispose();}
});

test('a place tagged on a large table top is reached from the floor beside it', async () => {
  const root = new Group(), add = (w, h, d, y) => { const mesh = new Mesh(new BoxGeometry(w, h, d), new MeshBasicMaterial()); mesh.position.y = y; root.add(mesh); };
  add(7, .2, 6, -.1); add(4, .8, 3, .4);
  const nav = await buildNavigation(root, {fillHoles: false});
  try {
    const from = new Vector3(3.2, 0, 2.6), place = new Vector3(0.5, .85, 0);
    assert.ok(nav.target(place).point.y > .7, 'the nearest walkable patch is the table top');
    const beside = nav.reachableTarget(place, from);
    assert.ok(beside.point.y < .2 && nav.route(from, beside.point));
    assert.ok(Math.abs(Math.abs(beside.point.z) - 1.7) < .3, 'at the nearer long side');
  } finally { nav.dispose(); }
});
