import { useCallback, useEffect, useState } from "react";
import { api, MapCluster, MapPoint, MapView, Position, Tier } from "./api";
import { Galaxy3D, SceneFrame } from "./three/Scene";

const TIER: Record<string, string> = { strong: "Strong fit", possible: "Possible fit", unlikely: "Unlikely fit", unranked: "Not ranked" };
const RADIUS: Record<string, number> = { strong: 9, possible: 7, unlikely: 5, unranked: 6 };
const W = 640, H = 460, PAD = 28;

export default function CandidateMap({ pos }: { pos: Position }) {
  const id = pos.role.id;
  const [view, setView] = useState<MapView | null>(null);
  const [focus, setFocus] = useState<string | null>(null);
  const [hover, setHover] = useState<MapPoint | null>(null);
  const [busy, setBusy] = useState(false);
  const [mode, setMode] = useState<"2d" | "3d">("2d");
  const [err, setErr] = useState("");

  const load = useCallback(async () => { try { setView(await api.map(id)); } catch (e) { setErr((e as Error).message); } }, [id]);
  useEffect(() => { if (pos.role.current_lens_id) load(); }, [pos.role.current_lens_id, load]);

  async function build() {
    setBusy(true); setErr("");
    try { await api.buildMap(id, view?.state !== "none"); await load(); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }

  if (!pos.role.current_lens_id) return <section className="card"><h2>Map</h2><p>Freeze the hiring criteria and read some CVs first.</p><a href={`#/p/${id}/review`}>Go to review &amp; freeze</a></section>;
  if (!view) return err ? <div className="banner error">{err}</div> : <p className="muted">Loading…</p>;

  const colour = (cid: string) => `var(--c${Math.max(0, view.clusters.findIndex((c) => c.id === cid)) % 8})`;
  const px = (x: number) => PAD + x * (W - 2 * PAD), py = (y: number) => PAD + y * (H - 2 * PAD);
  const focused = view.clusters.find((c) => c.id === focus);

  return (
    <>
      <section className="card">
        <div className="row between">
          <div><h2>Candidate map</h2>
            <p className="muted">Candidates with similar CVs sit close together and share a colour. Bigger dots are better fits. Distance is only a guide: far apart does not always mean very different.</p></div>
          <div className="row" style={{ margin: 0 }}>
            <button className={mode === "2d" ? "primary" : ""} onClick={() => setMode("2d")}>Flat map</button>
            <button className={mode === "3d" ? "primary" : ""} onClick={() => setMode("3d")}>3D world</button>
          <button className="primary" disabled={busy || view.pool < 3} onClick={build}>{busy ? "Building…" : view.state === "none" ? "Build the map" : "Rebuild"}</button></div>
        </div>
        {err && <div className="banner error">{err}</div>}
        {view.pool < 3 && <p className="muted">Read at least 3 CVs to build a map.</p>}
        {view.state === "stale" && <div className="banner error">Candidates have changed since this map was built. Rebuild to include them.</div>}
        {view.state === "none" && view.pool >= 3 && <p className="muted">{view.pool} candidates are ready to be mapped. Naming the groups takes about a minute.</p>}

        {view.points.length > 0 && mode === "3d" && <SceneFrame height={560}><Galaxy3D view={view} focus={focus} onFocus={setFocus} /></SceneFrame>}
        {view.points.length > 0 && mode === "2d" && (
          <div className="mapbox">
            <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Candidate map" onClick={() => setFocus(null)}>
              {view.clusters.map((c) => {
                const top = Math.min(...view.points.filter((p) => p.cluster_id === c.id).map((p) => py(p.y)));   // sit above the group, never on a dot
                return <text key={c.id} x={Math.min(Math.max(px(c.x), 80), W - 80)} y={Math.max(top - 16, 14)} className="maplabel" opacity={focus && focus !== c.id ? 0.2 : 1} textAnchor="middle">{c.label}</text>;
              })}
              {view.points.map((p) => (
                <circle key={p.application_id} cx={px(p.x)} cy={py(p.y)} r={RADIUS[p.tier]} fill={colour(p.cluster_id)}
                  opacity={focus && focus !== p.cluster_id ? 0.15 : 0.85} stroke="var(--card)" strokeWidth={1.5} className="dot-pt"
                  onMouseEnter={() => setHover(p)} onMouseLeave={() => setHover(null)}
                  onClick={(e) => { e.stopPropagation(); setFocus(p.cluster_id); }}><title>{p.name} · {TIER[p.tier]}</title></circle>
              ))}
            </svg>
            <div className="maptip muted small">{hover ? <><strong>{hover.name}</strong> · {TIER[hover.tier]}{hover.rank ? ` · #${hover.rank}` : ""}</> : focused ? `Showing "${focused.label}". Click empty space to see everyone.` : "Hover a dot for a name. Click a dot or a group card to focus."}</div>
          </div>
        )}
      </section>

      {view.insights.length > 0 && (
        <section className="card"><h2>What Sieve noticed</h2><ul>{view.insights.map((t, i) => <li key={i}>{t}</li>)}</ul></section>
      )}

      <div className="groups">
        {view.clusters.map((c, i) => <GroupCard key={c.id} c={c} colour={`var(--c${i % 8})`} active={focus === c.id} dim={!!focus && focus !== c.id}
          onFocus={() => setFocus(focus === c.id ? null : c.id)} onRename={async (label) => { try { await api.renameCluster(c.id, label); await load(); } catch (e) { setErr((e as Error).message); } }} />)}
      </div>
    </>
  );
}

function GroupCard({ c, colour, active, dim, onFocus, onRename }: { c: MapCluster; colour: string; active: boolean; dim: boolean; onFocus: () => void; onRename: (l: string) => void }) {
  const [editing, setEditing] = useState(false);
  const [label, setLabel] = useState(c.label);
  useEffect(() => setLabel(c.label), [c.label]);
  const tiers = ["strong", "possible", "unlikely", "unranked"] as (Tier | "unranked")[];
  return (
    <section className={`card group ${active ? "active" : ""}`} style={{ opacity: dim ? 0.55 : 1, borderTop: `4px solid ${colour}` }}>
      <div className="row between" style={{ margin: 0 }}>
        {editing
          ? <input className="grow" value={label} autoFocus onChange={(e) => setLabel(e.target.value)} onBlur={() => { setEditing(false); if (label.trim() && label !== c.label) onRename(label); else setLabel(c.label); }} onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()} />
          : <h2 style={{ cursor: "pointer" }} onClick={onFocus}>{c.label}</h2>}
        <button className="link-btn" onClick={() => setEditing(true)}>Rename</button>
      </div>
      <div className="muted small">{c.size} candidate{c.size === 1 ? "" : "s"}{c.avg_years != null && ` · avg ${c.avg_years} years`}{c.top_employer && ` · common employer: ${c.top_employer}`}</div>
      <p>{c.description}</p>
      <div className="tierbar" title={tiers.map((t) => `${TIER[t]}: ${c.tiers[t] ?? 0}`).join(", ")}>
        {tiers.filter((t) => c.tiers[t]).map((t) => <i key={t} className={`t-${t}`} style={{ flex: c.tiers[t] }} />)}
      </div>
      <div className="muted small">{tiers.filter((t) => c.tiers[t]).map((t) => `${c.tiers[t]} ${TIER[t].toLowerCase()}`).join(" · ")}</div>
      <div className="chips">{c.terms.slice(0, 8).map((t) => <span key={t} className="chip">{t}</span>)}</div>
      <details><summary className="muted small">Members</summary><div className="small">{c.members.join(", ")}</div></details>
    </section>
  );
}
