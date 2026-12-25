// A time of day as two drums (「点选不太行 滑动那种」「拖动时间的动效没做好」). The drum follows the pointer
// 1:1, keeps its speed when let go and settles on a value with a spring; it turns round and round (23 → 00).
// Each value is drawn twice: grey on the drum, and in the brand colour inside the band, so it changes colour as it passes.
import { h } from "./dom.js";
import { calm } from "./motion.js";

const ROW = 40, TURN = .38, RADIUS = ROW / TURN;   // px between two values, radians between them, px of the drum
const STIFF = 15, GLIDE = .2;                      // spring (1/s); seconds of the let-go speed that count as distance
const two = (n) => String(n).padStart(2, "0"), mod = (n, m) => ((n % m) + m) % m;
const HOURS = Array.from({ length: 24 }, (_, i) => two(i)), FIVES = Array.from({ length: 12 }, (_, i) => two(i * 5));

/** One frame of the critically damped spring: [position, speed] after dt seconds. It never swings past the goal by itself. */
export function springStep(pos, speed, goal, dt) {
  const x = pos - goal, c = speed + STIFF * x, e = Math.exp(-STIFF * dt);
  return [goal + (x + c * dt) * e, (speed - STIFF * c * dt) * e];
}

function column(label, unit, values, value, key) {
  const n = values.length, frame = globalThis.requestAnimationFrame;
  let pos = Math.max(0, values.indexOf(value)), goal = pos, speed = 0, last = 0, moving = 0, turned = 0;
  const layer = () => values.map((v) => h("span", { class: "wheel-value" }, v));
  const drum = layer(), band = layer();
  const draw = () => {
    for (let i = 0; i < n; i += 1) {
      const off = mod(i - pos + n / 2, n) - n / 2, a = off * TURN, near = Math.abs(a) < 1.4;
      for (const el of [drum[i], band[i]]) {
        el.style.visibility = near ? "" : "hidden";
        if (near) el.style.transform = `translateY(${(RADIUS * Math.sin(a)).toFixed(2)}px) scaleY(${Math.cos(a).toFixed(3)})`;
      }
    }
    const now = Number(values[mod(Math.round(goal), n)]);
    list.setAttribute("aria-valuenow", String(now));
    list.setAttribute("aria-valuetext", `${now} ${unit}`);
  };
  const tick = (t) => {
    [pos, speed] = springStep(pos, speed, goal, Math.min(.05, Math.max(0, t - last) / 1000));
    last = t;
    const there = Math.abs(goal - pos) < .003 && Math.abs(speed) < .05;
    if (there) { pos = goal = mod(goal, n); speed = 0; }
    draw();
    moving = there || !list.isConnected ? 0 : frame(tick);
  };
  const to = (i) => {
    goal = i;
    if (!frame || calm()) { pos = goal = mod(goal, n); speed = 0; draw(); return; }
    if (!moving) { last = performance.now(); moving = frame(tick); }
  };
  const hold = () => { if (moving) globalThis.cancelAnimationFrame(moving); const was = Boolean(moving); moving = 0; speed = 0; return was; };
  const onKey = (event) => {
    const step = { ArrowUp: -1, ArrowDown: 1, PageUp: -4, PageDown: 4 }[event.key];
    if (step) { event.preventDefault(); to(goal + step); }
  };
  const onWheel = (event) => {
    event.preventDefault();   // one notch of the mouse is one value, a touchpad moves by distance
    if (event.deltaMode || Math.abs(event.deltaY) >= 50) { turned = 0; to(goal + Math.sign(event.deltaY)); return; }
    turned += event.deltaY / ROW;
    const step = Math.trunc(turned * 1.5);
    if (step) { turned = 0; to(goal + step); }
  };
  const onDown = (event) => {
    if (event.button) return;
    const caught = hold(), from = pos, y0 = event.clientY, id = event.pointerId;
    let trail = [[event.timeStamp, y0]], dragged = false;
    const move = (ev) => {
      if (ev.pointerId !== id) return;
      if (!dragged && Math.abs(ev.clientY - y0) < 3) return;
      if (!dragged) { dragged = true; list.classList.add("is-dragging"); }
      trail = [...trail.filter(([t]) => ev.timeStamp - t < 90), [ev.timeStamp, ev.clientY]];
      pos = from + (y0 - ev.clientY) / ROW;
      goal = Math.round(pos);
      draw();
    };
    const up = (ev) => {
      if (ev.pointerId !== id) return;
      for (const [name, fn] of MOVES) list.removeEventListener(name, fn);
      list.classList.remove("is-dragging");
      if (dragged) {
        const [t, y] = trail[0], still = ev.timeStamp - trail.at(-1)[0] > 80, time = trail.at(-1)[0] - t;
        speed = still || time < 8 ? 0 : Math.max(-40, Math.min(40, (y - trail.at(-1)[1]) / ROW / (time / 1000)));
        to(Math.round(pos + speed * GLIDE));
        return;
      }
      const box = list.getBoundingClientRect(), dy = (ev.clientY - box.top) * (list.offsetHeight / box.height) - list.offsetHeight / 2;
      to(Math.round(pos) + (caught || ev.type !== "pointerup" ? 0 : Math.round(Math.asin(Math.max(-1, Math.min(1, dy / RADIUS))) / TURN)));
    };
    const MOVES = [["pointermove", move], ["pointerup", up], ["pointercancel", up]];
    for (const [name, fn] of MOVES) list.addEventListener(name, fn);
    list.setPointerCapture?.(id);
  };
  const list = h("div", { class: "time-wheel num", role: "spinbutton", tabindex: 0, "aria-label": label, "aria-valuemin": Number(values[0]), "aria-valuemax": Number(values.at(-1)),
    dataset: { focusKey: key }, onkeydown: onKey, onwheel: onWheel, onpointerdown: onDown },
  h("div", { class: "wheel-drum", "aria-hidden": "true" }, drum), h("div", { class: "wheel-band", "aria-hidden": "true" }, band));
  draw();
  return { list, value: () => values[mod(Math.round(goal), n)] };
}

/** { view, start(), value() }: start() puts the keyboard on the hours. Minutes go in fives; another saved minute stays offered. */
export function timeWheel(time, key) {
  const [hour, minute] = time.split(":");
  const hours = column("时", "时", HOURS, hour, `${key}-hour`), minutes = column("分", "分", [...new Set([...FIVES, minute])].sort(), minute, `${key}-minute`);
  return { view: h("div", { class: "time-wheels" }, hours.list, h("span", { class: "time-colon", "aria-hidden": "true" }, ":"), minutes.list),
    // a microtask later: dialog-frame.js first moves the content of a new dialog, which drops the focus
    start: () => queueMicrotask(() => hours.list.focus?.({ preventScroll: true })), value: () => `${hours.value()}:${minutes.value()}` };
}
