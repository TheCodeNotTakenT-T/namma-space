import test from 'node:test';
import assert from 'node:assert/strict';
import {liveDirection,routeDistance} from '../src/ar-live.js';
import {describeRoute} from '../src/route.js';
import {guidance} from '../src/ar-guide.js';

const p=(x,z)=>({x,y:0,z}), forward=p(0,-1), route=[p(0,0),p(0,-2.6)];
test('a 2.6 m straight trip uses current position, including reversing and the last metre',()=>{
  const old=guidance(route,describeRoute(route).steps,0);
  assert.equal(old.next.type,'arrive');
  for(const [walked,expected,arrived] of [[0,'2.6 m',false],[1,'1.6 m',false],[.5,'2.1 m',false],
      [1.8,'0.8 m',false],[2.1,'0.5 m',true]]) {
    const g=liveDirection(route,p(0,-walked),forward);
    assert.equal(routeDistance(g.remaining),expected);
    assert.equal(g.arrived,arrived);
    assert.equal(g.cue,arrived?'Near destination':'Follow the arrows');
  }
});
test('the turn is relative to the phone, not the heading in the viewer',()=>{
  const cue=forward=>liveDirection(route,route[0],forward).cue;
  assert.equal(cue(p(-1,0)),'Turn right');
  assert.equal(cue(p(1,0)),'Turn left');
  assert.equal(cue(p(0,1)),'Turn around');
  assert.equal(cue(forward),'Follow the arrows');
  assert.equal(liveDirection([p(0,0),p(0,-.32),p(1,-.32)],p(0,0),forward).cue,'Follow the arrows');
});
test('a snapped floor endpoint cannot claim arrival through a wall or far from the object',()=>{
  const eye=p(0,-2.5);
  assert.equal(liveDirection(route,eye,forward,p(0,-2.9),true).arrived,false);
  const far=liveDirection(route,eye,forward,p(2,-2.5));
  assert.equal(far.arrived,false);
  assert.equal(far.cue,'Turn right');
  assert.equal(far.remaining,2);
});
