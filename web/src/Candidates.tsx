import { useCallback, useEffect, useState } from "react";
import { api, SourceCheck, Upload, Candidate, Candidates as Data, Duplicates, Folder, Position, Progress, RankRow, Ranking, Tier } from "./api";

const fmt = (v: unknown) => (v === null || v === undefined ? "—" : Array.isArray(v) ? v.join(", ") : String(v));
const TIER: Record<Tier, string> = { strong: "Strong fit", possible: "Possible fit", unlikely: "Unlikely fit" };
const STEP_LABEL: Record<string, string> = { read: "Read CVs", details: "Pick out details", check: "Double-check" };

export default function Candidates({ pos }: { pos: Position }) {
  const id = pos.role.id;
  const frozen = !!pos.role.current_lens_id;
  const [folders, setFolders] = useState<Folder[]>([]);
  const saved = (() => { try { return localStorage.getItem(`sieve.address.${id}`) ?? ""; } catch { return ""; } })();
  const [address, setAddress] = useState(saved);
  const [check, setCheck] = useState<SourceCheck | null>(null);
  const [checking, setChecking] = useState(false);
  const [prog, setProg] = useState<Progress | null>(null);
  const [data, setData] = useState<Data | null>(null);
  const [open, setOpen] = useState<Candidate | null>(null);
  const [dups, setDups] = useState<Duplicates>({ open: [], merged: [] });
  const [ranking, setRanking] = useState<Ranking | null>(null);
  const [uploads, setUploads] = useState<Upload[]>([]);
  const [err, setErr] = useState("");

  useEffect(() => {   // show where the CVs on this page came from, instead of an empty box
    if (!address && prog?.folder && prog.folder !== "(top folder)") setAddress(prog.folder);
  }, [prog?.folder]);   // eslint-disable-line react-hooks/exhaustive-deps

  const refresh = useCallback(async () => {
    try { const [p, d, du, rk, up] = await Promise.all([api.progress(id), api.candidates(id), api.duplicates(id), api.ranking(id), api.uploads(id)]); setProg(p); setData(d); setDups(du); setRanking(rk); setUploads(up); }
    catch (e) { setErr((e as Error).message); }
  }, [id]);

  useEffect(() => { if (frozen) { refresh(); api.folders().then(setFolders).catch(() => setFolders([])); } }, [frozen, refresh]);
  useEffect(() => {
    if (prog?.state !== "running" && prog?.state !== "pausing") return;
    const t = setInterval(refresh, 2000);
    return () => clearInterval(t);
  }, [prog?.state, refresh]);

  // validate what was pasted as the person types (debounced), so mistakes show before pressing the button
  useEffect(() => {
    if (!frozen) return;
    setChecking(true);
    const t = setTimeout(() => { api.checkSource(address).then(setCheck).catch((e) => setCheck({ ok: false, kind: null, folder: null, files: 0, folders: 0, skipped: {}, sample: [], error: e.message })).finally(() => setChecking(false)); }, 450);
    return () => clearTimeout(t);
  }, [address, frozen]);

  async function pause() {
    setErr("");
    try { setProg(await api.pause(id)); } catch (e) { setErr((e as Error).message); }
  }

  async function start() {
    setErr("");
    try { localStorage.setItem(`sieve.address.${id}`, address); } catch { /* storage may be unavailable */ }
    try { setProg(await api.startIntake(id, address)); } catch (e) { setErr((e as Error).message); }
  }

  if (!frozen) return <section className="card"><h2>Candidates</h2><p>Freeze the hiring criteria first. Sieve needs them to know what to look for.</p><a href={`#/p/${id}/review`}>Go to review &amp; freeze</a></section>;

  const ranks = new Map((ranking?.rows ?? []).map((r) => [r.application_id, r]));
  const rows = [...(data?.rows ?? [])].sort((a, b) => (ranks.get(a.application_id)?.rank ?? 1e9) - (ranks.get(b.application_id)?.rank ?? 1e9));
  const rankAgain = async () => { setErr(""); try { await api.rank(id); } catch (e) { setErr((e as Error).message); } finally { await refresh(); } };
  const running = prog?.state === "running" || prog?.state === "pausing";
  const total = prog?.total || 0;
  const pct = (k: string) => (total && prog ? Math.round(((prog.steps[k]?.done ?? 0) + (prog.steps[k]?.flagged ?? 0) + (prog.steps[k]?.failed ?? 0)) / total * 100) : 0);

  return (
    <>
      <section className="card">
        <h2>Read CVs</h2>
        <p className="muted">Paste the folder that holds this position's CVs: a path on this machine or a OneDrive link. Leave it empty for the top CV folder. Files that were already read are skipped.</p>
        <div className="row">
          <input className="grow" value={address} onChange={(e) => setAddress(e.target.value)} disabled={running} list="cv-folders" spellCheck={false} autoComplete="off"
            placeholder="/path/to/cvs   or   https://…sharepoint.com/…" aria-label="CV folder address" onKeyDown={(e) => e.key === "Enter" && check?.ok && !running && start()} />
          <datalist id="cv-folders">{folders.filter((f) => f.path).map((f) => <option key={f.path} value={f.path}>{f.files} CVs</option>)}</datalist>
          {running
            ? <button disabled={prog?.state === "pausing"} onClick={pause}>{prog?.state === "pausing" ? "Pausing…" : "⏸ Pause"}</button>
            : <button className="primary" disabled={!check?.ok || checking} onClick={start}>
                {prog?.state === "interrupted" || prog?.state === "paused" ? "Resume" : prog?.state === "done" ? ((check?.files ?? 0) > (data?.rows.length ?? 0) ? "Read the rest" : "Read again") : "Read CVs"}
              </button>}
        </div>
        <div className="small" style={{ minHeight: 20 }}>
          {checking ? <span className="muted">Checking…</span>
            : check?.ok ? <span className="okmsg">✓ {check.files} CV{check.files === 1 ? "" : "s"} found{check.folders > 1 ? ` in ${check.folders} folders` : ""}{check.kind === "onedrive" ? " in OneDrive" : ""}{(data?.rows.length ?? 0) > 0 && check.files > (data?.rows.length ?? 0) ? ` · ${data?.rows.length} read here so far, ${check.files - (data?.rows.length ?? 0)} not yet` : ""} · <span className="muted">{check.sample.join(", ")}{check.files > 3 ? ", …" : ""}{Object.keys(check.skipped).length > 0 && ` · skipped ${Object.entries(check.skipped).map(([e, n]) => `${n} ${e}`).join(", ")}`}</span></span>
            : check ? <span className="errmsg">{check.error}</span> : null}
        </div>
        {err && <div className="banner error">{err}</div>}
        {prog && prog.state !== "none" && (
          <>
            {prog.state === "pausing" && <div className="banner">Pausing: finishing the CVs already being read. This can take a minute.</div>}
            {prog.state === "paused" && <div className="banner">Paused. Press Resume to carry on; CVs that are already done are skipped.</div>}
            {prog.state === "interrupted" && <div className="banner error">The last run was interrupted. Press Resume to carry on; finished CVs are skipped.</div>}
            <div className="steps">
              {Object.keys(STEP_LABEL).map((k) => (
                <div key={k}><div className="muted small">{STEP_LABEL[k]}</div>
                  <b>{(prog.steps[k]?.done ?? 0) + (prog.steps[k]?.flagged ?? 0)}</b><span className="muted"> / {total}</span>
                  <div className="bar"><i style={{ width: `${pct(k)}%` }} /></div></div>
              ))}
            </div>
            {prog.problems.length > 0 && <><h3>Needs your attention</h3><ul>{prog.problems.map((p, i) => <li key={i}>{p}</li>)}</ul></>}
          </>
        )}
        <UploadHistory uploads={uploads} />
        {!running && ((prog && prog.state !== "none") || (data?.rows.length ?? 0) > 0) && <ResetButton id={id} onDone={refresh} />}
      </section>

      <DuplicatesCard dups={dups} run={async (f) => { setErr(""); try { await f(); } catch (e) { setErr((e as Error).message); } finally { await refresh(); } }} id={id} />

      {data && data.rows.length > 0 && (
        <div className="row between"><span className="muted small">Best fit first. Click a candidate to see why they are ranked where they are.</span>
          <button onClick={rankAgain}>Rank again</button></div>
      )}
      {data && data.rows.length > 0 && (
        <div className="tablewrap">
          <table>
            <thead>
              <tr><th rowSpan={2}>#</th><th rowSpan={2}>Candidate</th><th rowSpan={2}>Fit</th><th className="group" colSpan={data.columns.length}>Details</th><th rowSpan={2}>Checks</th></tr>
              <tr>{data.columns.map((c) => <th key={c.id}>{c.name}</th>)}</tr>
            </thead>
            <tbody>
              {rows.map((r) => {
                const rk = ranks.get(r.application_id);
                return (
                <tr key={r.application_id} className="click" onClick={() => setOpen(r)}>
                  <td>{rk?.rank ?? "—"}</td>
                  <td><strong>{r.name}</strong><div className="muted small">{r.email ?? r.file}</div>{r.also_files.length > 0 && <div className="muted small">+ duplicate: {r.also_files.join(", ")}</div>}</td>
                  <td>{rk ? <FitPill rk={rk} /> : <span className="muted">—</span>}</td>
                  {data.columns.map((c) => {
                    const bad = !!r.issues[c.id];
                    return <td key={c.id} className={bad ? "warn" : ""}><div className="cell" title={fmt(r.values[c.id]?.value)}>{bad && "⚠ "}{r.values[c.id] ? fmt(r.values[c.id].value) : bad ? "needs review" : "—"}</div></td>;
                  })}
                  <td><Status r={r} /></td>
                </tr>
              );})}
            </tbody>
          </table>
        </div>
      )}
      {data && data.rows.length === 0 && prog?.state !== "running" && <p className="muted">No candidates yet. Read a folder of CVs above.</p>}
      {open && data && <Drawer r={open} data={data} rk={ranks.get(open.application_id)} onClose={() => setOpen(null)} />}
    </>
  );
}

function Status({ r }: { r: Candidate }) {
  const n = Object.values(r.issues).flat().length + r.notes.length;
  if (r.status.details === null) return <span className="pill">Waiting</span>;
  if (r.status.details === "failed" || r.status.check === "failed") return <span className="pill bad">Failed</span>;
  if (r.status.check === null) return <span className="pill">Checking…</span>;
  return n ? <span className="pill bad">{n} to review</span> : <span className="pill ok">Clear</span>;
}

function FitPill({ rk }: { rk: RankRow }) {
  return <span className={`pill ${rk.tier === "strong" ? "ok" : rk.tier === "unlikely" ? "bad" : ""}`}>{TIER[rk.tier]}{rk.max > 0 && ` · ${rk.score}/${rk.max}`}</span>;
}

function Why({ rk }: { rk: RankRow }) {
  return (
    <>
      <h3>Why #{rk.rank}? <FitPill rk={rk} /></h3>
      {!rk.gate_ok && <div className="banner error small">Missing a must-have, so this candidate is ranked as an unlikely fit whatever else they offer.</div>}
      {rk.trace.length === 0 && <p className="muted small">No ranking rules were set, so everyone is ranked equally.</p>}
      {rk.trace.map((t, i) => (
        <div key={i} className="trace">
          <div className="row"><span className={`pill ${t.fired ? "ok" : t.kind === "must_have" ? "bad" : ""}`}>{t.outcome}</span>
            <span className="grow small"><strong>{t.label}:</strong> {t.rule}</span></div>
          <div className="muted small">{t.missing ? "Nothing found in the CV for this detail." : <>Found: <strong>{fmt(t.value)}</strong></>}{t.uncertain && " ⚠ this value is flagged for review"}</div>
          {t.quote && <blockquote>“{t.quote}”</blockquote>}
        </div>
      ))}
    </>
  );
}

function Drawer({ r, data, rk, onClose }: { r: Candidate; data: Data; rk?: RankRow; onClose: () => void }) {
  return (
    <aside className="drawer">
      <div className="row between"><div><h2>{r.name}</h2><div className="muted small">{r.email} · {r.file}</div></div><button onClick={onClose}>Close</button></div>
      {rk && <Why rk={rk} />}
      <h3>Details found</h3>
      <p className="muted small">Why each value is what it is: the sentence from the CV, and any problem found.</p>
      {data.columns.map((c) => {
        const v = r.values[c.id];
        return (
          <div key={c.id} style={{ margin: "14px 0" }}>
            <div className="muted small">{c.name}</div>
            <div><strong>{v ? fmt(v.value) : "—"}</strong></div>
            {v?.quote && <blockquote>“{v.quote}”</blockquote>}
            {(r.issues[c.id] ?? []).map((i, k) => <div key={k} className="banner error small">{i}</div>)}
          </div>
        );
      })}
      {r.notes.map((n, k) => <div key={k} className="banner error small">{n}</div>)}
    </aside>
  );
}

function DuplicatesCard({ dups, run, id }: { dups: Duplicates; run: (f: () => Promise<unknown>) => Promise<void>; id: string }) {
  const [showMerged, setShowMerged] = useState(false);
  if (!dups.open.length && !dups.merged.length)
    return <p className="muted small">No duplicates suspected. <button className="link-btn" onClick={() => run(() => api.scanDuplicates(id))}>Check again</button></p>;
  return (
    <section className="card">
      <div className="row between"><div><h2>Possible duplicates {dups.open.length > 0 && <span className="badge">{dups.open.length}</span>}</h2>
        <p className="muted">The same person may have sent more than one CV. Nothing is merged until you say so, and a merge can be undone.</p></div>
        <button onClick={() => run(() => api.scanDuplicates(id))}>Check again</button></div>
      {dups.open.map((p) => (
        <div key={p.id} className="item on" style={{ display: "block" }}>
          <div className="row"><span className={`pill ${p.confidence === "likely" ? "bad" : ""}`}>{p.confidence === "likely" ? "Very likely the same person" : "Possibly the same person"}</span>
            <span className="muted small">{p.reasons.join(" · ")}</span></div>
          <div className="pair">
            {[p.a, p.b].map((c) => (
              <div key={c.candidate_id}><strong>{c.name}</strong><div className="muted small">{c.email ?? "no email"}</div><div className="muted small">{c.file}</div>
                <button className="primary" onClick={() => run(() => api.merge(p.id, c.candidate_id))}>Same person · keep this one</button></div>
            ))}
          </div>
          <button className="link-btn" onClick={() => run(() => api.separate(p.id))}>These are different people</button>
        </div>
      ))}
      {dups.merged.length > 0 && (
        <>
          <button className="link-btn" onClick={() => setShowMerged(!showMerged)}>{showMerged ? "Hide" : "Show"} merged ({dups.merged.length})</button>
          {showMerged && dups.merged.map((p) => {
            const kept = p.a.candidate_id === p.winner_id ? p.a : p.b, gone = kept === p.a ? p.b : p.a;
            return <div key={p.id} className="row"><span className="grow small">{gone.file} merged into <strong>{kept.name}</strong></span><button onClick={() => run(() => api.undoMerge(p.id))}>Undo</button></div>;
          })}
        </>
      )}
    </section>
  );
}

function ResetButton({ id, onDone }: { id: string; onDone: () => Promise<void> }) {
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  async function go() {
    setBusy(true); setMsg("");
    try {
      const { cleared } = await api.reset(id);
      setMsg(`Cleared ${cleared.candidates ?? 0} candidates' results.`);
      setAsking(false);
      await onDone();
    } catch (e) { setMsg((e as Error).message); } finally { setBusy(false); }
  }
  return (
    <div style={{ marginTop: 12 }}>
      {!asking && <button className="link-btn" onClick={() => setAsking(true)}>Reset this position…</button>}
      {asking && (
        <div className="banner error">
          <strong>Start this position over?</strong> This clears every candidate's details, ranking, duplicate decisions and the map for this position.
          The CV files and the hiring criteria are not touched, and reading the CVs again starts from scratch (which takes the same time again).
          <div className="row"><button className="primary" disabled={busy} onClick={go}>{busy ? "Resetting…" : "Yes, reset"}</button><button disabled={busy} onClick={() => setAsking(false)}>Cancel</button></div>
        </div>
      )}
      {msg && <div className="muted small">{msg}</div>}
    </div>
  );
}

const STATE_TEXT: Record<string, string> = { scanning: "in progress or interrupted", ready: "finished", paused: "paused", failed: "failed", reset: "cleared by a reset" };

function UploadHistory({ uploads }: { uploads: Upload[] }) {
  if (!uploads.length) return null;
  return (
    <details style={{ marginTop: 10 }}>
      <summary className="muted small">Upload history ({uploads.length})</summary>
      <table style={{ marginTop: 6 }}>
        <thead><tr><th>When</th><th>Started by</th><th>From</th><th>Files</th><th>Status</th></tr></thead>
        <tbody>
          {uploads.map((u) => (
            <tr key={u.id}><td>{new Date(u.at).toLocaleString()}</td><td>{u.by.name}</td>
              <td><div className="cell" title={u.address} style={{ maxWidth: 260 }}>{u.address}</div></td><td>{u.files}</td><td>{STATE_TEXT[u.state] ?? u.state}</td></tr>
          ))}
        </tbody>
      </table>
    </details>
  );
}
