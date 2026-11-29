import test from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { onRequestGet, onRequestPut } from '../functions/scene/venue.json.js';
import { emptyVenue } from '../src/venue.js';

const KEY = 'correct horse battery staple';
const packaged = () => new Response('{"packaged":true}', { status: 200 });

function site() {
  const store = new Map();
  const PLACES = { get: async key => store.get(key) ?? null, put: async (key, value) => { store.set(key, value); } };
  return { store, env: { PLACES, EDIT_KEY_SHA256: createHash('sha256').update(KEY).digest('hex') } };
}

const put = (env, body, key = KEY) => onRequestPut({
  env, request: new Request('https://space.example/scene/venue.json', {
    method: 'PUT', body: typeof body === 'string' ? body : JSON.stringify(body), headers: key ? { Authorization: `Bearer ${key}` } : {},
  }),
});

test('the packaged venue.json is served until places are saved', async () => {
  const { env } = site();
  assert.deepEqual(await (await onRequestGet({ env, next: packaged })).json(), { packaged: true });
  assert.deepEqual(await (await onRequestGet({ env: {}, next: packaged })).json(), { packaged: true });
});

test('saving needs the edit key and a valid venue, and is then served to everyone', async () => {
  const { env, store } = site();
  const venue = { ...emptyVenue('Hall'), pois: [{ id: 'desk', name: 'Front desk', category: 'desk', position: [1, 0, 2] }] };
  assert.equal((await put(env, venue, null)).status, 403);
  assert.equal((await put(env, venue, 'guess')).status, 403);
  assert.equal((await put(env, { type: 'something-else' })).status, 400);
  assert.equal((await put(env, '{not json')).status, 400);
  assert.equal(store.size, 0);
  const saved = await put(env, venue);
  assert.equal(saved.status, 200);
  assert.match(await saved.text(), /1 places and 0 zones/);
  const served = await onRequestGet({ env, next: packaged });
  assert.equal(served.headers.get('Cache-Control'), 'no-store');
  assert.equal((await served.json()).pois[0].name, 'Front desk');
});

test('a site without the bindings refuses saves', async () => {
  assert.equal((await put({}, emptyVenue())).status, 501);
});
