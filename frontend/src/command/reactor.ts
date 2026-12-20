/**
 * The arc reactor: JARVIS's face on the command screen.
 *
 * A vanilla port of the old dashboard's `Reactor.jsx` drawing, built with
 * createElementNS (never innerHTML). It implements the same two controls the
 * orb had — setState and setAnalyser — so main.ts swaps one for the other:
 *
 *   idle       slow rings, dim core
 *   listening  steady rings, the core breathes
 *   thinking   the scanner races and the rings speed up
 *   speaking   the core and halo swell with the actual audio level
 *   compacting like thinking, amber
 */

export type ReactorState = "idle" | "listening" | "thinking" | "speaking" | "compacting";

export interface Reactor {
  setState(s: ReactorState): void;
  setAnalyser(a: AnalyserNode | null): void;
  setReadout(n: number | null, label?: string): void;
  pulse(): void;
  root: HTMLElement;
}

const SVG = "http://www.w3.org/2000/svg";
const CYAN = "#79edff";
const AMBER = "#e8b45a";

type Attrs = Record<string, string | number>;

function el(tag: string, attrs: Attrs = {}, children: Element[] = []): SVGElement {
  const node = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, String(v));
  for (const c of children) node.appendChild(c);
  return node;
}

function text(x: number, y: number, s: string, attrs: Attrs = {}): SVGElement {
  const t = el("text", { x, y, ...attrs });
  t.textContent = s;
  return t;
}

const polar = (r: number, deg: number): [number, number] => {
  const a = ((deg - 90) * Math.PI) / 180;
  return [320 + r * Math.cos(a), 320 + r * Math.sin(a)];
};
const arc = (r: number, start: number, end: number) => {
  const [x, y] = polar(r, start);
  const [x2, y2] = polar(r, end);
  return `M ${x} ${y} A ${r} ${r} 0 ${end - start > 180 ? 1 : 0} 1 ${x2} ${y2}`;
};
const segment = (outer: number, inner: number, start: number, end: number) => {
  const a = polar(outer, start), b = polar(outer, end);
  const c = polar(inner, end), d = polar(inner, start);
  return `M ${a.join(" ")} A ${outer} ${outer} 0 0 1 ${b.join(" ")} L ${c.join(" ")} A ${inner} ${inner} 0 0 0 ${d.join(" ")} Z`;
};

let uid = 0;

function drawing(id: string): { svg: SVGElement; receipt: SVGElement } {
  const defs = el("defs", {}, [
    el("radialGradient", { id: `${id}-halo` }, [
      el("stop", { "stop-color": "#87f5ff", "stop-opacity": ".28" }),
      el("stop", { offset: ".35", "stop-color": "#36cffa", "stop-opacity": ".09" }),
      el("stop", { offset: "1", "stop-color": "#36cffa", "stop-opacity": "0" }),
    ]),
    el("radialGradient", { id: `${id}-glass` }, [
      el("stop", { "stop-color": "#1c718d", "stop-opacity": ".22" }),
      el("stop", { offset: "1", "stop-color": "#020c1c", "stop-opacity": ".9" }),
    ]),
    el("linearGradient", { id: `${id}-metal`, x1: 180, y1: 120, x2: 460, y2: 510, gradientUnits: "userSpaceOnUse" }, [
      el("stop", { "stop-color": "#defdff" }),
      el("stop", { offset: ".42", "stop-color": "#459ab8" }),
      el("stop", { offset: ".7", "stop-color": "#174563" }),
      el("stop", { offset: "1", "stop-color": "#9becff" }),
    ]),
    el("linearGradient", { id: `${id}-energy`, x1: 260, y1: 260, x2: 362, y2: 355, gradientUnits: "userSpaceOnUse" }, [
      el("stop", { "stop-color": "white" }),
      el("stop", { offset: ".55", "stop-color": "#bcfaff" }),
      el("stop", { offset: "1", "stop-color": "#43d5ff" }),
    ]),
    el("filter", { id: `${id}-bloom`, x: "-80%", y: "-80%", width: "260%", height: "260%" }, [
      el("feGaussianBlur", { stdDeviation: 5 }),
    ]),
    el("filter", { id: `${id}-soft`, x: "-60%", y: "-60%", width: "220%", height: "220%" }, [
      el("feGaussianBlur", { stdDeviation: 1.8 }),
    ]),
  ]);

  const ticks: Element[] = [];
  for (let i = 0; i < 120; i++) {
    const major = i % 10 === 0, mid = i % 5 === 0;
    const a = polar(major ? 256 : mid ? 260 : 264, i * 3), b = polar(270, i * 3);
    ticks.push(el("path", {
      d: `M${a.join(" ")}L${b.join(" ")}`, "stroke-width": major ? 2 : 1,
      opacity: major ? 0.7 : mid ? 0.35 : 0.17,
    }));
  }

  const outer = [0, 120, 240].map((deg) => el("g", {}, [
    el("path", { d: arc(244, deg + 7, deg + 76), stroke: CYAN, "stroke-width": 2, opacity: 0.6 }),
    el("path", { d: arc(239, deg + 7, deg + 48), stroke: CYAN, "stroke-width": 0.7, opacity: 0.35 }),
    el("path", { d: arc(244, deg + 79, deg + 84), stroke: AMBER, "stroke-width": 3, class: "rx-amber" }),
  ]));

  const sectors: Element[] = [];
  for (let i = 0; i < 12; i++) {
    sectors.push(el("g", {}, [
      el("path", {
        d: segment(215, 192, i * 30 + 2, i * 30 + 27), fill: `url(#${id}-metal)`,
        "fill-opacity": i % 3 === 0 ? 0.2 : 0.08, stroke: CYAN, "stroke-opacity": 0.3, "stroke-width": 0.8,
      }),
      el("path", { d: arc(207, i * 30 + 5, i * 30 + 24), stroke: CYAN, "stroke-width": 2, opacity: i % 3 === 0 ? 0.8 : 0.3 }),
    ]));
  }

  const turbine = [0, 120, 240].map((deg) => el("g", {}, [
    el("path", { d: segment(147, 135, deg + 12, deg + 103), fill: `url(#${id}-metal)`, "fill-opacity": 0.55 }),
    el("path", { d: arc(129, deg + 14, deg + 101), stroke: CYAN, "stroke-width": 3, opacity: 0.75 }),
    el("path", { d: arc(123, deg + 25, deg + 92), stroke: CYAN, "stroke-width": 1, opacity: 0.3 }),
  ]));

  const receipt = el("circle", { cx: 320, cy: 320, r: 180, stroke: CYAN, opacity: 0, class: "rx-receipt" });

  const svg = el("svg", { class: "rx-drawing", viewBox: "0 0 640 640", fill: "none", "aria-hidden": "true" }, [
    defs,
    el("circle", { cx: 320, cy: 320, r: 275, fill: `url(#${id}-halo)`, class: "rx-halo" }),
    el("g", { stroke: CYAN, "stroke-opacity": 0.12, "stroke-width": 0.7 }, [
      el("path", { d: "M320 24v110M320 506v110M24 320h110M506 320h110" }),
      el("circle", { cx: 320, cy: 320, r: 280, "stroke-dasharray": "1 9" }),
      el("circle", { cx: 320, cy: 320, r: 252 }),
      el("path", { d: "M91 120v-29h29M520 91h29v29M549 520v29h-29M120 549H91v-29", "stroke-width": 2 }),
    ]),
    el("g", { stroke: CYAN }, ticks),
    el("g", { class: "rx-rotate rx-outer" }, outer),
    el("circle", { cx: 320, cy: 320, r: 225, stroke: CYAN, "stroke-opacity": 0.18, "stroke-width": 0.8 }),
    el("g", { class: "rx-rotate rx-segments" }, sectors),
    el("g", { class: "rx-rotate rx-scanner" }, [
      el("path", { d: arc(183, 0, 88), stroke: CYAN, "stroke-width": 2, opacity: 0.2 }),
      el("path", { d: arc(183, 66, 88), stroke: CYAN, "stroke-width": 3, opacity: 0.7 }),
      el("circle", { cx: 503, cy: 320, r: 3, fill: "#e6fdff" }),
    ]),
    el("circle", { cx: 320, cy: 320, r: 172, stroke: CYAN, "stroke-width": 1, "stroke-opacity": 0.4 }),
    el("circle", { cx: 320, cy: 320, r: 167, stroke: CYAN, "stroke-width": 0.7, "stroke-opacity": 0.15, "stroke-dasharray": "1 5" }),
    el("circle", { cx: 320, cy: 320, r: 150, fill: `url(#${id}-glass)`, stroke: CYAN, "stroke-opacity": 0.18 }),
    el("g", { class: "rx-rotate rx-turbine" }, turbine),
    el("circle", { cx: 320, cy: 320, r: 110, stroke: CYAN, "stroke-opacity": 0.25, "stroke-width": 1 }),
    el("circle", { cx: 320, cy: 320, r: 103, stroke: CYAN, "stroke-opacity": 0.55, "stroke-width": 0.8 }),
    el("g", { class: "rx-energy" }, [
      el("path", { d: "M320 243L392 365H248Z", stroke: "#61eaff", "stroke-width": 15, "stroke-linejoin": "round", filter: `url(#${id}-bloom)`, opacity: 0.7, class: "rx-bloom" }),
      el("path", { d: "M320 243L392 365H248Z", stroke: `url(#${id}-energy)`, "stroke-width": 4, "stroke-linejoin": "round", fill: "#63eaff", "fill-opacity": 0.04 }),
      el("path", { d: "M320 261L376 355H264Z", stroke: CYAN, "stroke-width": 1, "stroke-opacity": 0.5 }),
      el("path", { d: "M320 291L345 334H295Z", fill: `url(#${id}-energy)`, filter: `url(#${id}-soft)` }),
      el("path", { d: "M320 291L345 334H295Z", fill: `url(#${id}-energy)` }),
      el("path", { d: "M320 220v13M235 373l-12 7M405 373l12 7", stroke: CYAN, "stroke-width": 2 }),
    ]),
    el("g", { stroke: CYAN, "stroke-width": 0.8, "stroke-opacity": 0.35 }, [
      el("path", { d: "M57 194h67l36 34M480 224l36-36h67M77 455h58l32-32M475 429l30 30h67" }),
      el("circle", { cx: 160, cy: 228, r: 3, fill: CYAN }), el("circle", { cx: 480, cy: 224, r: 3, fill: CYAN }),
      el("circle", { cx: 167, cy: 423, r: 3, fill: CYAN }), el("circle", { cx: 475, cy: 429, r: 3, fill: CYAN }),
    ]),
    el("g", { fill: "#8cbbd0", "font-family": "'Geist Mono', monospace", "font-size": 9, "letter-spacing": 2 }, [
      text(57, 184, "FARO"), text(583, 178, "SACRED", { "text-anchor": "end" }),
      text(77, 474, "BRAND"), text(573, 478, "TASKS", { "text-anchor": "end" }),
    ]),
    el("g", { fill: "#759aae", "font-family": "'Geist Mono', monospace", "font-size": 8, "letter-spacing": 1.6 }, [
      text(320, 31, "N", { "text-anchor": "middle" }), text(610, 323, "E"),
      text(320, 617, "S", { "text-anchor": "middle" }), text(20, 323, "W"),
    ]),
    receipt,
  ]);
  return { svg, receipt };
}

export function createReactor(host: HTMLElement): Reactor {
  const id = `rx${++uid}`;
  const root = document.createElement("section");
  root.className = "rx rx--idle";
  root.setAttribute("aria-label", "JARVIS");

  const heading = document.createElement("div");
  heading.className = "rx-heading";
  const diamond = document.createElement("span");
  diamond.className = "rx-diamond";
  const label = document.createElement("span");
  label.textContent = "PERSONAL INTELLIGENCE";
  const rule = document.createElement("span");
  rule.className = "rx-rule";
  const state = document.createElement("span");
  state.className = "rx-state";
  state.textContent = "STANDBY";
  heading.append(diamond, label, rule, state);

  const scene = document.createElement("div");
  scene.className = "rx-scene";
  const ambient = document.createElement("div");
  ambient.className = "rx-ambient";
  const { svg, receipt } = drawing(id);
  const identity = document.createElement("div");
  identity.className = "rx-identity";
  const name = document.createElement("span");
  name.textContent = "J.A.R.V.I.S.";
  const sub = document.createElement("small");
  sub.textContent = "YOUR PERSONAL COMMAND CENTRE";
  identity.append(name, sub);
  scene.append(ambient, svg, identity);

  const footer = document.createElement("div");
  footer.className = "rx-footer";
  const readout = document.createElement("div");
  readout.className = "rx-readout";
  const bar = document.createElement("span");
  bar.className = "rx-readout-bar";
  const num = document.createElement("strong");
  num.textContent = "—";
  const numLabel = document.createElement("span");
  numLabel.textContent = "TASKS CLOSED TODAY";
  readout.append(bar, num, numLabel);
  footer.append(readout);

  root.append(heading, scene, footer);
  host.appendChild(root);

  const STATE_WORDS: Record<ReactorState, string> = {
    idle: "STANDBY", listening: "LISTENING", thinking: "THINKING",
    speaking: "SPEAKING", compacting: "REORGANISING",
  };

  let current: ReactorState = "idle";
  let analyser: AnalyserNode | null = null;
  let buf: Uint8Array<ArrayBuffer> | null = null;
  let level = 0;

  function frame() {
    let target = 0;
    if (analyser && buf && current === "speaking") {
      analyser.getByteFrequencyData(buf);
      let sum = 0;
      for (let i = 0; i < buf.length; i++) sum += buf[i];
      target = Math.min(1, (sum / buf.length / 255) * 2.6);
    }
    // Fast attack, slow release: it swells on a syllable and settles after.
    level += (target - level) * (target > level ? 0.45 : 0.08);
    if (level < 0.002) level = 0;
    root.style.setProperty("--level", level.toFixed(3));
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);

  return {
    root,
    setState(s: ReactorState) {
      if (s === current) return;
      root.classList.remove(`rx--${current}`);
      current = s;
      root.classList.add(`rx--${s}`);
      state.textContent = STATE_WORDS[s] ?? s.toUpperCase();
    },
    setAnalyser(a: AnalyserNode | null) {
      analyser = a;
      buf = a ? new Uint8Array(new ArrayBuffer(a.frequencyBinCount)) : null;
    },
    setReadout(n: number | null, text?: string) {
      num.textContent = n === null ? "—" : String(n);
      if (text) numLabel.textContent = text;
    },
    pulse() {
      receipt.classList.remove("rx-receipt--go");
      void (receipt as unknown as HTMLElement).getBoundingClientRect();
      receipt.classList.add("rx-receipt--go");
    },
  };
}
