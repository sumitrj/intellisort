import { useCallback, useEffect, useRef, useState } from "react";
import { api, NewCategory, Proposal, TCategory, TLive, TMatch, TSnapshot, TTurn } from "./api";
import { HeatResults, LiveLadder, StandingsLive } from "./Standings";
import { Arena3D, SceneFrame } from "./three/Scene";

type State = { snap: TSnapshot; live: Record<string, TLive>; tick: number };
type Ev = { type: string; [k: string]: any }; // eslint-disable-line @typescript-eslint/no-explicit-any

const clean = (t: string) => t.replace(/SCORES:.*$/im, "").trim();
const when = (s?: string) => (s ? new Date(s).toLocaleString() : "");

/** Applies one live event to what is on screen. Returns "reload" when something unknown arrived. */
function apply(st: State, e: Ev): State | "reload" {
  const { snap, live } = st;
  const known = (id: string) => snap.matches.some((m) => m.id === id);
  const upd = (id: string, f: (m: TMatch) => TMatch) => ({ ...st, snap: { ...snap, matches: snap.matches.map((m) => (m.id === id ? f(m) : m)) } });
  switch (e.type) {
    case "turn_start": return known(e.turn.match_id) ? { ...st, live: { ...live, [e.turn.id]: { ...e.turn, text: "" } } } : "reload";
    case "delta": { const t = live[e.turn_id]; return t ? { ...st, live: { ...live, [e.turn_id]: { ...t, text: t.text + e.text } } } : st; }
    case "turn_end": {
      const { [e.turn.id]: _gone, ...rest } = live; // eslint-disable-line @typescript-eslint/no-unused-vars
      const next = { ...st, live: rest };
      if (!known(e.turn.match_id)) return "reload";
      return { ...next, ...upd(e.turn.match_id, (m) => ({ ...m, turns: [...m.turns.filter((t) => t.id !== e.turn.id), e.turn as TTurn].sort((a, b) => a.seq - b.seq) })), live: rest };
    }
    case "score": return known(e.match_id) ? upd(e.match_id, (m) => ({ ...m, scores: { ...m.scores, [e.category_id]: { a: e.a, b: e.b, winner: e.winner } } })) : "reload";
    case "match": return known(e.match.id) ? upd(e.match.id, (m) => ({ ...m, ...e.match })) : "reload";
    case "tournament": return { ...st, snap: { ...snap, tournament: { ...snap.tournament, status: e.status, winner_application_id: e.winner_application_id ?? snap.tournament.winner_application_id } } };
    case "standings": return { ...st, tick: st.tick + 1 };   // a match added evidence: the ranking refetches
    case "stage": case "criteria": case "judgement": return "reload";
    default: return st;
  }
}

function useTournament(tid: string) {
  const [st, setSt] = useState<State | null>(null);
  const [err, setErr] = useState("");
  const [nonce, setNonce] = useState(0);
  const ref = useRef<State | null>(null);
  const put = (s: State) => { ref.current = s; setSt(s); };
  const load = useCallback(async () => { const s = await api.tournament(tid); put({ snap: s, live: s.live, tick: (ref.current?.tick ?? 0) + 1 }); return s; }, [tid]);

  useEffect(() => {
    let es: EventSource | null = null, dead = false;
    (async () => {
      try {
        const s = await load();
        if (dead || s.tournament.status !== "running") return;
        es = new EventSource(`/api/tournaments/${tid}/events?after=${s.seq}`);
        es.onmessage = (m) => {
          const e: Ev = JSON.parse(m.data);
          if (e.type === "end") { es?.close(); load().catch(() => undefined); return; }
          if (!ref.current) return;
          const r = apply(ref.current, e);
          if (r === "reload") load().catch(() => undefined); else put(r);
        };
      } catch (e) { setErr((e as Error).message); }
    })();
    return () => { dead = true; es?.close(); };
  }, [tid, load, nonce]);

  return { st, err, reload: load, restart: () => setNonce((n) => n + 1) };
}

export default function Arena({ tid, roleId, base = "tournaments" }: { tid: string; roleId: string; base?: "tournaments" | "compare" | "competitions" }) {
  const { st, err, reload, restart } = useTournament(tid);
  const [sel, setSel] = useState<string | null>(null);
  const [problem, setProblem] = useState("");
  if (!st) return err ? <div className="banner error">{err}</div> : <p className="muted">Loading…</p>;
  const { snap, live } = st;
  const t = snap.tournament;
  const liveMatches = snap.matches.filter((m) => m.state === "live");
  const auto = liveMatches[0] ?? snap.matches[snap.matches.length - 1];
  const match = snap.matches.find((m) => m.id === sel) ?? auto;
  const unapplied = snap.matches.reduce((n, m) => n + m.judgements.filter((j) => j.applied_in_version === null).length, 0);
  const champion = snap.entrants.find((e) => e.application_id === t.winner_application_id);

  async function resume() { setProblem(""); try { await api.runTournament(tid); restart(); } catch (e) { setProblem((e as Error).message); } }

  return (
    <>
      <a className="muted small" href={`#/p/${roleId}/${base}`}>← All {base === "compare" ? "comparisons" : base === "competitions" ? "competitions" : "tournaments"}</a>
      <div className="row between">
        <div><h2 style={{ margin: "4px 0" }}>{t.name}</h2>
          <div className="muted small">Started by {t.by}, {when(t.at)} · {snap.entrants.length} candidates · criteria v{t.criteria_version}</div></div>
        <span className={`badge ${t.status === "done" ? "ok" : ""}`}>{t.status === "running" ? <><span className="livedot" /> live · {liveMatches.length} match{liveMatches.length === 1 ? "" : "es"} playing</> : t.status}</span>
      </div>
      {(err || problem) && <div className="banner error">{err || problem}</div>}
      {(t.status === "interrupted" || t.status === "failed") && <div className="banner error">This tournament stopped before it finished. <button onClick={resume}>Resume</button> Finished matches are kept.</div>}
      {champion && <div className="banner ok"><strong>🏆 {champion.name}</strong> wins the tournament.</div>}

      <StandingsLive tid={tid} tick={st.tick} open={t.kind === "compare" || t.kind === "competition"} />
      {snap.competition && <HeatResults heats={snap.competition.heats} size={snap.competition.match_size} advance={snap.competition.advance} />}
      <CriteriaCard snap={snap} unapplied={unapplied} reload={reload} />

      <div className="arena">
        <div><LiveLadder tid={tid} tick={st.tick} /><Bracket snap={snap} live={live} selected={match?.id} onSelect={setSel} /></div>
        {match ? <MatchView key={match.id} snap={snap} live={live} match={match} reload={reload} /> : <p className="muted">Waiting for the first match…</p>}
      </div>
    </>
  );
}

// ───────── criteria and the update operation ─────────
function CriteriaCard({ snap, unapplied, reload }: { snap: TSnapshot; unapplied: number; reload: () => Promise<unknown> }) {
  const t = snap.tournament;
  const cats = snap.categories[t.criteria_version] ?? [];
  const [prop, setProp] = useState<Proposal | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  async function propose() { setBusy(true); setErr(""); try { setProp(await api.proposeCriteria(t.id)); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); } }
  async function accept() {
    if (!prop) return; setBusy(true); setErr("");
    try { await api.reviseCriteria(t.id, { criteria: prop.criteria, categories: prop.categories, note: `Revised from ${prop.feedback.length} judgement(s): ${prop.rationale}`.slice(0, 400) }); setProp(null); await reload(); }
    catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }
  const patch = (i: number, v: Partial<NewCategory>) => prop && setProp({ ...prop, categories: prop.categories.map((c, j) => (j === i ? { ...c, ...v } : c)) });

  return (
    <section className="card">
      <div className="row between">
        <div><h3 style={{ margin: 0 }}>Criteria · v{t.criteria_version}</h3><p style={{ margin: "4px 0" }}>{t.criteria}</p></div>
        <div style={{ textAlign: "right" }}>
          <button disabled={busy || unapplied === 0} onClick={propose} title="Your judgements of finished matches are feedback for the criteria">{busy ? "Thinking…" : `Update criteria from my judgements (${unapplied})`}</button>
        </div>
      </div>
      <div className="chips">{cats.map((c) => <span key={c.id} className="chip" title={c.focus}>{c.name} ×{c.weight}</span>)}</div>
      {err && <div className="banner error">{err}</div>}
      {snap.versions.length > 1 && (
        <details><summary className="muted small">Criteria history ({snap.versions.length} versions)</summary>
          {snap.versions.slice().reverse().map((v) => <div key={v.version} className="small" style={{ margin: "6px 0" }}><strong>v{v.version}</strong> · {v.by}, {when(v.at)}{v.note && <> · <span className="muted">{v.note}</span></>}<div>{v.criteria}</div></div>)}
        </details>
      )}
      {prop && (
        <div className="item on" style={{ display: "block", marginTop: 10 }}>
          <strong>Proposed update</strong>
          <p className="small">{prop.rationale}</p>
          <div className="small muted">Your judgements used:</div>
          <ul className="small">{prop.feedback.map((f) => <li key={f.id}>{f.match} · {f.scope}: you picked <strong>{f.person_picked}</strong>, the judges picked {f.ai_picked} ({f.ai_scores}){f.note && <> — “{f.note}”</>}</li>)}</ul>
          <label>Criteria<textarea rows={3} value={prop.criteria} onChange={(e) => setProp({ ...prop, criteria: e.target.value })} /></label>
          <div className="small muted">Was: {prop.from.criteria}</div>
          {prop.categories.map((c, i) => (
            <div key={i} className="row" style={{ margin: "6px 0" }}>
              <input className="grow" value={c.name} onChange={(e) => patch(i, { name: e.target.value })} />
              <select value={c.weight} onChange={(e) => patch(i, { weight: Number(e.target.value) })}><option value={1}>×1</option><option value={2}>×2</option><option value={3}>×3</option></select>
              <input className="grow" value={c.focus} onChange={(e) => patch(i, { focus: e.target.value })} />
            </div>
          ))}
          <p className="muted small">This creates criteria v{prop.from.version + 1}. Matches already played keep v{prop.from.version}; matches that have not started use the new version.</p>
          <div className="row"><button className="primary" disabled={busy} onClick={accept}>Accept as v{prop.from.version + 1}</button><button onClick={() => setProp(null)}>Discard</button></div>
        </div>
      )}
    </section>
  );
}

// ───────── bracket ─────────
function Bracket({ snap, live, selected, onSelect }: { snap: TSnapshot; live: Record<string, TLive>; selected?: string; onSelect: (id: string) => void }) {
  const rounds = [...new Set(snap.matches.map((m) => m.round))].sort();
  const liveIn = (m: TMatch) => Object.values(live).some((l) => l.match_id === m.id);
  return (
    <aside className="bracket">
      {rounds.map((r) => (
        <div key={r}><div className="muted small" style={{ margin: "8px 0 4px" }}>{snap.tournament.kind === "competition" ? `Stage ${r}` : snap.matches.find((m) => m.round === r)?.label}</div>
          {snap.matches.filter((m) => m.round === r).map((m) => (
            <button key={m.id} className={`mcard ${selected === m.id ? "sel" : ""}`} onClick={() => onSelect(m.id)}>
              <span className={m.winner_application_id === m.a.application_id ? "won" : ""}>{m.a.name}{m.a_total != null && <b> {m.a_total}</b>}</span>
              <span className={m.winner_application_id === m.b.application_id ? "won" : ""}>{m.b.name}{m.b_total != null && <b> {m.b_total}</b>}</span>
              <span className="muted small">{snap.tournament.kind === "competition" && m.heat ? `Heat ${m.heat} · ` : ""}{m.state === "live" ? <><span className="livedot" /> {liveIn(m) ? "speaking…" : "live"}</> : m.state === "failed" ? "failed" : m.state === "pending" ? "waiting" : "finished"}</span>
            </button>
          ))}</div>
      ))}
      {rounds.length === 0 && <p className="muted small">Starting…</p>}
    </aside>
  );
}

// ───────── one match ─────────
function MatchView({ snap, live, match, reload }: { snap: TSnapshot; live: Record<string, TLive>; match: TMatch; reload: () => Promise<unknown> }) {
  const cats = snap.categories[match.criteria_version] ?? snap.categories[snap.tournament.criteria_version] ?? [];
  const catName = (id: string | null) => cats.find((c) => c.id === id)?.name ?? "";
  const partial = Object.values(live).filter((l) => l.match_id === match.id);
  const turns: (TTurn | (TLive & { live: true }))[] = [...match.turns, ...partial.map((p) => ({ ...p, live: true as const }))].sort((a, b) => a.seq - b.seq);
  const bottom = useRef<HTMLDivElement>(null);
  const [follow, setFollow] = useState(true);
  const [stage3d, setStage3d] = useState(false);
  useEffect(() => { if (follow) bottom.current?.scrollIntoView({ block: "nearest" }); }, [turns.length, partial.map((p) => p.text.length).join(), follow]);

  const judgeLive = (c: TCategory) => partial.find((p) => p.speaker === "judge" && p.category_id === c.id);
  const verdict = (c: TCategory) => match.turns.find((t) => t.speaker === "judge" && t.category_id === c.id);

  return (
    <div className="match">
      <div className="scoreline">
        <div className="side sideA"><span className="muted small">Candidate A</span><strong>{match.a.name}</strong></div>
        <div className="vs"><b>{match.a_total ?? "–"}</b><span>vs</span><b>{match.b_total ?? "–"}</b></div>
        <div className="side sideB"><span className="muted small">Candidate B</span><strong>{match.b.name}</strong></div>
      </div>
      {match.state === "failed" && <div className="banner error">This match failed: {match.error}. Resume the tournament to replay it.</div>}
      {match.state === "done" && match.summary && <p className="commentary">🎙 {match.summary}</p>}

      <h3>Judges</h3>
      <div className="judges">
        {cats.map((c) => {
          const s = match.scores[c.id], l = judgeLive(c), v = verdict(c);
          return (
            <div key={c.id} className={`judge ${l ? "speaking" : ""}`}>
              <div className="row between" style={{ margin: 0 }}><strong>⚖ {c.name}</strong><span className="muted small">×{c.weight}</span></div>
              <div className="muted small">{c.focus}</div>
              {s ? <div className="bars"><Bar side="A" v={s.a} /><Bar side="B" v={s.b} /></div> : <div className="muted small">{l ? "deliberating…" : "watching"}</div>}
              {(l || v) && <p className="small judgetext">{clean(l ? l.text : v!.text)}{l && <span className="caret" />}</p>}
            </div>
          );
        })}
      </div>

      <div className="row between" style={{ margin: "10px 0 0" }}><h3 style={{ margin: 0 }}>The match</h3>
        <button onClick={() => setStage3d(!stage3d)}>{stage3d ? "Hide the 3D stage" : "▶ 3D stage"}</button></div>
      {stage3d && <SceneFrame height={520}><Arena3D snap={snap} live={live} match={match} /></SceneFrame>}
      <div className="transcript" onScroll={(e) => { const el = e.currentTarget; setFollow(el.scrollHeight - el.scrollTop - el.clientHeight < 60); }}>
        {turns.length === 0 && <p className="muted small">{match.state === "pending" ? "Waiting for a free judge panel…" : "The commentator is warming up…"}</p>}
        {turns.map((t) => <Turn key={t.id} t={t} match={match} cat={catName(t.category_id)} />)}
        <div ref={bottom} />
      </div>
      {!follow && <button className="link-btn" onClick={() => { setFollow(true); bottom.current?.scrollIntoView(); }}>↓ Follow live</button>}

      {match.state === "done" && <YourJudgement match={match} cats={cats} reload={reload} />}
    </div>
  );
}

function Bar({ side, v }: { side: "A" | "B"; v: number }) {
  return <div className="bar2"><span className="muted small">{side}</span><div><i className={`side${side}`} style={{ width: `${v * 10}%` }} /></div><b className="small">{v}</b></div>;
}

function Turn({ t, match, cat }: { t: TTurn | (TLive & { live: true }); match: TMatch; cat: string }) {
  const isLive = "live" in t;
  const who = t.speaker === "A" ? `A · ${match.a.name}` : t.speaker === "B" ? `B · ${match.b.name}` : t.speaker === "judge" ? `Judge · ${cat}` : "Commentator";
  const total = "quotes_total" in t ? t.quotes_total : 0, ok = "quotes_verified" in t ? t.quotes_verified : 0;
  return (
    <div className={`turn t-${t.speaker}`}>
      <div className="who">{t.speaker === "commentator" ? "🎙 " : t.speaker === "judge" ? "⚖ " : ""}<span>{who}</span>{cat && t.speaker !== "judge" && <span className="muted small"> · {cat}</span>}</div>
      <div>{clean(t.text)}{isLive && <span className="caret" />}</div>
      {total > 0 && <div className={`small ${ok === total ? "okmsg" : "errmsg"}`}>{ok === total ? `✓ ${ok}/${total} quotes found in the CV` : `⚠ only ${ok} of ${total} quotes found in the CV`}</div>}
    </div>
  );
}

// ───────── the person's own judgement ─────────
function YourJudgement({ match, cats, reload }: { match: TMatch; cats: TCategory[]; reload: () => Promise<unknown> }) {
  const [scope, setScope] = useState<string>("");
  const [pick, setPick] = useState<"A" | "B" | "tie" | "">("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  async function save() {
    if (!pick) return; setBusy(true); setErr("");
    try { await api.judge(match.id, { pick, note, category_id: scope || null }); setPick(""); setNote(""); await reload(); }
    catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }
  const aiPick = (m: TMatch) => (m.winner_application_id === m.a.application_id ? "A" : "B");
  return (
    <section className="card" style={{ marginTop: 12 }}>
      <h3 style={{ marginTop: 0 }}>Your judgement</h3>
      <p className="muted small">The judges picked <strong>{aiPick(match)}</strong>. Say who you would pick and why. This is feedback: later you can use it to update the criteria.</p>
      <div className="row wrap">
        <select value={scope} onChange={(e) => setScope(e.target.value)}><option value="">The match overall</option>{cats.map((c) => <option key={c.id} value={c.id}>Category: {c.name}</option>)}</select>
        {(["A", "tie", "B"] as const).map((p) => <button key={p} className={pick === p ? "primary" : ""} onClick={() => setPick(p)}>{p === "tie" ? "Tie" : `${p} · ${p === "A" ? match.a.name : match.b.name}`}</button>)}
      </div>
      <textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Why? e.g. B led a real incident; that matters more than tool breadth." />
      {err && <div className="banner error">{err}</div>}
      <div className="row"><button className="primary" disabled={!pick || busy} onClick={save}>Save my judgement</button></div>
      {match.judgements.map((j) => (
        <div key={j.id} className="small" style={{ margin: "6px 0" }}>
          <span className="pill">{j.category_id ? cats.find((c) => c.id === j.category_id)?.name : "Overall"}: {j.pick}</span> {j.by} · {when(j.at)}{j.note && <> — “{j.note}”</>}
          {j.applied_in_version ? <span className="muted"> · used in criteria v{j.applied_in_version}</span> : <span className="muted"> · not yet used</span>}
        </div>
      ))}
    </section>
  );
}
