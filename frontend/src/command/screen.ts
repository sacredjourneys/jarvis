/**
 * The command screen: the business board laid out around the reactor.
 *
 * Reads GET /api/business, redraws whenever the server says the board
 * changed (a {"type":"business"} frame on /ws/voice), and every minute for
 * the clock-driven bits. Built with createElement/textContent only.
 *
 * Two switches, both remembered across reloads:
 *   privacy  — names and money masked, so the screen can be filmed anywhere
 *   film     — the lower sections hidden, the reactor and headline numbers only
 */
import { createReactor, type Reactor } from "./reactor";

type Dict = Record<string, any>;

const BIZ: { id: string; name: string; short: string }[] = [
  { id: "all", name: "All", short: "ALL" },
  { id: "faro", name: "Faro Studio", short: "FARO" },
  { id: "sacred", name: "Sacred Journeys", short: "SACRED" },
  { id: "brand", name: "Personal brand", short: "BRAND" },
];

const PRIVACY_KEY = "jarvis.privacy";
const FILM_KEY = "jarvis.film";
const BIZ_KEY = "jarvis.business";

function load(key: string, fallback: string): string {
  try { return localStorage.getItem(key) ?? fallback; } catch { return fallback; }
}
function save(key: string, value: string) {
  try { localStorage.setItem(key, value); } catch { /* private mode */ }
}

function h<K extends keyof HTMLElementTagNameMap>(
  tag: K, cls = "", text?: string | number, children: Node[] = [],
): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = String(text);
  for (const c of children) node.appendChild(c);
  return node;
}

export interface CommandScreen {
  reactor: Reactor;
  refresh(): void;
  controlsSlot: HTMLElement;
}

export function createCommandScreen(root: HTMLElement): CommandScreen {
  let privacy = load(PRIVACY_KEY, "0") === "1";
  let film = load(FILM_KEY, "0") === "1";
  let biz = load(BIZ_KEY, "all");
  if (!BIZ.some((b) => b.id === biz)) biz = "all";
  let snap: Dict | null = null;

  root.textContent = "";
  root.className = "cc";
  document.body.classList.toggle("cc-private", privacy);
  document.body.classList.toggle("cc-film", film);

  // ---- grain ------------------------------------------------------------
  const SVG = "http://www.w3.org/2000/svg";
  const grain = document.createElementNS(SVG, "svg");
  grain.setAttribute("class", "cc-grain");
  grain.setAttribute("aria-hidden", "true");
  const filter = document.createElementNS(SVG, "filter");
  filter.setAttribute("id", "cc-grain-f");
  const turb = document.createElementNS(SVG, "feTurbulence");
  turb.setAttribute("type", "fractalNoise");
  turb.setAttribute("baseFrequency", "0.9");
  turb.setAttribute("numOctaves", "2");
  turb.setAttribute("stitchTiles", "stitch");
  filter.appendChild(turb);
  const rect = document.createElementNS(SVG, "rect");
  rect.setAttribute("width", "100%");
  rect.setAttribute("height", "100%");
  rect.setAttribute("filter", "url(#cc-grain-f)");
  grain.append(filter, rect);
  root.appendChild(grain);

  // ---- header -----------------------------------------------------------
  const header = h("header", "cc-header");
  const brand = h("div", "cc-brand", undefined, [h("span", "cc-dot"), h("span", "", "JARVIS · COMMAND")]);
  const clock = h("div", "cc-clock");
  const objective = h("div", "cc-objective");
  const switcher = h("nav", "cc-switch");
  const toggles = h("div", "cc-toggles");
  const btnPrivacy = h("button", "cc-toggle", "PRIVACY");
  const btnFilm = h("button", "cc-toggle", "FILM");
  btnPrivacy.title = "Hide names and money (for filming)";
  btnFilm.title = "Reactor and headline numbers only";
  const controlsSlot = h("div", "cc-controls-slot");
  toggles.append(btnPrivacy, btnFilm, controlsSlot);
  header.append(brand, clock, objective, switcher, toggles);
  root.appendChild(header);

  for (const b of BIZ) {
    const btn = h("button", "cc-switch-btn", b.short);
    btn.dataset.biz = b.id;
    btn.addEventListener("click", () => { biz = b.id; save(BIZ_KEY, biz); render(); });
    switcher.appendChild(btn);
  }
  btnPrivacy.addEventListener("click", () => {
    privacy = !privacy; save(PRIVACY_KEY, privacy ? "1" : "0");
    document.body.classList.toggle("cc-private", privacy); render();
  });
  btnFilm.addEventListener("click", () => {
    film = !film; save(FILM_KEY, film ? "1" : "0");
    document.body.classList.toggle("cc-film", film); render();
  });

  // ---- command row ------------------------------------------------------
  const grid = h("main", "cc-grid");
  const left = h("section", "cc-col cc-stats");
  const centre = h("section", "cc-col cc-centre");
  const right = h("section", "cc-col cc-right");
  grid.append(left, centre, right);
  root.appendChild(grid);
  const reactor = createReactor(centre);

  // ---- lower ------------------------------------------------------------
  const lower = h("section", "cc-lower");
  root.appendChild(lower);

  // ---- helpers ----------------------------------------------------------
  const money = (n: number) => privacy ? "$•••" : `$${Math.round(n).toLocaleString("en-US")}`;
  const nameOf = (s: string) => privacy ? mask(s) : s;
  function mask(s: string) {
    return String(s).split(" ").map((w) => w ? w[0] + "•".repeat(Math.min(5, Math.max(2, w.length - 1))) : w).join(" ");
  }
  const bizName = (id: string) => BIZ.find((b) => b.id === id)?.short ?? id.toUpperCase();
  const mine = (x: Dict) => biz === "all" || x.business === biz;
  const today = () => new Date().toLocaleDateString("en-CA");

  function panel(title: string, extra?: string): { box: HTMLElement; body: HTMLElement } {
    const head = h("div", "cc-panel-head", undefined, [h("span", "cc-diamond"), h("span", "", title), h("span", "cc-rule")]);
    if (extra) head.appendChild(h("span", "cc-panel-extra", extra));
    const body = h("div", "cc-panel-body");
    return { box: h("div", "cc-panel", undefined, [head, body]), body };
  }

  function stat(label: string, value: string, sub = "", tone = "") {
    return h("div", `cc-stat ${tone}`, undefined, [
      h("span", "cc-stat-label", label), h("strong", "cc-stat-value", value), h("span", "cc-stat-sub", sub),
    ]);
  }

  async function change(body: Dict) {
    try {
      const r = await fetch("/api/business", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      });
      if (r.ok) reactor.pulse();
    } catch { /* the next refresh shows the truth */ }
    refresh();
  }

  // ---- render -----------------------------------------------------------
  function render() {
    for (const btn of Array.from(switcher.children) as HTMLElement[]) {
      btn.classList.toggle("on", btn.dataset.biz === biz);
    }
    btnPrivacy.classList.toggle("on", privacy);
    btnFilm.classList.toggle("on", film);
    if (!snap) return;
    const board = snap.board as Dict, sync = (snap.sync || {}) as Dict, stats = snap.stats as Dict;
    const per = stats.per[biz] as Dict;
    const faro = (sync.faro || {}) as Dict, brandSync = (sync.brand || {}) as Dict;
    const goals = (stats.goals as Dict[]).filter(mine);

    // header objective: the first goal in view, else the overdue count
    objective.textContent = "";
    const g0 = goals[0];
    objective.append(h("span", "cc-obj-label", "OBJECTIVE"),
      h("span", "cc-obj-text", g0 ? `${g0.title} · ${g0.current}/${g0.target}` : "Tell me a goal and I'll track it"));
    const owedDue = (faro.owed || []).filter((o: Dict) => o.due <= today()).length;
    const needs = per.overdue + (biz === "all" || biz === "faro" ? owedDue : 0);
    if (needs) objective.append(h("span", "cc-needs", `${needs} NEED YOU`));

    // left: headline numbers
    left.textContent = "";
    left.append(
      stat("REVENUE · MONTH", money(per.revenue_month), "USD, pesos converted"),
      stat("OWED TO YOU", money(per.owed), "", per.owed ? "amber" : ""),
      stat("ACTIVE CLIENTS", String(per.active_clients), `${per.open_tasks} open tasks`),
    );
    if (biz === "brand" || biz === "all") {
      if (brandSync.available) left.append(stat("POSTS · 7 DAYS", String(brandSync.posted_7d), `${brandSync.scheduled} scheduled · ${brandSync.dms_waiting} DMs waiting`));
    }
    if ((biz === "faro" || biz === "all") && faro.available) {
      const d = (faro.outreach_daily || {})[today()] || { sent: 0, replies: 0 };
      left.append(stat("OUTREACH · TODAY", String(d.sent), `${d.replies} replies`));
    }
    reactor.setReadout(per.done_today, "TASKS CLOSED TODAY");

    // right: goals + pipeline
    right.textContent = "";
    const gp = panel("GOALS", `${goals.length}`);
    if (!goals.length) gp.body.append(h("p", "cc-empty", "No goals yet. Say: “Jarvis, new goal for Sacred Journeys…”"));
    for (const g of goals.slice(0, 5)) {
      const pct = Math.round((g.progress || 0) * 100);
      const bar = h("div", "cc-bar"); const fill = h("span", "cc-bar-fill"); fill.style.width = `${pct}%`; bar.append(fill);
      gp.body.append(h("div", "cc-goal", undefined, [
        h("div", "cc-goal-top", undefined, [h("span", "cc-tag", bizName(g.business)), h("span", "cc-goal-title", g.title)]),
        bar,
        h("div", "cc-goal-num", `${g.current} / ${g.target}${g.unit ? " " + g.unit : ""}${g.due ? " · due " + g.due : ""}`),
      ]));
    }
    right.append(gp.box);
    if ((biz === "faro" || biz === "all") && faro.available) {
      const pp = panel("FARO PIPELINE", `${faro.leads_total} leads`);
      const p = faro.pipeline || {};
      const stages: [string, number][] = [["NEW", p.new], ["CONTACTED", p.contacted], ["REPLIED", p.replied], ["WON", p.won]];
      const max = Math.max(1, ...stages.map((s) => s[1] || 0));
      for (const [label, n] of stages) {
        const bar = h("div", "cc-funnel-bar"); bar.style.width = `${Math.max(4, ((n || 0) / max) * 100)}%`;
        pp.body.append(h("div", "cc-funnel", undefined, [h("span", "cc-funnel-label", label), bar, h("span", "cc-funnel-n", n || 0)]));
      }
      right.append(pp.box);
    }

    // lower sections
    lower.textContent = "";
    if (film) return;

    // task lanes
    const tasks = (board.tasks as Dict[]).filter(mine);
    const lanes = h("div", "cc-lanes");
    for (const [status, title] of [["todo", "TO DO"], ["doing", "IN PROGRESS"], ["done", "DONE"]] as const) {
      let items = tasks.filter((t) => t.status === status);
      if (status === "done") items = items.sort((a, b) => String(b.done_at).localeCompare(String(a.done_at))).slice(0, 6);
      const lp = panel(title, String(items.length));
      for (const t of items) {
        const overdue = t.status !== "done" && t.due && t.due < today();
        const card = h("button", `cc-task ${t.priority === "high" ? "hi" : ""} ${overdue ? "late" : ""}`, undefined, [
          h("span", "cc-task-title", t.title),
          h("span", "cc-task-meta", [bizName(t.business), t.owner === "jarvis" ? "JARVIS" : "YOU", t.due ? `due ${t.due}` : ""].filter(Boolean).join(" · ")),
        ]);
        card.title = status === "done" ? "Click to reopen" : "Click to move forward";
        const next = status === "todo" ? "doing" : status === "doing" ? "done" : "todo";
        card.addEventListener("click", () => change({ action: "update", kind: "task", id: t.id, fields: { status: next } }));
        lp.body.append(card);
      }
      if (!items.length) lp.body.append(h("p", "cc-empty", status === "todo" ? "Clear." : "—"));
      lanes.append(lp.box);
    }
    lower.append(lanes);

    const row = h("div", "cc-row");
    // clients
    const clients = (board.clients as Dict[]).filter(mine).filter((c) => c.stage !== "lost");
    const cp = panel("CLIENTS & PROJECTS", String(clients.length));
    for (const c of clients.slice(0, 8)) {
      cp.body.append(h("div", "cc-client", undefined, [
        h("span", "cc-tag", bizName(c.business)),
        h("span", "cc-client-name", nameOf(c.title)),
        h("span", `cc-stage s-${c.stage}`, String(c.stage).toUpperCase()),
        h("span", "cc-client-next", c.next_step || ""),
        h("span", "cc-client-val", c.value ? (privacy ? "$•••" : `${c.currency === "MXN" ? "MX$" : "$"}${Number(c.value).toLocaleString("en-US")}`) : ""),
      ]));
    }
    if (!clients.length) cp.body.append(h("p", "cc-empty", "No clients on the board yet."));
    row.append(cp.box);

    // promises due (Faro owed.md)
    if ((biz === "faro" || biz === "all") && faro.available) {
      const owed = (faro.owed || []) as Dict[];
      const op = panel("PROMISES DUE", String(owed.length));
      for (const o of owed.slice(0, 8)) {
        op.body.append(h("div", `cc-owed ${o.due < today() ? "late" : o.due === today() ? "today" : ""}`, undefined, [
          h("span", "cc-owed-due", o.due === today() ? "TODAY" : o.due.slice(5)),
          h("span", "cc-owed-who", nameOf(o.who)),
          h("span", "cc-owed-what", o.what),
        ]));
      }
      if (!owed.length) op.body.append(h("p", "cc-empty", "Nothing owed."));
      row.append(op.box);
    }
    lower.append(row);

    const row2 = h("div", "cc-row");
    // outreach chart: 14 days
    if ((biz === "faro" || biz === "all") && faro.available) {
      const ch = panel("OUTREACH · 14 DAYS");
      const daily = faro.outreach_daily || {};
      const days: string[] = [];
      for (let i = 13; i >= 0; i--) {
        const d = new Date(); d.setDate(d.getDate() - i); days.push(d.toLocaleDateString("en-CA"));
      }
      const max = Math.max(1, ...days.map((d) => (daily[d]?.sent || 0)));
      const bars = h("div", "cc-bars");
      for (const d of days) {
        const v = daily[d] || { sent: 0, replies: 0 };
        const col = h("div", "cc-bars-col"); col.title = `${d}: ${v.sent} sent, ${v.replies} replies`;
        const s = h("span", "cc-bars-sent"); s.style.height = `${(v.sent / max) * 100}%`;
        const r = h("span", "cc-bars-rep"); r.style.height = `${(v.replies / max) * 100}%`;
        col.append(s, r, h("small", "", d.slice(8)));
        bars.append(col);
      }
      ch.body.append(bars);
      row2.append(ch.box);
    }
    // recent work in Claude sessions, per business
    const byBiz = (sync.sessions?.by_business || {}) as Record<string, Dict[]>;
    const work = (biz === "all" ? Object.values(byBiz).flat() : (byBiz[biz] || []))
      .sort((a, b) => String(b.last_at).localeCompare(String(a.last_at))).slice(0, 6);
    const bizOf = (w: Dict) => Object.keys(byBiz).find((k) => byBiz[k].includes(w)) || "";
    const wp = panel("RECENT WORK · CLAUDE", String(work.length));
    for (const w of work) {
      const when = new Date(String(w.last_at) + "Z");
      const ago = Math.max(0, (Date.now() - when.getTime()) / 3600000);
      const agoText = ago < 1 ? "just now" : ago < 24 ? `${Math.round(ago)}h ago` : `${Math.round(ago / 24)}d ago`;
      wp.body.append(h("div", "cc-work", undefined, [
        h("div", "cc-work-top", undefined, [
          h("span", "cc-tag", bizName(bizOf(w))), h("span", "cc-work-title", w.title), h("span", "cc-work-ago", agoText),
        ]),
        h("p", "cc-work-recap", w.recap),
      ]));
    }
    if (!work.length) wp.body.append(h("p", "cc-empty", "No Claude sessions for this business in the last 7 days."));
    lower.insertBefore(wp.box, lower.firstChild);

    // activity feed
    const act = (board.activity as Dict[]).filter((a) => biz === "all" || a.business === biz).slice(0, 8);
    const ap = panel("ACTIVITY");
    for (const a of act) {
      ap.body.append(h("div", "cc-act", undefined, [
        h("span", "cc-act-time", String(a.at).slice(5, 16).replace("T", " ")),
        h("span", "cc-act-text", privacy ? a.text.replace(/\$?[\d,.]+/g, "•••") : a.text),
      ]));
    }
    if (!act.length) ap.body.append(h("p", "cc-empty", "Talk to me and the board fills in."));
    const synced = snap.sync?.synced_at ? `synced ${String(snap.sync.synced_at).slice(11, 16)}` : "not synced";
    ap.box.querySelector(".cc-panel-head")?.appendChild(h("span", "cc-panel-extra", synced));
    row2.append(ap.box);
    lower.append(row2);
  }

  // ---- clock ------------------------------------------------------------
  function tick() {
    const now = new Date();
    clock.textContent = now.toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit", hour12: false })
      + "  ·  " + now.toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" }).toUpperCase();
  }
  tick();
  setInterval(tick, 15_000);

  let inflight = false;
  async function refresh() {
    if (inflight) return;
    inflight = true;
    try {
      const r = await fetch("/api/business");
      if (r.ok) { snap = await r.json(); render(); }
    } catch { /* server restarting: keep the last board */ }
    finally { inflight = false; }
  }
  render();
  refresh();
  setInterval(refresh, 60_000);

  return { reactor, refresh, controlsSlot };
}
