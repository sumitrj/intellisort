import { useMemo, useState } from "react";
import { GradeRow, Results, TListItem } from "./api";
import { short } from "./pool";
import { Grade, MiniProfile } from "./ui";

const prob = (a: number, b: number) => 1 / (1 + Math.exp(-(a - b) / 173.7));

/** What this competition was for and how it was run, so the table below is read in its own terms. */
export function Objective({ res, run }: { res: Results; run?: TListItem }) {
  const t = res.tournament;
  return (
    <section className="card objective">
      <div className="row between wrap" style={{ margin: 0 }}>
        <div><div className="muted small">Competition objective</div><h2 style={{ margin: "2px 0 4px" }}>{t.name}</h2></div>
        <span className="muted small">{t.entrants.length} candidates · {res.duel_count} duels{run && ` · ${new Date(run.at).toLocaleDateString()}`}</span>
      </div>
      <p className="objtext">{t.criteria}</p>
      <div className="chips">
        {res.categories.map((c) => <span key={c.name} className="chip" title={c.name}>{c.name} <b>×{c.weight}</b></span>)}
      </div>
      {res.certificate && (
        <p className="small" style={{ margin: "6px 0 0" }}>
          <b className={res.certificate.sorted_proven ? "okmsg" : "errmsg"}>{res.certificate.sorted_proven ? "✓ Sorted list proven" : "Order not yet proven"}</b>: {res.certificate.confirmed} of {res.certificate.neighbour_pairs} neighbouring pairs are confirmed by a duel won by the higher-placed candidate{res.certificate.disputed > 0 && `, ${res.certificate.disputed} disputed`}{res.certificate.open > 0 && `, ${res.certificate.open} never met`}.
        </p>
      )}
      <p className="muted small" style={{ margin: "6px 0 0" }}>
        How it was decided: {res.certificate ? "neighbouring candidates in the current order were compared in scheduled rounds, re-ordered after each pass, until every neighbouring pair was settled." : "candidates met in head-to-head duels, the winner of each went through until one was left."} Every duel is judged twice (the CVs in both orders) on the weighted categories above and the scores averaged; a third judgement breaks a tie.
      </p>
    </section>
  );
}

export function Board({ rows, cats, q, onPick, a, b }: { rows: GradeRow[]; cats: string[]; q: string; onPick: (a: string, b: string) => void; a: string; b: string }) {
  const [limit, setLimit] = useState(50);
  const shown = useMemo(() => rows.filter((r) => !q.trim() || r.name.toLowerCase().includes(q.trim().toLowerCase())), [rows, q]);
  return (
    <>
      <div className="tablewrap">
        <table className="board">
          <thead><tr><th>#</th><th>Candidate</th><th>Grade</th><th>Record</th><th>Rating</th><th title={cats.join(" · ")}>Profile <span className="muted small">{cats.map(short).map((c) => c.slice(0, 4)).join("·")}</span></th></tr></thead>
          <tbody>
            {shown.slice(0, limit).map((r) => (
              <tr key={r.application_id} className={`click ${r.place <= 3 ? "podium" : ""} ${r.application_id === a ? "sel" : r.application_id === b ? "selb" : ""}`}
                onClick={(e) => (e.shiftKey ? onPick(a, r.application_id) : onPick(r.application_id, b))}>
                <td className="place">{r.place}</td>
                <td><strong>{r.name}</strong><div className="muted small">{r.result}</div></td>
                <td><Grade g={r.grade} /></td>
                <td>{r.wins}–{r.losses}</td>
                <td>{r.rating !== null ? <>{Math.round(r.rating)} <span className="muted small">±{Math.round(((r.rating_hi ?? r.rating) - (r.rating_lo ?? r.rating)) / 2)}</span></> : "–"}</td>
                <td><MiniProfile cats={cats} profile={r.profile} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {shown.length > limit && <div className="row"><button onClick={() => setLimit(limit + 100)}>Show {Math.min(100, shown.length - limit)} more ({shown.length - limit} left)</button></div>}
    </>
  );
}

type List = { rows: GradeRow[]; lo: number; hi: number; spread: number };

/** Split the field into lists of candidates who are, for practical purposes, the same: neighbouring in rating AND alike category by category. */
function lists(rows: GradeRow[], cats: string[], gap: number, apart: number): { lists: List[]; alone: GradeRow[]; unrated: GradeRow[] } {
  const rated = rows.filter((r) => r.rating !== null && cats.every((c) => r.profile[c] !== undefined)).sort((x, y) => (y.rating ?? 0) - (x.rating ?? 0));
  const unrated = rows.filter((r) => !rated.includes(r));
  const dist = (g: GradeRow[], r: GradeRow) => {
    const mean = cats.map((c) => g.reduce((t, x) => t + x.profile[c], 0) / g.length);
    return Math.sqrt(cats.reduce((t, c, i) => t + (r.profile[c] - mean[i]) ** 2, 0) / cats.length);
  };
  const groups: GradeRow[][] = [];
  rated.forEach((r) => {
    const g = groups[groups.length - 1];
    if (g && (g[g.length - 1].rating ?? 0) - (r.rating ?? 0) <= gap && dist(g, r) <= apart) g.push(r); else groups.push([r]);
  });
  const out: List[] = groups.filter((g) => g.length > 1).map((g) => ({
    rows: g, hi: g[0].rating ?? 0, lo: g[g.length - 1].rating ?? 0,
    spread: Math.max(...cats.map((c) => Math.max(...g.map((x) => x.profile[c])) - Math.min(...g.map((x) => x.profile[c])))),
  }));
  return { lists: out, alone: groups.filter((g) => g.length === 1).map((g) => g[0]), unrated };
}

export function NearEqual({ rows, cats, onPick, a, b }: { rows: GradeRow[]; cats: string[]; onPick: (a: string, b: string) => void; a: string; b: string }) {
  const [gap, setGap] = useState(20);
  const [apart, setApart] = useState(1.0);
  const { lists: ls, alone, unrated } = useMemo(() => lists(rows, cats, gap, apart), [rows, cats, gap, apart]);
  const near = ls.reduce((t, l) => t + l.rows.length, 0);
  return (
    <>
      <div className="card" style={{ margin: "0 0 10px", padding: 12 }}>
        <b>Candidates who are almost the same</b>
        <p className="muted small" style={{ margin: "2px 0 8px" }}>
          Each list holds neighbours in the rating order whose category scores are also alike, so any order inside a list is close to a toss-up. {near} of {rows.length} candidates sit in a list; {alone.length} stand apart.
        </p>
        <div className="row wrap" style={{ margin: 0 }}>
          <label className="small">Rating within <select value={gap} onChange={(e) => setGap(Number(e.target.value))} style={{ width: "auto" }}>{[10, 20, 40, 80].map((n) => <option key={n} value={n}>{n} points (≈{Math.round(prob(n, 0) * 100)}% for the higher)</option>)}</select></label>
          <label className="small">Profiles within <select value={apart} onChange={(e) => setApart(Number(e.target.value))} style={{ width: "auto" }}>{[0.5, 1, 1.5, 2.5].map((n) => <option key={n} value={n}>{n} score point{n > 1 ? "s" : ""} per category</option>)}</select></label>
        </div>
      </div>
      {ls.map((l, i) => (
        <section key={l.rows[0].application_id} className="lgroup">
          <div className="lhead" style={{ cursor: "default" }}>
            <b>List {i + 1}</b><span className="pill">{l.rows.length} almost the same</span>
            <span className="muted small">rating {Math.round(l.lo)}–{Math.round(l.hi)} · top beats bottom {Math.round(prob(l.hi, l.lo) * 100)}% of the time · profiles differ by at most {l.spread.toFixed(1)} points</span>
          </div>
          <table><tbody>
            {l.rows.map((r) => (
              <tr key={r.application_id} className={`click ${r.application_id === a ? "sel" : r.application_id === b ? "selb" : ""}`} onClick={(e) => (e.shiftKey ? onPick(a, r.application_id) : onPick(r.application_id, b))}>
                <td className="place">{r.place}</td><td><strong>{r.name}</strong></td><td><Grade g={r.grade} /></td><td>{r.wins}–{r.losses}</td><td className="small">{Math.round(r.rating ?? 0)}</td><td><MiniProfile cats={cats} profile={r.profile} /></td>
              </tr>
            ))}
          </tbody></table>
        </section>
      ))}
      {ls.length === 0 && <p className="muted">No two candidates are that alike at these settings. Widen them above.</p>}
      <details><summary className="small muted">{alone.length} candidates stand apart{unrated.length > 0 && ` · ${unrated.length} without enough duels to compare`}</summary>
        <table><tbody>{alone.slice(0, 80).map((r) => <tr key={r.application_id} className="click" onClick={() => onPick(r.application_id, b)}><td className="place">{r.place}</td><td>{r.name}</td><td><Grade g={r.grade} /></td><td><MiniProfile cats={cats} profile={r.profile} /></td></tr>)}</tbody></table>
        {alone.length > 80 && <p className="muted small">…and {alone.length - 80} more.</p>}
      </details>
    </>
  );
}
