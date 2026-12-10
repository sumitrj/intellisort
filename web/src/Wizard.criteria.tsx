import { useState } from "react";
import { api, ParamSpec, ParamType, RuleKind, RuleSpec, StoredRule } from "./api";
import type { StepProps } from "./Wizard";

const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");

// ───────── Details to look for ─────────
type PRow = ParamSpec & { selected: boolean; why?: string; reuse?: boolean };

export function Details({ pos, set, next, busy, run }: StepProps) {
  const [rows, setRows] = useState<PRow[]>(pos.draft.parameters.map((p) => ({ ...p, selected: true })));
  const [note, setNote] = useState("");
  const patch = (i: number, v: Partial<PRow>) => setRows((r) => r.map((x, j) => (j === i ? { ...x, ...v } : x)));

  async function suggest() {
    const out = await run(() => api.suggestParams(pos.role.id));
    if (!out) return;
    const have = new Set(rows.map((r) => r.key));
    const fresh = out.filter((s) => !have.has(s.key)).map((s) => ({ ...s, selected: false }));
    setRows((r) => [...r, ...fresh]);
    setNote(fresh.length ? `${fresh.length} suggestions added below. Tick the ones you want.` : "No new suggestions.");
  }
  async function save() {
    const chosen = rows.filter((r) => r.selected).map((r) => ({ ...r, key: r.key || slug(r.name) }));
    if (!chosen.length) return run(async () => { throw new Error("Tick at least one detail."); });
    const p = await run(() => api.saveParams(pos.role.id, chosen.map(({ key, name, description, type, extraction_hint }) => ({ key, name, description, type, extraction_hint: extraction_hint || null }))));
    if (p) { set(p); next(); }
  }

  return (
    <section className="card">
      <div className="row between">
        <div><h2>Details to look for</h2><p className="muted">What Sieve should find in every CV. Tick the ones you want, and edit the wording.</p></div>
        <button disabled={busy} onClick={suggest}>{busy ? "Thinking…" : "✨ Suggest from the job description"}</button>
      </div>
      {note && <p className="muted small">{note}</p>}
      {rows.map((r, i) => (
        <div key={r.key || i} className={`item ${r.selected ? "on" : ""}`}>
          <input type="checkbox" checked={r.selected} onChange={(e) => patch(i, { selected: e.target.checked })} />
          <div className="grow">
            <div className="row">
              <input className="grow" placeholder="Name, e.g. Years of experience" value={r.name} onChange={(e) => patch(i, { name: e.target.value })} />
              <select value={r.type} onChange={(e) => patch(i, { type: e.target.value as ParamType })}>
                <option value="text">Text</option><option value="number">Number</option><option value="list">List</option>
              </select>
              {r.reuse && <span className="badge">From library</span>}
            </div>
            <input placeholder="What exactly to look for" value={r.description} onChange={(e) => patch(i, { description: e.target.value })} />
            {r.why && <div className="muted small">{r.why}</div>}
          </div>
        </div>
      ))}
      <div className="row">
        <button onClick={() => setRows((r) => [...r, { key: "", name: "", description: "", type: "text", extraction_hint: null, selected: true }])}>+ Add your own</button>
        {rows.some((r) => !r.selected) && <button className="link-btn" onClick={() => setRows((r) => r.map((x) => ({ ...x, selected: true })))}>Tick all</button>}
      </div>
      <div className="row end"><button className="primary" disabled={busy} onClick={save}>Save and continue</button></div>
    </section>
  );
}

// ───────── What matters most ─────────
const KINDS: Record<RuleKind, string> = { must_have: "Must have", weight: "Adds points", tiebreaker: "Breaks ties" };
const OPS: Record<string, string> = { ">=": "is at least", "<=": "is at most", "==": "equals", contains_any: "includes any of", contains_all: "includes all of" };
type RRow = { kind: RuleKind; param: string; op: string; value: string; score: string; selected: boolean; why?: string };

const show = (v: unknown) => (Array.isArray(v) ? v.join(", ") : String(v));
const fromStored = (r: StoredRule, selected: boolean): RRow => ({ kind: r.kind, param: r.condition.param, op: r.condition.op, value: show(r.condition.value), score: r.effect.score != null ? String(r.effect.score) : "", selected, why: r.why });

function toSpec(r: RRow): RuleSpec {
  const list = r.op.startsWith("contains");
  const value = list ? r.value.split(",").map((s) => s.trim()).filter(Boolean) : r.value.trim() !== "" && !isNaN(Number(r.value)) ? Number(r.value) : r.value.trim();
  if (!list && (r.op === ">=" || r.op === "<=") && typeof value !== "number") throw new Error(`"${r.value}" must be a number for "${OPS[r.op]}".`);
  return { kind: r.kind, param: r.param, op: r.op, value, score: r.kind === "weight" ? Number(r.score) || 1 : null };
}

export function Priorities({ pos, set, next, busy, run }: StepProps) {
  const params = pos.draft.parameters;
  const [rows, setRows] = useState<RRow[]>(pos.draft.rules.map((r) => fromStored(r, true)));
  const [note, setNote] = useState("");
  const patch = (i: number, v: Partial<RRow>) => setRows((r) => r.map((x, j) => (j === i ? { ...x, ...v } : x)));
  if (!params.length) return <section className="card"><p>Choose the details to look for first.</p><a href={`#/p/${pos.role.id}/details`}>Go to details</a></section>;

  async function suggest() {
    const out = await run(() => api.suggestRules(pos.role.id));
    if (!out) return;
    setRows((r) => [...r, ...out.map((o) => fromStored(o, false))]);
    setNote(`${out.length} suggestions added below. Tick the ones you want.`);
  }
  async function save() {
    const p = await run(async () => api.saveRules(pos.role.id, rows.filter((r) => r.selected).map(toSpec)));
    if (p) { set(p); next(); }
  }
  return (
    <section className="card">
      <div className="row between">
        <div><h2>What matters most</h2><p className="muted">How candidates are ranked. Optional, but this is what puts the best ones on top.</p></div>
        <button disabled={busy} onClick={suggest}>{busy ? "Thinking…" : "✨ Suggest from the job description"}</button>
      </div>
      {note && <p className="muted small">{note}</p>}
      {rows.map((r, i) => (
        <div key={i} className={`item ${r.selected ? "on" : ""}`}>
          <input type="checkbox" checked={r.selected} onChange={(e) => patch(i, { selected: e.target.checked })} />
          <div className="grow">
            <div className="row wrap">
              <select value={r.kind} onChange={(e) => patch(i, { kind: e.target.value as RuleKind })}>{Object.entries(KINDS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
              <select value={r.param} onChange={(e) => patch(i, { param: e.target.value })}>{params.map((p) => <option key={p.key} value={p.key}>{p.name}</option>)}</select>
              <select value={r.op} onChange={(e) => patch(i, { op: e.target.value })}>{Object.entries(OPS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
              <input className="grow" placeholder={r.op.startsWith("contains") ? "comma separated" : "value"} value={r.value} onChange={(e) => patch(i, { value: e.target.value })} />
              {r.kind === "weight" && <input className="num" title="Points" placeholder="pts" value={r.score} onChange={(e) => patch(i, { score: e.target.value })} />}
            </div>
            {r.why && <div className="muted small">{r.why}</div>}
          </div>
        </div>
      ))}
      <div className="row">
        <button onClick={() => setRows((r) => [...r, { kind: "weight", param: params[0].key, op: ">=", value: "", score: "1", selected: true }])}>+ Add a rule</button>
      </div>
      <div className="row end"><button className="primary" disabled={busy} onClick={save}>Save and continue</button></div>
    </section>
  );
}
