import { Html, OrbitControls, Sky } from "@react-three/drei";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { useLayoutEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import type { MapView } from "../api";
import { MOOD, PALETTE, Puff, Toon, toonGradient, Tree, hash, rng } from "./toon";

// The candidate map as a toon world: every cluster is an island, every candidate a little beacon standing on it.
export type Galaxy3DProps = { view: MapView; focus: string | null; onFocus: (clusterId: string | null) => void };
const SCALE = 16;
const TIER_SCALE = { strong: 1.0, possible: 0.8, unlikely: 0.6, unranked: 0.7 } as const;

type Island = { id: string; label: string; color: string; x: number; z: number; h: number; trees: { x: number; z: number; s: number }[] };

function Spinner({ position }: { position: [number, number, number] }) {
  const m = useRef<THREE.Group>(null);
  useFrame(({ clock }) => { if (m.current) { m.current.rotation.y = clock.elapsedTime * 2; m.current.position.y = position[1] + Math.sin(clock.elapsedTime * 3) * 0.08; } });
  return <group ref={m} position={position}><Toon color="#f3c969" outline={0.02} castShadow={false}><octahedronGeometry args={[0.18]} /></Toon></group>;
}

function Waves({ island }: { island: Island }) {
  const ring = useRef<THREE.Mesh>(null);
  useFrame(({ clock }) => {
    const t = (clock.elapsedTime * 0.35 + (island.x + island.z)) % 1;
    if (!ring.current) return;
    ring.current.scale.setScalar(1 + t * 0.5);
    (ring.current.material as THREE.MeshBasicMaterial).opacity = 0.6 * (1 - t);
  });
  return <mesh ref={ring} position={[island.x, 0.03, island.z]} rotation={[-Math.PI / 2, 0, 0]}><ringGeometry args={[2.5, 2.7, 40]} /><meshBasicMaterial color="#ffffff" transparent opacity={0.5} depthWrite={false} /></mesh>;
}

/** Flies the camera to the focused island, then hands control back to the user. */
function Rig({ focus, islands }: { focus: string | null; islands: Island[] }) {
  const { camera, controls } = useThree();
  const until = useRef(0);
  const last = useRef<string | null | undefined>(undefined);
  useFrame(({ clock }) => {
    if (last.current !== focus) { last.current = focus; until.current = clock.elapsedTime + 1.8; }
    const c = controls as unknown as { target: THREE.Vector3; autoRotate: boolean } | null;
    if (!c) return;
    const isl = islands.find((i) => i.id === focus);
    c.autoRotate = !isl;
    if (clock.elapsedTime > until.current) return;
    const target = isl ? new THREE.Vector3(isl.x, isl.h, isl.z) : new THREE.Vector3(0, 0, 0);
    const want = isl ? target.clone().add(new THREE.Vector3(0, 3.5, 5.5)) : new THREE.Vector3(0, 9, 16);
    c.target.lerp(target, 0.07);
    camera.position.lerp(want, 0.05);
  });
  return null;
}

function World({ view, focus, onFocus }: Galaxy3DProps) {
  const [hover, setHover] = useState<number | null>(null);
  const beacons = useRef<THREE.InstancedMesh>(null);
  const clusterIndex = useMemo(() => new Map(view.clusters.map((c, i) => [c.id, i])), [view.clusters]);
  const islands: Island[] = useMemo(() => view.clusters.map((c, i) => {
    const r = rng(hash(c.id));
    return { id: c.id, label: c.label, color: PALETTE[i % 8], x: (c.x - 0.5) * SCALE, z: (c.y - 0.5) * SCALE, h: 0.5 + (c.z ?? 0.5) * 1.2,
             trees: Array.from({ length: 4 }, () => ({ x: (r() - 0.5) * 3, z: (r() - 0.5) * 3, s: 0.6 + r() * 0.5 })) };
  }), [view.clusters]);
  const byId = useMemo(() => new Map(islands.map((i) => [i.id, i])), [islands]);
  const spots = useMemo(() => view.points.map((p) => {
    const isl = byId.get(p.cluster_id), c = view.clusters.find((k) => k.id === p.cluster_id);
    if (!isl || !c) return new THREE.Vector3();
    const dx = (p.x - c.x) * 40, dz = (p.y - c.y) * 40, len = Math.hypot(dx, dz), k = len > 1.5 ? 1.5 / len : 1;
    return new THREE.Vector3(isl.x + dx * k, isl.h + 0.35, isl.z + dz * k);
  }), [view.points, view.clusters, byId]);
  const routes = useMemo(() => islands.flatMap((a) => {   // each island links to its nearest neighbour
    const near = islands.filter((b) => b !== a).sort((p, q) => Math.hypot(p.x - a.x, p.z - a.z) - Math.hypot(q.x - a.x, q.z - a.z))[0];
    return near ? Array.from({ length: 9 }, (_, i) => new THREE.Vector3(a.x + ((near.x - a.x) * (i + 1)) / 10, 0.06, a.z + ((near.z - a.z) * (i + 1)) / 10)) : [];
  }), [islands]);
  const dummy = useMemo(() => new THREE.Object3D(), []);
  useLayoutEffect(() => {
    const m = beacons.current;
    if (!m) return;
    view.points.forEach((p, i) => {
      const dim = focus !== null && focus !== p.cluster_id;
      dummy.position.copy(spots[i]);
      dummy.scale.setScalar(0.32 * TIER_SCALE[p.tier] * (dim ? 0.8 : 1));
      dummy.updateMatrix();
      m.setMatrixAt(i, dummy.matrix);
      const col = new THREE.Color(PALETTE[(clusterIndex.get(p.cluster_id) ?? 0) % 8]);
      if (dim) col.offsetHSL(0, -0.35, 0.18);
      m.setColorAt(i, col);
    });
    m.instanceMatrix.needsUpdate = true;
    if (m.instanceColor) m.instanceColor.needsUpdate = true;
  }, [view.points, spots, focus, clusterIndex, dummy]);

  return (
    <>
      <Sky sunPosition={[-50, 4, -20]} turbidity={9} rayleigh={3} mieCoefficient={0.02} />
      <fog attach="fog" args={[MOOD.sky, 40, 110]} />
      <ambientLight intensity={1.25} color="#c9b8e6" />
      <pointLight position={[0, 8, 0]} intensity={60} color={MOOD.ember} distance={40} />
      <directionalLight color={MOOD.sun} position={[-10, 10, 8]} intensity={1.5} castShadow shadow-mapSize={[2048, 2048]} shadow-camera-left={-14} shadow-camera-right={14} shadow-camera-top={14} shadow-camera-bottom={-14} />
      <mesh rotation={[-Math.PI / 2, 0, 0]} receiveShadow onClick={() => onFocus(null)}><planeGeometry args={[120, 120]} /><meshToonMaterial color="#2f6485" gradientMap={toonGradient()} /></mesh>
      {[[-16, 9, -14], [14, 11, -18], [20, 8, 6], [-20, 10, 8], [2, 12, 16]].map((p, i) => <Puff key={i} position={p as [number, number, number]} scale={1.8} speed={0.1 + i * 0.03} />)}
      {routes.map((p, i) => <Toon key={i} color="#fff4c9" outline={0.015} position={p.toArray()} castShadow={false}><sphereGeometry args={[0.07, 8, 6]} /></Toon>)}
      {islands.map((isl) => {
        const dim = focus !== null && focus !== isl.id;
        return (
          <group key={isl.id} scale={dim ? 0.88 : 1}>
            <Waves island={isl} />
            <group position={[isl.x, 0, isl.z]} onClick={(e) => { e.stopPropagation(); onFocus(isl.id); }}>
              <Toon color={MOOD.rim} position={[0, isl.h / 2 - 0.1, 0]}><cylinderGeometry args={[2.1, 2.5, isl.h + 0.2, 24]} /></Toon>
              <Toon color={dim ? "#6a6178" : MOOD.groundTop} position={[0, isl.h, 0]}><cylinderGeometry args={[2.1, 2.1, 0.16, 24]} /></Toon>
              <Toon color={isl.color} position={[0, isl.h + 0.18, 0]} scale={[1.2, 0.05, 1.2]}><cylinderGeometry args={[1, 1, 1, 24]} /></Toon>
              {isl.trees.map((t, i) => <Tree key={i} position={[t.x, isl.h + 0.08, t.z]} scale={t.s} />)}
              <Html center position={[0, isl.h + 2.1, 0]} distanceFactor={11} style={{ pointerEvents: "none" }}>
                <div style={{ padding: "3px 10px", borderRadius: 99, background: "#fffdf5", border: `3px solid ${dim ? "#9a9a9a" : "#101018"}`, font: "700 12px system-ui", color: "#101018", whiteSpace: "nowrap", opacity: dim ? 0.6 : 1 }}>{isl.label}</div>
              </Html>
            </group>
          </group>
        );
      })}
      {view.points.length > 0 && (
        <instancedMesh ref={beacons} args={[undefined, undefined, view.points.length]} castShadow
          onPointerMove={(e) => { e.stopPropagation(); setHover(e.instanceId ?? null); }} onPointerOut={() => setHover(null)}
          onClick={(e) => { e.stopPropagation(); if (e.instanceId !== undefined) onFocus(view.points[e.instanceId].cluster_id); }}>
          <sphereGeometry args={[1, 16, 12]} /><meshToonMaterial gradientMap={toonGradient()} />
        </instancedMesh>
      )}
      {view.points.map((p, i) => p.tier === "strong" ? <Spinner key={p.application_id} position={[spots[i].x, spots[i].y + 0.65, spots[i].z]} /> : null)}
      {hover !== null && view.points[hover] && (
        <Html position={[spots[hover].x, spots[hover].y + 0.9, spots[hover].z]} center style={{ pointerEvents: "none" }}>
          <div style={{ padding: "4px 9px", borderRadius: 8, background: "#fffdf5", border: "3px solid #101018", font: "600 12px system-ui", color: "#101018", whiteSpace: "nowrap" }}>
            {view.points[hover].name} · {view.points[hover].tier}{view.points[hover].rank ? ` · #${view.points[hover].rank}` : ""}
          </div>
        </Html>
      )}
      <Rig focus={focus} islands={islands} />
    </>
  );
}

export default function Galaxy3D(props: Galaxy3DProps) {
  return (
    <Canvas shadows dpr={[1, 2]} camera={{ position: [0, 9, 16], fov: 45 }} gl={{ antialias: true, powerPreference: "high-performance" }} onPointerMissed={() => props.onFocus(null)}>
      <color attach="background" args={[MOOD.sky]} />
      <World {...props} />
      <OrbitControls makeDefault enableDamping autoRotate autoRotateSpeed={0.3} maxPolarAngle={1.45} minDistance={4} maxDistance={32} />
    </Canvas>
  );
}
