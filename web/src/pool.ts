import { useEffect, useMemo, useState } from "react";
import { api, Candidates, GradeRow, MapView, Ranking, Results, TListItem } from "./api";

export type Row = {
  id: string; name: string; email: string | null; file: string; values: Candidates["rows"][number]["values"];
  tier: string; score: number | null; rank: number | null;
  cluster: string; clusterId: string | null; x: number; y: number; z: number;
  grade: string | null; place: number | null; result: string | null; wins: number; losses: number; rating: number | null;
  certs: string[]; frameworks: string[]; employer: string; years: number | null; leadership: string;
  profile: Record<string, number>; signature: string; weakest: string; pz: number[];
  title: string; location: string; phone: string; linkedin: string; previous: string[]; education: string[]; skills: string[];
  v: Record<string, unknown>;     // every extracted detail by its key
};
export type Pool = { cats: string[]; mean: Record<string, number>; rows: Row[]; byId: Record<string, Row>; map: MapView | null; results: Results | null; runs: TListItem[]; tid: string | null; loading: boolean; error: string; reload: () => void };

export const short = (c: string | undefined) => (c ?? "").replace(/ (Expertise|and|&) .*$/, "").replace(/^Professional /, "");
const CATS: { cats: string[]; mean: Record<string, number> } = { cats: [], mean: {} };
const list = (v: unknown): string[] => (Array.isArray(v) ? v.map(String).filter(Boolean) : v ? [String(v)] : []);

/** Everything the app shows about a position's candidates, joined once: CV details, fit ranking, semantic cluster and the latest tournament result. */
export function usePool(id: string, tid?: string | null): Pool {
  const [cand, setCand] = useState<Candidates | null>(null);
  const [rank, setRank] = useState<Ranking | null>(null);
  const [map, setMap] = useState<MapView | null>(null);
  const [runs, setRuns] = useState<TListItem[]>([]);
  const [results, setResults] = useState<Results | null>(null);
  const [error, setError] = useState("");
  const [n, setN] = useState(0);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let live = true;
    setLoading(true);
    Promise.all([api.candidates(id), api.ranking(id).catch(() => null), api.map(id).catch(() => null), api.tournaments(id).catch(() => [] as TListItem[])])
      .then(([c, r, m, t]) => { if (live) { setCand(c); setRank(r); setMap(m); setRuns(t); setLoading(false); } })
      .catch((e) => { if (live) { setError(e.message); setLoading(false); } });
    return () => { live = false; };
  }, [id, n]);

  const real = runs.filter((t) => t.status === "done" && t.entrants > 2);     // a head-to-head settled on demand is not the tournament
  const chosen = tid ?? [...real].sort((a, b) => b.entrants - a.entrants || b.at.localeCompare(a.at))[0]?.id ?? null;
  useEffect(() => {
    let live = true;
    setResults(null);
    if (chosen) api.results(chosen).then((r) => { if (live) setResults(r); }).catch(() => undefined);
    return () => { live = false; };
  }, [chosen, n]);

  const rows = useMemo<Row[]>(() => {
    if (!cand) return [];
    const rk = new Map((rank?.rows ?? []).map((r) => [r.application_id, r]));
    const pt = new Map((map?.points ?? []).map((p) => [p.application_id, p]));
    const cl = new Map((map?.clusters ?? []).map((c) => [c.id, c.label]));
    const gr = new Map<string, GradeRow>((results?.rows ?? []).map((r) => [r.application_id, r]));
    const key = new Map(cand.columns.map((c) => [c.id, c.key]));
    const built = cand.rows.map((c) => {
      const r = rk.get(c.application_id), p = pt.get(c.application_id), g = gr.get(c.application_id);
      const v: Candidates["rows"][number]["values"] = {};
      Object.entries(c.values).forEach(([id, x]) => { v[key.get(id) ?? id] = x; });
      const yrs = v.years_experience?.value;
      return {
        id: c.application_id, name: c.name, email: c.email, file: c.file, values: v,
        tier: r?.tier ?? "unranked", score: r ? r.score : null, rank: r?.rank ?? null,
        cluster: p ? cl.get(p.cluster_id) ?? "Ungrouped" : "Ungrouped", clusterId: p?.cluster_id ?? null, x: p?.x ?? 0, y: p?.y ?? 0, z: p?.z ?? 0,
        grade: g?.grade ?? null, place: g?.place ?? null, result: g?.result ?? null, wins: g?.wins ?? 0, losses: g?.losses ?? 0, rating: g?.rating ?? null,
        certs: list(v.certifications?.value), frameworks: list(v.security_frameworks?.value),
        employer: v.current_employer?.value ? String(v.current_employer.value) : "", years: typeof yrs === "number" ? yrs : yrs ? Number(yrs) || null : null,
        leadership: v.leadership?.value ? String(v.leadership.value) : "",
        title: v.current_title?.value ? String(v.current_title.value) : "", location: v.location?.value ? String(v.location.value) : "",
        phone: v.phone?.value ? String(v.phone.value) : "", linkedin: v.linkedin?.value ? String(v.linkedin.value) : "",
        previous: list(v.previous_companies?.value), education: list(v.education?.value), skills: list(v.skills?.value),
        v: Object.fromEntries(Object.entries(v).map(([k, x]) => [k, x.value])), profile: g?.profile ?? {}, signature: "Not rated", weakest: "", pz: [] as number[],
      };
    });
    // Performance is several dimensions: each candidate's average in every judged category, read against the pool.
    const cats = (results?.categories ?? []).map((c) => c.name);
    const have = cats.length ? built.filter((r) => cats.every((c) => r.profile[c] !== undefined)) : [];
    const mean: Record<string, number> = {}, sd: Record<string, number> = {};
    cats.forEach((c) => {
      const v = have.map((r) => r.profile[c]);
      mean[c] = v.reduce((t, x) => t + x, 0) / (v.length || 1);
      sd[c] = Math.sqrt(v.reduce((t, x) => t + (x - mean[c]) ** 2, 0) / (v.length || 1)) || 1;
    });
    have.forEach((r) => {
      r.pz = cats.map((c) => (r.profile[c] - mean[c]) / sd[c]);
      const hi = Math.max(...r.pz), lo = Math.min(...r.pz);
      r.weakest = short(cats[r.pz.indexOf(lo)]);
      r.signature = lo > 0.3 ? "Strong across the board" : hi < -0.3 ? "Below average across the board" : hi - lo < 0.9 ? "Balanced" : `${short(cats[r.pz.indexOf(hi)])}-led`;
    });
    CATS.cats = cats; CATS.mean = mean;
    return built;
  }, [cand, rank, map, results]);

  const byId = useMemo(() => Object.fromEntries(rows.map((r) => [r.id, r])), [rows]);
  return { cats: CATS.cats, mean: CATS.mean, rows, byId, map, results, runs, tid: chosen, loading, error, reload: () => setN((x) => x + 1) };
}

export const BANDS: [string, (y: number | null) => boolean][] = [
  ["Unknown", (y) => y === null], ["0–5 yrs", (y) => y !== null && y < 5], ["5–10 yrs", (y) => y !== null && y >= 5 && y < 10],
  ["10–15 yrs", (y) => y !== null && y >= 10 && y < 15], ["15+ yrs", (y) => y !== null && y >= 15],
];
const norm = (s: string) => s.trim().replace(/\s+/g, " ");

/** The ways a candidate can be grouped. Each returns the groups the candidate belongs to (a candidate can hold several certifications). */
export const FACETS: { id: string; label: string; of: (r: Row) => string[] }[] = [
  { id: "cluster", label: "Semantic cluster", of: (r) => [r.cluster] },
  { id: "profile", label: "Performance profile", of: (r) => [r.signature] },
  { id: "grade", label: "Tournament grade", of: (r) => [r.grade ?? "Not graded"] },
  { id: "tier", label: "Fit tier", of: (r) => [r.tier] },
  { id: "cert", label: "Certification", of: (r) => (r.certs.length ? r.certs.map((c) => norm(c).toUpperCase()) : ["None listed"]) },
  { id: "framework", label: "Security framework", of: (r) => (r.frameworks.length ? r.frameworks.map((c) => norm(c)) : ["None listed"]) },
  { id: "years", label: "Experience", of: (r) => [BANDS.find(([, f]) => f(r.years))![0]] },
  { id: "employer", label: "Current employer", of: (r) => [r.employer ? norm(r.employer) : "Unknown"] },
  { id: "location", label: "Location", of: (r) => [r.location ? norm(r.location) : "Unknown"] },
  { id: "skill", label: "Skill or tool", of: (r) => (r.skills.length ? r.skills.map((c) => norm(c)) : ["None listed"]) },
];
