import { useEffect, useState } from "react";
import { api, Role } from "./api";

export default function Home() {
  const [roles, setRoles] = useState<Role[] | null>(null);
  const [creating, setCreating] = useState(false);
  const [title, setTitle] = useState("");
  const [jd, setJd] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [q, setQ] = useState("");

  useEffect(() => { api.list().then(setRoles).catch((e) => setErr(e.message)); }, []);

  async function create() {
    setBusy(true); setErr("");
    try {
      const p = await api.create(title.trim(), jd.trim());
      location.hash = `#/p/${p.role.id}/details`;
    } catch (e) { setErr((e as Error).message); setBusy(false); }
  }

  return (
    <>
      <div className="row between">
        <h1>Positions</h1>
        {!creating && <button className="primary" onClick={() => setCreating(true)}>New position</button>}
      </div>
      {err && <div className="banner error">{err}</div>}
      {creating && (
        <section className="card">
          <h2>New position</h2>
          <label>Job title<input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="e.g. Cloud Security Engineer" autoFocus /></label>
          <label>Job description<textarea rows={9} value={jd} onChange={(e) => setJd(e.target.value)} placeholder="Paste the job description here" /></label>
          <div className="row">
            <button className="primary" disabled={busy || !title.trim() || jd.trim().length < 20} onClick={create}>{busy ? "Creating…" : "Create and continue"}</button>
            <button onClick={() => setCreating(false)}>Cancel</button>
          </div>
        </section>
      )}
      {roles && roles.length > 3 && <input className="search" placeholder="Search positions…" value={q} onChange={(e) => setQ(e.target.value)} />}
      {roles === null && !err && <p className="muted">Loading…</p>}
      {roles?.length === 0 && !creating && <p className="muted">No positions yet. Create the first one.</p>}
      <div className="list">
        {roles?.filter((r) => !q.trim() || r.title.toLowerCase().includes(q.trim().toLowerCase())).map((r) => (
          <a key={r.id} className="card link" href={`#/p/${r.id}/browse`}>
            <div>
              <strong>{r.title}</strong>
              <div className="muted small">Created {new Date(r.created_at).toLocaleDateString()}</div>
            </div>
            <span className={`badge ${r.current_lens_id ? "ok" : ""}`}>{r.current_lens_id ? "Criteria frozen" : "Draft"}</span>
          </a>
        ))}
      </div>
    </>
  );
}
