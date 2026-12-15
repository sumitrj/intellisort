import { useEffect, useState } from "react";
import { api, Position } from "./api";
import { Details, Priorities } from "./Wizard.criteria";
import Candidates from "./Candidates";
import CandidateMap from "./Map";
import Compare from "./Compare";
import Competitions from "./Competitions";
import Tournaments from "./Tournaments";
import Browse from "./Browse";
import Groups from "./Groups";
import Results from "./Results";
import Screen from "./Screen";
import { usePool } from "./pool";
import { useQuery } from "./ui";
import { Email, Review } from "./Wizard.finish";

const STEPS = [
  { id: "jd", label: "Job description" },
  { id: "details", label: "Details to look for" },
  { id: "priorities", label: "What matters most" },
  { id: "email", label: "Email style" },
  { id: "review", label: "Review & freeze" },
] as const;

export type StepProps = { pos: Position; set: (p: Position) => void; next: () => void; busy: boolean; run: <T>(f: () => Promise<T>) => Promise<T | undefined> };

function done(pos: Position, id: string) {
  const d = pos.draft;
  return { jd: true, details: d.parameters.length > 0, priorities: d.rules.length > 0, email: !!d.prompt_template, review: !!pos.role.current_lens_id }[id];
}

const SETUP = ["jd", "details", "priorities", "email", "review"];
const TABS = [["browse", "Candidates"], ["groups", "Groups"], ["screen", "Screening"], ["results", "Results"]] as const;
const MORE = [["candidates", "Intake"], ["map", "3D map"], ["tournaments", "Tournaments"], ["compare", "Compare"], ["competitions", "Competitions"]] as const;

export default function Wizard({ id, step, sub }: { id: string; step: string; sub: string | null }) {
  const [pos, setPos] = useState<Position | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const qs = useQuery();
  const pool = usePool(id, qs.get("t"));
  useEffect(() => { api.get(id).then(setPos).catch((e) => setErr(e.message)); }, [id]);

  async function run<T>(f: () => Promise<T>) {
    setBusy(true); setErr("");
    try { return await f(); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }
  const setup = SETUP.includes(step);
  const idx = Math.max(0, STEPS.findIndex((s) => s.id === step));
  const next = () => { location.hash = `#/p/${id}/${STEPS[Math.min(idx + 1, STEPS.length - 1)].id}`; };
  if (!pos) return err ? <div className="banner error">{err}</div> : <p className="muted">Loading…</p>;

  const props: StepProps = { pos, set: setPos, next, busy, run };
  return (
    <>
      <a className="muted small" href="#/">← All positions</a>
      <div className="row between"><h1>{pos.role.title}</h1>{pos.role.current_lens_id && <span className="badge ok">Criteria frozen</span>}</div>
      <nav className="tabs">
        {TABS.map(([k, l]) => <a key={k} href={`#/p/${id}/${k}`} className={step === k ? "active" : ""}>{l}</a>)}
        <a href={`#/p/${id}/details`} className={setup ? "active" : ""}>Criteria</a>
        <span className="grow" />
        {MORE.map(([k, l]) => <a key={k} href={`#/p/${id}/${k}`} className={`more ${step === k ? "active" : ""}`}>{l}</a>)}
      </nav>
      {step === "browse" && <Browse pos={pos} pool={pool} />}
      {step === "groups" && <Groups pos={pos} pool={pool} />}
      {step === "screen" && <Screen pos={pos} pool={pool} />}
      {step === "results" && <Results pos={pos} pool={pool} />}
      {step === "candidates" && <Candidates pos={pos} />}
      {step === "map" && <CandidateMap pos={pos} />}
      {step === "tournaments" && <Tournaments pos={pos} sub={sub} />}
      {step === "compare" && <Compare pos={pos} sub={sub} />}
      {step === "competitions" && <Competitions pos={pos} sub={sub} />}
      {setup && (
        <nav className="stepper">
          {STEPS.map((s, i) => (
            <a key={s.id} href={`#/p/${id}/${s.id}`} className={i === idx ? "active" : ""}>
              <span className={`dot ${done(pos, s.id) ? "done" : ""}`}>{done(pos, s.id) ? "✓" : i + 1}</span>{s.label}
            </a>
          ))}
        </nav>
      )}
      {err && <div className="banner error">{err}</div>}
      {setup && STEPS[idx].id === "jd" && <JobDescription {...props} />}
      {setup && STEPS[idx].id === "details" && <Details {...props} />}
      {setup && STEPS[idx].id === "priorities" && <Priorities {...props} />}
      {setup && STEPS[idx].id === "email" && <Email {...props} />}
      {setup && STEPS[idx].id === "review" && <Review {...props} />}
    </>
  );
}

function JobDescription({ pos, set, next, busy, run }: StepProps) {
  const [body, setBody] = useState(pos.jd.body);
  const changed = body.trim() !== pos.jd.body.trim();
  return (
    <section className="card">
      <div className="row between"><h2>Job description</h2><span className="muted small">Version {pos.jd.version}</span></div>
      <textarea rows={14} value={body} onChange={(e) => setBody(e.target.value)} />
      {changed && <p className="muted small">Saving creates version {pos.jd.version + 1}. Earlier versions are kept.</p>}
      <div className="row">
        {changed && <button disabled={busy || body.trim().length < 20} onClick={async () => { const p = await run(() => api.saveJd(pos.role.id, body.trim())); if (p) set(p); }}>Save new version</button>}
        <button className="primary" disabled={busy || changed} onClick={next}>Continue</button>
      </div>
    </section>
  );
}
