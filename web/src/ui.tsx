import { useEffect, useMemo, useRef, useState } from "react";

export const GRADE_COLOR: Record<string, string> = { "A+": "#e6b422", A: "#3f9d6b", B: "#3b6ea5", C: "#b59a20", D: "#c0762b", E: "#a63d2f" };

export function Grade({ g }: { g: string | null | undefined }) {
  if (!g) return <span className="muted">–</span>;
  return <span className="grade" style={{ background: GRADE_COLOR[g] ?? "var(--muted)" }}>{g}</span>;
}

/** A search-as-you-type picker over a list of {id, name}. */
export function Picker({ items, value, onChange, placeholder }: { items: { id: string; name: string; hint?: string }[]; value: string; onChange: (id: string) => void; placeholder: string }) {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const cur = items.find((i) => i.id === value);
  const found = useMemo(() => {
    const t = q.trim().toLowerCase();
    return (t ? items.filter((i) => i.name.toLowerCase().includes(t)) : items).slice(0, 12);
  }, [items, q]);
  return (
    <div className="picker">
      <input value={open ? q : cur?.name ?? ""} placeholder={placeholder} onFocus={() => { setOpen(true); setQ(""); }}
        onChange={(e) => setQ(e.target.value)} onBlur={() => setTimeout(() => setOpen(false), 150)} />
      {open && (
        <div className="pickmenu">
          {found.map((i) => <div key={i.id} className="pickitem" onMouseDown={() => { onChange(i.id); setOpen(false); }}><span>{i.name}</span>{i.hint && <span className="muted small">{i.hint}</span>}</div>)}
          {found.length === 0 && <div className="pickitem muted">No match</div>}
        </div>
      )}
    </div>
  );
}

/** Two bars side by side for one category: A on the left colour, B on the right. */
export function ScoreBars({ cats }: { cats: { category: string; weight: number; a: number; b: number }[] }) {
  return (
    <div className="sbars">
      {cats.map((c) => (
        <div key={c.category} className="sbar">
          <div className="small"><b>{c.category}</b> <span className="muted">×{c.weight}</span></div>
          <div className="sb"><i style={{ width: `${c.a * 10}%`, background: "var(--c0)" }} /><b>{c.a}</b></div>
          <div className="sb"><i style={{ width: `${c.b * 10}%`, background: "var(--c1)" }} /><b>{c.b}</b></div>
        </div>
      ))}
    </div>
  );
}

export function download(name: string, rows: (string | number | null | undefined)[][]) {
  const esc = (v: unknown) => `"${String(v ?? "").replace(/"/g, '""')}"`;
  const blob = new Blob(["﻿" + rows.map((r) => r.map(esc).join(",")).join("\n")], { type: "text/csv;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = name; a.click(); URL.revokeObjectURL(a.href);
}

export function useQuery(): URLSearchParams {
  const [h, setH] = useState(location.hash);
  useEffect(() => { const on = () => setH(location.hash); window.addEventListener("hashchange", on); return () => window.removeEventListener("hashchange", on); }, []);
  return new URLSearchParams(h.includes("?") ? h.slice(h.indexOf("?") + 1) : "");
}

export function useDebounced<T>(v: T, ms = 250): T {
  const [d, setD] = useState(v);
  const t = useRef<number>();
  useEffect(() => { t.current = window.setTimeout(() => setD(v), ms); return () => clearTimeout(t.current); }, [v, ms]);
  return d;
}

/** A candidate's (or a group's) profile over the judged categories, against the pool average as a dashed outline. */
export function Radar({ axes, base, colour = "var(--c0)", size = 150 }: { axes: { name: string; v: number }[]; base?: number[]; colour?: string; size?: number }) {
  const n = axes.length, r = size / 2 - 30, c = size / 2;
  if (n < 3) return null;
  const pt = (i: number, v: number): [number, number] => { const a = (-Math.PI / 2) + (2 * Math.PI * i) / n; return [c + Math.cos(a) * r * (v / 10), c + Math.sin(a) * r * (v / 10)]; };
  const poly = (vals: number[]) => vals.map((v, i) => pt(i, v).join(",")).join(" ");
  return (
    <svg viewBox={`-26 0 ${size + 52} ${size}`} width={size + 52} height={size} role="img" aria-label="performance profile" style={{ maxWidth: "100%" }}>
      {[0.5, 1].map((k) => <polygon key={k} points={poly(axes.map(() => 10 * k))} fill="none" stroke="var(--line)" />)}
      {axes.map((a, i) => { const [x, y] = pt(i, 10); const [lx, ly] = pt(i, 12.6); return <g key={a.name}><line x1={c} y1={c} x2={x} y2={y} stroke="var(--line)" /><text x={lx} y={ly} fontSize="9" textAnchor={lx < c - 4 ? "end" : lx > c + 4 ? "start" : "middle"} dominantBaseline="middle" fill="var(--muted)">{a.name.length > 12 ? a.name.slice(0, 11) + "…" : a.name}</text></g>; })}
      {base && <polygon points={poly(base)} fill="none" stroke="var(--muted)" strokeDasharray="3 2" />}
      <polygon points={poly(axes.map((a) => a.v))} fill={colour} fillOpacity={0.25} stroke={colour} strokeWidth="1.5" />
    </svg>
  );
}

const CAT_COL = ["var(--c0)", "var(--c1)", "var(--c2)", "var(--c3)", "var(--c4)", "var(--c5)"];
/** One small bar per judged category (0 to 10), so candidates can be compared at a glance. */
export function MiniProfile({ cats, profile }: { cats: string[]; profile: Record<string, number> }) {
  return (
    <span className="mini" title={cats.map((c) => `${c}: ${profile[c] ?? "–"}`).join("\n")}>
      {cats.map((c, i) => <i key={c} style={{ height: `${Math.max(8, ((profile[c] ?? 0) / 10) * 100)}%`, background: CAT_COL[i % CAT_COL.length], opacity: profile[c] === undefined ? 0.2 : 1 }} />)}
    </span>
  );
}
