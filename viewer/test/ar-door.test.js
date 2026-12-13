import test from 'node:test';
import assert from 'node:assert/strict';
import {doorTracker,nextGoal} from '../src/ar-door.js';

const door={door:'front',centre:{x:1,z:4},doorway:{spot:{x:1,y:0,z:3.4},outward:{x:0,z:1}}};
const eye=(z,x=1,y=1.45)=>({x,y,z});

test('AR waits for travel through the tagged plane, not just arrival at its approach',()=>{
  const at=doorTracker();
  assert.equal(at([door],eye(2),0,true),null);
  assert.equal(at([door],eye(3.3),100,true).crossed,false);
  assert.equal(at([door],eye(3.9),250,true).crossed,false);
  assert.equal(at([door],eye(4.2),600,true).crossed,true);
  assert.equal(doorTracker()([door],eye(4.2),0,true).crossed,false);
});

test('Walking past a door, changing floors or losing tracking never triggers a crossing',()=>{
  const at=doorTracker();
  for(const missing of [eye(4,2),eye(4,1,4),null]) {
    at([door],eye(3),0,true);
    assert.equal(at([door],missing,250,true),null);
    assert.equal(at([door],eye(4.3),500,true).crossed,false);
  }
  at([door],eye(3),700,true);
  assert.equal(at([door],eye(4.3),2200,true).crossed,false);
  at([door],eye(3),2400,false);
  assert.equal(at([door],eye(4.3),2700,false).crossed,false);
  at([door],eye(3),2800,true);
  assert.equal(at([{...door,door:'other'}],eye(4.3),2900,true).crossed,false);
});

test('Only the destination room resolves a local id, including through intermediate rooms',()=>{
  const point={x:3,y:0,z:0};
  const entries=new Map([['desk',{place:{id:'desk',name:'Reception'},target:{point}}]]);
  const remote={id:'c/desk',name:'Reception'};
  assert.deepEqual(nextGoal({...remote,point:{}},'b',entries),remote);
  assert.deepEqual(nextGoal(remote,'c',entries),{id:'desk',name:'Reception',point});
  for(const id of ['desk','b/','b/absent']) assert.equal(nextGoal({id},'b',entries),null);
});
