import { useEffect, useState } from "react";
import { api, ComparePreview, Position, TListItem } from "./api";
import Arena from "./Arena";
import StandingsPanel from "./Standings";
import { CandidatePicker, CriteriaFields, CriteriaState, useCandidatePool } from "./Tournaments";

export default function Compare({ pos, sub }: { pos: Position; sub: string | null }) {
  const id = pos.role.id;
  if (!pos.role.current_lens_id) return <section className="card"><h2>Compare</h2><p>Freeze the hiring criteria and read some CVs first.</p><a href={`#/p/${id}/review`}>Go to review &amp; freeze</a></section>;
  if (sub) return <Arena tid={sub} roleId={id} base="compare" />;
  return <Setup id={id} />;
}

function Setup({ id }: { id: string }) {
  const [err, setErr] = useState("");
  const pool = useCandidatePool(id, setErr);
  const [picked, setPicked] = useState<string[]>([]);
  const [form, setForm] = useState<CriteriaState>({ criteria: "", cats: [], exchanges: 1 });
  const [prev, setPrev] = useState<ComparePreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [past, setPast] = useState<TListItem[]>([]);
  useEffect(() => { api.tournaments(id).then((l) => setPast(l.filter((t) => t.kind === "compare"))).catch(() => setPast([])); }, [id]);

  const ready = picked.length >= 2 && form.criteria.trim() !== "" && form.cats.length > 0 && form.cats.every((c) => c.name.trim() && c.focus.trim());
  // what is already known is shown straight away, from the cache, before anything is run
  useEffect(() => {
    if (!ready) { setPrev(null); return; }
    const t = setTimeout(() => {
      api.comparePreview(id, { criteria: form.criteria, categories: form.cats, application_ids: picked, exchanges: form.exchanges })
        .then((p) => { setPrev(p); setErr(""); }).catch((e) => { setPrev(null); setErr(e.message); });
    }, 600);
    return () => clearTimeout(t);
  }, [id, ready, picked, form]);

  async function start() {
    setBusy(true); setErr("");
    try { const r = await api.startCompare(id, { criteria: form.criteria, categories: form.cats, application_ids: picked, exchanges: form.exchanges }); location.hash = `#/p/${id}/compare/${r.id}`; }
    catch (e) { setErr((e as Error).message); setBusy(false); }
  }
  const need = prev?.estimated_new_matches ?? 0;
  const label = !prev ? "Build the true ranking" : need === 0 ? "Open this ranking (nothing new to play)" : `Build the true ranking (about ${need} new match${need === 1 ? "" : "es"})`;

  return (
    <>
      <div><h2 style={{ margin: 0 }}>Compare</h2>
        <p className="muted">Rank any number of candidates on a criterion. Matches already played under the same criteria are reused, so a repeat is instant, and a different set only plays the pairs that are missing.</p></div>
      {err && <div className="banner error">{err}</div>}
      <section className="card">
        <h3 style={{ marginTop: 0 }}>1. Who is compared?</h3>
        <CandidatePicker pool={pool} picked={picked} setPicked={setPicked} />
        <h3>2. On what?</h3>
        <CriteriaFields roleId={id} picked={picked} value={form} onChange={setForm} setErr={setErr} withLibrary />
      </section>

      {prev && (
        <>
          <StandingsPanel s={prev} note={prev.known_pairs > 0 ? "preloaded from the cache" : "nothing played yet"} />
          <section className="card">
            <p className="small" style={{ marginTop: 0 }}>
              {need === 0 ? (prev.resolved ? "Everything needed is already known. No model time is needed." : "Every pair is already known.")
                : `To settle the order about ${need} more match${need === 1 ? "" : "es"} will be played (at most ${prev.budget}), chosen one round at a time, the most informative first. Several run side by side; each takes a few minutes.`}
            </p>
            <div className="row end"><button className="primary" disabled={busy} onClick={start}>{busy ? "Starting…" : label}</button></div>
          </section>
        </>
      )}
      {!prev && ready && <p className="muted small">Checking what is already known…</p>}

      {past.length > 0 && <><h3>Earlier comparisons</h3>
        <div className="list">{past.map((t) => (
          <a key={t.id} className="card link" href={`#/p/${id}/compare/${t.id}`}>
            <div><strong>{t.name}</strong><div className="muted small">{t.entrants} candidates · {t.played} matches · by {t.by}, {new Date(t.at).toLocaleString()}</div></div>
            <span className={`badge ${t.status === "done" ? "ok" : ""}`}>{t.status === "running" ? "● live" : t.status}</span>
          </a>))}</div></>}
    </>
  );
}
