import { useState } from "react";
import { api, ReviewRule } from "./api";
import type { StepProps } from "./Wizard";

export function Email({ pos, set, next, busy, run }: StepProps) {
  const [template, setTemplate] = useState(pos.draft.prompt_template ?? "");
  const [examples, setExamples] = useState<string[]>(pos.draft.prompt_examples);
  const [review, setReview] = useState<ReviewRule[]>(pos.draft.review_rules);
  async function save() {
    const p = await run(async () => {
      await api.savePrompt(pos.role.id, template.trim(), examples.filter((e) => e.trim()));
      return api.saveReview(pos.role.id, review.filter((r) => r.check_text.trim()));
    });
    if (p) { set(p); next(); }
  }
  return (
    <section className="card">
      <h2>Email style</h2>
      <p className="muted">How Sieve writes to candidates. Nothing is sent without a person approving it.</p>
      <label>Instructions for the writer
        <textarea rows={5} value={template} onChange={(e) => setTemplate(e.target.value)} placeholder="Write a short, warm email to {name} about the role. Mention one thing from their CV." />
      </label>
      <h3>Example emails <span className="muted small">(optional)</span></h3>
      {examples.map((ex, i) => (
        <div key={i} className="row top">
          <textarea className="grow" rows={4} value={ex} onChange={(e) => setExamples((x) => x.map((v, j) => (j === i ? e.target.value : v)))} />
          <button className="link-btn" onClick={() => setExamples((x) => x.filter((_, j) => j !== i))}>Remove</button>
        </div>
      ))}
      <button onClick={() => setExamples((x) => [...x, ""])}>+ Add an example</button>
      <h3>Checks before sending</h3>
      <p className="muted small">Emails that break a check are flagged for a person to review.</p>
      {review.map((r, i) => (
        <div key={i} className="row">
          <input className="grow" placeholder="e.g. Never mention salary" value={r.check_text} onChange={(e) => setReview((x) => x.map((v, j) => (j === i ? { ...v, check_text: e.target.value } : v)))} />
          <select value={r.severity} onChange={(e) => setReview((x) => x.map((v, j) => (j === i ? { ...v, severity: e.target.value as ReviewRule["severity"] } : v)))}>
            <option value="block">Must fix</option><option value="warn">Warn</option><option value="info">Note</option>
          </select>
          <button className="link-btn" onClick={() => setReview((x) => x.filter((_, j) => j !== i))}>Remove</button>
        </div>
      ))}
      <button onClick={() => setReview((x) => [...x, { check_text: "", severity: "block" }])}>+ Add a check</button>
      <div className="row end"><button className="primary" disabled={busy || template.trim().length < 10} onClick={save}>Save and continue</button></div>
    </section>
  );
}

export function Review({ pos, set, busy, run }: StepProps) {
  const d = pos.draft;
  const missing = [!d.parameters.length && "Choose at least one detail to look for.", !d.prompt_template && "Write the email style."].filter(Boolean) as string[];
  const [justFrozen, setJustFrozen] = useState<number | null>(null);
  async function freeze() {
    const lens = await run(() => api.freeze(pos.role.id));
    if (!lens) return;
    setJustFrozen(lens.version);
    set(await api.get(pos.role.id));
  }
  return (
    <section className="card">
      <h2>Review &amp; freeze</h2>
      <p className="muted">Freezing locks these hiring criteria as a numbered version. Every result will record the version that produced it. You can edit later and freeze a new version.</p>
      <dl>
        <dt>Job description</dt><dd>Version {pos.jd.version}</dd>
        <dt>Details to look for ({d.parameters.length})</dt><dd>{d.parameters.map((p) => p.name).join(" · ") || "—"}</dd>
        <dt>What matters most ({d.rules.length})</dt>
        <dd>{d.rules.length ? <ul>{d.rules.map((r, i) => <li key={i}>{r.kind === "must_have" ? "Must have" : r.kind === "weight" ? `+${r.effect.score ?? 1}` : "Tiebreaker"}: {r.condition.param} {r.condition.op} {Array.isArray(r.condition.value) ? r.condition.value.join(", ") : String(r.condition.value)}</li>)}</ul> : "—"}</dd>
        <dt>Email style</dt><dd>{d.prompt_template ?? "—"}</dd>
        <dt>Checks before sending ({d.review_rules.length})</dt><dd>{d.review_rules.map((r) => r.check_text).join(" · ") || "—"}</dd>
      </dl>
      {missing.map((m) => <div key={m} className="banner error">{m}</div>)}
      {justFrozen && <div className="banner ok">Hiring criteria v{justFrozen} frozen.</div>}
      <div className="row"><button className="primary" disabled={busy || missing.length > 0} onClick={freeze}>{busy ? "Freezing…" : pos.lens_versions.length ? "Freeze a new version" : "Freeze hiring criteria"}</button></div>
      {pos.lens_versions.length > 0 && (
        <><h3>Frozen versions</h3>
          <ul>{pos.lens_versions.map((v) => <li key={v.id}>v{v.version} · {new Date(v.frozen_at).toLocaleString()}</li>)}</ul></>
      )}
    </section>
  );
}
