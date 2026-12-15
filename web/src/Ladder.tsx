import { useMemo, useState } from "react";
import { GradeRow } from "./api";
import { Grade } from "./ui";

const prob = (a: GradeRow, b: GradeRow) => 1 / (1 + Math.exp(-(((a.rating ?? 1500) - (b.rating ?? 1500)) / 173.7)));
const ORDER = ["A+", "A", "B", "C", "D", "E"];
const MEANING: Record<string, string> = { "A+": "Champion", A: "Reached the last four", B: "Out in stage 6 or 7", C: "Out in stage 4 or 5", D: "Out in stage 2 or 3", E: "Out in stage 1" };
type Pair = { x: GradeRow; y: GradeRow; p: number; met: boolean };

function pairsOf(rows: GradeRow[], met: Set<string>): Pair[] {
  const by = [...rows].filter((r) => r.rating !== null).sort((a, b) => (b.rating ?? 0) - (a.rating ?? 0));
  return by.slice(1).map((y, i) => { const x = by[i]; return { x, y, p: prob(x, y), met: met.has(x.application_id + "|" + y.application_id) || met.has(y.application_id + "|" + x.application_id) }; });
}

/** The ranking as a tree: grade, then the round they went out in. Each level shows the decisions the rating model finds likeliest or closest. */
export default function Ladder({ rows, met, a, b, onPick, q }: { rows: GradeRow[]; met: [string, string][]; a: string; b: string; onPick: (a: string, b: string) => void; q: string }) {
  const [open, setOpen] = useState<Set<string>>(new Set(["A+", "A", "B", "C"]));
  const metSet = useMemo(() => new Set(met.map(([x, y]) => x + "|" + y)), [met]);
  const filtered = useMemo(() => rows.filter((r) => !q.trim() || r.name.toLowerCase().includes(q.trim().toLowerCase())), [rows, q]);
  const grades = ORDER.filter((g) => filtered.some((r) => r.grade === g));
  const close = useMemo(() => pairsOf(rows.filter((r) => r.place <= 40), metSet).filter((p) => !p.met).sort((u, v) => Math.abs(u.p - 0.5) - Math.abs(v.p - 0.5)).slice(0, 6), [rows, metSet]);
  const toggle = (g: string) => { const n = new Set(open); n.has(g) ? n.delete(g) : n.add(g); setOpen(n); };

  const row = (r: GradeRow) => (
    <tr key={r.application_id} className={`click ${r.application_id === a ? "sel" : r.application_id === b ? "selb" : ""}`} onClick={(e) => (e.shiftKey ? onPick(a, r.application_id) : onPick(r.application_id, b))}>
      <td>{r.place}</td><td><strong>{r.name}</strong></td><td>{r.wins}–{r.losses}</td><td className="small">{r.rating !== null ? Math.round(r.rating) : "–"}</td>
    </tr>
  );

  return (
    <div className="ladder2">
      <div className="card" style={{ margin: "0 0 10px", padding: 12 }}>
        <b className="small">Closest calls among the top 40 that never met</b>
        <p className="muted small" style={{ margin: "2px 0 6px" }}>Where the rating model is least sure who would win. Click one to see the reasoning, or settle it with a real duel.</p>
        {close.map((p) => (
          <div key={p.x.application_id + p.y.application_id} className="decision" onClick={() => onPick(p.x.application_id, p.y.application_id)}>
            <span className="grow"><b>{p.x.name}</b> <span className="muted">vs</span> <b>{p.y.name}</b></span>
            <span className="dbar"><i style={{ width: `${p.p * 100}%` }} /></span><span className="small">{Math.round(p.p * 100)}% / {Math.round((1 - p.p) * 100)}%</span>
          </div>
        ))}
        {close.length === 0 && <span className="muted small">No open questions.</span>}
      </div>
      {grades.map((g) => {
        const mem = filtered.filter((r) => r.grade === g);
        const stages = [...new Set(mem.map((r) => r.exit_stage ?? 99))].sort((x, y) => y - x);
        const isOpen = open.has(g) || q.trim() !== "";
        const rs = mem.map((r) => r.rating ?? 0);
        const dec = pairsOf(mem, metSet).filter((p) => p.x.exit_stage !== 99).slice(0, 4);
        return (
          <section key={g} className="lgroup">
            <button className="lhead" onClick={() => toggle(g)}>
              <span>{isOpen ? "▾" : "▸"}</span><Grade g={g} /><b>{MEANING[g]}</b><span className="muted small">{mem.length} candidate{mem.length > 1 ? "s" : ""}{rs.length > 0 && ` · rating ${Math.round(Math.min(...rs))}–${Math.round(Math.max(...rs))}`}</span>
            </button>
            {isOpen && (
              <div className="lbody">
                {stages.map((s) => {
                  const sub = mem.filter((r) => (r.exit_stage ?? 99) === s);
                  return (
                    <div key={s}>
                      {g !== "A+" && <div className="lsub">{s === 99 ? "Still in" : `Out in stage ${s}`} <span className="muted">· {sub.length}</span></div>}
                      <table><tbody>{sub.slice(0, 60).map(row)}</tbody></table>
                      {sub.length > 60 && <div className="muted small" style={{ padding: "4px 12px" }}>…and {sub.length - 60} more (use search or the flat list)</div>}
                    </div>
                  );
                })}
                {dec.length > 0 && g !== "A+" && (
                  <div className="lpred"><b className="small">Likely decisions between neighbours</b>
                    {dec.map((p) => (
                      <div key={p.x.application_id + p.y.application_id} className="decision" onClick={() => onPick(p.x.application_id, p.y.application_id)}>
                        <span className="grow">{p.x.name} <span className="muted">over</span> {p.y.name}{!p.met && <span className="pill" style={{ marginLeft: 6 }}>never met</span>}</span>
                        <span className="dbar"><i style={{ width: `${p.p * 100}%` }} /></span><span className="small">{Math.round(p.p * 100)}%</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </section>
        );
      })}
    </div>
  );
}
