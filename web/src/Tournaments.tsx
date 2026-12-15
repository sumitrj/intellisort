import { useEffect, useState } from "react";
import { api, CriteriaSet, NewCategory, Position, TListItem } from "./api";
import Arena from "./Arena";

export type Entrant = { id: string; name: string; rank: number | null; tier: string | null };
const TIER: Record<string, string> = { strong: "Strong fit", possible: "Possible fit", unlikely: "Unlikely fit" };

export default function Tournaments({ pos, sub }: { pos: Position; sub: string | null }) {
  const id = pos.role.id;
  if (!pos.role.current_lens_id) return <section className="card"><h2>Tournaments</h2><p>Freeze the hiring criteria and read some CVs first.</p><a href={`#/p/${id}/review`}>Go to review &amp; freeze</a></section>;
  if (sub && sub !== "new") return <Arena tid={sub} roleId={id} base="tournaments" />;
  return <TournamentList id={id} creating={sub === "new"} />;
}

function TournamentList({ id, creating }: { id: string; creating: boolean }) {
  const [items, setItems] = useState<TListItem[] | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => { api.tournaments(id).then((l) => setItems(l.filter((t) => t.kind === "knockout"))).catch((e) => setErr(e.message)); }, [id]);
  return (
    <>
      <div className="row between">
        <div><h2 style={{ margin: 0 }}>Tournaments</h2><p className="muted">Put CVs head to head on a criterion you set. Judges watch each category, and you can watch every match live.</p></div>
        {!creating && <a href={`#/p/${id}/tournaments/new`}><button className="primary">New tournament</button></a>}
      </div>
      {err && <div className="banner error">{err}</div>}
      {creating && <NewTournament id={id} />}
      {items?.length === 0 && !creating && <p className="muted">No tournaments yet.</p>}
      <div className="list">
        {items?.map((t) => (
          <a key={t.id} className="card link" href={`#/p/${id}/tournaments/${t.id}`}>
            <div><strong>{t.name}</strong><div className="muted small">{t.entrants} candidates · {t.played} matches played · criteria v{t.criteria_version} · started by {t.by}, {new Date(t.at).toLocaleString()}</div></div>
            <span className={`badge ${t.status === "done" ? "ok" : ""}`}>{t.status === "running" ? "● live" : t.status}</span>
          </a>
        ))}
      </div>
    </>
  );
}

// ───────── pieces shared with the Compare tab ─────────
export function useCandidatePool(id: string, setErr: (m: string) => void): Entrant[] {
  const [pool, setPool] = useState<Entrant[]>([]);
  useEffect(() => {
    Promise.all([api.candidates(id), api.ranking(id)]).then(([c, r]) => {
      const rk = new Map(r.rows.map((x) => [x.application_id, x]));
      const list = c.rows.map((x) => ({ id: x.application_id, name: x.name, rank: rk.get(x.application_id)?.rank ?? null, tier: rk.get(x.application_id)?.tier ?? null }));
      list.sort((a, b) => (a.rank ?? 1e9) - (b.rank ?? 1e9) || a.name.localeCompare(b.name));
      setPool(list);
    }).catch((e) => setErr(e.message));
  }, [id, setErr]);
  return pool;
}

export function CandidatePicker({ pool, picked, setPicked }: { pool: Entrant[]; picked: string[]; setPicked: (p: string[]) => void }) {
  const toggle = (a: string) => setPicked(picked.includes(a) ? picked.filter((x) => x !== a) : [...picked, a]);
  const top = (n: number) => setPicked(pool.slice(0, n).map((p) => p.id));
  return (
    <>
      <div className="row"><span className="muted small">{picked.length} chosen (2 to 16).</span>
        {[2, 4, 6, 8].map((n) => <button key={n} className="link-btn" onClick={() => top(n)} disabled={pool.length < 2}>Top {n}</button>)}
        {picked.length > 0 && <button className="link-btn" onClick={() => setPicked([])}>Clear</button>}</div>
      <div className="pickgrid">
        {pool.map((p) => (
          <label key={p.id} className={`pick ${picked.includes(p.id) ? "on" : ""}`}>
            <input type="checkbox" checked={picked.includes(p.id)} onChange={() => toggle(p.id)} />
            <span className="grow"><strong>{p.name}</strong>{p.rank && <span className="muted small"> · #{p.rank}{p.tier && ` ${TIER[p.tier]}`}</span>}</span>
          </label>
        ))}
      </div>
    </>
  );
}

export type CriteriaState = { criteria: string; cats: NewCategory[]; exchanges: number };

export function CriteriaFields({ roleId, picked, value, onChange, setErr, withLibrary }: {
  roleId: string; picked: string[]; value: CriteriaState; onChange: (v: CriteriaState) => void; setErr: (m: string) => void; withLibrary?: boolean;
}) {
  const { criteria, cats, exchanges } = value;
  const [busy, setBusy] = useState("");
  const [lib, setLib] = useState<CriteriaSet[]>([]);
  useEffect(() => { if (withLibrary) api.criteriaLibrary(roleId).then(setLib).catch(() => setLib([])); }, [roleId, withLibrary]);
  async function task<T>(what: string, f: () => Promise<T>): Promise<T | undefined> {
    setBusy(what); setErr("");
    try { return await f(); } catch (e) { setErr((e as Error).message); } finally { setBusy(""); }
  }
  const patch = (i: number, v: Partial<NewCategory>) => onChange({ ...value, cats: cats.map((x, j) => (j === i ? { ...x, ...v } : x)) });
  return (
    <>
      {withLibrary && lib.length > 0 && (
        <label>Start from criteria used before (matches already played under them are reused)
          <select value="" onChange={(e) => { const c = lib.find((x) => x.hash === e.target.value); if (c) onChange({ criteria: c.criteria, cats: c.categories, exchanges: c.exchanges }); }}>
            <option value="">Choose…</option>{lib.map((c) => <option key={c.hash} value={c.hash}>{c.from} — {c.criteria.slice(0, 60)}…</option>)}
          </select>
        </label>
      )}
      <textarea rows={3} value={criteria} onChange={(e) => onChange({ ...value, criteria: e.target.value })} placeholder="e.g. Who would be the stronger hire to run our security operations, hands-on or as a leader?" />
      <div className="row"><button disabled={picked.length < 2 || !!busy} onClick={async () => { const r = await task("criteria", () => api.suggestCriteria(roleId, picked)); if (r) onChange({ ...value, criteria: r.criteria }); }}>{busy === "criteria" ? "Thinking…" : "✨ Suggest from the job and these CVs"}</button></div>
      <h3>Categories, each with its own judge</h3>
      <p className="muted small">Each category becomes a judge who scores both CVs from 0 to 10. Weights say how much a category counts.</p>
      <div className="row"><button disabled={!criteria.trim() || !!busy} onClick={async () => { const r = await task("cats", () => api.suggestCategories(roleId, criteria)); if (r) onChange({ ...value, cats: r.categories }); }}>{busy === "cats" ? "Thinking…" : "✨ Draft categories from the criteria"}</button></div>
      {cats.map((c, i) => (
        <div key={i} className="item on" style={{ display: "block" }}>
          <div className="row" style={{ margin: 0 }}>
            <input className="grow" placeholder="Category name" value={c.name} onChange={(e) => patch(i, { name: e.target.value })} />
            <select value={c.weight} onChange={(e) => patch(i, { weight: Number(e.target.value) })}><option value={1}>Counts ×1</option><option value={2}>Counts ×2</option><option value={3}>Counts ×3</option></select>
            <button className="link-btn" onClick={() => onChange({ ...value, cats: cats.filter((_, j) => j !== i) })}>Remove</button>
          </div>
          <input style={{ marginTop: 6 }} placeholder="What this judge looks for" value={c.focus} onChange={(e) => patch(i, { focus: e.target.value })} />
        </div>
      ))}
      <button onClick={() => onChange({ ...value, cats: [...cats, { name: "", focus: "", weight: 1 }] })}>+ Add a category</button>
      <div className="row" style={{ marginTop: 10 }}>
        <select value={exchanges} onChange={(e) => onChange({ ...value, exchanges: Number(e.target.value) })}><option value={1}>1 exchange per category</option><option value={2}>2 exchanges per category (longer)</option></select>
      </div>
    </>
  );
}

function NewTournament({ id }: { id: string }) {
  const [err, setErr] = useState("");
  const pool = useCandidatePool(id, setErr);
  const [picked, setPicked] = useState<string[]>([]);
  const [form, setForm] = useState<CriteriaState>({ criteria: "", cats: [], exchanges: 1 });
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const ready = picked.length >= 2 && form.criteria.trim() && form.cats.length > 0;
  async function start() {
    setBusy(true); setErr("");
    try { const r = await api.createTournament(id, { name: name.trim() || null, criteria: form.criteria, categories: form.cats, application_ids: picked, exchanges: form.exchanges }); location.hash = `#/p/${id}/tournaments/${r.id}`; }
    catch (e) { setErr((e as Error).message); setBusy(false); }
  }
  return (
    <section className="card">
      <h2>New tournament</h2>
      {err && <div className="banner error">{err}</div>}
      <h3>1. Who competes?</h3>
      <CandidatePicker pool={pool} picked={picked} setPicked={setPicked} />
      <h3>2. What should decide it?</h3>
      <CriteriaFields roleId={id} picked={picked} value={form} onChange={setForm} setErr={setErr} />
      <h3>3. Start</h3>
      <div className="row"><input className="grow" placeholder="Name (optional)" value={name} onChange={(e) => setName(e.target.value)} /></div>
      <p className="muted small">With more than two candidates this is a knockout: winners advance and matches in the same round are played at the same time. Judges see "Candidate A" and "Candidate B", never names.</p>
      <div className="row end"><button className="primary" disabled={!ready || busy} onClick={start}>{busy ? "Starting…" : "Start the tournament"}</button></div>
    </section>
  );
}
