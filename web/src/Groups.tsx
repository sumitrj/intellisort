import { useMemo, useState } from "react";
import { Position } from "./api";
import { FACETS, Pool, Row, short } from "./pool";
import { GRADE_COLOR, Radar } from "./ui";

const PAL = ["var(--c0)", "var(--c1)", "var(--c2)", "var(--c3)", "var(--c4)", "var(--c5)", "var(--c6)", "var(--c7)"];
const GRADES = ["A+", "A", "B", "C", "D", "E"];
const SPECIAL: Record<string, string> = { Balanced: "#8a9ba8", "Strong across the board": "#e6b422", "Below average across the board": "#b5564a", "Not rated": "var(--line)" };

type Group = { name: string; rows: Row[]; graded: number; avgGrade: number; strong: number; years: number | null; profile: number[]; topCerts: string[] };

function groupsOf(rows: Row[], facet: string, facets: typeof FACETS, cats: string[]): Group[] {
  const f = facets.find((x) => x.id === facet)!;
  const m = new Map<string, Row[]>();
  rows.forEach((r) => f.of(r).forEach((v) => m.set(v, [...(m.get(v) ?? []), r])));
  return [...m.entries()].map(([name, rs]) => {
    const g = rs.filter((r) => r.grade);
    const yrs = rs.filter((r) => r.years !== null);
    const certs = new Map<string, number>();
    rs.forEach((r) => r.certs.forEach((c) => certs.set(c.toUpperCase(), (certs.get(c.toUpperCase()) ?? 0) + 1)));
    const prof = cats.map((c) => { const v = rs.filter((r) => r.profile[c] !== undefined).map((r) => r.profile[c]); return v.length ? v.reduce((a, x) => a + x, 0) / v.length : 0; });
    return { name, rows: rs, graded: g.length, profile: prof, avgGrade: g.length ? g.reduce((a, r) => a + (5 - GRADES.indexOf(r.grade!)), 0) / g.length : 0,
      strong: rs.filter((r) => r.tier === "strong").length, years: yrs.length ? yrs.reduce((a, r) => a + (r.years ?? 0), 0) / yrs.length : null,
      topCerts: [...certs.entries()].sort((a, b) => b[1] - a[1]).slice(0, 3).map(([c]) => c) };
  }).sort((a, b) => b.rows.length - a.rows.length).slice(0, 24);
}

const STOP = new Set(["and", "the", "for", "with", "senior", "manager", "lead", "head", "of", "in", "at", "to", "engineer", "specialist", "security", "information", "technology", "services", "limited", "ltd", "pvt", "private", "india"]);
const tokens = (r: Row): string[] => [...new Set([
  ...r.skills, ...r.certs, ...r.frameworks,
  ...r.title.toLowerCase().split(/[^a-z0-9+#.]+/).filter((w) => w.length > 3 && !STOP.has(w)),
].map((t) => t.trim()).filter((t) => t.length > 1 && t.length < 40).map((t) => t.toUpperCase()))];

/** k-means over the map coordinates PLUS performance as a profile (one dimension per judged category) and the extracted scores
 *  (years, certifications, skills). `w` is how much those count next to the CV text: 0 = text only. Each subgroup is named by
 *  what is unusually common in it, and by where its profile sits above or below the pool. */
function subgroupsOf(rows: Row[], k: number, w: number, cats: string[]): Map<string, string> {
  const pts = rows.filter((r) => r.clusterId);
  if (pts.length < k * 2) return new Map();
  const col = (f: (r: Row) => number | null) => {       // percentile rank, centred on 0: one outlier cannot make a group of its own
    const v = pts.map(f), known = v.filter((x): x is number => x !== null).sort((x, y) => x - y), med = known.length ? known[Math.floor(known.length / 2)] : 0;
    return v.map((x) => { const y = x ?? med; const lo = known.filter((z) => z < y).length, eq = known.filter((z) => z === y).length; return ((lo + eq / 2) / (known.length || 1) - 0.5) * 2; });
  };
  const perf = cats.map((_, ci) => col((r) => (r.pz.length ? r.pz[ci] : null)));
  const feats = [...perf, col((r) => r.years), col((r) => r.certs.length), col((r) => r.skills.length)];
  const X = pts.map((p, i) => [p.x, p.y, p.z, ...feats.map((f) => 0.35 * w * f[i])]);
  const dim = X[0].length;
  const d2 = (u: number[], v: number[]) => u.reduce((t, x, i) => t + (x - v[i]) ** 2, 0);
  let C = [X[0]];
  while (C.length < k) { let bi = 0, bd = -1; X.forEach((x, i) => { const m = Math.min(...C.map((c) => d2(x, c))); if (m > bd) { bd = m; bi = i; } }); C.push(X[bi]); }
  let as: number[] = [];
  for (let it = 0; it < 25; it++) {
    as = X.map((x) => { let bi = 0, bd = 1e9; C.forEach((c, i) => { const d = d2(x, c); if (d < bd) { bd = d; bi = i; } }); return bi; });
    C = C.map((c, i) => { const m = X.filter((_, j) => as[j] === i); return m.length ? Array.from({ length: dim }, (_, a) => m.reduce((t, v) => t + v[a], 0) / m.length) : c; });
  }
  const pool = new Map<string, number>();
  pts.forEach((p) => tokens(p).forEach((t) => pool.set(t, (pool.get(t) ?? 0) + 1)));
  const out = new Map<string, string>();
  C.forEach((_, i) => {
    const idx = pts.map((_p, j) => j).filter((j) => as[j] === i), mem = idx.map((j) => pts[j]), cnt = new Map<string, number>();
    mem.forEach((p) => tokens(p).forEach((t) => cnt.set(t, (cnt.get(t) ?? 0) + 1)));
    const top = [...cnt.entries()].filter(([t, n]) => n >= 3 && (pool.get(t) ?? 0) >= 4)
      .map(([t, n]) => ({ t, s: (n / mem.length) / ((pool.get(t) ?? 1) / pts.length) * Math.log(n + 1) })).sort((x, y) => y.s - x.s).slice(0, 2).map((x) => x.t);
    const z = cats.map((_c, ci) => { const v = mem.filter((p) => p.pz.length).map((p) => p.pz[ci]); return v.length ? v.reduce((a, x) => a + x, 0) / v.length : 0; });
    const up = cats.filter((_c, ci) => z[ci] > 0.35).map(short), down = cats.filter((_c, ci) => z[ci] < -0.35).map(short);
    const prof = w > 0 && (up.length || down.length) ? `${up.length ? "▲ " + up.join(", ") : ""}${up.length && down.length ? " · " : ""}${down.length ? "▼ " + down.join(", ") : ""} — ` : "";
    const label = `${i + 1}. ${prof}${top.length ? top.join(" · ") : `${mem.length} candidates`}`;
    mem.forEach((p) => out.set(p.id, label));
  });
  return out;
}

export default function Groups({ pos, pool }: { pos: Position; pool: Pool }) {
  const id = pos.role.id;
  const cats = pool.cats;
  const [facet, setFacet] = useState("profile");
  const [hot, setHot] = useState<string | null>(null);
  const [k, setK] = useState(6);
  const [sw, setSw] = useState(2);
  const [paint, setPaint] = useState<string>("profile");       // group | profile | dim:<category> | years | certs
  const sub = useMemo(() => (facet === "subgroup" ? subgroupsOf(pool.rows, k, sw, cats) : null), [pool.rows, facet, k, sw, cats]);
  const rowsFacets = useMemo(() => (sub ? [...FACETS, { id: "subgroup", label: "Semantic subgroup", of: (r: Row) => [sub.get(r.id) ?? "Ungrouped"] }] : FACETS), [sub]);
  const groups = useMemo(() => groupsOf(pool.rows, facet, rowsFacets, cats), [pool.rows, facet, rowsFacets, cats]);
  const catColour = (name: string) => PAL[cats.findIndex((c) => short(c) + "-led" === name) % PAL.length];
  const sigColour = (name: string) => SPECIAL[name] ?? (name.endsWith("-led") ? catColour(name) : "var(--muted)");
  const colour = useMemo(() => Object.fromEntries(groups.map((g, i) => [g.name, facet === "grade" ? GRADE_COLOR[g.name] ?? "var(--muted)" : facet === "profile" ? sigColour(g.name) : PAL[i % PAL.length]])), [groups, facet]); // eslint-disable-line react-hooks/exhaustive-deps

  const span = useMemo(() => {
    const val = (r: Row) => (paint.startsWith("dim:") ? r.profile[paint.slice(4)] ?? null : paint === "years" ? r.years : paint === "certs" ? r.certs.length : null);
    const v = pool.rows.map(val).filter((x): x is number => x !== null).sort((a, b) => a - b);
    return { val, lo: v[Math.floor(v.length * 0.05)] ?? 0, hi: v[Math.floor(v.length * 0.95)] ?? 1 };
  }, [pool.rows, paint]);
  const paintOf = (r: Row, fallback: string) => {
    if (paint === "group") return fallback;
    if (paint === "profile") return sigColour(r.signature);            // which dimension this candidate is strongest in
    const x = span.val(r);
    if (x === null) return "var(--line)";
    const t = Math.max(0, Math.min(1, (x - span.lo) / (span.hi - span.lo || 1)));      // a single dimension, low to high
    return `hsl(${210} ${Math.round(25 + t * 55)}% ${Math.round(88 - t * 52)}%)`;
  };
  const f = rowsFacets.find((x) => x.id === facet)!;
  const pts = pool.rows.filter((r) => r.clusterId);
  const [mnx, mxx, mny, mxy] = [Math.min(...pts.map((p) => p.x)), Math.max(...pts.map((p) => p.x)), Math.min(...pts.map((p) => p.y)), Math.max(...pts.map((p) => p.y))];
  const sx = (x: number) => 30 + ((x - mnx) / (mxx - mnx || 1)) * 740, sy = (y: number) => 20 + ((y - mny) / (mxy - mny || 1)) * 460;
  const base = cats.map((c) => pool.mean[c] ?? 0);
  const axes = (v: number[]) => cats.map((c, i) => ({ name: short(c), v: v[i] }));
  if (pool.loading) return <p className="muted">Loading…</p>;
  const noPerf = cats.length === 0;
  return (
    <>
      <div className="toolbar">
        <span className="muted small">Group candidates by</span>
        {[...FACETS, { id: "subgroup", label: "Semantic subgroup", of: () => [] }].map((x) => <button key={x.id} className={facet === x.id ? "primary" : ""} onClick={() => { setFacet(x.id); setHot(null); }}>{x.label}</button>)}
        {facet === "subgroup" && <label className="row" style={{ margin: 0, fontWeight: 400 }}>how many <select value={k} onChange={(e) => setK(Number(e.target.value))} style={{ width: "auto" }}>{[3, 4, 5, 6, 8, 10, 12].map((n) => <option key={n}>{n}</option>)}</select></label>}
        {facet === "subgroup" && <label className="row" style={{ margin: 0, fontWeight: 400 }}>performance and extracted scores count <select value={sw} onChange={(e) => setSw(Number(e.target.value))} style={{ width: "auto" }}><option value={0}>not at all (CV text only)</option><option value={1}>a little</option><option value={2}>as much as the text</option><option value={4}>mostly</option></select></label>}
      </div>
      {noPerf && <div className="banner">No tournament results yet, so performance profiles are not available. Run a tournament on the Screening tab.</div>}
      {pts.length > 0 && (
        <section className="card">
          <div className="row between wrap"><h2>Semantic map</h2>
            <label className="row" style={{ margin: 0, fontWeight: 400 }}>Colour dots by <select value={paint} onChange={(e) => setPaint(e.target.value)} style={{ width: "auto" }}>
              <option value="profile">performance profile: strongest dimension</option>
              {cats.map((c) => <option key={c} value={`dim:${c}`}>one dimension: {c}</option>)}
              <option value="group">the group below</option><option value="years">years of experience</option><option value="certs">number of certifications</option></select></label></div>
          {paint === "profile" && !noPerf && (
            <div className="chips" style={{ margin: "2px 0 6px" }}>
              {cats.map((c, i) => <span key={c} className="chip" style={{ background: "transparent", border: `2px solid ${PAL[i % PAL.length]}` }}><span className="swatch" style={{ background: PAL[i % PAL.length] }} />{short(c)}-led</span>)}
              {["Balanced", "Strong across the board", "Below average across the board"].map((s) => <span key={s} className="chip" style={{ background: "transparent", border: `2px solid ${SPECIAL[s]}` }}><span className="swatch" style={{ background: SPECIAL[s] }} />{s}</span>)}
            </div>
          )}
          {paint.startsWith("dim:") && <p className="small muted"><span style={{ background: "linear-gradient(90deg,hsl(210 25% 88%),hsl(210 80% 36%))", display: "inline-block", width: 90, height: 8, borderRadius: 4, verticalAlign: "middle" }} /> low → high average {paint.slice(4)} score (0 to 10), over each candidate's own duels</p>}
          <svg viewBox="0 0 800 500" className="mapsvg">
            {pts.map((p) => {
              const mine = f.of(p);
              const lit = !hot || mine.includes(hot);
              const tip = cats.length && p.profile[cats[0]] !== undefined ? ` · ${cats.map((c) => `${short(c)} ${p.profile[c]}`).join(", ")}` : "";
              return <circle key={p.id} cx={sx(p.x)} cy={sy(p.y)} r={p.place && p.place <= 16 ? 6.5 : 4.2} fill={paintOf(p, colour[mine[0]] ?? "var(--muted)")} opacity={lit ? 0.92 : 0.12} stroke={p.place && p.place <= 16 ? "var(--ink)" : "none"} strokeWidth="1.5"><title>{`${p.name} · ${p.signature}${tip}`}</title></circle>;
            })}
          </svg>
          <p className="muted small">Candidates close together read alike. Outlined dots are the top 16 of the tournament. Hover a dot for its profile, a group below to highlight it.</p>
        </section>
      )}
      <div className="groups">
        {groups.map((g) => (
          <div key={g.name} className={`card group ${hot === g.name ? "active" : ""}`} onMouseEnter={() => setHot(g.name)} onMouseLeave={() => setHot(null)}>
            <div className="row between" style={{ margin: 0 }}><strong className="gname" title={g.name}><span className="swatch" style={{ background: colour[g.name] }} />{g.name}</strong><span className="badge">{g.rows.length}</span></div>
            <div className="muted small">{g.strong > 0 && `${g.strong} strong fit · `}{g.years !== null && `avg ${g.years.toFixed(1)} yrs`}{g.graded > 0 && ` · avg grade ${GRADES[Math.max(0, Math.min(5, 5 - Math.round(g.avgGrade)))]}`}</div>
            {!noPerf && g.profile.some((v) => v > 0) && (
              <div className="gprofile">
                <Radar axes={axes(g.profile)} base={base} colour={colour[g.name]} size={140} />
                <div className="small" style={{ flex: 1 }}>{cats.map((c, i) => <div key={c} className="row between" style={{ margin: 0 }}><span className="muted">{short(c)}</span><b style={{ color: g.profile[i] >= (pool.mean[c] ?? 0) ? "var(--accent)" : "var(--danger)" }}>{g.profile[i].toFixed(1)}</b></div>)}<div className="muted" style={{ marginTop: 2 }}>dashed = pool average</div></div>
              </div>
            )}
            {g.topCerts.length > 0 && facet !== "cert" && <div className="chips">{g.topCerts.map((c) => <span key={c} className="chip" title={c}>{c.length > 26 ? c.slice(0, 25) + "…" : c}</span>)}</div>}
            <div className="small muted clamp2" title={g.rows.map((r) => r.name).join(", ")}>{g.rows.slice(0, 4).map((r) => r.name).join(", ")}{g.rows.length > 4 && ` +${g.rows.length - 4} more`}</div>
            {facet !== "subgroup" && <a className="small" href={`#/p/${id}/browse?f=${facet}:${encodeURIComponent(g.name)}`}>Browse these {g.rows.length} →</a>}
          </div>
        ))}
      </div>
    </>
  );
}
