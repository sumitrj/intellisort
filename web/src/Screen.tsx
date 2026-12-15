import { useEffect, useState } from "react";
import { api, CompetitionPreview, Position, SchedulePlan, SelectionSpec, TListItem } from "./api";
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
  const [goal, setGoal] = useState<"winner" | "full" | "top">("winner");
  const [topN, setTopN] = useState(10);
  const [plan, setPlan] = useState<SchedulePlan | null>(null);
  const [showPairs, setShowPairs] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [runs, setRuns] = useState<TListItem[]>(pool.runs);
  const p = useDebounced(prompt, 400);

  useEffect(() => { api.competitionPreview(id, { selection: spec(scope, top), match_size: 2, advance: 1 }).then(setPrev).catch((e) => setErr(e.message)); }, [id, scope, top]);
  useEffect(() => {
    if (goal === "winner") { setPlan(null); return; }
    const t = setTimeout(async () => {
      try {
        const cats = p.trim().length >= 20 ? (await api.suggestCategories(id, p.trim())).categories : [];
        setPlan(await api.schedulePreview(id, { selection: spec(scope, top), criteria: cats.length ? p.trim() : "", categories: cats, exchanges: 1, goal, top: goal === "top" ? topN : null }));
      } catch (e) { setErr((e as Error).message); }
    }, 600);
    return () => clearTimeout(t);
  }, [id, goal, topN, scope, top, p]);   // eslint-disable-line react-hooks/exhaustive-deps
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
      if (goal === "winner") await api.startCompetition(id, { name: name.trim() || null, selection: spec(scope, top), match_size: 2, advance: 1, criteria: prompt.trim(), categories, exchanges: 1 });
      else await api.startSchedule(id, { name: name.trim() || null, selection: spec(scope, top), criteria: prompt.trim(), categories, exchanges: 1, goal, top: goal === "top" ? topN : null });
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
        <div className="row wrap">
          <span className="muted small">What you need:</span>
          <button className={goal === "winner" ? "primary" : ""} onClick={() => setGoal("winner")}>The winner (fewest duels)</button>
          <button className={goal === "full" ? "primary" : ""} onClick={() => setGoal("full")}>A fully sorted list</button>
          <button className={goal === "top" ? "primary" : ""} onClick={() => setGoal("top")}>The top</button>
          <input type="number" min={2} className="num" value={topN} onChange={(e) => { setTopN(Number(e.target.value) || 2); setGoal("top"); }} /><span className="muted small">sorted</span>
        </div>
        {goal !== "winner" && plan && (
          <div className="verdict" style={{ fontWeight: 400 }}>
            <b>Match schedule.</b> To prove {goal === "top" ? `the top ${topN}` : "the whole list"} sorted, every neighbouring pair in the final order needs a duel won in the right direction ({plan.neighbour_pairs_to_prove} pairs, {plan.already_confirmed} already confirmed from earlier duels).
            Pass 1 schedules <b>{plan.first_pass_duels}</b> duels in {plan.rounds.length} round{plan.rounds.length === 1 ? "" : "s"}{plan.rounds.map((r) => ` (${r.duels} side by side in round ${r.round})`).join("")}; after each pass the order is re-fitted and only new neighbour pairs are added.
            Expect about <b>{plan.expected_total_duels}</b> duels, roughly {plan.minutes} min. For comparison: a knockout for the winner alone is {plan.comparison.knockout_duels_for_the_winner_only} duels; sorting from scratch (merge sort) would be about {plan.comparison.merge_sort_duels_from_scratch}.
            <div><button className="link-btn" onClick={() => setShowPairs(!showPairs)}>{showPairs ? "Hide" : "Show"} the pairs in pass 1</button></div>
            {showPairs && plan.rounds.map((r) => (
              <div key={r.round}><div className="small muted" style={{ marginTop: 6 }}>Round {r.round}: {r.label} ({r.duels} duels, nobody plays twice)</div>
                <div className="schedpairs">{r.pairs.slice(0, 60).map((x) => <div key={x.a_id + x.b_id} className="small" title={x.why}>#{x.positions[0]} {x.a} <span className="muted">vs</span> #{x.positions[1]} {x.b}</div>)}</div>
                {r.pairs.length > 60 && <div className="small muted">…and {r.pairs.length - 60} more</div>}</div>
            ))}
          </div>
        )}
        <div className="row between">
          <span className="muted small">{goal !== "winner" ? "" : prev ? `${n} entrants · ${prev.total_duels} duels${prev.cached_duels ? ` (${prev.cached_duels} already known)` : ""}` : "…"}</span>
          <button className="primary" disabled={busy || p.trim().length < 20 || n < 2} onClick={run}>{busy ? "Starting…" : goal === "winner" ? "Run tournament" : "Run schedule"}</button>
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
