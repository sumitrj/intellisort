import { useMemo, useState } from "react";
import { Position } from "./api";
import { FACETS, Pool, Row } from "./pool";
import { download, Grade, Radar, useQuery } from "./ui";
import { short } from "./pool";

const TIER: Record<string, string> = { strong: "Strong", possible: "Possible", unlikely: "Unlikely", unranked: "–" };
type Sort = "place" | "name" | "score" | "years";

export default function Browse({ pos, pool }: { pos: Position; pool: Pool }) {
  const id = pos.role.id;
  const qs = useQuery();
  const [q, setQ] = useState(qs.get("q") ?? "");
  const [filters, setFilters] = useState<Record<string, string>>(() => {
    const f = qs.get("f"); const [k, ...v] = f ? f.split(":") : [];
    return k ? { [k]: v.join(":") } : {};
  });
  const [sort, setSort] = useState<Sort>(pool.results ? "place" : "score");
  const [limit, setLimit] = useState(80);
  const [open, setOpen] = useState<Row | null>(null);

  const options = useMemo(() => Object.fromEntries(FACETS.map((f) => {
    const c = new Map<string, number>();
    pool.rows.forEach((r) => f.of(r).forEach((v) => c.set(v, (c.get(v) ?? 0) + 1)));
    return [f.id, [...c.entries()].sort((a, b) => b[1] - a[1]).slice(0, 40)];
  })), [pool.rows]);

  const shown = useMemo(() => {
    const t = q.trim().toLowerCase();
    const rows = pool.rows.filter((r) => {
      if (t && !`${r.name} ${r.email ?? ""} ${r.phone} ${r.title} ${r.location} ${r.employer} ${r.previous.join(" ")} ${r.education.join(" ")} ${r.skills.join(" ")} ${r.certs.join(" ")} ${r.frameworks.join(" ")} ${r.leadership} ${r.file}`.toLowerCase().includes(t)) return false;
      return FACETS.every((f) => !filters[f.id] || f.of(r).some((v) => v === filters[f.id]));
    });
    const by: Record<Sort, (a: Row, b: Row) => number> = {
      place: (a, b) => (a.place ?? 1e9) - (b.place ?? 1e9), name: (a, b) => a.name.localeCompare(b.name),
      score: (a, b) => (b.score ?? -1) - (a.score ?? -1), years: (a, b) => (b.years ?? -1) - (a.years ?? -1),
    };
    return [...rows].sort(by[sort]);
  }, [pool.rows, q, filters, sort]);

  const active = Object.entries(filters).filter(([, v]) => v);
  const exportCsv = () => download("candidates.csv", [["Place", "Grade", "Name", "Email", "Phone", "Location", "Title", "Employer", "Previous companies", "Education", "Years", "Certifications", "Skills", "Cluster", "File"],
    ...shown.map((r) => [r.place, r.grade, r.name, r.email, r.phone, r.location, r.title, r.employer, r.previous.join("; "), r.education.join("; "), r.years, r.certs.join("; "), r.skills.join("; "), r.cluster, r.file])]);

  if (pool.loading) return <p className="muted">Loading candidates…</p>;
  if (pool.rows.length === 0) return <section className="card"><h2>No candidates yet</h2><p>Read some CVs first.</p><a href={`#/p/${id}/candidates`}><button className="primary">Go to intake</button></a></section>;
  return (
    <>
      <div className="toolbar">
        <input className="search" autoFocus placeholder="Search name, title, employer, school, skill, certification, location…" value={q} onChange={(e) => { setQ(e.target.value); setLimit(80); }} />
        {(["cluster", "grade", "tier", "cert", "years"] as const).map((k) => {
          const f = FACETS.find((x) => x.id === k)!;
          return (
            <select key={k} value={filters[k] ?? ""} onChange={(e) => { setFilters({ ...filters, [k]: e.target.value }); setLimit(80); }}>
              <option value="">{f.label}: all</option>
              {options[k].map(([v, n]) => <option key={v} value={v}>{v} ({n})</option>)}
            </select>
          );
        })}
        <button onClick={exportCsv}>Download CSV</button>
      </div>
      <div className="row between" style={{ margin: "4px 0" }}>
        <span className="muted small">{shown.length} of {pool.rows.length} candidates{active.length > 0 && <> · <button className="link-btn" onClick={() => setFilters({})}>clear filters</button></>}</span>
        <span className="muted small">Sort <select value={sort} onChange={(e) => setSort(e.target.value as Sort)} style={{ width: "auto" }}>
          <option value="place">Tournament place</option><option value="score">Fit score</option><option value="years">Experience</option><option value="name">Name</option></select></span>
      </div>
      <div className="tablewrap">
        <table>
          <thead><tr><th>Place</th><th>Candidate</th><th>Title · employer</th><th>Years</th><th>Location</th><th>Certifications</th><th>Cluster</th></tr></thead>
          <tbody>
            {shown.slice(0, limit).map((r) => (
              <tr key={r.id} className="click" onClick={() => setOpen(r)}>
                <td>{r.place ? <><Grade g={r.grade} /> <span className="muted small">#{r.place}</span></> : <span className="muted">–</span>}</td>
                <td><strong>{r.name}</strong><div className="muted small cell">{r.email ?? ""}</div></td>
                <td className="cell">{[r.title, r.employer].filter(Boolean).join(" · ") || "–"}</td>
                <td>{r.years ?? "–"}</td>
                <td className="cell">{r.location || "–"}</td>
                <td className="cell">{r.certs.slice(0, 4).join(", ") || "–"}</td>
                <td className="cell">{r.cluster}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {shown.length > limit && <div className="row"><button onClick={() => setLimit(limit + 120)}>Show more ({shown.length - limit} left)</button></div>}
      {open && <Detail row={open} id={id} tid={pool.tid} onClose={() => setOpen(null)} cats={pool.cats} base={pool.cats.map((c) => pool.mean[c] ?? 0)} />}
    </>
  );
}

function Detail({ row: r, id, tid, onClose, cats, base }: { row: Row; id: string; tid: string | null; onClose: () => void; cats: string[]; base: number[] }) {
  return (
    <div className="drawer">
      <div className="row between"><h2>{r.name}</h2><button onClick={onClose}>Close</button></div>
      <p className="muted small">{r.email ?? "no email"} · {r.file}</p>
      <div className="row wrap"><Grade g={r.grade} />{r.result && <span className="pill">{r.result}</span>}{r.tier !== "unranked" && <span className="pill">Fit: {TIER[r.tier]}</span>}<span className="pill">{r.cluster}</span></div>
      {r.place && <p>Tournament place <b>#{r.place}</b> · {r.wins} wins, {r.losses} losses{r.rating !== null && ` · rating ${Math.round(r.rating)}`}</p>}
      {cats.length > 0 && r.profile[cats[0]] !== undefined && (
        <div className="row" style={{ alignItems: "center" }}>
          <Radar axes={cats.map((c) => ({ name: short(c), v: r.profile[c] }))} base={base} size={150} />
          <div className="small"><b>{r.signature}</b>{r.weakest && r.signature.endsWith("-led") && <span className="muted"> · weakest on {r.weakest}</span>}{cats.map((c) => <div key={c} className="row between" style={{ margin: 0 }}><span className="muted">{c}</span><b>{r.profile[c]}</b></div>)}<div className="muted">dashed = pool average</div></div>
        </div>
      )}
      {tid && r.place && <a href={`#/p/${id}/results?a=${r.id}`}><button className="primary">Why did they place here? (head-to-head)</button></a>}
      <h3>Contact</h3>
      <dl><div><dt>Email</dt><dd>{r.email ?? "–"}</dd></div><div><dt>Phone</dt><dd>{r.phone || "–"}</dd></div><div><dt>Location</dt><dd>{r.location || "–"}</dd></div>{r.linkedin && <div><dt>LinkedIn</dt><dd>{r.linkedin}</dd></div>}</dl>
      <h3>Career</h3>
      <dl><div><dt>Current</dt><dd>{[r.title, r.employer].filter(Boolean).join(" at ") || "–"}</dd></div><div><dt>Previous companies</dt><dd>{r.previous.join(", ") || "–"}</dd></div><div><dt>Education</dt><dd>{r.education.join("; ") || "–"}</dd></div><div><dt>Skills</dt><dd>{r.skills.join(", ") || "–"}</dd></div></dl>
      <h3>Everything extracted, with the evidence</h3>
      <dl>
        {Object.entries(r.values).filter(([, v]) => v.value !== null && v.value !== undefined && !(Array.isArray(v.value) && v.value.length === 0)).map(([k, v]) => (
          <div key={k}><dt>{k.replace(/_/g, " ")}</dt><dd>{Array.isArray(v.value) ? v.value.join(", ") : String(v.value ?? "–")}{v.quote && <blockquote>{v.quote}</blockquote>}</dd></div>
        ))}
      </dl>
    </div>
  );
}
