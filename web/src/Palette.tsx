import { useEffect, useRef, useState } from "react";
import { api, Role } from "./api";

type Hit = { key: string; label: string; hint: string; href: string };

/** Ctrl/Cmd+K or "/" : quick search across positions and, inside a position, its candidates. */
export default function Palette({ roleId }: { roleId: string | null }) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [roles, setRoles] = useState<Role[]>([]);
  const [people, setPeople] = useState<{ id: string; name: string; hint: string }[]>([]);
  const [i, setI] = useState(0);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      const typing = ["INPUT", "TEXTAREA", "SELECT"].includes((e.target as HTMLElement).tagName);
      if ((e.key === "k" && (e.metaKey || e.ctrlKey)) || (e.key === "/" && !typing)) { e.preventDefault(); setOpen(true); setQ(""); setI(0); }
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", on);
    const openIt = () => { setOpen(true); setQ(""); setI(0); };
    window.addEventListener("open-palette", openIt);
    return () => { window.removeEventListener("keydown", on); window.removeEventListener("open-palette", openIt); };
  }, []);
  useEffect(() => { if (open) { api.list().then(setRoles).catch(() => undefined); setTimeout(() => input.current?.focus(), 30); } }, [open]);
  useEffect(() => {
    if (!open || !roleId) { setPeople([]); return; }
    api.candidates(roleId).then((c) => setPeople(c.rows.map((r) => ({ id: r.application_id, name: r.name, hint: [r.values.current_employer?.value, r.values.years_experience?.value ? `${r.values.years_experience.value} yrs` : ""].filter(Boolean).join(" · ") })))).catch(() => undefined);
  }, [open, roleId]);

  if (!open) return null;
  const t = q.trim().toLowerCase();
  const hits: Hit[] = [
    ...roles.filter((r) => !t || r.title.toLowerCase().includes(t)).slice(0, 6).map((r) => ({ key: "p" + r.id, label: r.title, hint: "Position", href: `#/p/${r.id}/browse` })),
    ...(roleId && t ? people.filter((p) => p.name.toLowerCase().includes(t) || p.hint.toLowerCase().includes(t)).slice(0, 10).map((p) => ({ key: "c" + p.id, label: p.name, hint: p.hint || "Candidate", href: `#/p/${roleId}/browse?q=${encodeURIComponent(p.name)}` })) : []),
  ];
  const go = (h: Hit | undefined) => { if (h) { location.hash = h.href; setOpen(false); } };
  return (
    <div className="palette" onMouseDown={() => setOpen(false)}>
      <div className="palbox" onMouseDown={(e) => e.stopPropagation()}>
        <input ref={input} value={q} placeholder={roleId ? "Search positions and candidates…" : "Search positions…"} onChange={(e) => { setQ(e.target.value); setI(0); }}
          onKeyDown={(e) => { if (e.key === "ArrowDown") { e.preventDefault(); setI(Math.min(i + 1, hits.length - 1)); } if (e.key === "ArrowUp") { e.preventDefault(); setI(Math.max(i - 1, 0)); } if (e.key === "Enter") go(hits[i]); }} />
        {hits.map((h, n) => <div key={h.key} className={`palrow ${n === i ? "on" : ""}`} onMouseEnter={() => setI(n)} onClick={() => go(h)}><span>{h.label}</span><span className="muted small">{h.hint}</span></div>)}
        {hits.length === 0 && <div className="palrow muted">No matches</div>}
      </div>
    </div>
  );
}
