import { Html, OrbitControls, Sky } from "@react-three/drei";
import { Canvas, useFrame } from "@react-three/fiber";
import { useLayoutEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import type { StandingRow } from "../api";
import { Creature, MOOD, PALETTE, Puff, Toon, toonGradient, Tree, rng } from "./toon";

// The ranking as a toon hall of champions: pedestal height = rating, the band on each card = how sure we are.
export type Podium3DProps = { rows: StandingRow[] };
const MEDAL = ["#f3c969", "#cfd6e0", "#c98b5a"];

function Confetti({ at }: { at: [number, number, number] }) {
  const mesh = useRef<THREE.InstancedMesh>(null);
  const items = useMemo(() => { const r = rng(7); return Array.from({ length: 90 }, () => ({ x: (r() - 0.5) * 5, z: (r() - 0.5) * 5, phase: r() * 8, speed: 0.6 + r() * 0.8, spin: r() * 4 })); }, []);
  useLayoutEffect(() => { items.forEach((_, i) => mesh.current?.setColorAt(i, new THREE.Color(PALETTE[i % PALETTE.length]))); if (mesh.current?.instanceColor) mesh.current.instanceColor.needsUpdate = true; }, [items]);
  const dummy = useMemo(() => new THREE.Object3D(), []);
  useFrame(({ clock }) => {
    items.forEach((p, i) => {
      dummy.position.set(at[0] + p.x, at[1] + 7 - ((clock.elapsedTime * p.speed + p.phase) % 8), at[2] + p.z);
      dummy.rotation.set(clock.elapsedTime * p.spin, clock.elapsedTime, 0);
      dummy.scale.setScalar(0.12);
      dummy.updateMatrix();
      mesh.current?.setMatrixAt(i, dummy.matrix);
    });
    if (mesh.current) mesh.current.instanceMatrix.needsUpdate = true;
  });
  return <instancedMesh ref={mesh} args={[undefined, undefined, items.length]}><boxGeometry /><meshToonMaterial gradientMap={toonGradient()} /></instancedMesh>;
}

function Pedestal({ row, x, target, index, range, width }: { row: StandingRow; x: number; target: number; index: number; range: [number, number]; width: number }) {
  const column = useRef<THREE.Mesh>(null);
  const top = useRef<THREE.Group>(null);
  const cur = useRef(0.01);
  const crown = useRef<THREE.Group>(null);
  useFrame(({ clock }) => {
    const wait = clock.elapsedTime > index * 0.12;                      // pedestals rise one after another
    if (wait) cur.current += (target - cur.current) * 0.06;
    column.current?.scale.set(1, Math.max(cur.current, 0.01), 1);
    if (column.current) column.current.position.y = cur.current / 2;
    if (top.current) top.current.position.y = cur.current;
    if (crown.current) crown.current.position.y = 1.9 + Math.sin(clock.elapsedTime * 3) * 0.08;
  });
  const color = MEDAL[row.rank - 1] ?? "#7fb0e6";
  const pos = (v: number) => (range[1] > range[0] ? ((v - range[0]) / (range[1] - range[0])) * 100 : 50);
  return (
    <group position={[x, 0, 0]}>
      {row.rank === 1 && <Toon color="#f3c969" position={[0, 0.12, 0]} scale={[width * 1.4, 0.24, width * 1.4]}><cylinderGeometry args={[1, 1.1, 1, 24]} /></Toon>}
      <mesh ref={column} castShadow receiveShadow scale={[1, 0.01, 1]}>
        <cylinderGeometry args={[width * 0.5, width * 0.55, 1, 24]} />
        <meshToonMaterial color={color} gradientMap={toonGradient()} />
      </mesh>
      <group ref={top}>
        <Creature seed={row.name} color={color} scale={0.8} state={{ winner: row.rank === 1 }} />
        {row.rank === 1 && (
          <group ref={crown}>
            <Toon color="#f3c969" rotation={[Math.PI / 2, 0, 0]} scale={0.5}><torusGeometry args={[0.5, 0.1, 8, 20]} /></Toon>
            {[0, 1, 2, 3, 4].map((i) => <Toon key={i} color="#f3c969" position={[Math.cos(i * 1.257) * 0.25, 0.28, Math.sin(i * 1.257) * 0.25]} scale={[0.09, 0.3, 0.09]}><coneGeometry args={[1, 1, 5]} /></Toon>)}
          </group>
        )}
        <Html center position={[0, 2.7, 0]} distanceFactor={9} style={{ pointerEvents: "none" }}>
          <div style={{ width: 150, padding: "6px 8px", borderRadius: 10, background: "#fffdf5", border: "3px solid #101018", font: "600 12px system-ui", color: "#101018", textAlign: "center" }}>
            <div style={{ fontSize: 13 }}>{row.name.length > 18 ? row.name.slice(0, 17) + "…" : row.name}</div>
            <div style={{ opacity: 0.7 }}>{row.rank_lo === row.rank_hi ? `rank ${row.rank}` : `rank ${row.rank_lo}-${row.rank_hi}`} · {row.wins}-{row.losses}</div>
            <div style={{ position: "relative", height: 10, margin: "5px 2px 2px", background: "#ddd6c2", border: "2px solid #101018", borderRadius: 99 }}>
              <div style={{ position: "absolute", inset: 0, width: `${pos(row.rating)}%`, background: color, borderRadius: 99 }} />
              <div style={{ position: "absolute", top: -2, bottom: -2, left: `${pos(row.rating_lo)}%`, width: `${Math.max(pos(row.rating_hi) - pos(row.rating_lo), 2)}%`, background: "rgba(16,16,24,.25)", border: "1px dashed #101018" }} />
            </div>
            <div>{Math.round(row.rating)}</div>
          </div>
        </Html>
      </group>
    </group>
  );
}

function Hall({ rows }: Podium3DProps) {
  const ordered = useMemo(() => [...rows].sort((a, b) => a.rank - b.rank), [rows]);
  const n = ordered.length;
  const spacing = n > 12 ? 1.15 : 1.7, width = n > 12 ? 0.8 : 1.15;
  const lo = Math.min(...ordered.map((r) => r.rating)) - 60, hi = Math.max(...ordered.map((r) => r.rating)) + 60;
  const range: [number, number] = [Math.min(...ordered.map((r) => r.rating_lo)), Math.max(...ordered.map((r) => r.rating_hi))];
  const height = (r: number) => 1.2 + ((r - lo) / Math.max(hi - lo, 1)) * 6.8;
  const trees = useMemo(() => { const r = rng(3); return Array.from({ length: 14 }, (_, i) => ({ a: (i / 14) * Math.PI * 2 + r() * 0.3, d: 15 + r() * 4, s: 0.9 + r() * 0.8 })); }, []);
  return (
    <>
      <Sky sunPosition={[-40, 4, -20]} turbidity={9} rayleigh={3} mieCoefficient={0.02} />
      <fog attach="fog" args={[MOOD.sky, 20, 55]} />
      <ambientLight intensity={0.6} color="#b9a6d8" />
      <pointLight position={[0, 6, 4]} intensity={18} color={MOOD.ember} distance={18} />
      <directionalLight color={MOOD.sun} position={[-8, 9, 6]} intensity={1.5} castShadow shadow-mapSize={[2048, 2048]} shadow-camera-left={-14} shadow-camera-right={14} shadow-camera-top={12} shadow-camera-bottom={-6} />
      <Toon color={MOOD.ground} position={[0, -0.15, 0]} castShadow={false}><cylinderGeometry args={[18, 18, 0.3, 48]} /></Toon>
      <Toon color={MOOD.rim} position={[0, -0.4, 0]} castShadow={false}><cylinderGeometry args={[18.6, 18.8, 0.3, 48]} /></Toon>
      {trees.map((t, i) => <Tree key={i} position={[Math.cos(t.a) * t.d * 0.8, 0, Math.sin(t.a) * t.d * 0.5 - 2]} scale={t.s} />)}
      {[[-10, 11, -14], [8, 13, -16], [18, 10, -8], [-16, 12, -4]].map((p, i) => <Puff key={i} position={p as [number, number, number]} scale={1.6} />)}
      {ordered.map((r, i) => <Pedestal key={r.application_id} row={r} x={(i - (n - 1) / 2) * spacing} target={height(r.rating)} index={i} range={range} width={width} />)}
      {n > 0 && <Confetti at={[(0 - (n - 1) / 2) * spacing, 0, 0]} />}
      {n === 0 && <Html center><div style={{ font: "600 18px system-ui", color: "#101018", background: "#fffdf5", padding: "8px 14px", border: "3px solid #101018", borderRadius: 12 }}>No ranking yet</div></Html>}
    </>
  );
}

export default function Podium3D({ rows }: Podium3DProps) {
  return (
    <Canvas shadows dpr={[1, 2]} camera={{ position: [0, 6, 14], fov: 45 }} gl={{ antialias: true, powerPreference: "high-performance" }}>
      <color attach="background" args={[MOOD.sky]} />
      <Hall rows={rows} />
      <OrbitControls makeDefault autoRotate autoRotateSpeed={0.4} maxPolarAngle={1.45} minDistance={6} maxDistance={26} target={[0, 2.5, 0]} />
    </Canvas>
  );
}
