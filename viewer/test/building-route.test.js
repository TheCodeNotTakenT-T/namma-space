import { test } from 'node:test';
import assert from 'node:assert/strict';
import { explore, tripTo } from '../src/building-route.js';

const end = text => { const [room, door] = text.split('/'); return { room, door }; };
const building = (...links) => ({ version: 1, type: 'namma-building', links: links.map(link => link.map(end)) });
/** A room whose doors and places lie on a line: name => x. Everything is as far apart as it looks. */
const room = (doors, places = {}) => ({
  doors: Object.fromEntries(Object.entries(doors).map(([id, x]) => [id, { at: [x, 0], facing: [0, 1] }])),
  paths: Object.fromEntries(Object.entries(doors).map(([id, x]) => [id, Object.fromEntries(Object.entries({ ...doors, ...places }).filter(([other]) => other !== id).map(([other, to]) => [other, [[x, 0], [to, 0]]]))])),
});

test('a place in the next room: through the linked door and on to it', () => {
  const plans = new Map([['class', room({ a: 0, b: 9 })], ['common', room({ c: 0, d: 7 }, { table: 3 })]]);
  const reach = explore(building(['class/a', 'common/c']), plans, 'class', new Map([['a', 4]]));
  const trip = tripTo(reach, plans, { room: 'common', place: 'table' });
  assert.equal(trip.metres, 4 + 1 + 3);
  assert.deepEqual(trip.doors, [{ room: 'class', door: 'a', to: { room: 'common', door: 'c' } }]);
  assert.deepEqual(trip.legs, [{ room: 'common', points: [[0, 0], [3, 0]], door: null }]);
  assert.equal(tripTo(reach, plans, { room: 'common', place: null }).metres, 5, 'the room itself: just inside');
  assert.equal(tripTo(reach, plans, { room: 'common', place: 'c' }).metres, 5, 'the door you come in by');
  assert.equal(tripTo(reach, plans, { room: 'common', place: 'd' }).metres, 12);
});

test('several rooms away, the shortest way over the doors is taken, not the fewest doors', () => {
  const links = building(['a/1', 'hall/1'], ['hall/2', 'c/1'], ['a/2', 'c/2']);
  const plans = new Map([['a', room({ 1: 0, 2: 30 })], ['hall', room({ 1: 0, 2: 5 })], ['c', room({ 1: 0, 2: 20 }, { desk: 2 })]]);
  const from = (one, two) => tripTo(explore(links, plans, 'a', new Map([['1', one], ['2', two]])), plans, { room: 'c', place: 'desk' });
  const long = from(3, 27);
  assert.deepEqual(long.doors.map(door => `${door.room}/${door.door}`), ['a/1', 'hall/2']);
  assert.equal(long.metres, 3 + 1 + 5 + 1 + 2);
  assert.deepEqual(long.legs.map(leg => [leg.room, leg.door]), [['hall', '2'], ['c', null]]);
  assert.deepEqual(from(29, 1).doors.map(door => `${door.room}/${door.door}`), ['a/2']);
});

test('doors out of reach, places without a path and rooms without a link give no way', () => {
  const links = building(['a/1', 'b/1']), plans = new Map([['a', room({ 1: 0 })], ['b', room({ 1: 0 }, { desk: 2 })], ['lone', room({ 1: 0 }, { desk: 2 })]]);
  const reach = explore(links, plans, 'a', new Map([['1', 3]]));
  assert.equal(tripTo(reach, plans, { room: 'lone', place: 'desk' }), null);
  assert.equal(tripTo(reach, plans, { room: 'b', place: 'gone' }), null);
  assert.equal(tripTo(explore(links, plans, 'a', new Map([['1', Infinity]])), plans, { room: 'b', place: 'desk' }), null);
  plans.delete('b');
  assert.equal(tripTo(explore(links, plans, 'a', new Map([['1', 3]])), plans, { room: 'b', place: 'desk' }), null);
});
