import { Html, Sky } from "@react-three/drei";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { RefObject, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import type { TCategory, TLive, TMatch, TSnapshot } from "../api";
import { Creature, MOOD, PALETTE, Puff, SIDE, Toon, toonGradient, Tree, rng } from "./toon";

// A live match as a creature-battle stage: original characters, toon shading, HP-style bars, a text box that types,
// attack bursts and camera cuts. Everything is drawn in code; there is no audio.
export type Arena3DProps = { snap: TSnapshot; live: Record<string, TLive>; match: TMatch };
const A_POS = new THREE.Vector3(-2.6, 0, 2.2), B_POS = new THREE.Vector3(3.0, 0, -2.4);
const BATTLE_CAM = new THREE.Vector3(-7, 4, 10), CENTER = new THREE.Vector3(0.8, 1, -0.5);
const facing = (from: THREE.Vector3, to: THREE.Vector3) => Math.atan2(to.x - from.x, to.z - from.z);
const clean = (t: string) => t.replace(/SCORES:.*$/im, "").trim();
const now = () => performance.now() / 1000;

type Attack = { from: THREE.Vector3; to: THREE.Vector3; t0: number; color: string };

/** Each side's health: it drains by how much the other side won each category by, weighted by the category. */
function health(match: TMatch, cats: TCategory[]) {
  const total = cats.reduce((s, c) => s + c.weight, 0) || 1;
  let a = 100, b = 100;
  for (const c of cats) {
    const sc = match.scores[c.id];
    if (!sc) continue;
    const d = (Math.abs(sc.a - sc.b) / 10) * (c.weight / total) * 100;
    if (sc.b > sc.a) a -= d; else if (sc.a > sc.b) b -= d;
  }
  return { a: Math.max(0, a), b: Math.max(0, b) };
}

function Platform({ at, scale }: { at: THREE.Vector3; scale: number }) {
  return (
    <group position={at} scale={scale}>
      <Toon color={MOOD.groundTop} position={[0, -0.1, 0]}><cylinderGeometry args={[2.3, 2.3, 0.3, 36]} /></Toon>
      <Toon color={MOOD.rim} position={[0, -0.35, 0]}><cylinderGeometry args={[2.2, 1.9, 0.3, 36]} /></Toon>
      <Toon color={MOOD.ground} outline={0} position={[0, 0.07, 0]} scale={[1.5, 0.02, 1.5]} castShadow={false}><cylinderGeometry args={[1, 1, 1, 36]} /></Toon>
    </group>
  );
}

function Scenery() {
  const hills = useMemo(() => { const r = rng(11); return Array.from({ length: 7 }, (_, i) => ({ x: -16 + i * 5.5 + r() * 2, z: -13 - r() * 4, s: 3 + r() * 3 })); }, []);
  return (
    <>
      <Sky sunPosition={[-30, 3, -20]} turbidity={9} rayleigh={3} mieCoefficient={0.02} />
      <fog attach="fog" args={[MOOD.sky, 18, 48]} />
      <ambientLight intensity={0.6} color="#b9a6d8" />
      <pointLight position={[0, 5, 0]} intensity={14} color={MOOD.ember} distance={14} />
      <directionalLight color={MOOD.sun} position={[-8, 8, 6]} intensity={1.5} castShadow shadow-mapSize={[2048, 2048]} shadow-camera-left={-12} shadow-camera-right={12} shadow-camera-top={12} shadow-camera-bottom={-12} />
      <Toon color={MOOD.ground} position={[0, -0.7, 0]} castShadow={false}><cylinderGeometry args={[40, 40, 0.5, 40]} /></Toon>
      {hills.map((h, i) => <Toon key={i} color={i % 2 ? MOOD.hillA : MOOD.hillB} position={[h.x, -0.4, h.z]} scale={[h.s, h.s * 0.7, h.s]} castShadow={false}><sphereGeometry args={[1, 18, 12]} /></Toon>)}
      {[[-9, 0, -3], [10, 0, 2], [-7, 0, 6], [8, 0, -8]].map((p, i) => <Tree key={i} position={p as [number, number, number]} scale={1.4} />)}
      {[[-12, 9, -12], [6, 11, -16], [16, 8, -6], [-4, 12, -20]].map((p, i) => <Puff key={i} position={p as [number, number, number]} scale={2} speed={0.08 + i * 0.02} />)}
    </>
  );
}

/** A glowing orb flies from the speaker to the other creature, then bursts. */
function Attacks({ attack, onLand }: { attack: RefObject<Attack | null>; onLand: (color: string) => void }) {
  const orb = useRef<THREE.Mesh>(null);
  const trail = useRef<(THREE.Mesh | null)[]>([]);
  const ring = useRef<THREE.Mesh>(null);
  const sparks = useRef<THREE.Group>(null);
  const landed = useRef(0);
  const FLIGHT = 0.6;
  useFrame(() => {
    const a = attack.current;
    const show = (m: THREE.Object3D | null, v: boolean) => { if (m) m.visible = v; };
    if (!a) { show(orb.current, false); show(ring.current, false); show(sparks.current, false); trail.current.forEach((m) => show(m, false)); return; }
    const p = (now() - a.t0) / FLIGHT;
    const at = (q: number) => new THREE.Vector3().lerpVectors(a.from, a.to, q).add(new THREE.Vector3(0, 1.1 + Math.sin(Math.PI * q) * 1.3, 0));
    show(orb.current, p >= 0 && p < 1);
    if (p >= 0 && p < 1 && orb.current) orb.current.position.copy(at(p));
    trail.current.forEach((m, i) => { const q = p - (i + 1) * 0.06; show(m, q > 0 && q < 1); if (m && q > 0 && q < 1) { m.position.copy(at(q)); m.scale.setScalar(0.2 - i * 0.025); } });
    if (p >= 1 && landed.current !== a.t0) { landed.current = a.t0; onLand(a.color); }
    const burst = p - 1;
    show(ring.current, burst >= 0 && burst < 0.7);
    show(sparks.current, burst >= 0 && burst < 0.7);
    if (burst >= 0 && burst < 0.7) {
      const end = a.to.clone().add(new THREE.Vector3(0, 1.1, 0));
      ring.current?.position.copy(end);
      ring.current?.scale.setScalar(0.4 + burst * 5);
      (ring.current?.material as THREE.MeshBasicMaterial).opacity = 1 - burst / 0.7;
      sparks.current?.position.copy(end);
      sparks.current?.children.forEach((c, i) => { const ang = i * 0.5236, d = burst * 3.2; c.position.set(Math.cos(ang) * d, Math.sin(ang * 2) * d * 0.6 + burst, Math.sin(ang) * d); c.rotation.set(burst * 9, burst * 7, 0); });
    }
  });
  const color = attack.current?.color ?? "#ffffff";
  return (
    <>
      <Toon color={color} emissive={color} outline={0.03} castShadow={false}><sphereGeometry args={[0.28, 16, 12]} /></Toon>
      <mesh ref={orb} visible={false}><sphereGeometry args={[0.28, 16, 12]} /><meshToonMaterial color={color} emissive={color} gradientMap={toonGradient()} /></mesh>
      {Array.from({ length: 5 }).map((_, i) => <mesh key={i} ref={(m) => { trail.current[i] = m; }} visible={false}><sphereGeometry args={[1, 10, 8]} /><meshBasicMaterial color={color} transparent opacity={0.7} /></mesh>)}
      <mesh ref={ring} visible={false} rotation={[Math.PI / 2, 0, 0]}><torusGeometry args={[1, 0.08, 8, 28]} /><meshBasicMaterial color="#ffffff" transparent /></mesh>
      <group ref={sparks} visible={false}>{Array.from({ length: 12 }).map((_, i) => <Toon key={i} color={color} emissive={color} outline={0.02} scale={0.14} castShadow={false}><boxGeometry /></Toon>)}</group>
    </>
  );
}

/** Intro swoop around the arena, then the battle camera; quick side cut on every attack; zoom on the winner. */
function Camera({ attack, winner }: { attack: RefObject<Attack | null>; winner: "A" | "B" | null }) {
  const { camera } = useThree();
  const t0 = useRef(now());
  const look = useRef(CENTER.clone());
  useFrame(() => {
    const t = now() - t0.current, a = attack.current;
    let pos = BATTLE_CAM.clone(), tgt = CENTER.clone();
    if (t < 2.6) {                                                      // intro: orbit down into the battle view
      const s = t / 2.6, k = s * s * (3 - 2 * s), v = BATTLE_CAM.clone().sub(CENTER).applyAxisAngle(new THREE.Vector3(0, 1, 0), (1 - k) * 2.4);
      pos = CENTER.clone().add(v).add(new THREE.Vector3(0, (1 - k) * 3.5, 0));
    } else if (winner) {
      const w = winner === "A" ? A_POS : B_POS;
      pos = w.clone().add(new THREE.Vector3(winner === "A" ? 1.5 : -1.5, 2, 4.5)); tgt = w.clone().add(new THREE.Vector3(0, 1.2, 0));
    } else if (a && now() - a.t0 < 1.1) {                              // the cut to the attack
      const mid = a.from.clone().lerp(a.to, 0.5);
      pos = mid.clone().add(new THREE.Vector3(4.6, 1.2, 2.8)); tgt = mid.clone().add(new THREE.Vector3(0, 1.2, 0));
    }
    camera.position.lerp(pos, t < 2.6 ? 1 : 0.09);
    look.current.lerp(tgt, t < 2.6 ? 1 : 0.12);
    camera.lookAt(look.current);
  });
  return null;
}

function Lantern({ cat, index, count, lit, score }: { cat: TCategory; index: number; count: number; lit: boolean; score?: { a: number; b: number } }) {
  const g = useRef<THREE.Group>(null);
  const mat = useRef<THREE.MeshToonMaterial>(null);
  const x = (index - (count - 1) / 2) * 2.2;
  useFrame(({ clock }) => {
    if (g.current) { g.current.position.y = 4.2 + Math.sin(clock.elapsedTime * 1.6 + index) * 0.15; g.current.rotation.y = clock.elapsedTime * (lit ? 3 : 0.6); }
    mat.current?.emissive.set(lit ? "#ffd86b" : score ? "#6b5a2a" : "#2a2a35");
  });
  return (
    <group ref={g} position={[x, 4.2, -6]}>
      <mesh castShadow><octahedronGeometry args={[0.5]} /><meshToonMaterial ref={mat} color="#fff1b8" gradientMap={toonGradient()} /></mesh>
      <Html center position={[0, 1, 0]} distanceFactor={11} style={{ pointerEvents: "none" }}>
        <div style={{ font: "700 11px system-ui", color: "#101018", background: "#fffdf5", border: "2px solid #101018", borderRadius: 8, padding: "2px 7px", whiteSpace: "nowrap", textAlign: "center" }}>
          {cat.name}{score && <div style={{ color: SIDE.A }}>{score.a} <span style={{ color: "#101018" }}>-</span> <span style={{ color: "#c27a22" }}>{score.b}</span></div>}
        </div>
      </Html>
    </group>
  );
}

function Confetti({ at }: { at: THREE.Vector3 }) {
  const mesh = useRef<THREE.InstancedMesh>(null);
  const items = useMemo(() => { const r = rng(5); return Array.from({ length: 120 }, () => ({ x: (r() - 0.5) * 6, z: (r() - 0.5) * 6, ph: r() * 6, sp: 0.8 + r(), spin: r() * 5 })); }, []);
  useLayoutEffect(() => { items.forEach((_, i) => mesh.current?.setColorAt(i, new THREE.Color(PALETTE[i % 8]))); if (mesh.current?.instanceColor) mesh.current.instanceColor.needsUpdate = true; }, [items]);
  const d = useMemo(() => new THREE.Object3D(), []);
  useFrame(({ clock }) => {
    items.forEach((p, i) => { d.position.set(at.x + p.x, at.y + 6 - ((clock.elapsedTime * p.sp + p.ph) % 6), at.z + p.z); d.rotation.set(clock.elapsedTime * p.spin, clock.elapsedTime, 0); d.scale.setScalar(0.12); d.updateMatrix(); mesh.current?.setMatrixAt(i, d.matrix); });
    if (mesh.current) mesh.current.instanceMatrix.needsUpdate = true;
  });
  return <instancedMesh ref={mesh} args={[undefined, undefined, items.length]}><boxGeometry /><meshToonMaterial gradientMap={toonGradient()} /></instancedMesh>;
}

// ───────── the overlay: info boxes, banner and the text box ─────────
const box: React.CSSProperties = { background: "#fffdf5", border: "4px solid #101018", borderRadius: 14, padding: "8px 12px", font: "700 14px system-ui", color: "#101018", boxShadow: "4px 4px 0 rgba(16,16,24,.25)" };

function Info({ name, total, hp, color, style }: { name: string; total: number | null; hp: number; color: string; style: React.CSSProperties }) {
  const bar = hp > 50 ? "#4cc35b" : hp > 20 ? "#f2c230" : "#e4503f";
  return (
    <div style={{ ...box, position: "absolute", width: 250, ...style }}>
      <div style={{ display: "flex", justifyContent: "space-between" }}><span style={{ color }}>{name.length > 20 ? name.slice(0, 19) + "…" : name}</span><span>Lv{Math.round(total ?? 0)}</span></div>
      <div style={{ display: "flex", alignItems: "center", gap: 6, marginTop: 4 }}>
        <span style={{ fontSize: 11 }}>HP</span>
        <div style={{ flex: 1, height: 12, background: "#3b3b46", border: "2px solid #101018", borderRadius: 99, overflow: "hidden" }}>
          <div style={{ width: `${hp}%`, height: "100%", background: bar, transition: "width 1.1s ease, background .4s" }} />
        </div>
      </div>
      <div style={{ fontSize: 11, textAlign: "right", opacity: 0.7 }}>{Math.round(hp)}/100</div>
    </div>
  );
}

function TextBox({ announce, speech }: { announce: string | null; speech: string }) {
  const [n, setN] = useState(0);
  const [phase, setPhase] = useState<"announce" | "speech">(announce ? "announce" : "speech");
  useEffect(() => { const id = setInterval(() => setN((v) => v + 1), 22); return () => clearInterval(id); }, []);   // about 45 characters a second
  const text = phase === "announce" ? announce ?? "" : speech;
  useEffect(() => { if (phase === "announce" && n > text.length + 40) { setPhase("speech"); setN(0); } }, [n, phase, text.length]);
  const visibleChars = Math.max(n, text.length - 240);                   // never fall far behind a fast stream
  const shown = text.slice(0, visibleChars);
  const done = visibleChars >= text.length;
  return (
    <div style={{ ...box, position: "absolute", left: 14, right: 14, bottom: 12, minHeight: 74, background: "#22232e", color: "#fff", borderColor: "#f4efe0", font: "600 15px/1.4 system-ui" }}>
      {shown.length > 230 ? "…" + shown.slice(-230) : shown}{done && <span style={{ marginLeft: 6, animation: "blink 1s infinite" }}>▼</span>}
      <style>{"@keyframes blink{50%{opacity:0}} @keyframes slide{from{transform:translateX(-120%)}to{transform:none}}"}</style>
    </div>
  );
}

type SceneProps = { match: TMatch; cats: TCategory[]; cur: { id: string; speaker: string; category_id: string | null } | null; isLive: boolean;
  winner: "A" | "B" | null; attack: RefObject<Attack | null>; hits: { A?: number; B?: number }; land: (color: string) => void };

function Scene({ match, cats, cur, isLive, winner, attack, hits, land }: SceneProps) {
  return (
    <>
      <Scenery />
      <Platform at={B_POS} scale={1} />
      <Platform at={A_POS} scale={1.25} />
      <group position={B_POS} rotation={[0, facing(B_POS, A_POS), 0]}><Creature seed={match.b.name} color={SIDE.B} scale={0.95} state={{ speaking: isLive && cur?.speaker === "B", hitAt: hits.B, fainted: winner === "A", winner: winner === "B" }} /></group>
      <group position={A_POS} rotation={[0, facing(A_POS, B_POS), 0]}><Creature seed={match.a.name} color={SIDE.A} scale={1.2} state={{ speaking: isLive && cur?.speaker === "A", hitAt: hits.A, fainted: winner === "B", winner: winner === "A" }} /></group>
      {cats.map((c, i) => <Lantern key={c.id} cat={c} index={i} count={cats.length} lit={isLive && cur?.speaker === "judge" && cur.category_id === c.id} score={match.scores[c.id]} />)}
      <Attacks attack={attack} onLand={land} />
      {winner && <Confetti at={winner === "A" ? A_POS : B_POS} />}
      <Camera attack={attack} winner={winner} />
    </>
  );
}

export default function Arena3D({ snap, live, match }: Arena3DProps) {
  const cats = snap.categories[match.criteria_version] ?? snap.categories[snap.tournament.criteria_version] ?? [];
  const partial = Object.values(live).filter((l) => l.match_id === match.id).sort((a, b) => a.seq - b.seq);
  const cur = partial[partial.length - 1] ?? match.turns[match.turns.length - 1] ?? null;
  const isLive = partial.length > 0;
  const done = match.state === "done";
  const winner: "A" | "B" | null = done && match.winner_application_id ? (match.winner_application_id === match.a.application_id ? "A" : "B") : null;
  const hp = health(match, cats);
  const catName = cats.find((c) => c.id === cur?.category_id)?.name;
  const name = cur?.speaker === "A" ? match.a.name : cur?.speaker === "B" ? match.b.name : "";
  const announce = !cur ? null : cur.speaker === "A" || cur.speaker === "B" ? (catName ? `${name} uses ${catName}!` : null) : cur.speaker === "judge" && catName ? `The ${catName} judge weighs in…` : null;
  const speech = match.state === "pending" ? "Waiting for the match..." : clean(cur?.text ?? "") || "The commentator is warming up...";

  const attack = useRef<Attack | null>(null);
  const [hits, setHits] = useState<{ A?: number; B?: number }>({});
  const seen = useRef<string | null>(null);
  useEffect(() => {
    if (!cur || cur.id === seen.current) return;
    seen.current = cur.id;
    if (cur.speaker === "A" || cur.speaker === "B") attack.current = { from: (cur.speaker === "A" ? A_POS : B_POS).clone(), to: (cur.speaker === "A" ? B_POS : A_POS).clone(), t0: now(), color: SIDE[cur.speaker] };
  }, [cur]);
  const land = () => { const side = attack.current && attack.current.to.equals(A_POS) ? "A" : "B"; setHits((h) => ({ ...h, [side]: now() })); };

  const [banner, setBanner] = useState<string | null>(null);
  const lastScored = [...match.turns].reverse().find((t) => t.speaker === "judge" && t.category_id && match.scores[t.category_id]);
  useEffect(() => {
    if (!lastScored?.category_id) return;
    const sc = match.scores[lastScored.category_id], diff = Math.abs(sc.a - sc.b);
    const who = sc.a > sc.b ? match.a.name : match.b.name;
    setBanner(diff === 0 ? "A dead heat" : diff >= 3 ? "Direct hit!" : diff < 1.5 ? "Glancing blow" : `${who} takes it`);
    const id = setTimeout(() => setBanner(null), 2300);
    return () => clearTimeout(id);
  }, [lastScored?.id]);     // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!winner || !cats.length) return;
    if (cats.every((c) => match.scores[c.id]?.winner === winner)) { const id = setTimeout(() => setBanner("Clean sweep!"), 2600); return () => clearTimeout(id); }
  }, [winner]);             // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div style={{ position: "relative", width: "100%", height: "100%" }}>
      <Canvas shadows dpr={[1, 2]} camera={{ position: [-7, 4, 10], fov: 40 }} gl={{ antialias: true, powerPreference: "high-performance" }}>
        <color attach="background" args={[MOOD.sky]} />
        <Scene match={match} cats={cats} cur={cur} isLive={isLive} winner={winner} attack={attack} hits={hits} land={land} />
      </Canvas>
      <div style={{ position: "absolute", inset: 0, pointerEvents: "none" }}>
        <Info name={match.b.name} total={match.b_total} hp={hp.b} color="#c27a22" style={{ left: 14, top: 14 }} />
        <Info name={match.a.name} total={match.a_total} hp={hp.a} color="#2f7f61" style={{ right: 14, bottom: 100 }} />
        {banner && <div key={banner} style={{ position: "absolute", left: 0, top: "38%", padding: "6px 26px", background: "#ffd23f", border: "4px solid #101018", borderLeft: 0, borderRadius: "0 14px 14px 0", font: "900 30px system-ui", color: "#101018", letterSpacing: 1, animation: "slide .35s ease-out", textShadow: "2px 2px 0 rgba(255,255,255,.6)" }}>{banner}</div>}
        <TextBox key={cur?.id ?? "none"} announce={announce} speech={speech} />
      </div>
    </div>
  );
}
