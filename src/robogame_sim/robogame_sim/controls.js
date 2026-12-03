// The RoboGame Gamemaster's controls, the same on every tab: a slider with
// its number beside it. Drag the slider, or tap the number to type the
// value exactly (Enter keeps it, Escape goes back). A page loads it as
// it loads dialogs.js, then makes one with slider({...}).
// The Scoring tab uses it first; other tabs move to it as they are reworked.
"use strict";

// The tabs' own colours: --panel, --ink, --muted, --line, --accent.
document.head.append(Object.assign(document.createElement("style"), {
  textContent: `
  .ctl { display: grid; grid-template-columns: minmax(0, 1fr) auto;
         gap: 0 8px; align-items: center; margin: 6px 0; }
  .ctl-label { font-size: 12px; color: var(--muted); grid-column: 1 / -1; }
  .ctl input[type="range"] { width: 100%; margin: 0; accent-color: var(--accent);
                             height: 22px; cursor: pointer; }
  .ctl-num { min-width: 64px; text-align: right; padding: 2px 6px;
             font: 600 13px/1.4 ui-monospace, Menlo, monospace;
             font-variant-numeric: tabular-nums; cursor: text;
             border: 1px dashed transparent; border-radius: 5px;
             background: none; color: var(--ink); }
  .ctl-num:hover, .ctl-num:focus-visible { border-color: var(--line); }
  .ctl input.ctl-type { width: 74px; text-align: right; padding: 2px 6px;
                        font: 600 13px ui-monospace, Menlo, monospace; }
  .ctl.compact { grid-template-columns: minmax(0, 1fr) auto; margin: 2px 0; }
  .ctl.compact .ctl-label { display: none; }`,
}));

// Rounds value to the slider's step, without float dust (0.1 + 0.2).
function ctlRound(value, step) {
  if (!step || step === "any") return value;
  const places = (String(step).split(".")[1] || "").length;
  return Number((Math.round(value / step) * step).toFixed(places));
}

// A slider. Options:
//   label, title: its name above it, and a tooltip;
//   min, max, step: the slider's range;
//   typeMin, typeMax: what may be typed (the slider's range if not given);
//   value: where it starts;
//   unit: shown after the number ("cm", "°", "×"...);
//   format(v) and parse(text): for numbers not shown plainly (a clock);
//   onInput(v): while it is dragged (call it as often as you like);
//   onChange(v): once it is let go, or a typed value is kept;
//   compact: no label line.
// Gives the element, with .set(v) to move it from outside (skipped while
// it is held or typed in), .value and .busy().
function slider(options) {
  const o = Object.assign({ min: 0, max: 100, step: 1, unit: "" }, options);
  const typeMin = o.typeMin ?? o.min, typeMax = o.typeMax ?? o.max;
  const show = o.format || ((v) => `${v}${o.unit}`);
  const parse = o.parse || ((text) => Number(String(text).replace(o.unit, "").trim()));
  const box = document.createElement("div");
  box.className = "ctl" + (o.compact ? " compact" : "");
  if (o.title) box.title = o.title;
  const label = document.createElement("span");
  label.className = "ctl-label";
  label.textContent = o.label || "";
  const range = document.createElement("input");
  range.type = "range";
  range.min = o.min; range.max = o.max; range.step = o.step;
  range.setAttribute("aria-label", o.label || "value");
  const num = document.createElement("button");
  num.type = "button";
  num.className = "ctl-num";
  num.title = "Tap to type it";
  box.append(label, range, num);
  let value = o.value ?? o.min;
  let held = false, typing = null;

  function paint() {
    range.value = Math.min(o.max, Math.max(o.min, value));
    num.textContent = show(value);
    num.setAttribute("aria-label", `${o.label || "value"}: ${show(value)}, tap to type`);
  }
  range.addEventListener("pointerdown", () => { held = true; });
  range.addEventListener("input", () => {
    value = Number(range.value);
    num.textContent = show(value);
    if (o.onInput) o.onInput(value);
  });
  range.addEventListener("change", () => {
    held = false;
    value = Number(range.value);
    paint();
    if (o.onChange) o.onChange(value);
  });
  range.addEventListener("pointerup", () => { held = false; });
  range.addEventListener("blur", () => { held = false; });

  num.addEventListener("click", () => {
    typing = document.createElement("input");
    typing.className = "ctl-type";
    typing.value = show(value).replace(o.unit, "");
    typing.setAttribute("aria-label", `${o.label || "value"}, type it`);
    num.replaceWith(typing);
    typing.focus();
    typing.select();
    let done = false;
    const finish = (keep) => {
      if (done) return;
      done = true;
      const text = typing.value;
      typing.replaceWith(num);
      typing = null;
      if (keep) {
        const next = parse(text);
        if (Number.isFinite(next)) {
          value = Math.min(typeMax, Math.max(typeMin, next));
          paint();
          if (o.onChange) o.onChange(value);
          return;
        }
      }
      paint();
    };
    typing.addEventListener("keydown", (event) => {
      if (event.key === "Enter") { event.preventDefault(); finish(true); }
      if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); finish(false); }
    });
    typing.addEventListener("blur", () => finish(true));
  });

  box.busy = () => held || typing !== null;
  box.set = (next) => {
    if (box.busy() || next === null || next === undefined) return;
    value = next;
    paint();
  };
  Object.defineProperty(box, "value", { get: () => value });
  paint();
  return box;
}

// Calls fn at most once every ms while it is called, and once more at
// the end, with the last arguments: for sending a slider while it moves.
function throttle(fn, ms = 250) {
  let last = 0, timer = null, args = null;
  return (...given) => {
    args = given;
    const wait = last + ms - Date.now();
    if (wait <= 0) {
      last = Date.now();
      fn(...args);
    } else if (!timer) {
      timer = setTimeout(() => { timer = null; last = Date.now(); fn(...args); }, wait);
    }
  };
}
