// Shared look for the three scenes: toon (cel) shading with outlines, and original procedural creatures.
// Everything is built from primitives in code: no downloads, no assets, no audio.
import { Outlines } from "@react-three/drei";
import { useFrame } from "@react-three/fiber";
import { ReactNode, useMemo, useRef } from "react";
import * as THREE from "three";

export const SIDE = { A: "#5fb394", B: "#e0a05a" };
export const PALETTE = ["#5fb394", "#e0a05a", "#7fb0e6", "#e07f9b", "#b69be0", "#d8c15a", "#6cc4d2", "#a6abb3"];
export const INK = "#101018";

export function hash(s: string): number {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); }
  return h >>> 0;
}
export function rng(seed: number) { let t = seed; return () => { t = (t + 0x6d2b79f5) >>> 0; let r = Math.imul(t ^ (t >>> 15), 1 | t); r ^= r + Math.imul(r ^ (r >>> 7), 61 | r); return ((r ^ (r >>> 14)) >>> 0) / 4294967296; }; }

let gradient: THREE.DataTexture | null = null;
/** A 4-step light ramp: this is what makes the shading look hand-painted instead of smooth. */
export function toonGradient(): THREE.DataTexture {
  if (!gradient) {
    gradient = new THREE.DataTexture(new Uint8Array([70, 140, 210, 255]), 4, 1, THREE.RedFormat);
    gradient.minFilter = gradient.magFilter = THREE.NearestFilter;
    gradient.needsUpdate = true;
  }
  return gradient;
}

/** A toon-shaded, outlined mesh. Children are the geometry. */
export function Toon({ color, children, outline = 0.035, emissive, position, scale, rotation, castShadow = true, onClick }: {
  color: string; children: ReactNode; outline?: number; emissive?: string; position?: [number, number, number];
  scale?: number | [number, number, number]; rotation?: [number, number, number]; castShadow?: boolean; onClick?: () => void;
}) {
  return (
    <mesh position={position} scale={scale} rotation={rotation} castShadow={castShadow} receiveShadow onClick={onClick}>
      {children}
      <meshToonMaterial color={color} gradientMap={toonGradient()} emissive={emissive ?? "#000000"} />
      {outline > 0 && <Outlines thickness={outline} color={INK} />}
    </mesh>
  );
}

export type CreatureState = { speaking?: boolean; hitAt?: number; fainted?: boolean; winner?: boolean };

/** The scenes' mood: a dusk storm over a scorched, purple-grey land. One place to change the whole atmosphere. */
export const MOOD = {
  sky: "#2a1633", ground: "#4b4258", groundTop: "#5d5370", rim: "#2c2430", hillA: "#3d3150", hillB: "#33294a",
  sea: "#1b3a4f", ember: "#ff5a36", sun: "#ff8e6e", cloud: "#66597a", trunk: "#2c2230", leafA: "#3b2b4d", leafB: "#4d3a63",
};

/** An original creature, different for every name, and meant to look dangerous: dark body, slanted glowing eyes,
 *  fangs, horns, back spikes and claws. Features come from a hash of the name. */
export function Creature({ seed, color, state = {}, scale = 1 }: { seed: string; color: string; state?: CreatureState; scale?: number }) {
  const g = useRef<THREE.Group>(null);
  const body = useRef<THREE.Mesh>(null);
  const glow = useRef<THREE.PointLight>(null);
  const traits = useMemo(() => {
    const r = rng(hash(seed));
    return { shape: Math.floor(r() * 3), ears: Math.floor(r() * 3), horns: 2 + Math.floor(r() * 2), spikes: 3 + Math.floor(r() * 3), tail: 1 + Math.floor(r() * 2), cracks: 1 + Math.floor(r() * 3),
             tint: new THREE.Color(color).offsetHSL((r() - 0.5) * 0.08, -0.12, -0.24).getStyle(), phase: r() * 6 };
  }, [seed, color]);
  const sx = traits.shape === 2 ? 0.8 : 1, sy = traits.shape === 0 ? 1 : traits.shape === 1 ? 0.85 : 1.25;
  useFrame(({ clock }) => {
    if (!g.current) return;
    const t = clock.elapsedTime;
    const since = state.hitAt !== undefined ? performance.now() / 1000 - state.hitAt : 9;   // hitAt is in performance seconds
    let y = Math.sin(t * 2 + traits.phase) * 0.05, rz = 0, sc = 1, x = 0;
    if (state.speaking) { y += Math.abs(Math.sin(t * 9)) * 0.28; sc = 1 + Math.sin(t * 9) * 0.05; }
    if (since < 0.5) x = Math.sin(since * 60) * 0.12 * (1 - since * 2);
    if (state.winner) y += Math.abs(Math.sin(t * 5)) * 0.5;
    if (state.fainted) { rz = 1.5; y = -0.35; sc = 0.9; }
    g.current.position.set(x, Math.max(y, -0.4), 0);
    g.current.rotation.z += (rz - g.current.rotation.z) * 0.1;
    g.current.scale.setScalar(scale * sc * (state.fainted ? 0.92 : 1));
    const m = body.current?.material as THREE.MeshToonMaterial | undefined;
    if (m) m.emissive.set(since < 0.25 ? "#ffffff" : state.speaking ? "#5a0a14" : "#1a0508");
    if (glow.current) glow.current.intensity = state.fainted ? 0 : state.speaking ? 5 + Math.sin(t * 14) * 2 : 1.6;
  });
  const c = traits.tint, dark = new THREE.Color(c).multiplyScalar(0.55).getStyle();
  const eyeY = 0.9 * sy + 0.04, mouthY = 0.5 * sy;
  return (
    <group ref={g}>
      <pointLight ref={glow} color="#ff2a2a" distance={4} position={[0, 0.9 * sy, 0.9]} />
      <mesh ref={body} position={[0, 0.7 * sy, 0]} scale={[sx, sy, sx]} castShadow>
        <sphereGeometry args={[0.62, 24, 18]} /><meshToonMaterial color={c} gradientMap={toonGradient()} emissive="#1a0508" /><Outlines thickness={0.04} color={INK} />
      </mesh>
      {Array.from({ length: traits.cracks }).map((_, i) => <Toon key={i} color="#ff3a1a" emissive="#ff3a1a" outline={0} position={[Math.sin(i * 2.1) * 0.32, 0.5 * sy + i * 0.2, 0.52]} rotation={[0, 0, 0.6 - i * 0.5]} scale={[0.17, 0.025, 0.03]} castShadow={false}><boxGeometry /></Toon>)}
      {[-1, 1].map((s) => (
        <group key={s} position={[s * 0.22, eyeY, 0.5]}>
          <Toon color="#ffe14a" emissive="#ff3a1a" outline={0.02} castShadow={false}><sphereGeometry args={[0.13, 12, 10]} /></Toon>
          <Toon color={INK} outline={0} position={[0, 0, 0.11]} scale={[0.3, 1, 0.3]} castShadow={false}><sphereGeometry args={[0.1, 8, 8]} /></Toon>
          <Toon color={INK} outline={0} position={[-s * 0.01, 0.15, 0.08]} rotation={[0, 0, s * 0.55]} scale={[0.34, 0.07, 0.08]} castShadow={false}><boxGeometry /></Toon>
        </group>
      ))}
      <Toon color="#2a0a12" outline={0.02} position={[0, mouthY, 0.54]} scale={[0.34, 0.09, 0.06]} castShadow={false}><sphereGeometry args={[1, 12, 8]} /></Toon>
      {[-0.16, -0.055, 0.055, 0.16].map((fx, i) => <Toon key={i} color="#f6f1e6" outline={0.012} position={[fx, mouthY - 0.06, 0.575]} rotation={[Math.PI, 0, 0]} scale={[0.03, i % 3 === 0 ? 0.13 : 0.09, 0.03]} castShadow={false}><coneGeometry args={[1, 1, 5]} /></Toon>)}
      {Array.from({ length: traits.horns }).map((_, i) => {
        const s = i % 2 ? 1 : -1, big = i < 2;
        return <Toon key={i} color="#241522" position={[s * (0.3 + Math.floor(i / 2) * 0.16) * sx, 1.32 * sy + (big ? 0.08 : -0.02), 0.05]} rotation={[0.2, 0, -s * (big ? 0.45 : 0.25)]} scale={[0.1, big ? 0.55 : 0.36, 0.1]}><coneGeometry args={[1, 1, 6]} /></Toon>;
      })}
      {traits.ears === 2 && [-1, 1].map((s) => <Toon key={s} color={c} position={[s * 0.5 * sx, 1.05 * sy, 0]} rotation={[0, 0, -s * 1.1]} scale={[0.13, 0.4, 0.1]}><coneGeometry args={[1, 1, 6]} /></Toon>)}
      {Array.from({ length: traits.spikes }).map((_, i) => <Toon key={i} color="#1c1020" position={[0, (1.05 - i * 0.2) * sy, -0.5 * sx - i * 0.03]} rotation={[-1.1, 0, 0]} scale={[0.09, 0.28 - i * 0.02, 0.09]}><coneGeometry args={[1, 1, 5]} /></Toon>)}
      <Toon color={dark} position={[0, 0.5, -0.62 * sx]} rotation={[0.9, 0, 0]} scale={traits.tail === 2 ? [0.1, 0.1, 0.62] : [0.07, 0.07, 0.5]}><coneGeometry args={[1, 1, 6]} /></Toon>
      {[-1, 1].map((s) => (
        <group key={s} position={[s * 0.25 * sx, 0.1, 0.12]}>
          <Toon color={dark} scale={[0.2, 0.12, 0.26]}><sphereGeometry args={[1, 10, 8]} /></Toon>
          {[-0.06, 0, 0.06].map((cx, i) => <Toon key={i} color="#e8e0d2" outline={0.01} position={[cx, -0.02, 0.26]} rotation={[Math.PI / 2, 0, 0]} scale={[0.025, 0.1, 0.025]} castShadow={false}><coneGeometry args={[1, 1, 4]} /></Toon>)}
        </group>
      ))}
    </group>
  );
}

/** A puffy cloud: a few white toon spheres. Drifts slowly. */
export function Puff({ position, scale = 1, speed = 0.15 }: { position: [number, number, number]; scale?: number; speed?: number }) {
  const g = useRef<THREE.Group>(null);
  useFrame(({ clock }) => { if (g.current) g.current.position.x = position[0] + Math.sin(clock.elapsedTime * speed + position[2]) * 2; });
  return (
    <group ref={g} position={position} scale={scale}>
      {[[0, 0, 0, 1], [0.9, -0.1, 0.1, 0.75], [-0.9, -0.1, -0.1, 0.8], [0.3, 0.3, 0, 0.7]].map(([x, y, z, r], i) => (
        <Toon key={i} color={MOOD.cloud} outline={0.02} position={[x, y, z]} scale={r} castShadow={false}><sphereGeometry args={[0.7, 14, 12]} /></Toon>
      ))}
    </group>
  );
}

/** A little low-poly tree. */
export function Tree({ position, scale = 1 }: { position: [number, number, number]; scale?: number }) {
  return (
    <group position={position} scale={scale}>
      <Toon color={MOOD.trunk} position={[0, 0.25, 0]} scale={[0.12, 0.5, 0.12]}><cylinderGeometry args={[1, 1, 1, 6]} /></Toon>
      <Toon color={MOOD.leafA} position={[0, 0.85, 0]} scale={[0.5, 0.7, 0.5]}><coneGeometry args={[1, 1, 7]} /></Toon>
      <Toon color={MOOD.leafB} position={[0, 1.3, 0]} scale={[0.36, 0.55, 0.36]}><coneGeometry args={[1, 1, 7]} /></Toon>
    </group>
  );
}
