import { useEffect, useState } from "react";
import { api, User } from "./api";
import Home from "./Home";
import Wizard from "./Wizard";

// Hash routes: #/ (home)  #/p/<id>/<step>
function useRoute() {
  const [hash, setHash] = useState(location.hash || "#/");
  useEffect(() => {
    const on = () => setHash(location.hash || "#/");
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  const m = hash.match(/^#\/p\/([^/]+)(?:\/(\w+))?(?:\/([^/?]+))?/);
  return m ? { id: m[1], step: m[2] ?? "details", sub: m[3] ?? null } : null;
}

export default function App() {
  const route = useRoute();
  const [user, setUser] = useState<User | null>(null);
  useEffect(() => { api.me().then(setUser).catch(() => setUser(null)); }, []);
  return (
    <>
      <header className="top">
        <a className="brand" href="#/">Sieve</a>
        <span className="who">{user ? user.name : ""}</span>
      </header>
      <main>{route ? <Wizard key={route.id} id={route.id} step={route.step} sub={route.sub} /> : <Home />}</main>
    </>
  );
}
