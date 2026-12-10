import { Component, ReactNode, Suspense, lazy } from "react";

// The three immersive scenes load on demand, so the main app stays small. Workers rewrite the three scene files only.
export const Galaxy3D = lazy(() => import("./Galaxy3D"));
export const Arena3D = lazy(() => import("./Arena3D"));
export const Podium3D = lazy(() => import("./Podium3D"));

export function hasWebGL(): boolean {
  try { const c = document.createElement("canvas"); return !!(c.getContext("webgl2") || c.getContext("webgl")); } catch { return false; }
}

class Boundary extends Component<{ children: ReactNode }, { err: string }> {
  state = { err: "" };
  static getDerivedStateFromError(e: Error) { return { err: e.message }; }
  render() { return this.state.err ? <div className="banner error">The 3D view could not start: {this.state.err}</div> : this.props.children; }
}

/** Frame for a 3D scene: checks WebGL, catches scene errors, shows a loader while the 3D code loads. */
export function SceneFrame({ children, height = 560 }: { children: ReactNode; height?: number }) {
  if (!hasWebGL()) return <div className="banner error">This browser cannot show 3D (WebGL is off). Use the 2D view.</div>;
  return (
    <div className="scene" style={{ height }}>
      <Boundary><Suspense fallback={<div className="muted" style={{ padding: 24 }}>Loading the 3D scene…</div>}>{children}</Suspense></Boundary>
    </div>
  );
}
