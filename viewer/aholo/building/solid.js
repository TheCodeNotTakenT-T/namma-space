/**
 * Runs solid-worker.js: `computeSolid({scene, floor, metresPerUnit})` => Promise<{parts, surface, navmesh}> for walking-tools'
 * `prepare`; with {entrance, doors, places, key} as well => Promise<room plan> (src/floor-plan.js).
 */
let worker = null, count = 0;
const waiting = new Map();

export function computeSolid(job) {
  if (!worker) {
    worker = new Worker(new URL('./solid-worker.js', import.meta.url), { type: 'module' });
    const settle = (id, act) => { const entry = waiting.get(id); waiting.delete(id); if (entry) act(entry); };
    worker.onmessage = ({ data }) => settle(data.id, entry => (data.error ? entry.reject(Error(data.error)) : entry.resolve(data.result)));
    worker.onerror = event => {                              // it could not start: the next try gets a new one
      event.preventDefault();
      for (const id of [...waiting.keys()]) settle(id, entry => entry.reject(Error('its walking surfaces could not be built.')));
      worker.terminate(); worker = null;
    };
  }
  return new Promise((resolve, reject) => {
    const id = ++count;
    waiting.set(id, { resolve, reject });
    worker.postMessage({ id, ...job });
  });
}
