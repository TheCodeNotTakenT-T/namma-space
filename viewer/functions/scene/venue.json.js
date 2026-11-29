/**
 * Live places for a published space (Cloudflare Pages Function at /scene/venue.json).
 *
 * GET  the places saved on the live site (Workers KV, binding PLACES), or the packaged scene/venue.json
 *      while nothing has been saved yet.
 * PUT  save places from the site's tagging tools. Needs the space's edit key (Authorization: Bearer <key>);
 *      the project stores only its SHA-256 (EDIT_KEY_SHA256). The viewer's own validator checks the file.
 * The studio (namma/publish.py) creates the KV namespace, sets both bindings and deploys this with the site.
 * A copy of the site on any other static host has no function and simply serves the packaged file.
 */
import { validateVenue } from '../../src/venue.js';

const KEY = 'venue';
const MAX_BYTES = 2 * 1024 ** 2;

const reply = (body, status, type = 'text/plain; charset=utf-8') =>
  new Response(body, { status, headers: { 'Content-Type': type, 'Cache-Control': 'no-store' } });

async function sha256(text) {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return [...new Uint8Array(digest)].map(byte => byte.toString(16).padStart(2, '0')).join('');
}

export async function onRequestGet({ env, next }) {
  const saved = env.PLACES ? await env.PLACES.get(KEY) : null;
  return saved ? reply(saved, 200, 'application/json') : next();
}

export async function onRequestPut({ request, env }) {
  if (!env.PLACES || !env.EDIT_KEY_SHA256) return reply('This copy of the site cannot save places.', 501);
  const key = (request.headers.get('Authorization') ?? '').replace(/^Bearer\s+/i, '');
  if (!key || (await sha256(key)) !== env.EDIT_KEY_SHA256) return reply('Wrong or missing edit key: open the editor link from the studio.', 403);
  const body = await request.text();
  if (body.length > MAX_BYTES) return reply('That is too large to be a list of places.', 413);
  let venue;
  try { venue = validateVenue(JSON.parse(body)); } catch (error) { return reply(error.message, 400); }
  await env.PLACES.put(KEY, JSON.stringify(venue));
  return reply(`Saved ${venue.pois.length} places and ${venue.zones.length} zones.`, 200);
}
