// Offline end-to-end check of Sanket's Ask. Reads every question in qbank.json, answers it with the real engine over the saved feed data
// (database-backed calls return nothing, as when the database is full), and prints what came back. Run: npx tsx tests/qrun.ts [filter]
import { existsSync, readFileSync, writeFileSync } from "fs";
import { gunzipSync } from "zlib";
const DATA = "/home/claude/feed/data/";
const prevFy = (fy: string) => { const [a, b] = fy.split(/[\/-]/); return `${String(Number(a) - 1).padStart(3, "0")}${fy.includes("/") ? "/" : "-"}${String(Number(b) - 1).padStart(3, "0")}`; };
(globalThis as any).fetch = async (u: string) => {
  const i = u.indexOf("/data/"); if (i < 0) return { ok: false, status: 404, json: async () => ({}) };
  const p = DATA + u.slice(i + 6).split("?")[0];
  try { const b = readFileSync(p); return { ok: true, status: 200, json: async () => JSON.parse(p.endsWith(".gz") ? gunzipSync(b).toString() : b.toString()), body: new Response(b).body }; } catch { return { ok: false, status: 404, json: async () => ({}) }; }
};
import { picksAnswer, loadTable } from "../../techtara-web/app/nepse/askPicks";
import { lockAnswer } from "../../techtara-web/app/nepse/askLock";
import { ask, findEntities, type Ctx } from "../../techtara-web/app/nepse/askEngine";
import { understand } from "../../techtara-web/app/nepse/askThink";
import { loadGz, loadJson } from "../../techtara-web/app/nepse/histCore";
import { loadPx } from "../../techtara-web/app/nepse/invLib";
import { loadPolicy } from "../../techtara-web/app/nepse/policyLib";
import { loadDivRows, loadEvents, loadFundAll, loadFundHist, loadMf, loadShares } from "../../techtara-web/app/nepse/recordsLib";
import { loadBroker, loadStory, loadStoryFull } from "../../techtara-web/app/nepse/storyLib";

const sym = JSON.parse(readFileSync(DATA + "derived/symbols.json", "utf8"));
const tbl0 = JSON.parse(readFileSync(DATA + "derived/stocktable.json", "utf8")).rows as Record<string, any>;
const stocks = [...Object.entries(tbl0).filter(([k]) => !sym[k]).map(([k, v]: any) => ({ symbol: k, name: v.name || k, sector: v.sec })), ...Object.entries(sym).map(([k, v]: any) => ({ symbol: k, name: v.n, sector: v.s }))];
const today = JSON.parse(readFileSync(DATA + "derived/stocktable.json", "utf8")).d as string;
const ctx: Ctx = {
  today, stocks,
  bars: async (e) => {
    if (e.kind === "index") { const d: any = await loadGz(`index/${e.code}.json.gz`); return d?.rows?.length ? d.rows.map((r: any[]) => ({ d: r[0], o: r[1], h: r[2], l: r[3], c: r[4], v: r[5] || 0, a: 0 })) : null; }
    const px = await loadPx(e.code).catch(() => []); return px.length ? px.map((x: any) => ({ d: x.d, o: x.o, h: x.h, l: x.l, c: x.c, v: x.q, a: x.a })) : null;
  },
  story: (s) => loadStory(s), storyFull: (s, f) => loadStoryFull(s, f), brokerHist: (n) => loadBroker(n),
  policy: loadPolicy, events: loadEvents, fundAll: loadFundAll, fundHist: loadFundHist, mf: loadMf, shares: loadShares,
  brokerNames: async () => { const n: any = (await loadJson("brokers.json")) || {}; const o: Record<number, string> = {}; for (const [k, v] of Object.entries(n)) o[Number(k)] = String(v); return o; },
  // the database's company-figures answer, rebuilt from the saved quarterly reports (newest first, with profit against the same quarter a year before)
  fund: async (sym: string) => {
    try {
      const all: any = await loadFundAll(); const f = all?.rows?.[sym]; if (!f) return null;
      const q: any = JSON.parse(gunzipSync(readFileSync(DATA + "fund/q/" + sym + ".json.gz")).toString());
      const rows = q.rows as any[];
      const out = rows.map((x, i) => { const prev = rows.find((y) => y.q === x.q && y.fy === prevFy(x.fy)); return { fy: x.fy.replace("/", "-"), q: x.q, eps: x.eps, net_profit: x.np, profit_yoy: prev && prev.np ? ((x.np - prev.np) / Math.abs(prev.np)) * 100 : null }; }).reverse();
      return { success: true, fund: f, quarters: out };
    } catch { return null; }
  },
  broker: async () => null, stock: async () => null,
  // the same saved copies the page falls back on when the database is busy
  ipo: async () => { const s: any = await loadJson("snap/ipo.json"); return s?.success ? s : null; },
  todayRows: async () => { const s: any = await loadJson("snap/today.json"); return s?.success ? s : null; },
  market: async () => { const s: any = await loadJson("snap/market.json"); return s?.success ? s : null; },
  brokers: async (days: number) => { const s: any = await loadJson(`snap/brokers_days_${days <= 7 ? 5 : 30}.json`); return s?.success ? s : null; },
  dividends: async (s: string) => loadDivRows(s),
};

type Q = { q: string; want?: string[]; not?: string[]; intent?: string; note?: string; api?: boolean; notok?: boolean; trailwant?: string[] };
const bank: Q[] = process.env.QFILE ? JSON.parse(readFileSync(process.env.QFILE, "utf8")).map((q: string) => ({ q, notok: true })) : JSON.parse(readFileSync(new URL("./qbank.json", import.meta.url), "utf8"));
const only = process.argv[2];
const text = (a: any) => [...(process.env.TRAIL ? (a.trail || []).map((t: any) => `[${t.k}] ${t.t}`) : []), a.verdict?.text, ...(a.lines || []), ...(a.table ? [a.table.head.join(" | "), ...a.table.rows.map((r: string[]) => r.join(" | "))] : []), ...(a.extra ? [a.extra.head.join(" | "), ...a.extra.rows.map((r: string[]) => r.join(" | "))] : [])].filter(Boolean).join("\n");
(async () => {
  let pass = 0, fail = 0; const out: string[] = [];
  for (const t of bank) {
    if (only && !t.q.toLowerCase().includes(only.toLowerCase())) continue;
    if (t.api) { out.push(`skip [needs the database] ${t.q}`); continue; }
    let intent = "?", body = "", ok = false, err = "", trl = "";
    try { const u = await understand(t.q, ctx as any, findEntities); intent = u.intent; if (process.env.DBG) console.log("U", u.canon, u.intent, !!u.direct, u.stock); const pk = await picksAnswer(t.q) || await lockAnswer(t.q, ""); const a: any = pk ? { ok: true, lines: pk.text.split("\n") } : await ask(t.q, ctx); ok = !!a.ok; body = text(a); trl = (a.trail || []).map((x: any) => x.t).join(" | "); } catch (e: any) { err = String(e?.message || e).slice(0, 120); }
    const why: string[] = [];
    if (err) why.push("CRASH " + err);
    if (!err && !body.trim()) why.push("empty answer");
    if (t.intent && t.intent !== intent) why.push(`intent ${intent} (want ${t.intent})`);
    for (const w of t.want || []) if (!new RegExp(w, "i").test(body)) why.push(`missing /${w}/`);
    for (const n of t.not || []) if (new RegExp(n, "i").test(body)) why.push(`has /${n}/`);
    for (const w of t.trailwant || []) if (!new RegExp(w, "i").test(trl)) why.push(`trail missing /${w}/`);
    if (!why.length && !ok) why.push("engine said not ok");
    if (why.length) fail++; else pass++;
    out.push(`${why.length ? "FAIL" : "ok  "} [${intent}] ${t.q}${why.length ? "\n       ! " + why.join("; ") : ""}\n       ${body.split("\n").slice(0, process.env.FULL ? 60 : 3).join(process.env.FULL ? "\n       " : " ⏎ ").slice(0, process.env.FULL ? 4000 : 260)}`);
  }
  // questions people reported as weak (weak.json): shown as a to-do list, never counted as failures
  if (!only && existsSync(new URL("./weak.json", import.meta.url))) {
    const weak: { q: string; note?: string }[] = JSON.parse(readFileSync(new URL("./weak.json", import.meta.url), "utf8"));
    let fixed = 0; const todo: string[] = [];
    for (const w of weak) { try { const a = await ask(w.q, ctx); if (a.ok) fixed++; else todo.push(w.q); } catch { todo.push(w.q); } }
    out.push(`\nWeak questions reported: ${weak.length}; answered now: ${fixed}; still not answered: ${todo.length}${todo.length ? "\n       " + todo.slice(0, 20).join("\n       ") : ""}`);
  }
  console.log(out.join("\n")); console.log(`\n${pass} passed, ${fail} failed of ${pass + fail}`);
  writeFileSync("/tmp/h/qreport2.txt", out.join("\n") + `\n\n${pass} passed, ${fail} failed`);
  process.exit(fail ? 1 : 0);
})();
