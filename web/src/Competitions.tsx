import { useEffect, useMemo, useState } from "react";
import { api, Column, CompetitionPreview, Position, SelectionRule, SelectionSpec, TListItem } from "./api";
import Arena from "./Arena";
import { CriteriaFields, CriteriaState } from "./Tournaments";

const TIERS: [string, string][] = [["strong", "Strong fit"], ["possible", "Possible fit"], ["unlikely", "Unlikely fit"], ["unranked", "Not ranked"]];
const OPS: Record<string, string> = { ">=": "is at least", "<=": "is at most", "==": "equals", contains_any: "includes any of", contains_all: "includes all of" };
const EMPTY: SelectionSpec = { tiers: [], top: null, clear_only: false, rules: [], include: [], exclude: [] };

export default function Competitions({ pos, sub }: { pos: Position; sub: string | null }) {
  const id = pos.role.id;
  if (!pos.role.current_lens_id) return <section className="card"><h2>Competitions</h2><p>Freeze the hiring criteria and read some CVs first.</p><a href={`#/p/${id}/review`}>Go to review &amp; freeze</a></section>;
  if (sub && sub !== "new") return <Arena tid={sub} roleId={id} base="competitions" />;
  return <Home id={id} hosting={sub === "new"} />;
}

function Home({ id, hosting }: { id: string; hosting: boolean }) {
  const [items, setItems] = useState<TListItem[] | null>(null);
  useEffect(() => { api.tournaments(id).then((l) => setItems(l.filter((t) => t.kind === "competition"))).catch(() => setItems([])); }, [id]);
  return (
    <>
      <div className="row between">
        <div><h2 style={{ margin: 0 }}>Competitions</h2><p className="muted">Host a competition: choose who may enter, how many candidates meet in each match group, and how the matches are judged.</p></div>
        {!hosting && <a href={`#/p/${id}/competitions/new`}><button className="primary">Host a competition</button></a>}
      </div>
      {hosting && <Host id={id} />}
      {items?.length === 0 && !hosting && <p className="muted">No competitions yet.</p>}
      <div className="list">{items?.map((t) => (
        <a key={t.id} className="card link" href={`#/p/${id}/competitions/${t.id}`}>
          <div><strong>{t.name}</strong><div className="muted small">{t.entrants} entrants · {t.played} matches played · by {t.by}, {new Date(t.at).toLocaleString()}</div></div>
          <span className={`badge ${t.status === "done" ? "ok" : ""}`}>{t.status === "running" ? "● live" : t.status}</span>
        </a>))}</div>
    </>
  );
}

function Host({ id }: { id: string }) {
  const [err, setErr] = useState("");
  const [cols, setCols] = useState<Column[]>([]);
  const [sel, setSel] = useState<SelectionSpec>(EMPTY);
  const [size, setSize] = useState(2);
  const [adv, setAdv] = useState(1);
  const [form, setForm] = useState<CriteriaState>({ criteria: "", cats: [], exchanges: 1 });
  const [name, setName] = useState("");
  const [prev, setPrev] = useState<CompetitionPreview | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { api.candidates(id).then((c) => setCols(c.columns)).catch(() => setCols([])); }, [id]);
  const catsReady = form.criteria.trim() !== "" && form.cats.length > 0 && form.cats.every((c) => c.name.trim() && c.focus.trim());
  const spec = useMemo(() => sel, [sel]);

  // The field, the stages and what is already known update as the rules change.
  useEffect(() => {
    const body = { selection: spec, match_size: size, advance: adv, ...(catsReady ? { criteria: form.criteria, categories: form.cats, exchanges: form.exchanges } : {}) };
    const t = setTimeout(() => { api.competitionPreview(id, body).then((p) => { setPrev(p); setErr(""); }).catch((e) => setErr(e.message)); }, 500);
    return () => clearTimeout(t);
  }, [id, spec, size, adv, catsReady, form]);

  const set = (v: Partial<SelectionSpec>) => setSel({ ...sel, ...v });
  const toggleTier = (t: string) => set({ tiers: sel.tiers.includes(t) ? sel.tiers.filter((x) => x !== t) : [...sel.tiers, t] });
  const patchRule = (i: number, v: Partial<SelectionRule>) => set({ rules: sel.rules.map((r, j) => (j === i ? { ...r, ...v } : r)) });
  const ruleSpec = (): SelectionSpec => ({ ...sel, rules: sel.rules.filter((r) => String(r.value).trim() !== "").map((r) => ({ ...r, value: r.op.startsWith("contains") ? String(r.value).split(",").map((x) => x.trim()).filter(Boolean) : r.op === "==" ? r.value : Number(r.value) })) });
  useEffect(() => { /* rules are sent in their typed form */ }, []);
  const safeSpec = useMemo(() => ruleSpec(), [sel]); // eslint-disable-line react-hooks/exhaustive-deps

  async function start() {
    setBusy(true); setErr("");
    try { const r = await api.startCompetition(id, { name: name.trim() || null, selection: safeSpec, match_size: size, advance: adv, criteria: form.criteria, categories: form.cats, exchanges: form.exchanges }); location.hash = `#/p/${id}/competitions/${r.id}`; }
    catch (e) { setErr((e as Error).message); setBusy(false); }
  }
  const plan = prev?.plan ?? [];
  const ready = (prev?.selected.length ?? 0) >= 2 && catsReady;

  return (
    <section className="card">
      <h2>Host a competition</h2>
      {err && <div className="banner error">{err}</div>}

      <h3>1. Who may enter?</h3>
      <label className="row" style={{ margin: "6px 0", fontWeight: 600 }}>
        <input type="checkbox" style={{ width: "auto" }} checked={sel.clear_only} onChange={(e) => set({ clear_only: e.target.checked })} />
        Clear only: candidates whose details were read, double-checked, and have nothing to review
        {prev && <span className="muted small">({prev.clear_total} of {prev.pool_total} are clear)</span>}
      </label>
      <div className="row wrap"><span className="muted small">Fit:</span>{TIERS.map(([t, l]) => <button key={t} className={sel.tiers.includes(t) ? "primary" : ""} onClick={() => toggleTier(t)}>{l}</button>)}<span className="muted small">{sel.tiers.length ? "" : "any fit"}</span></div>
      {sel.rules.map((r, i) => (
        <div key={i} className="row wrap">
          <select value={r.param} onChange={(e) => patchRule(i, { param: e.target.value })}><option value="">Detail…</option>{cols.map((c) => <option key={c.key} value={c.key}>{c.name}</option>)}</select>
          <select value={r.op} onChange={(e) => patchRule(i, { op: e.target.value })}>{Object.entries(OPS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
          <input className="grow" placeholder={r.op.startsWith("contains") ? "comma separated" : "value"} value={String(r.value)} onChange={(e) => patchRule(i, { value: e.target.value })} />
          <button className="link-btn" onClick={() => set({ rules: sel.rules.filter((_, j) => j !== i) })}>Remove</button>
        </div>
      ))}
      <div className="row">
        <button onClick={() => set({ rules: [...sel.rules, { param: cols[0]?.key ?? "", op: ">=", value: "" }] })} disabled={!cols.length}>+ Add a rule</button>
        <label className="row" style={{ margin: 0, fontWeight: 400 }}>Only the top <input type="number" min={2} style={{ width: 70 }} value={sel.top ?? ""} onChange={(e) => set({ top: e.target.value ? Number(e.target.value) : null })} placeholder="all" /> by rank</label>
      </div>
      <Field prev={prev} onAdd={(a) => set({ include: [...sel.include, a], exclude: sel.exclude.filter((x) => x !== a) })} onRemove={(a) => set({ exclude: [...sel.exclude, a], include: sel.include.filter((x) => x !== a) })} />

      <h3>2. Match size</h3>
      <div className="row wrap">
        <span className="muted small">Candidates in each match group:</span>
        {[2, 3, 4, 5, 6].map((k) => <button key={k} className={size === k ? "primary" : ""} onClick={() => { setSize(k); setAdv(Math.min(adv, k - 1)); }}>{k}</button>)}
        <span className="muted small">Go through from each group:</span>
        <select value={adv} onChange={(e) => setAdv(Number(e.target.value))}>{Array.from({ length: size - 1 }, (_, i) => i + 1).map((n) => <option key={n} value={n}>{n}</option>)}</select>
      </div>
      <p className="muted small">Everyone in a group faces everyone else. The best go through, and groups form again until the survivors fit in one final group. A size of 2 is a knockout.</p>
      {plan.length > 0 && (
        <table><thead><tr><th>Stage</th><th>Entering</th><th>Groups</th><th>Duels</th><th>Go through</th></tr></thead>
          <tbody>{plan.map((p) => <tr key={p.stage}><td>{p.final ? `${p.stage} (final)` : p.stage}</td><td>{p.entering}</td><td>{p.heats.join(" + ")}</td><td>{p.duels}</td><td>{p.final ? "winner" : p.advance}</td></tr>)}</tbody></table>
      )}
      {prev && plan.length > 0 && <p className="small muted">{prev.total_duels} duels in all{prev.cached_duels > 0 && `, ${prev.cached_duels} of the first stage already known from earlier matches`}. First stage: about {prev.minutes} min.</p>}

      <h3>3. How matches are judged</h3>
      <CriteriaFields roleId={id} picked={(prev?.selected ?? []).map((x) => x.application_id)} value={form} onChange={setForm} setErr={setErr} withLibrary />

      <h3>4. Start</h3>
      <div className="row"><input className="grow" placeholder="Name (optional)" value={name} onChange={(e) => setName(e.target.value)} /></div>
      <div className="row end"><button className="primary" disabled={!ready || busy} onClick={start}>{busy ? "Starting…" : `Start with ${prev?.selected.length ?? 0} entrants`}</button></div>
    </section>
  );
}

/** Who got in and who did not, with the reason; one click moves anyone across. */
function Field({ prev, onAdd, onRemove }: { prev: CompetitionPreview | null; onAdd: (id: string) => void; onRemove: (id: string) => void }) {
  if (!prev) return null;
  return (
    <div className="pair" style={{ marginTop: 10 }}>
      <div><strong>Entering ({prev.selected.length})</strong>
        <div className="small" style={{ maxHeight: 220, overflowY: "auto", width: "100%" }}>{prev.selected.map((r) => (
          <div key={r.application_id} className="row" style={{ margin: "2px 0" }}><span className="grow">{r.rank ? `#${r.rank} ` : ""}{r.name}{r.clear && <span className="okmsg"> ✓ clear</span>}{r.why[0] && <span className="muted"> · {r.why[0]}</span>}</span><button className="link-btn" onClick={() => onRemove(r.application_id)}>Remove</button></div>))}</div></div>
      <div><strong>Not entering ({prev.excluded.length})</strong>
        <div className="small" style={{ maxHeight: 220, overflowY: "auto", width: "100%" }}>{prev.excluded.map((r) => (
          <div key={r.application_id} className="row" style={{ margin: "2px 0" }}><span className="grow">{r.name}<span className="muted"> · {r.why[0]}</span></span><button className="link-btn" onClick={() => onAdd(r.application_id)}>Add</button></div>))}</div></div>
    </div>
  );
}
