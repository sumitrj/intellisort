import { useEffect, useRef, useState } from "react";
import { api, Heat, Standings, StandingRow } from "./api";
import { Podium3D, SceneFrame } from "./three/Scene";

/** The true ranking: a rating with its uncertainty band, and the rank each candidate could plausibly hold. */
export default function StandingsPanel({ s, note }: { s: Standings; note?: string }) {
  const [view, setView] = useState<"table" | "3d">("table");
  const lo = Math.min(...s.rows.map((r) => r.rating_lo)), hi = Math.max(...s.rows.map((r) => r.rating_hi));
  const pos = (v: number) => (hi > lo ? ((v - lo) / (hi - lo)) * 100 : 50);
  const status = s.rows.length < 2 ? "" : s.resolved ? "✓ Settled: every neighbouring pair is in the right order with at least " + Math.round(s.confidence * 100) + "% confidence."
    : s.complete ? "Every pair has been compared; some neighbours are still too close to call." : "Not settled yet: some neighbours are too close to call.";
  return (
    <section className="card">
      <div className="row between">
        <div><h3 style={{ margin: 0 }}>True ranking</h3>
          <div className="muted small">{s.known_pairs} of {s.total_pairs} pairs compared{s.reused_matches > 0 && ` · ${s.reused_matches} reused from earlier matches`}{note && ` · ${note}`}</div></div>
        <div className="row" style={{ margin: 0 }}>
          <button className={view === "table" ? "primary" : ""} onClick={() => setView("table")}>Table</button>
          <button className={view === "3d" ? "primary" : ""} onClick={() => setView("3d")}>3D podium</button>
        </div>
      </div>
      <p className={`small ${s.resolved ? "okmsg" : "muted"}`}>{status}</p>
      {view === "3d"
        ? <SceneFrame height={520}><Podium3D rows={s.rows} /></SceneFrame>
        : (
          <table>
            <thead><tr><th>#</th><th>Candidate</th><th style={{ width: "42%" }}>Rating <span className="muted small">(bar = best estimate, band = 90% range)</span></th><th>Rank could be</th><th>W–L</th></tr></thead>
            <tbody>
              {s.rows.map((r) => (
                <tr key={r.application_id}>
                  <td><strong>{r.rank}</strong></td><td>{r.name}</td>
                  <td><div className="ratingbar"><i className="band" style={{ left: `${pos(r.rating_lo)}%`, width: `${pos(r.rating_hi) - pos(r.rating_lo)}%` }} /><i className="dotr" style={{ left: `${pos(r.rating)}%` }} /></div><span className="small">{Math.round(r.rating)}</span></td>
                  <td>{r.rank_lo === r.rank_hi ? `#${r.rank}` : `#${r.rank_lo}–${r.rank_hi}`}</td>
                  <td>{r.wins}–{r.losses}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      {s.close_calls.length > 0 && <div className="small muted" style={{ marginTop: 8 }}>Close calls: {s.close_calls.map((c) => `${c.a} vs ${c.b} (${Math.round(c.p * 100)}% sure)`).join(" · ")}</div>}
    </section>
  );
}

/** Standings of a running or finished tournament; refetches whenever a match adds evidence (tick changes). */
export function StandingsLive({ tid, tick, open }: { tid: string; tick: number; open: boolean }) {
  const [s, setS] = useState<Standings | null>(null);
  useEffect(() => { api.standings(tid).then(setS).catch(() => setS(null)); }, [tid, tick]);
  if (!s || s.rows.length < 2) return null;
  return <details open={open} style={{ margin: "12px 0" }}><summary className="muted small">True ranking so far</summary><StandingsPanel s={s} /></details>;
}

/** Each stage's match groups: who placed where, and who went through. */
export function HeatResults({ heats, size, advance }: { heats: Heat[]; size: number; advance: number }) {
  if (!heats.length) return null;
  const stages = [...new Set(heats.map((h) => h.stage))];
  return (
    <details open style={{ margin: "12px 0" }}>
      <summary className="muted small">Match groups of {size}, {advance} through from each</summary>
      {stages.map((st) => (
        <div key={st}><h3 style={{ margin: "10px 0 4px" }}>Stage {st}</h3>
          <div className="groups">{heats.filter((h) => h.stage === st).map((h) => (
            <section key={h.heat} className="card" style={{ margin: 0 }}>
              <strong>Group {h.heat}</strong>
              {h.rows.map((r) => <div key={r.application_id} className="row" style={{ margin: "3px 0" }}><span className={`pill ${r.advanced ? "ok" : ""}`}>{r.heat_rank}</span><span className="grow small">{r.name}</span><span className="small muted">{r.rating}</span>{r.advanced && <span className="okmsg small">through</span>}</div>)}
            </section>))}</div></div>))}
    </details>
  );
}

const RUNG = 40;

/** The candidates in rank order, climbing and falling live: it refetches on every judge's score, includes the match in
 *  progress, and shows who is on stage and how far each moved. */
export function LiveLadder({ tid, tick }: { tid: string; tick: number }) {
  const [rows, setRows] = useState<StandingRow[]>([]);
  const prev = useRef<Map<string, number>>(new Map());
  const [moves, setMoves] = useState<Record<string, number>>({});
  useEffect(() => {
    api.standings(tid, true).then((s) => {
      const m: Record<string, number> = {};
      s.rows.forEach((r) => { const p = prev.current.get(r.application_id); if (p !== undefined && p !== r.rank) m[r.application_id] = p - r.rank; });
      prev.current = new Map(s.rows.map((r) => [r.application_id, r.rank]));
      if (Object.keys(m).length) { setMoves((x) => ({ ...x, ...m })); setTimeout(() => setMoves({}), 6000); }
      setRows(s.rows);
    }).catch(() => undefined);
  }, [tid, tick]);
  if (rows.length < 2) return null;
  const lo = Math.min(...rows.map((r) => r.rating)), hi = Math.max(...rows.map((r) => r.rating));
  return (
    <section className="card ladder" style={{ margin: "0 0 12px", padding: 12 }}>
      <h3 style={{ margin: "0 0 8px" }}>Live ladder</h3>
      <div style={{ position: "relative", height: rows.length * RUNG }}>
        {rows.map((r) => (
          <div key={r.application_id} className={`rung ${r.playing ? "playing" : ""}`} style={{ transform: `translateY(${(r.rank - 1) * RUNG}px)`, height: RUNG - 4 }}>
            <strong className="pos">{r.rank}</strong>
            <span className="grow small nm" title={r.name}>{r.name}</span>
            {moves[r.application_id] ? <span className={moves[r.application_id] > 0 ? "up" : "down"}>{moves[r.application_id] > 0 ? "▲" : "▼"}{Math.abs(moves[r.application_id])}</span> : null}
            {r.playing && <span className="live small">● playing</span>}
            <div className="rbar"><i style={{ width: `${hi > lo ? 8 + ((r.rating - lo) / (hi - lo)) * 92 : 50}%` }} /></div>
          </div>
        ))}
      </div>
    </section>
  );
}
