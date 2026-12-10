// The only place that talks to the backend. Auth will plug in here (one headers() function).
const BASE = "/api";

function headers(): Record<string, string> {
  return { "content-type": "application/json" }; // later: add the signed-in user's token
}

function message(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((d) => `${(d.loc ?? []).slice(1).join(".")}: ${d.msg}`).join("; ");
  return "Something went wrong";
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(BASE + path, { method, headers: headers(), body: body === undefined ? undefined : JSON.stringify(body) });
  if (!res.ok) {
    const j = await res.json().catch(() => ({}));
    throw new Error(message(j.detail) + (res.status >= 500 ? " (server error)" : ""));
  }
  return res.json() as Promise<T>;
}

export const api = {
  me: () => call<User>("GET", "/me"),
  list: () => call<Role[]>("GET", "/positions"),
  get: (id: string) => call<Position>("GET", `/positions/${id}`),
  create: (title: string, jd: string) => call<Position>("POST", "/positions", { title, jd }),
  saveJd: (id: string, body: string) => call<Position>("PUT", `/positions/${id}/jd`, { body }),
  suggestParams: (id: string) => call<ParamSuggestion[]>("POST", `/positions/${id}/parameters/suggest`),
  saveParams: (id: string, specs: ParamSpec[]) => call<Position>("PUT", `/positions/${id}/parameters`, specs),
  suggestRules: (id: string) => call<StoredRule[]>("POST", `/positions/${id}/priorities/suggest`),
  saveRules: (id: string, rules: RuleSpec[]) => call<Position>("PUT", `/positions/${id}/priorities`, rules),
  savePrompt: (id: string, template: string, examples: string[]) =>
    call<Position>("PUT", `/positions/${id}/message-prompt`, { template, examples }),
  saveReview: (id: string, rules: ReviewRule[]) => call<Position>("PUT", `/positions/${id}/review-rules`, rules),
  folders: () => call<Folder[]>("GET", "/sources/folders"),
  startIntake: (id: string, address: string) => call<Progress>("POST", `/positions/${id}/intake`, { address }),
  uploads: (id: string) => call<Upload[]>("GET", `/positions/${id}/uploads`),
  pause: (id: string) => call<Progress>("POST", `/positions/${id}/intake/pause`),
  reset: (id: string) => call<{ cleared: Record<string, number> }>("POST", `/positions/${id}/intake/reset`, { confirm: true }),
  checkSource: (address: string) => call<SourceCheck>("POST", "/sources/check", { address }),
  progress: (id: string) => call<Progress>("GET", `/positions/${id}/intake`),
  candidates: (id: string) => call<Candidates>("GET", `/positions/${id}/candidates`),
  duplicates: (id: string) => call<Duplicates>("GET", `/positions/${id}/duplicates`),
  scanDuplicates: (id: string) => call<Duplicates>("POST", `/positions/${id}/duplicates/scan`),
  merge: (pair: string, keep: string) => call<unknown>("POST", `/duplicates/${pair}/merge`, { keep }),
  separate: (pair: string) => call<unknown>("POST", `/duplicates/${pair}/separate`),
  undoMerge: (pair: string) => call<unknown>("POST", `/duplicates/${pair}/undo`),
  rank: (id: string) => call<{ ranked: number; unchanged: number }>("POST", `/positions/${id}/rank`),
  ranking: (id: string) => call<Ranking>("GET", `/positions/${id}/ranking`),
  map: (id: string) => call<MapView>("GET", `/positions/${id}/map`),
  buildMap: (id: string, force = false) => call<{ built: boolean; reason?: string }>("POST", `/positions/${id}/map${force ? "?force=true" : ""}`),
  renameCluster: (id: string, label: string) => call<unknown>("PUT", `/clusters/${id}`, { label }),
  tournaments: (id: string) => call<TListItem[]>("GET", `/positions/${id}/tournaments`),
  suggestCriteria: (id: string, application_ids: string[]) => call<{ criteria: string }>("POST", `/positions/${id}/tournaments/suggest-criteria`, { application_ids }),
  suggestCategories: (id: string, criteria: string) => call<{ categories: NewCategory[] }>("POST", `/positions/${id}/tournaments/suggest-categories`, { criteria }),
  createTournament: (id: string, body: unknown) => call<{ id: string }>("POST", `/positions/${id}/tournaments`, body),
  tournament: (tid: string) => call<TSnapshot>("GET", `/tournaments/${tid}`),
  runTournament: (tid: string) => call<unknown>("POST", `/tournaments/${tid}/run`),
  judge: (matchId: string, body: { pick: string; note?: string; category_id?: string | null }) => call<unknown>("POST", `/matches/${matchId}/judgement`, body),
  proposeCriteria: (tid: string) => call<Proposal>("POST", `/tournaments/${tid}/criteria/propose`),
  reviseCriteria: (tid: string, body: { criteria: string; categories: NewCategory[]; note?: string }) => call<{ version: number; judgements_applied: number }>("PUT", `/tournaments/${tid}/criteria`, body),
  freeze: (id: string) => call<{ version: number }>("POST", `/positions/${id}/freeze`),
};

export type User = { id: string; email: string; name: string };
export type Role = { id: string; title: string; current_lens_id: string | null; created_at: string };
export type ParamType = "number" | "text" | "list";
export type ParamSpec = { key: string; name: string; description: string; type: ParamType; extraction_hint: string | null };
export type ParamSuggestion = ParamSpec & { reuse: boolean; why: string };
export type RuleKind = "must_have" | "weight" | "tiebreaker";
export type RuleSpec = { kind: RuleKind; param: string; op: string; value: number | string | string[]; score: number | null };
export type StoredRule = { kind: RuleKind; condition: { param: string; op: string; value: number | string | string[] }; effect: { score?: number }; why?: string };
export type ReviewRule = { check_text: string; severity: "info" | "warn" | "block" };
export type Position = {
  role: Role;
  jd: { id: string; version: number; body: string };
  draft: { parameters: ParamSpec[]; rules: StoredRule[]; prompt_template: string | null; prompt_examples: string[]; review_rules: ReviewRule[] };
  lens_versions: { id: string; version: number; frozen_at: string }[];
};

export type Folder = { path: string; name: string; files: number };
export type Step = { done: number; flagged: number; failed: number };
export type Progress = { state: "none" | "running" | "pausing" | "paused" | "interrupted" | "done"; total: number; folder?: string; steps: Record<string, Step>; problems: string[] };
export type Column = { id: string; key: string; name: string; type: ParamType };
export type Candidate = {
  application_id: string; name: string; email: string | null; file: string;
  status: { details: string | null; check: string | null };
  values: Record<string, { value: unknown; quote: string | null }>;
  issues: Record<string, string[]>; notes: string[]; also_files: string[];
};
export type Candidates = { columns: Column[]; rows: Candidate[] };

export type Side = { candidate_id: string; name: string; email: string | null; file: string };
export type Pair = { id: string; confidence: "likely" | "possible"; reasons: string[]; a: Side; b: Side; winner_id: string | null };
export type Duplicates = { open: Pair[]; merged: Pair[] };

export type Tier = "strong" | "possible" | "unlikely";
export type TraceEntry = { kind: string; label: string; rule: string; fired: boolean; outcome: string; missing: boolean; value: unknown; quote: string | null; uncertain: boolean };
export type RankRow = { application_id: string; name: string; rank: number; tier: Tier; score: number; max: number; gate_ok: boolean; trace: TraceEntry[] };
export type Ranking = { rows: RankRow[]; thresholds: { strong: number; possible: number } };

export type MapPoint = { application_id: string; name: string; x: number; y: number; z?: number; cluster_id: string; tier: Tier | "unranked"; rank: number | null };
export type MapCluster = {
  id: string; label: string; description: string; terms: string[]; size: number; x: number; y: number; z?: number;
  tiers: Record<string, number>; avg_years: number | null; top_employer: string | null; members: string[];
};
export type MapView = { state: "none" | "ready" | "stale"; pool: number; points: MapPoint[]; clusters: MapCluster[]; insights: string[] };

export type SourceCheck = { ok: boolean; kind: "local" | "onedrive" | null; folder: string | null; files: number; folders: number; skipped: Record<string, number>; sample: string[]; error: string | null };

export type Upload = { id: string; at: string; by: { id: string | null; name: string }; address: string; files: number; state: string };

export type NewCategory = { name: string; focus: string; weight: number };
export type TCategory = NewCategory & { id: string };
export type TTurn = { id: string; seq: number; speaker: "commentator" | "A" | "B" | "judge"; category_id: string | null; text: string; quotes_total: number; quotes_verified: number };
export type TJudgement = { id: string; category_id: string | null; pick: "A" | "B" | "tie"; note: string | null; by?: string; at?: string; applied_in_version: number | null };
export type TSide = { application_id: string; name: string };
export type TMatch = {
  id: string; round: number; slot: number; label: string; state: "pending" | "live" | "done" | "failed"; criteria_version: number;
  a: TSide; b: TSide; winner_application_id: string | null; a_total: number | null; b_total: number | null; summary: string | null; error: string | null;
  scores: Record<string, { a: number; b: number; winner: string }>; turns: TTurn[]; judgements: TJudgement[];
};
export type TLive = { id: string; match_id: string; seq: number; speaker: TTurn["speaker"]; category_id: string | null; text: string };
export type TSnapshot = {
  tournament: { id: string; name: string; criteria: string; criteria_version: number; exchanges: number; winner_application_id: string | null; status: string; by: string; at: string };
  categories: Record<string, TCategory[]>; versions: { version: number; criteria: string; note: string | null; by: string; at: string }[];
  entrants: { application_id: string; name: string; seed: number; rank: number | null; tier: string | null }[];
  matches: TMatch[]; live: Record<string, TLive>; seq: number;
};
export type TListItem = { id: string; name: string; status: string; at: string; by: string; criteria_version: number; entrants: number; played: number };
export type Proposal = { rationale: string; criteria: string; categories: NewCategory[]; from: { criteria: string; categories: NewCategory[]; version: number }; feedback: { id: string; match: string; scope: string; person_picked: string; note: string | null; ai_picked: string | null; ai_scores: string | null }[] };

// True ranking of a set of candidates, built from pairwise matches (Bradley-Terry): see src/sieve/tournament/standings.py
export type StandingRow = {
  application_id: string; name: string; rank: number; rank_lo: number; rank_hi: number;   // rank_lo..rank_hi: 90% range of the rank
  rating: number; rating_lo: number; rating_hi: number;                                      // Elo-like, 1500 = average; lo..hi is a 90% band
  wins: number; losses: number; matches: number;
};
export type Standings = {
  rows: StandingRow[]; known_pairs: number; total_pairs: number; reused_matches: number;
  resolved: boolean; complete: boolean; close_calls: { a: string; b: string; p: number }[]; confidence: number;
};
