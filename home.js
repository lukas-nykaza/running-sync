// The dashboard's home screen in each theme, after the mockups in the theme handoff: the header, the cards
// above the weekly chart, the chart's look, and the recent runs, shoes and recovery panel below it.
// Loaded before the page's own script; renderHome() runs after the weekly section renders, and its helpers
// (html, el, fmtMiles, WEEKS, YEARS, RUNS, SECTIONS, ...) are globals from that script by then.

const LEVEL_MILES = 500;  // Arcade: lifetime miles per level
const FAST_PACE = 390;  // seconds a mile: runs faster than 6:30 /mi are tinted
const themeId = () => document.documentElement.dataset.theme || "paper";

// How each theme draws its column charts. axis: false drops the y-axis when every bar carries its value.
// now: the in-progress bar ("hatch", "dashed" outline, or for blocks, outlined blocks).
const LOOKS = {
  paper: { radius: 6, now: "dashed", avg: true },
  graphite: { radius: 10, now: "dashed", tick: "slash", nowLabel: "Now" },
  trailhead: { radius: 6, avg: true, flag: true },
  "race-day": { radius: 0, flag: true, flagText: "PR" },
  "riso-zine": { radius: 0, now: "dashed", nowStroke: "--bar", offset: true, nowLabel: "Now" },
  arcade: { shape: "blocks", mark: "crown", nowLabel: "NOW" },
  sunrise: { shape: "pill", now: "hatch", hatch: "--highlight", monthColors: true, mark: "star", nowLabel: "now!" },
  headlamp: { radius: 2, now: "lit", flag: true, flagText: "best", nowLabel: "Now" },
};
function chartLook() {
  return { axis: false, avg: false, now: "hatch", flag: false, radius: 10, nowLabel: "This wk", ...LOOKS[themeId()] };
}

// ---------- small builders ----------
const H = (tag, cls, ...kids) => html(tag, cls ? { className: cls } : {}, ...kids.filter(k => k != null && k !== false));
const A = (cls, href, ...kids) => Object.assign(H("a", cls, ...kids), { href });
const num = (value, unit, cls = "num") => H("span", cls, value, unit ? H("small", "", unit) : null);
function svg(viewBox, cls, inner) {
  const node = document.createElementNS(NS, "svg");
  node.setAttribute("viewBox", viewBox);
  node.setAttribute("aria-hidden", "true");
  if (cls) node.setAttribute("class", cls);
  node.innerHTML = inner;
  return node;
}
const addDays = (d, n) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
function isoWeek(d) {
  const t = new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()));
  t.setUTCDate(t.getUTCDate() + 4 - (t.getUTCDay() || 7));
  return Math.ceil(((t - Date.UTC(t.getUTCFullYear(), 0, 1)) / DAY + 1) / 7);
}
const clockOf = r => { const [h, m] = r.time.split(":").map(Number); return new Date(2000, 0, 1, h, m)
  .toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" }); };
const paceOf = r => r.miles && !r.cross ? r.seconds / r.miles : null;
const paceText = s => { const p = Math.round(s); return `${Math.floor(p / 60)}:${String(p % 60).padStart(2, "0")}`; };
const weekday = (d, style = "short") => d.toLocaleDateString("en-US", { weekday: style });
const monthDay = d => d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
const runHref = r => `/run?f=${encodeURIComponent(r.file)}`;
const shoeOf = r => SHOE_NAMES[SHOE_OF[r.file]];
const runFacts = (r, ...parts) => [...parts, ...(r.cross ? ["cross training"] : []), shoeOf(r)].filter(Boolean).join(" · ");

function weeklyGoal() { return load("weeklyGoal", 60); }
function askGoal() {
  const v = prompt("Weekly goal in miles", weeklyGoal());
  if (v !== null && +v > 0) { save("weeklyGoal", +v); renderHome(); }
}

// ---------- the numbers every theme draws from ----------
function homeStats() {
  const week = SECTIONS[0], shown = week.shown, now = WEEKS[WEEKS.length - 1];
  const before = WEEKS.slice(-5, -1);
  const most = rows => rows.reduce((b, d) => (d.miles > b.miles ? d : b), rows[0]);
  const year = YEARS[YEARS.length - 1], last = YEARS[YEARS.length - 2];
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const ran = new Map();
  for (const r of RUNS) ran.set(r.date, (ran.get(r.date) || 0) + r.miles);
  let d = ran.has(iso(today)) ? today : addDays(today, -1), streak = 0;
  while (ran.has(iso(d))) { streak++; d = addDays(d, -1); }
  const best = most(shown);
  return {
    week, shown, now, before, best, bestEver: most(WEEKS), year, last, today, streak,
    avg: sum(before, "miles") / Math.max(before.length, 1),
    ahead: last ? Math.round(year.miles) - Math.round(last.miles) : null,
    bestYear: !!last && YEARS.slice(0, -1).every(y => year.miles > y.miles),
    lifetime: sum(RUNS, "miles"), total: sum(shown, "miles"), totalRuns: sum(shown, "runs"),
    range: week.rangeLabel(shown[0], shown[shown.length - 1]),
    days: Array.from({ length: 7 }, (_, i) => {
      const day = addDays(now.date, i);
      return { day, miles: ran.get(iso(day)) || 0, future: day > today, today: +day === +today };
    }),
    shoes: [...DATA.shoes.shoes].sort((a, b) => b.miles - a.miles),
    camp: DATA.camp, explorer: DATA.explorer, name: DATA.runner || "runner",
  };
}
const shoeShare = s => s.miles / s.target;
const retiring = s => shoeShare(s) >= RETIRE_AT;
const milesLeft = s => Math.max(0, Math.round(s.target - s.miles));
const yearLine = S => S.ahead == null ? `${plural(S.year.runs, "run")} since Jan 1`
  : S.ahead > 0 ? `+${fmtWhole(S.ahead)} mi on all of ${S.year.date.getFullYear() - 1}`
  : `${fmtWhole(-S.ahead)} mi to pass ${S.year.date.getFullYear() - 1}`;
const bestWeekNote = S => `week of ${monthDay(S.best.date)}`;
const nightOf = c => {
  const newest = [c.hrv, c.restingHR, c.sleep].filter(Boolean).map(n => n.date).sort().pop();
  return newest === iso(new Date()) ? "last night" : `night before ${monthDay(new Date(newest + "T00:00:00"))}`;
};
// Wellness readings, each with its word for this theme: [value text, label, word, "good" | "warn" | ""]
function readings(c, words) {
  const word = n => n?.state === "in" ? [words.in, "good"] : n?.state === "high" ? [words.high, "warn"]
    : n?.state === "low" ? [words.low, "warn"] : ["", ""];
  const sleepWord = c.sleep?.avg ? (c.sleep.value >= c.sleep.avg ? [words.sleepGood, "good"] : [words.sleepShort, "warn"]) : ["", ""];
  return [
    [c.hrv ? `${Math.round(c.hrv.value)} ms` : "–", "HRV", ...word(c.hrv)],
    [c.restingHR ? `${Math.round(c.restingHR.value)} bpm` : "–", "Resting HR", ...word(c.restingHR)],
    [c.sleep ? fmtTime(c.sleep.value).replace(/^0h /, "") : "–", "Sleep", ...(words.sleepGood ? sleepWord : ["", ""])],
  ];
}

// ---------- header ----------
function brand(...kids) { document.getElementById("brand").replaceChildren(...kids); }
// The page buttons' look and labels follow the theme on every page (base.css, themes.py); the home screen
// only adds Paper's "Overview" pill
function navLabels() {
  const nav = document.querySelector(".markers");
  nav.querySelector(".overview")?.remove();
  return nav;
}
const longDate = d => d.toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric" });
const placeText = () => DATA.place ? ` · ${DATA.place}` : "";

// ---------- shared pieces ----------
function sectionHead(title, note, cls = "") {
  return H("div", "home-head " + cls, H("h2", "", title), note ? H("p", "sub", note) : null);
}
function weekText(title, sub) {
  const root = document.getElementById("week");
  root.querySelector("h2").textContent = title;
  if (sub !== undefined) root.querySelector(".sub").textContent = sub;
}
const recent = n => NEWEST.slice(0, n);

// ======================= the themes =======================
const HOMES = {};

// ---------- Paper: light and calm, one cobalt accent ----------
HOMES.paper = S => {
  brand(H("div", "eyebrow", longDate(S.today)), H("h1", "", "Running"));
  const nav = navLabels();
  nav.prepend(Object.assign(A("marker overview", "/", "Overview"), { ariaCurrent: "page" }));

  const share = S.avg ? S.now.miles / S.avg : 0;
  const meter = H("div", "p-meter", H("i"));
  meter.firstChild.style.width = `${Math.min(100, share * 100)}%`;
  const spark = WEEKS.slice(-13, -1).map(w => w.miles), top = Math.max(...spark, 1);
  const points = spark.map((v, i) => `${(i / Math.max(spark.length - 1, 1)) * 100},${28 - (v / top) * 24}`).join(" ");
  const card = (cls, label, value, ...rest) => H("div", "card p-stat " + cls, H("div", "p-label", label),
    num(value, "mi", "p-num"), ...rest);
  const up = S.ahead > 0;
  document.getElementById("hero").replaceChildren(
    card("p-now", "This week", fmtMiles(S.now.miles), meter,
      H("div", "p-note", `${plural(S.now.runs, "run")} · ${Math.round(share * 100)}% of your 4-week average`)),
    card("", "4-week average", fmtMiles(S.avg),
      svg("0 0 100 30", "p-spark", `<polyline points="${points}" vector-effect="non-scaling-stroke"/>`)),
    card("", "Best week in range", fmtMiles(S.best.miles), H("div", "p-note", `Week of ${monthDay(S.best.date)}`)),
    card("", `${S.year.date.getFullYear()} so far`, fmtWhole(S.year.miles),
      H("div", "p-note", S.ahead == null ? `${plural(S.year.runs, "run")} since Jan 1`
        : up ? H("span", "", H("b", "good", `▲ ${fmtWhole(S.ahead)} mi`), ` on all of ${S.year.date.getFullYear() - 1}`)
        : `${fmtWhole(-S.ahead)} mi to pass ${S.year.date.getFullYear() - 1}`)));
  weekText("Weekly mileage", `${S.range} · ${fmtWhole(S.total)} mi over ${plural(S.totalRuns, "run")}`);

  const runs = H("div", "card p-runs", H("h3", "", "Recent runs"), H("ol", "", ...recent(6).map(r => H("li", "",
    A("p-run", runHref(r),
      H("span", "p-chip", String(r.day.getDate()), H("small", "", weekday(r.day).toUpperCase())),
      H("span", "p-what", H("span", "", H("b", "", `${fmtMiles(r.miles)} mi`),
        r.cross ? ` · ${fmtDuration(r.seconds)}` : ` · ${fmtPace(r.seconds, r.miles)} · ${fmtDuration(r.seconds)}`),
        H("small", "", runFacts(r, clockOf(r)))),
      H("span", "p-map", "Map →"))))));
  const shoes = H("div", "card p-shoes", H("h3", "", "Shoes"), ...S.shoes.map(s => {
    const bar = H("i");
    bar.style.width = `${Math.min(100, shoeShare(s) * 100)}%`;
    return H("div", "p-shoe" + (retiring(s) ? " warn" : ""),
      H("div", "", H("b", "", s.name), H("span", "", `${fmtMiles(s.miles)} mi${retiring(s) ? " · retire soon" : ""}`)),
      H("div", "p-track", bar));
  }));
  const side = [shoes];
  if (S.camp) side.push(H("div", "card p-night", H("h3", "", nightOf(S.camp)[0].toUpperCase() + nightOf(S.camp).slice(1)),
    H("div", "p-read", ...readings(S.camp, { in: "normal", high: "high", low: "low" }).map(([v, label, word, tone]) => {
      const [n, unit] = / (ms|bpm)$/.test(v) ? v.split(" ") : [v, ""];
      return H("div", tone === "warn" ? "warn" : "", num(n, unit, "p-num"), H("small", "", word ? `${label} · ${word}` : label));
    }))));
  return [runs, H("div", "home-side", ...side)];
};

// ---------- Graphite: refined dark, one amber accent ----------
HOMES.graphite = S => {
  brand(H("div", "g-brand", H("span", "g-icon", svg("0 0 24 24", "", '<path d="M4 16l5-5 4 4 7-8"/>')),
    H("div", "", H("h1", "", "Running"),
      H("div", "g-date", `${S.today.toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" })}` +
        (S.streak > 1 ? ` · ${S.streak}-day streak` : "")))));
  navLabels();
  document.getElementById("hero").replaceChildren();
  const stat = (label, value, cls = "") => H("div", "g-stat " + cls, H("span", "", label), H("b", "", value));
  document.querySelector("#week .tiles").replaceChildren(H("div", "g-side",
    H("div", "g-label", "This week"), num(fmtMiles(S.now.miles), "mi", "g-big"),
    H("div", "g-note", `${plural(S.now.runs, "run")} since ${monthDay(S.now.date)}`),
    H("div", "g-stats", stat("4-week avg", `${fmtMiles(S.avg)} mi`), stat("Best week", `${fmtMiles(S.best.miles)} mi`, "hl"),
      stat(`${S.shown.length} weeks`, `${fmtWhole(S.total)} mi`), stat(String(S.year.date.getFullYear()), `${fmtWhole(S.year.miles)} mi`))));
  weekText("Miles per week", "");

  const runs = H("div", "card g-runs", H("div", "g-head", H("h3", "", "Recent runs"),
    A("g-all", "#runs", `All ${NEWEST.length.toLocaleString("en-US")} →`)),
    H("ol", "", ...recent(6).map(r => {
      const pace = paceOf(r);
      return H("li", "", A("g-run", runHref(r),
        H("span", "g-what", H("b", "", `${weekday(r.day)}, ${monthDay(r.day)}`), H("small", "", runFacts(r, clockOf(r)))),
        H("span", "g-num" + (r.cross ? " cross" : ""), fmtMiles(r.miles), H("small", "", "mi")),
        H("span", "g-num" + (pace && pace < FAST_PACE ? " fast" : ""), pace ? paceText(pace) : fmtDuration(r.seconds),
          H("small", "", pace ? "/mi" : "time"))));
    })));
  const ring = s => {
    const c = 2 * Math.PI * 16, share = Math.min(1, shoeShare(s));
    return svg("0 0 40 40", "g-ring" + (retiring(s) ? " warn" : ""),
      `<circle cx="20" cy="20" r="16"/><circle cx="20" cy="20" r="16" class="fill" stroke-dasharray="${share * c} ${c}"/>`);
  };
  const shoes = H("div", "card g-shoes", H("h3", "", "Shoes"), ...S.shoes.map(s => H("div", "g-shoe", ring(s),
    H("div", "", H("b", "", s.name), H("small", retiring(s) ? "warn" : "",
      retiring(s) ? `${fmtMiles(s.miles)} mi · retire soon` : `${fmtMiles(s.miles)} mi · ${milesLeft(s)} left`)))));
  const side = [shoes];
  if (S.camp) side.push(H("div", "card g-rec", H("h3", "", "Recovery"), H("div", "g-boxes",
    ...readings(S.camp, { in: "Normal", high: "High", low: "Low" }).map(([v, label, word, tone], i) =>
      H("div", "", H("span", "", label), H("b", "", v), H("em", tone,
        i === 2 && S.camp.sleep?.avg ? `Avg ${fmtTime(S.camp.sleep.avg)}` : word))))));
  return [runs, H("div", "home-side", ...side)];
};

// ---------- Trailhead: the field journal ----------
HOMES.trailhead = S => {
  brand(H("div", "eyebrow", new Date().toLocaleDateString("en-US", { weekday: "long", month: "short", day: "numeric" }) + placeText()),
    H("h1", "", "The trail log"));
  navLabels();
  document.getElementById("hero").replaceChildren(...heroCards());
  weekText("Miles per week");
  const list = H("ol", "entries", ...recent(6).map(entryItem));
  setTimeout(() => loadThumbs(recent(6)));
  const left = H("div", "", sectionHead("Recent entries", "Newest first. Tap one to open its map."),
    H("div", "card t-runs", list));
  const tread = H("div", "card", campTitle("Tread left", "/shoes"),
    ...(S.shoes.length ? S.shoes.map(shoeRow) : [H("p", "lede", "No shoes yet.")]));
  const right = H("div", "", sectionHead("Base camp", "Gear, ground covered, and how you slept."),
    H("div", "home-side", tread, ...(S.explorer ? [explorerCard(S.explorer)] : []),
      ...(S.camp ? [reportCard(S.camp)] : [])));
  return [left, right];
};

// ---------- Race Day: bib, finish line and timing-chip yellow ----------
HOMES["race-day"] = S => {
  const t = S.today;
  brand(H("div", "eyebrow", `${t.toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" })} · Week ${isoWeek(t)}${placeText()}`),
    H("h1", "", "Race Day"));
  navLabels();
  const end = addDays(S.now.date, 6);
  const range = end.getMonth() === S.now.date.getMonth() ? `${monthDay(S.now.date)} – ${end.getDate()}` : `${monthDay(S.now.date)} – ${monthDay(end)}`;
  const card = (cls, label, value, note, tag) => H("div", "card r-card " + cls,
    H("div", "r-label", label, tag ? H("span", "r-tag", tag) : null), num(value, cls.includes("season") ? "" : "mi", "r-num"),
    H("div", "r-note", note));
  document.getElementById("hero").replaceChildren(
    H("div", "card r-bib", H("div", "r-band", H("span", "", "This week"), H("span", "", range)),
      H("i", "pin"), H("i", "pin"), H("i", "pin"), H("i", "pin"),
      H("div", "r-bignum", fmtMiles(S.now.miles)), H("div", "r-bibnote", `Miles · ${plural(S.now.runs, "run")}`),
      H("div", "r-checker")),
    card("", "4-week avg", fmtMiles(S.avg), "the 4 full weeks before"),
    card("r-best", "Best week", fmtMiles(S.best.miles), bestWeekNote(S), S.best === S.bestEver ? "PR" : null),
    card("", `${S.shown.length}-week total`, fmtWhole(S.total), plural(S.totalRuns, "run")),
    card("r-season", `Season ${S.year.date.getFullYear()}`, fmtWhole(S.year.miles),
      (S.bestYear ? "New season record · " : "") + yearLine(S)));
  weekText("Weekly splits", "");

  const pace = r => { const p = paceOf(r); return p ? H("span", "r-pace" + (p < FAST_PACE ? " fast" : ""), paceText(p)) : "–"; };
  const rows = recent(7).map((r, i) => H("tr", "",
    H("td", "r-pos", String(i + 1)),
    H("td", "", A("r-date", runHref(r), `${weekday(r.day)}, ${monthDay(r.day)}`), H("small", "", clockOf(r))),
    H("td", "", fmtMiles(r.miles)), H("td", "", fmtDuration(r.seconds)), H("td", "", pace(r)),
    H("td", "r-shoe", r.cross ? "Cross training" : shoeOf(r) || "")));
  const results = H("div", "card r-results", H("h3", "", "Results"), H("table", "",
    H("thead", "", H("tr", "", ...["#", "Date", "Dist", "Time", "Pace", "Shoe"].map(x => H("th", "", x)))),
    H("tbody", "", ...rows)), H("p", "r-foot", "Red = faster than 6:30 /mi"));
  const gear = H("div", "card r-gear", H("h3", "", "Gear check"), ...S.shoes.map(s => {
    const bar = H("i");
    bar.style.width = `${Math.min(100, shoeShare(s) * 100)}%`;
    return H("div", "r-shoe-row" + (retiring(s) ? " warn" : ""),
      H("div", "", H("b", "", s.name, retiring(s) ? H("em", "", " · retire soon") : null), H("span", "r-num", fmtMiles(s.miles))),
      H("div", "r-track", bar));
  }));
  const side = [gear];
  if (S.camp) side.push(H("div", "card r-tent", H("h3", "", "Recovery tent"), H("div", "r-reads",
    ...readings(S.camp, { in: "in range", high: "high", low: "low" }).map(([v, label, word, tone]) =>
      H("div", tone === "warn" ? "warn" : "", H("b", "", v), H("small", "", word ? `${label} · ${word}` : label))))));
  return [results, H("div", "home-side", ...side)];
};

// ---------- Riso Zine: the hand-printed zine ----------
HOMES["riso-zine"] = S => {
  const t = S.today;
  brand(H("div", "eyebrow", `Issue #${isoWeek(t)} · ${monthDay(t)}, ${t.getFullYear()} · Free`),
    H("h1", "", H("span", "", "Mile"), H("span", "", "Zine")),
    H("div", "z-art", H("i", "z-dots"), H("i", "z-pink"), H("i", "z-blue"), H("i", "z-orange"), H("i", "z-green")));
  navLabels();
  const clip = (cls, label, value, note, tape) => H("div", "card z-clip " + cls,
    tape ? H("i", "z-tape") : null, H("div", "z-label", label), H("div", "z-num", value), H("div", "z-note", note));
  document.getElementById("hero").replaceChildren(
    clip("z-a", "This week", fmtMiles(S.now.miles), `miles · ${plural(S.now.runs, "run")} since Mon`, true),
    clip("z-b", "4-week average", fmtMiles(S.avg), "the 4 weeks before"),
    clip("z-c", "Best week ★", fmtMiles(S.best.miles), bestWeekNote(S)),
    clip("z-d", `${S.year.date.getFullYear()} so far`, fmtWhole(S.year.miles),
      (S.bestYear ? "best year · " : "") + yearLine(S), true));
  weekText("Miles per week", `${S.shown.length} weeks · ${fmtWhole(S.total)} mi · ${plural(S.totalRuns, "run")}`);

  const log = H("div", "z-log", sectionHead("Run log"), H("ol", "", ...recent(6).map(r => H("li", "", A("z-run", runHref(r),
    H("b", "", `${weekday(r.day)} ${monthDay(r.day)}`),
    H("span", "", runFacts(r, clockOf(r), paceOf(r) ? `${paceText(paceOf(r))}/mi` : fmtDuration(r.seconds))),
    H("span", "z-dist", fmtMiles(r.miles)))))));
  const rack = H("div", "z-rack", ...S.shoes.slice(0, 4).map(s => H("div", "z-shoe" + (retiring(s) ? " warn" : ""),
    H("b", "", s.name), H("div", "z-num", fmtMiles(s.miles)),
    H("small", "", retiring(s) ? "retire soon!" : `${milesLeft(s)} mi left`))));
  const side = [sectionHead("Shoe rack"), rack];
  if (S.camp) {
    const c = S.camp, line = (n, label, unit, words) => !n ? null : H("p", "",
      `${label} ${Math.round(n.value)}${unit} — `, n.state === "in" ? words.in : H("mark", "", n.state === "high" ? words.high : words.low));
    side.push(H("div", "z-body", H("h3", "", "Body check"),
      line(c.hrv, "HRV", " ms", { in: "right in your normal.", high: "higher than usual", low: "a little low" }),
      line(c.restingHR, "Resting HR", "", { in: "right in your normal.", high: "a little high", low: "a little low" }),
      c.sleep ? H("p", "", `Slept ${fmtTime(c.sleep.value).replace(/^0h /, "")}.${c.sleep.avg && c.sleep.value >= c.sleep.avg ? " Nice." : ""}`) : null));
  }
  return [log, H("div", "home-side", ...side)];
};

// ---------- Arcade: the game HUD ----------
HOMES.arcade = S => {
  const level = Math.floor(S.lifetime / LEVEL_MILES) + 1, into = S.lifetime - (level - 1) * LEVEL_MILES;
  const xp = H("div", "a-xp", ...Array.from({ length: 50 }, (_, i) => H("i", i < Math.round(into / LEVEL_MILES * 50) ? "on" : "")));
  const flame = svg("0 0 8 10", "a-flame", '<path class="o" d="M3 0h1v1h1v2h1v1h1v4h-1v1h-1v1h-3v-1h-1v-1h-1v-4h1v-2h1v-1h1z"/>' +
    '<path class="i" d="M3 4h1v1h1v1h1v2h-1v1h-3v-1h-1v-2h1v-1h1z"/>');
  brand(H("div", "card a-player",
    H("div", "a-level", H("small", "", "LVL"), String(level)),
    H("div", "a-who", H("h1", "", `Player ${S.name}`), xp,
      H("div", "a-xpnote", H("span", "", `${fmtWhole(into)} / ${LEVEL_MILES} mi to lvl ${level + 1}`),
        H("span", "", `${fmtWhole(S.lifetime)} lifetime mi`))),
    H("div", "a-streak", flame, H("b", "", String(S.streak)), H("small", "", "day streak"))));
  navLabels();
  const tile = (cls, label, value, note, tag) => H("div", "card a-tile " + cls,
    H("div", "a-label", label, tag ? H("span", "a-tag", tag) : null), num(value, "mi", "a-num"), H("div", "a-note", note));
  document.getElementById("hero").replaceChildren(
    tile("live", "This week", fmtMiles(S.now.miles), `${plural(S.now.runs, "run")} since Mon`, "LIVE"),
    tile("", "4-wk avg", fmtMiles(S.avg), "the 4 weeks before"),
    tile("pb", "High score", fmtMiles(S.best.miles), bestWeekNote(S), S.best === S.bestEver ? "PB" : null),
    tile("", `${S.shown.length}-wk total`, fmtWhole(S.total), plural(S.totalRuns, "run")));
  const unit = SECTIONS[0].chartObj.blockUnit;
  weekText("Weekly mileage", unit ? `1 block = ${unit} mi` : "");

  // quests: this year's next 500, and the weekly goal; badges from the explorer square and the longest run
  const goal = weeklyGoal(), yearGoal = Math.ceil((Math.max(S.year.miles, S.last?.miles || 0) + 1) / 500) * 500;
  const quest = (title, have, need, reward, cls) => {
    const bar = H("i"); bar.style.width = `${Math.min(100, have / need * 100)}%`;
    return H("div", "a-quest", H("div", "", H("b", "", title), H("span", "", `${fmtWhole(have)} / ${fmtWhole(need)}`)),
      H("div", "a-bar " + cls, bar), H("small", "", `Reward: ${reward}`));
  };
  const longest = RUNS.filter(r => !r.cross).reduce((b, r) => (r.miles > (b?.miles || 0) ? r : b), null);
  const badge = (shape, text, locked) => H("div", "a-badge" + (locked ? " locked" : ""), svg("0 0 40 40", "", shape), H("small", "", text));
  const hex = '<path d="M20 3l15 8.5v17L20 37 5 28.5v-17z"/>';
  const n = S.explorer?.n;
  document.getElementById("week-side").replaceChildren(H("div", "card a-quests",
    H("div", "a-qhead", H("h3", "", "Quests"), H("small", "", "2 active")),
    quest(`Run ${fmtWhole(yearGoal)} mi in ${S.year.date.getFullYear()}`, S.year.miles, yearGoal, `gold ${S.year.date.getFullYear()} badge`, "lime"),
    quest(`Bank a ${goal} mi week`, S.now.miles, goal, `+${goal * 10} XP`, "cyan"),
    H("div", "a-badges",
      ...(n ? [badge(hex + '<rect x="14" y="14" width="12" height="12" class="cut"/>', `${n}×${n} square`)] : []),
      ...(longest ? [badge(hex + '<path d="M20 12l7 14H13z" class="cut"/>', `${fmtMiles(longest.miles)} mi run`)] : []),
      badge(hex + '<path d="M20 14v12M14 20h12" class="cut"/>', n ? `${n + 1}×${n + 1} · locked` : "Locked", true))));

  const grade = p => p == null ? ["–", "x"] : p < 390 ? ["S", "s"] : p < 450 ? ["A", "a"] : p < 495 ? ["B", "b"] : ["C", "c"];
  const runs = H("div", "card a-runs", H("div", "a-qhead", H("h3", "", "Match history"), H("small", "", "Graded by pace")),
    H("ol", "", ...recent(6).map(r => {
      const [g, cls] = grade(paceOf(r));
      return H("li", "", A("a-run", runHref(r), H("span", "a-grade " + cls, g),
        H("span", "a-what", H("b", "", `${weekday(r.day)} ${monthDay(r.day)} · ${clockOf(r)}`),
          H("small", "", runFacts(r, paceOf(r) ? `${paceText(paceOf(r))} /mi` : null, fmtDuration(r.seconds)))),
        num(fmtMiles(r.miles), "mi", "a-dist"), H("span", "a-xpgain", `+${Math.round(r.miles * 10)} XP`)));
    })));
  const life = S.shoes.length && S.shoes.every(s => s.target === S.shoes[0].target) ? `${S.shoes[0].target} mi life` : "HP = miles left";
  const gear = H("div", "card a-gear", H("div", "a-qhead", H("h3", "", "Gear"), H("small", "", life)), ...S.shoes.map(s => {
    const hp = 1 - Math.min(1, shoeShare(s)), on = Math.ceil(hp * 10), low = hp <= 1 - RETIRE_AT;
    return H("div", "a-shoe", H("div", "", H("b", "", s.name),
      H("small", low ? "low" : "", low ? `Low HP · ${milesLeft(s)} mi left` : `${milesLeft(s)} mi HP`)),
      H("div", "a-hp " + (low ? "low" : hp < 0.5 ? "mid" : "high"), ...Array.from({ length: 10 }, (_, i) => H("i", i < on ? "on" : ""))));
  }));
  const side = [gear];
  if (S.camp) side.push(H("div", "card a-energy", H("div", "a-qhead", H("h3", "", "Energy"), H("small", "", nightOf(S.camp))),
    H("div", "a-boxes", ...readings(S.camp, { in: "In range", high: "Above normal", low: "Below normal",
      sleepGood: "Fully charged", sleepShort: "Low battery" }).map(([v, label, word, tone]) =>
      H("div", "", H("small", "", label === "Resting HR" ? "Rest HR" : label), H("b", "", v), H("em", tone, word))))));
  return [runs, H("div", "home-side", ...side)];
};

// ---------- Sunrise: the sticker book ----------
HOMES.sunrise = S => {
  const goal = weeklyGoal(), c = 2 * Math.PI * 44, share = Math.min(1, S.now.miles / goal);
  const ring = H("button", "s-ring", svg("0 0 100 100", "", `<circle cx="50" cy="50" r="44"/>` +
      `<circle cx="50" cy="50" r="44" class="fill" stroke-dasharray="${share * c} ${c}"/>`),
    H("span", "", H("b", "", fmtMiles(S.now.miles)), H("small", "", `of ${goal} mi goal`)));
  ring.type = "button"; ring.title = "Change your weekly goal"; ring.onclick = askGoal;
  const mood = S.now.miles >= goal ? "Goal smashed," : S.now.runs ? "Nice week," : "New week,";
  brand(H("div", "s-hi", H("h1", "", mood, " ", H("mark", "", `${S.name}!`)),
    H("p", "s-sub", `${plural(S.now.runs, "run")} since Monday` + (S.streak > 1 ? ` and ${/^(8|11|18|8\d)$/.test(S.streak) ? "an" : "a"} ${S.streak}-day streak going.` : "."))), ring);
  navLabels();
  const dots = ["--cat-1", "--cat-2", "--cat-3"];
  const days = H("div", "s-days", ...S.days.map((d, i) => {
    const dot = H("span", "s-dot" + (d.future ? " soon" : d.miles ? "" : " rest"),
      d.future ? "soon" : d.miles ? fmtMiles(d.miles) : "rest");
    if (!d.future && d.miles) dot.style.background = `var(${dots[i % 3]})`;
    return H("div", "s-day" + (d.today ? " today" : ""), H("b", "", weekday(d.day)), dot,
      H("small", "", d.future ? monthDay(d.day) : d.miles ? "mi" : ""));
  }));
  const sticker = (dot, label, value, note, tag) => {
    const i = H("i"); i.style.background = `var(${dot})`;
    return H("div", "card s-sticker", tag ? H("span", "s-tag", tag) : null, H("div", "s-label", i, label),
      num(value, "mi", "s-num"), H("small", "", note));
  };
  const first = RUNS[0].day.getFullYear();
  document.getElementById("hero").replaceChildren(days, H("div", "s-stickers",
    sticker("--cat-3", "4-week average", fmtMiles(S.avg), "the 4 weeks before"),
    sticker("--cat-4", "Best week", fmtMiles(S.best.miles), bestWeekNote(S), S.best === S.bestEver ? "Record" : null),
    sticker("--cat-1", "This year", fmtWhole(S.year.miles), yearLine(S), S.bestYear ? "Best year" : null),
    sticker("--cat-2", "Lifetime", fmtWhole(S.lifetime), `${plural(RUNS.length, "run")} since ${first}`)));
  weekText("Miles per week", "");

  const runs = H("div", "", sectionHead("Latest runs"), H("ol", "s-runs", ...recent(5).map((r, i) => {
    const date = H("span", "s-date", String(r.day.getDate()), H("small", "", weekday(r.day).toUpperCase()));
    date.style.background = `var(${["--cat-4", "--cat-3", "--cat-2"][r.day.getDay() % 3]})`;
    return H("li", "", A("card s-run", runHref(r), date,
      H("span", "s-what", H("b", "", paceOf(r) ? `${paceText(paceOf(r))} /mi · ${fmtDuration(r.seconds)}` : fmtDuration(r.seconds)),
        H("small", "", runFacts(r, clockOf(r)))), num(fmtMiles(r.miles), "mi", "s-dist")));
  })));
  const fills = ["--cat-4", "--cat-2", "--cat-3"];  // tomato is kept for "retire soon"
  const closet = S.shoes.slice(0, 4).map((s, i) => {
    const bar = H("i"); bar.style.width = `${Math.min(100, shoeShare(s) * 100)}%`;
    bar.style.background = `var(${retiring(s) ? "--warn" : fills[i % 3]})`;
    return H("div", "card s-shoe", H("b", "", s.name), num(fmtMiles(s.miles), "mi", "s-num"), H("div", "s-track", bar),
      retiring(s) ? H("span", "s-pill warn", "Retire soon") : H("small", "", `${milesLeft(s)} mi of fun left`));
  });
  if (S.explorer) {
    const e = S.explorer, shown = Math.min(e.n, 7);
    const grid = H("div", "s-grid", ...Array.from({ length: shown * shown }, () => H("i")));
    grid.style.gridTemplateColumns = `repeat(${shown}, 1fr)`;
    closet.push(A("card s-tiles", "/explorer", H("b", "", `${e.tiles.toLocaleString("en-US")} tiles explored`),
      H("div", "", grid, H("span", "", H("small", "", "Biggest square"), H("b", "", `${e.n}×${e.n}`)))));
  }
  if (S.camp) closet.push(A("card s-feel", "/wellness", H("b", "", "How you feel"),
    ...readings(S.camp, { in: "Normal", high: "A bit high", low: "A bit low", sleepGood: "Great", sleepShort: "Short" })
      .map(([v, label, word, tone]) => H("div", "", `${label === "Resting HR" ? "Rest HR" : label} ${v.replace(/ (ms|bpm)$/, "")}`,
        word ? H("span", "s-pill " + (tone === "warn" ? "warn" : label === "Sleep" ? "blue" : "good"), word) : null))));
  return [runs, H("div", "", sectionHead("Shoe closet"), H("div", "s-closet", ...closet))];
};

// ---------- Headlamp: the 5 a.m. run, one beam of light ----------
// No cards: a ruled ledger on one ground. The accent lights only what is current: this week, the active
// range, and the last run's route, drawn large from its GPS track.
const BIG_ROUTES = new Map();  // run file -> large SVG path ("" for none), kept across re-renders
async function bigRoute(runs) {
  const missing = runs.filter(r => !BIG_ROUTES.has(r.file)).map(r => r.file);
  if (missing.length) {
    const query = missing.map(f => `f=${encodeURIComponent(f)}`).join("&");
    const found = await fetch(`/api/route-thumbs?size=large&${query}`).then(res => res.json()).catch(() => null);
    if (!found) return null;
    for (const f of missing) BIG_ROUTES.set(f, found[f] || "");
  }
  return runs.find(r => BIG_ROUTES.get(r.file)) || null;
}
function drawRoute(figure, r, newest) {
  const d = BIG_ROUTES.get(r.file), n = d.match(/-?\d+(\.\d+)?/g).map(Number);
  const map = A("h-map", runHref(r), svg("0 0 360 240", "", `<path class="road" d="${d}"/><path class="line" d="${d}"/>` +
    `<circle class="start" cx="${n[0]}" cy="${n[1]}" r="4"/><circle class="end" cx="${n[n.length - 2]}" cy="${n[n.length - 1]}" r="4"/>`));
  map.setAttribute("aria-label", `Map of the run on ${monthDay(r.day)}`);
  const p = paceOf(r), split = (label, value) => H("div", "", H("dt", "", label), H("dd", "", value));
  figure.replaceChildren(map, H("figcaption", "",
    H("div", "h-cap", H("b", "", r === newest ? "Last run" : "Latest route"), H("span", "", `${weekday(r.day)}, ${monthDay(r.day)} · ${clockOf(r)}`)),
    H("dl", "h-splits", split("Distance", `${fmtMiles(r.miles)} mi`), split("Pace", p ? `${paceText(p)} /mi` : "–"),
      split("Time", fmtDuration(r.seconds)))));
}
HOMES.headlamp = S => {
  const t = S.today;
  brand(H("div", "eyebrow", `${weekday(t)}, ${monthDay(t)} · week ${isoWeek(t)}${placeText()}`), H("h1", "", "Running"));
  navLabels();

  const end = addDays(S.now.date, 6), share = S.avg ? S.now.miles / S.avg : 0;
  const beam = H("div", "h-beam", H("i"));
  beam.firstChild.style.width = `${Math.min(100, share * 100)}%`;
  const stat = (label, value, note) => H("div", "", H("dt", "", label), H("dd", "", value), note ? H("small", "", note) : null);
  const now = H("div", "h-now",
    H("div", "h-label", "This week", H("span", "", `${monthDay(S.now.date)} – ${monthDay(end)}`)),
    num(fmtMiles(S.now.miles), "mi", "h-big"), beam,
    H("div", "h-note", `${plural(S.now.runs, "run")} · ${Math.round(share * 100)}% of your 4-week average`),
    H("dl", "h-stats",
      stat("4-week average", `${fmtMiles(S.avg)} mi`, "the 4 weeks before"),
      stat("Best week", `${fmtMiles(S.best.miles)} mi`, bestWeekNote(S)),
      stat(`${S.year.date.getFullYear()} so far`, `${fmtWhole(S.year.miles)} mi`, yearLine(S)),
      stat("Lifetime", `${fmtWhole(S.lifetime)} mi`, plural(RUNS.length, "run"))));
  const figure = H("figure", "h-route");
  const routed = recent(12).filter(r => !r.manual && !r.cross).slice(0, 10);
  bigRoute(routed).then(r => r ? drawRoute(figure, r, NEWEST[0]) : figure.remove());
  document.getElementById("hero").replaceChildren(now, figure);
  weekText("Miles per week", `${S.range} · ${fmtWhole(S.total)} mi over ${plural(S.totalRuns, "run")}`);

  const rows = recent(10);
  setTimeout(() => loadThumbs(rows));
  const runs = H("div", "h-block", H("div", "h-head", H("h3", "", "Recent runs"),
    A("h-link", "#runs", `All ${NEWEST.length.toLocaleString("en-US")}`)),
    H("div", "h-run h-th", H("span", "", "Date"), H("span", "h-col-route", "Route"), H("span", "", ""),
      H("span", "", "Distance"), H("span", "", "Pace"), H("span", "h-col-time", "Time")),
    H("ol", "", ...rows.map(r => {
      const p = paceOf(r);
      return H("li", "", A("h-run", runHref(r), H("span", "h-date", `${weekday(r.day)} ${monthDay(r.day)}`),
        H("span", "h-col-route", routeThumb(r.file)),
        H("span", "h-meta", runFacts(r, clockOf(r))),
        H("span", "h-fig", fmtMiles(r.miles), H("small", "", " mi")),
        H("span", "h-fig", p ? paceText(p) : "–"),
        H("span", "h-fig h-col-time", fmtDuration(r.seconds))));
    })));
  const shoes = H("div", "h-block", H("div", "h-head", H("h3", "", "Shoes"), A("h-link", "/shoes", "Manage")),
    ...S.shoes.map(s => {
      const bar = H("i"); bar.style.width = `${Math.min(100, shoeShare(s) * 100)}%`;
      return H("div", "h-shoe" + (retiring(s) ? " warn" : ""),
        H("div", "", H("span", "", s.name), H("span", "h-fig", `${fmtMiles(s.miles)} mi`)), H("div", "h-track", bar),
        H("small", "", retiring(s) ? `${milesLeft(s)} mi left · retire soon` : `${milesLeft(s)} mi left`));
    }));
  const side = [shoes];
  if (S.camp) side.push(H("div", "h-block", H("div", "h-head", H("h3", "", "Recovery"), H("span", "h-meta", nightOf(S.camp))),
    H("dl", "h-reads", ...readings(S.camp, { in: "in range", high: "high", low: "low",
      sleepGood: "long", sleepShort: "short" }).map(([v, label, word, tone]) =>
      H("div", "", H("dt", "", label), H("dd", "", v), word ? H("small", tone, word) : null)))));
  if (S.explorer) side.push(A("h-block h-explore", "/explorer", H("div", "h-head", H("h3", "", "Explorer"), H("span", "h-link", "Open")),
    H("dl", "h-reads", stat("Tiles", S.explorer.tiles.toLocaleString("en-US")), stat("Biggest square", `${S.explorer.n}×${S.explorer.n}`))));
  return [runs, H("div", "home-side", ...side)];
};

// ---------- render ----------
const RUNS_TITLE = { paper: "All runs", graphite: "All runs", trailhead: "Every entry", "race-day": "Full results",
  "riso-zine": "The archive", arcade: "Full match history", sunrise: "Every run", headlamp: "All runs" };

function renderHome() {
  const id = HOMES[themeId()] ? themeId() : "trailhead";
  document.body.dataset.home = id;
  document.getElementById("week-side").replaceChildren();
  document.getElementById("hero").className = `hero hero-${id}`;
  // The weekly chart drew itself before this theme's layout applied; draw it again at its real size,
  // or it keeps the old proportions and shrinks into the new space
  SECTIONS[0].chartObj.render();
  const S = homeStats();
  const bottom = HOMES[id](S);
  document.getElementById("home-bottom").replaceChildren(...bottom);
  document.getElementById("runs-title").textContent = RUNS_TITLE[id];
}
