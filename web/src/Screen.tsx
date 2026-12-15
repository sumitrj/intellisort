import { useEffect, useState } from "react";
import { api, CompetitionPreview, Position, SelectionSpec, TListItem } from "./api";
import { Pool } from "./pool";
import { useDebounced } from "./ui";

type Scope = "all" | "top" | "strong";
const spec = (scope: Scope, top: number): SelectionSpec => ({ tiers: scope === "strong" ? ["strong"] : [], top: scope === "top" ? top : null, clear_only: false, rules: [], include: [], exclude: [] });

export default function Screen({ pos, pool }: { pos: Position; pool: Pool }) {
  const id = pos.role.id;
  const [prompt, setPrompt] = useState("");
  const [scope, setScope] = useState<Scope>("all");
  const [top, setTop] = useState(32);
  const [name, setName] = useState("");
  const [prev, setPrev] = useState<CompetitionPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [runs, setRuns] = useState<TListItem[]>(pool.runs);
  const p = useDebounced(prompt, 400);

  useEffect(() => { api.competitionPreview(id, { selection: spec(scope, top), match_size: 2, advance: 1 }).then(setPrev).catch((e) => setErr(e.message)); }, [id, scope, top]);
  useEffect(() => {
    const load = () => api.tournaments(id).then(setRuns).catch(() => undefined);
    load();
    const t = setInterval(load, 4000);
    return () => clearInterval(t);
  }, [id]);
  useEffect(() => { if (runs.some((r) => r.status === "running") === false) pool.reload(); /* refresh grades when a run ends */ }, [runs.some((r) => r.status === "running")]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!pos.role.current_lens_id) return <section className="card"><h2>Screening</h2><p>Freeze the hiring criteria first, so candidates can be ranked.</p><a href={`#/p/${id}/review`}><button className="primary">Go to review &amp; freeze</button></a></section>;

  async function run() {
    setBusy(true); setErr("");
    try {
      const { categories } = await api.suggestCategories(id, prompt.trim());
      await api.startCompetition(id, { name: name.trim() || null, selection: spec(scope, top), match_size: 2, advance: 1, criteria: prompt.trim(), categories, exchanges: 1 });
      setPrompt(""); setName("");
      setRuns(await api.tournaments(id));
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }
  const n = prev?.selected.length ?? 0;
  const mine = runs.filter((r) => r.kind !== "knockout" && r.entrants > 2);
  return (
    <>
      <section className="card">
        <h2>Describe the rules in one prompt</h2>
        <p className="muted small">Say what makes a stronger hire for this position. The judges split it into weighted categories, then candidates meet in head-to-head duels and the winner of each goes through.</p>
        {err && <div className="banner error">{err}</div>}
        <textarea rows={4} value={prompt} onChange={(e) => setPrompt(e.target.value)} placeholder="e.g. Prefer hands-on security leaders with 8+ years who have run incident response and compliance programmes; CISSP, CISM or CISA is a plus." />
        <div className="row wrap">
          <span className="muted small">Who competes:</span>
          <button className={scope === "all" ? "primary" : ""} onClick={() => setScope("all")}>Everyone ({pool.rows.length})</button>
          <button className={scope === "strong" ? "primary" : ""} onClick={() => setScope("strong")}>Strong fit only</button>
          <button className={scope === "top" ? "primary" : ""} onClick={() => setScope("top")}>Top</button>
          <input type="number" min={2} className="num" value={top} onChange={(e) => { setTop(Number(e.target.value) || 2); setScope("top"); }} />
          <input className="grow" placeholder="Name (optional)" value={name} onChange={(e) => setName(e.target.value)} />
        </div>
        <div className="row between">
          <span className="muted small">{prev ? `${n} entrants · ${prev.total_duels} duels${prev.cached_duels ? ` (${prev.cached_duels} already known)` : ""}` : "…"}</span>
          <button className="primary" disabled={busy || p.trim().length < 20 || n < 2} onClick={run}>{busy ? "Starting…" : "Run tournament"}</button>
        </div>
      </section>
      <h3>Runs</h3>
      {mine.length === 0 && <p className="muted">No tournaments yet.</p>}
      {mine.map((r) => {
        const total = Math.max(r.entrants - 1, 1);
        const pct = Math.min(100, Math.round((r.played / total) * 100));
        return (
          <a key={r.id} className="card link" href={r.status === "done" ? `#/p/${id}/results?t=${r.id}` : `#/p/${id}/competitions/${r.id}`}>
            <div className="grow">
              <strong>{r.name}</strong>
              <div className="muted small">{r.entrants} entrants · {r.played} of about {total} duels · {new Date(r.at).toLocaleString()}</div>
              {r.status === "running" && <div className="bar" style={{ marginTop: 6 }}><i style={{ width: `${pct}%` }} /></div>}
            </div>
            <span className={`badge ${r.status === "done" ? "ok" : ""}`}>{r.status === "running" ? <><span className="livedot" />running {pct}%</> : r.status === "done" ? "View results →" : r.status}</span>
          </a>
        );
      })}
    </>
  );
}
