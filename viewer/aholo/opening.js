// Observe from before the splat enters the scene. By the time the floor is
// ready, the first sort may already have finished. A new camera can invalidate it.
export function watchOpening(splat, events) {
  let sorted = false, stable = false;
  const onSort = () => { sorted = true; };
  const onStable = value => { stable = value; };
  splat.on(events.SplatSortedEvent, onSort);
  splat.on(events.SplatRenderingStabilityChangedEvent, onStable);
  return {
    presented(limit = 6000) {
      return new Promise(resolve => {
        let frame, consecutive = 0;
        const done = () => {
          clearTimeout(timer);
          cancelAnimationFrame(frame);
          resolve();
        };
        // Give the walking camera a frame to submit and the sorted frame
        // a chance to reach the display. Never strand a visitor on the poster.
        const tick = () => {
          consecutive = sorted && stable ? consecutive + 1 : 0;
          if (consecutive >= 2) done();
          else frame = requestAnimationFrame(tick);
        };
        const timer = setTimeout(done, limit);
        frame = requestAnimationFrame(tick);
      });
    },
    dispose() {
      splat.off(events.SplatSortedEvent, onSort);
      splat.off(events.SplatRenderingStabilityChangedEvent, onStable);
    },
  };
}
