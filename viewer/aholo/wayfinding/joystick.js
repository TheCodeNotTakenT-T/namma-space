/**
 * Walking on a phone: a thumb stick in the bottom-right corner (dragging elsewhere still turns the view).
 * Pushing it up walks forward, sideways steps left or right, at up to WALK_SPEED; the walker keeps to the
 * walkable area exactly as with W/A/S/D (walk.advance).
 */
const WALK_SPEED = 1.4;   // metres per second at full deflection
const RADIUS = 46;        // pixels from the centre to full deflection

/** @returns {{show: Function, hide: Function}} */
export function createJoystick({ app, walk, onMove = () => {} }) {
  const base = Object.assign(document.createElement('div'), { className: 'wf-stick', hidden: true });
  const knob = Object.assign(document.createElement('div'), { className: 'wf-stick-knob' });
  base.append(knob);
  base.setAttribute('aria-label', 'Walk: drag the stick');
  app.append(base);

  let pointer = null, push = { x: 0, y: 0 }, last = 0, frame = 0;
  const setKnob = () => { knob.style.transform = `translate(${push.x * RADIUS}px, ${push.y * RADIUS}px)`; };
  const read = event => {
    const box = base.getBoundingClientRect();
    let x = (event.clientX - (box.left + box.width / 2)) / RADIUS, y = (event.clientY - (box.top + box.height / 2)) / RADIUS;
    const length = Math.hypot(x, y);
    if (length > 1) { x /= length; y /= length; }
    push = { x, y }; setKnob();
  };
  const step = time => {
    frame = 0;
    if (pointer === null) return;
    const dt = Math.min(0.05, last ? (time - last) / 1000 : 0); last = time;
    const forward = walk.heading();                         // unit {x, z} on the floor
    const right = { x: -forward.z, z: forward.x };          // a quarter turn clockwise, seen from above
    const ahead = -push.y, side = push.x;
    if (Math.hypot(ahead, side) > 0.12 && dt > 0) {
      const d = WALK_SPEED * dt;
      walk.advance({ x: (forward.x * ahead + right.x * side) * d, z: (forward.z * ahead + right.z * side) * d });
      onMove();
    }
    frame = requestAnimationFrame(step);
  };
  base.addEventListener('pointerdown', event => {
    event.preventDefault(); event.stopPropagation();
    pointer = event.pointerId; base.setPointerCapture(pointer); base.classList.add('active');
    last = 0; read(event);
    if (!frame) frame = requestAnimationFrame(step);
  });
  base.addEventListener('pointermove', event => { if (event.pointerId === pointer) { event.stopPropagation(); read(event); } });
  const release = event => {
    if (event.pointerId !== pointer) return;
    pointer = null; push = { x: 0, y: 0 }; setKnob(); base.classList.remove('active');
  };
  base.addEventListener('pointerup', release);
  base.addEventListener('pointercancel', release);

  return {
    show() { base.hidden = !window.matchMedia?.('(pointer: coarse)').matches; },
    hide() { base.hidden = true; },
  };
}
