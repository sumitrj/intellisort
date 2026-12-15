import { useEffect, useMemo, useState } from "react";
import { api, H2H, H2HDuel, Position, SanityCheck } from "./api";
import { Pool } from "./pool";
import Ladder from "./Ladder";
import { Board, NearEqual, Objective } from "./Leaders";
import { Grade, Picker, ScoreBars, useQuery } from "./ui";

export default function Results({ pos, pool }: { pos: Position; pool: Pool }) {
  const id = pos.role.id;
  const qs = useQuery();
  const done = pool.runs.filter((r) => r.status === "done" && r.entrants > 2);
  const res = pool.results;
  const [a, setA] = useState(qs.get("a") ?? "");
  const [b, setB] = useState("");
  const [q, setQ] = useState("");
  const [h, setH] = useState<H2H | null>(null);
  const [err, setErr] = useState("");
  const [order, setOrder] = useState<"board" | "tree" | "near" | "place" | "rating">("board");
  const [checks, setChecks] = useState<SanityCheck[] | null>(null);
  const [playing, setPlaying] = useState(false);

  const rows = res?.rows ?? [];
  useEffect(() => { setChecks(null); if (pool.tid) api.sanity(pool.tid).then(setChecks).catch(() => setChecks([])); }, [pool.tid]);
  useEffect(() => { if (rows.length > 1 && !a) { setA(rows[0].application_id); } }, [rows.length]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (rows.length > 1 && !b) setB(rows.find((r) => r.application_id !== (a || rows[0].application_id))!.application_id); }, [rows.length, a]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!pool.tid || !a || !b || a === b) { setH(null); return; }
    setErr(""); api.headToHead(pool.tid, a, b).then(setH).catch((e) => setErr(e.message));
  }, [pool.tid, a, b]);

  const items = useMemo(() => rows.map((r) => ({ id: r.application_id, name: r.name, hint: `#${r.place} · ${r.grade}` })), [rows]);
  const byRating = useMemo(() => new Map([...rows].filter((r) => r.rating !== null).sort((x, y) => (y.rating ?? 0) - (x.rating ?? 0)).map((r, i) => [r.application_id, i + 1])), [rows]);
  const shown = useMemo(() => {
    const f = rows.filter((r) => !q.trim() || r.name.toLowerCase().includes(q.trim().toLowerCase()));
    return order === "rating" ? [...f].sort((x, y) => (byRating.get(x.application_id) ?? 1e9) - (byRating.get(y.application_id) ?? 1e9)) : f;
  }, [rows, q, order, byRating]);

  async function settle() {
    if (!pool.tid) return;
    setPlaying(true); setErr("");
    try {
      await api.playDuel(pool.tid, a, b);
      for (let i = 0; i < 60; i++) {                       // a duel takes about ten seconds
        await new Promise((ok) => setTimeout(ok, 2500));
        const n = await api.headToHead(pool.tid, a, b);
        if (n.kind === "direct") { setH(n); pool.reload(); break; }
      }
    } catch (e) { setErr((e as Error).message); } finally { setPlaying(false); }
  }

  if (pool.loading) return <p className="muted">Loading…</p>;
  if (!res) return <section className="card"><h2>No results yet</h2><p>{done.length === 0 ? "Run a tournament first." : "Loading results…"}</p><a href={`#/p/${id}/screen`}><button className="primary">Go to screening</button></a></section>;
  const t = res.tournament;
  return (
    <>
      <div className="row between wrap">
        <div>
          <select value={pool.tid ?? ""} onChange={(e) => { location.hash = `#/p/${id}/results?t=${e.target.value}`; }} style={{ width: "auto", fontWeight: 600 }}>
            {done.map((r) => <option key={r.id} value={r.id}>{r.name} · {new Date(r.at).toLocaleDateString()}</option>)}
          </select>
          <div className="muted small" style={{ marginTop: 4 }}>{t.criteria}</div>
        </div>
        <div className="row">
          <a href={api.exportUrl(t.id, "xlsx")}><button className="primary">Download Excel</button></a>
          <a href={api.exportUrl(t.id, "csv", "leaderboard")}><button>Leaderboard CSV</button></a>
          <a href={api.exportUrl(t.id, "csv", "duels")}><button>Duels CSV</button></a>
        </div>
      </div>
      <Objective res={res} run={pool.runs.find((x) => x.id === t.id)} />
      <div className="resgrid">
        <section>
          <div className="row"><input className="search" placeholder="Find a candidate…" value={q} onChange={(e) => setQ(e.target.value)} />
            <select value={order} onChange={(e) => setOrder(e.target.value as typeof order)} style={{ width: "auto" }}><option value="board">View: leaderboard</option><option value="near">View: almost the same (split lists)</option><option value="tree">View: by grade and round</option><option value="place">View: flat, knockout place</option><option value="rating">View: flat, rating</option></select></div>
          {order === "board" ? (
            <div style={{ maxHeight: "74vh", overflowY: "auto" }}><Board rows={rows} cats={res.categories.map((c) => c.name)} a={a} b={b} q={q} onPick={(x, y) => { setA(x); setB(y); }} /></div>
          ) : order === "near" ? (
            <div style={{ maxHeight: "74vh", overflowY: "auto" }}><NearEqual rows={rows} cats={res.categories.map((c) => c.name)} a={a} b={b} onPick={(x, y) => { setA(x); setB(y); }} /></div>
          ) : order === "tree" ? (
            <div style={{ maxHeight: "74vh", overflowY: "auto" }}><Ladder rows={rows} met={res.met} a={a} b={b} q={q} onPick={(x, y) => { setA(x); setB(y); }} /></div>
          ) : (
          <div className="tablewrap" style={{ maxHeight: "70vh", overflowY: "auto" }}>
            <table>
              <thead><tr><th>{order === "rating" ? "Rating #" : "Place"}</th><th>Candidate</th><th>Grade</th><th>W–L</th><th>Rating</th><th>Result</th></tr></thead>
              <tbody>
                {shown.map((r) => (
                  <tr key={r.application_id} className={`click ${r.application_id === a ? "sel" : r.application_id === b ? "selb" : ""}`} onClick={(e) => (e.shiftKey ? setB(r.application_id) : setA(r.application_id))}>
                    <td>{order === "rating" ? byRating.get(r.application_id) : r.place}</td><td><strong>{r.name}</strong></td><td><Grade g={r.grade} /></td><td>{r.wins}–{r.losses}</td><td className="small">{r.rating !== null ? Math.round(r.rating) : "–"}</td><td className="muted small">{r.result}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          )}
          <p className="muted small">Click a row to set the first candidate; shift-click to set the second. {res.duel_count} duels.</p>
          {checks && checks.length > 0 && (
            <details open={checks.some((c) => !c.ok)}><summary className="small"><b>Pipeline checks</b> {checks.filter((c) => c.ok).length} of {checks.length} pass</summary>
              {checks.map((c) => <div key={c.check} className="small" style={{ margin: "4px 0" }}><span className={c.ok ? "okmsg" : "errmsg"}>{c.ok ? "✓" : "⚠"}</span> <b>{c.check}</b><div className="muted">{c.detail}</div></div>)}
            </details>
          )}
          <details><summary className="small muted">Grade key</summary>{res.grades.map((g) => <div key={g.grade} className="small"><Grade g={g.grade} /> {g.meaning}</div>)}</details>
        </section>
        <section className="card" style={{ margin: 0 }}>
          <h2>Why one ranks above the other</h2>
          <div className="row"><div className="grow"><Picker items={items} value={a} onChange={setA} placeholder="First candidate" /></div><span className="muted">vs</span><div className="grow"><Picker items={items} value={b} onChange={setB} placeholder="Second candidate" /></div></div>
          {err && <div className="banner error">{err}</div>}
          {h && <Explain h={h} playing={playing} onPlay={settle} />}
        </section>
      </div>
    </>
  );
}

function Explain({ h, playing, onPlay }: { h: H2H; playing: boolean; onPlay: () => void }) {
  return (
    <>
      <div className="verdict">{h.verdict}</div>
      {h.kind === "direct" && h.duels!.map((d) => <Duel key={d.match_id} d={d} h={h} />)}
      {h.kind === "profile" && h.profile && (
        <>
          <h3>Category by category, over each one's own duels</h3>
          <div className="sbars">
            {h.profile.categories.map((c) => (
              <div key={c.category} className="sbar">
                <div className="small"><b>{c.category}</b> <span className="muted">×{c.weight}</span></div>
                <div className="sb"><i style={{ width: `${(c.a ?? 0) * 10}%`, background: "var(--c0)" }} /><b>{c.a ?? "–"}</b></div>
                <div className="sb"><i style={{ width: `${(c.b ?? 0) * 10}%`, background: "var(--c1)" }} /><b>{c.b ?? "–"}</b></div>
              </div>
            ))}
          </div>
          <p className="muted small">Bars: {h.a.name} (green) over {h.profile.a_duels} duels, {h.b.name} (orange) over {h.profile.b_duels}.</p>
          {(h.evidence ?? []).length > 0 && <h3>What the judges said about each, where it mattered most</h3>}
          {(h.evidence ?? []).map((e, i) => <div key={i} className="reason"><b>{e.name}</b> · {e.category} ({e.score}/10, {e.match}): {e.text}</div>)}
        </>
      )}
      {h.can_play && <div className="row"><button className="primary" disabled={playing} onClick={onPlay}>{playing ? "Judging this pair…" : "Settle it: run this duel now"}</button><span className="muted small">Same judges and criteria, about ten seconds. The result is kept.</span></div>}
      <p className="muted small">Rating model: {h.a.name} is {h.model.rating_gap >= 0 ? "ahead of" : "behind"} {h.b.name} by {Math.abs(h.model.rating_gap)} points ({Math.round(h.model.p_a_beats_b * 100)}% chance {h.a.name} wins a rematch).</p>
    </>
  );
}

function Duel({ d, h }: { d: H2HDuel; h: H2H }) {
  const aw = d.a_total > d.b_total;
  const judge = d.turns.filter((t) => t.speaker === "judge");
  const note = d.turns.find((t) => t.speaker === "commentator" && t.text.startsWith("Candidate"));
  return (
    <div className="duel">
      <div className="scoreline">
        <div className="side sideA"><strong>{h.a.name}</strong></div>
        <div className="vs"><b className={aw ? "won" : ""}>{d.a_total}</b><span>vs</span><b className={!aw ? "won" : ""}>{d.b_total}</b></div>
        <div className="side sideB"><strong>{h.b.name}</strong></div>
      </div>
      <p className="muted small">{d.label} · {h.a.name} took {d.a_won_categories} categories, {h.b.name} took {d.b_won_categories}{d.biggest_swing && <> · decided most by <b>{d.biggest_swing}</b></>}</p>
      <ScoreBars cats={d.categories} />
      <h3>What the judges said</h3>
      {judge.map((t) => (
        <div key={t.seq} className="reason"><b>{t.category ?? "Overall"}</b> {t.text.replace(/^\[?JUDGE \d+\]?:?\s*/i, "")}{t.quotes_total > 0 && <span className="muted small"> · quotes verified {t.quotes_verified}/{t.quotes_total}</span>}</div>
      ))}
      {judge.length === 0 && <p className="muted small">No transcript was kept for this duel.</p>}
      {(d.summary || note) && <p className="small muted">{d.summary ?? note?.text}</p>}
    </div>
  );
}
