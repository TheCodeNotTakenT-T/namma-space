import assert from 'node:assert/strict';
import test from 'node:test';
import {createHash,randomUUID} from 'node:crypto';
import {onRequestGet,onRequestPut} from '../functions/scene/venue.json.js';
import {canTag,pickTag,saveARTag} from '../src/ar-tag.js';
import {cameraProjector} from '../src/ar-camera.js';
import {TriangleBVH} from '../src/bvh.js';
import {emptyVenue,places,validateVenue} from '../src/venue.js';
import {createSearchIndex} from '../src/search.js';

test('a tap hits the first mapped surface at the displayed point in both camera crops',()=>{
  const bvh=new TriangleBVH([-3,-3,-2,3,-3,-2,0,3,-2,-3,-3,-3,3,-3,-3,0,3,-3]);
  const walk={pickFrom:(o,d)=>bvh.raycast(o,d)};
  for(const [w,h,extra] of [[360,700,{}],[800,450,{cx:218,cy:135,aspect:1.04}]]) {
    const pose={rotation:[[1,0,0],[0,-1,0],[0,0,-1]],position:[0,0,0],width:448,height:252,focal:320,...extra};
    const pixel=cameraProjector(pose,w,h)({x:.18,y:-.3,z:-2});
    const hit=pickTag(walk,pose,w,h,pixel.x,pixel.y);
    assert.ok(Math.hypot(hit.point[0]-.18,hit.point[1]+.3,hit.point[2]+2)<1e-6);
    for(const flag of ['estimated','manual']) assert.equal(pickTag(walk,{...pose,[flag]:true},w,h,30,40),null);
    assert.equal(pickTag({pickFrom:()=>null},pose,w,h,30,40),null);
  }
});

test('only a confirmed editor write changes the venue a new visitor reads',async()=>{
  const origin='https://example.invalid', scene={saveUrl:origin+'/scene/venue.json',saveKey:randomUUID()};
  let value=JSON.stringify(emptyVenue('Room')), writes=0;
  const env={PLACES:{get:async()=>value,put:async(_,text)=>{value=text;writes++;}},
    EDIT_KEY_SHA256:createHash('sha256').update(scene.saveKey).digest('hex')};
  const send=async(url,opts)=>opts?.method==='PUT'?onRequestPut({env,request:new Request(url,opts)}):onRequestGet({env});
  const add=(key,current=emptyVenue('Room'))=>saveARTag({...scene,saveKey:key},current,'  Lamp  ',[1,2,3],origin,send);
  assert.equal(canTag({...scene,saveUrl:'https://elsewhere.invalid/scene/venue.json'},origin),false);
  await assert.rejects(add(null),/editor link/);
  await assert.rejects(add(randomUUID()),/refused/);
  assert.equal(writes,0);
  const saved=await add(scene.saveKey);
  const visitor=validateVenue(await (await send(scene.saveUrl)).json());
  assert.deepEqual(saved,visitor);
  assert.equal(createSearchIndex(places(visitor)).search('lamp')[0].entry.name,'Lamp');
  assert.deepEqual(visitor.pois[0].position,[1,2,3]);
  await assert.rejects(add(scene.saveKey),/changed/);
  assert.equal(writes,1);
});
