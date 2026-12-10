import type { MapView } from "../api";

// PLACEHOLDER: a worker replaces this file. Contract: props below; default export; render an immersive 3D galaxy.
export type Galaxy3DProps = { view: MapView; focus: string | null; onFocus: (clusterId: string | null) => void };
export default function Galaxy3D(_: Galaxy3DProps) { return <div className="muted" style={{ padding: 24 }}>placeholder: galaxy</div>; }
