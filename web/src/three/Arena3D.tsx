import type { TLive, TMatch, TSnapshot } from "../api";

// PLACEHOLDER: a worker replaces this file. Contract: props below; default export; render the live match as a 3D arena.
export type Arena3DProps = { snap: TSnapshot; live: Record<string, TLive>; match: TMatch };
export default function Arena3D(_: Arena3DProps) { return <div className="muted" style={{ padding: 24 }}>placeholder: arena</div>; }
