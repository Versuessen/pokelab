import { lazy, Suspense, useEffect, useState } from "react";
import { AppProvider, useApp } from "./state/store.jsx";
import { Sidebar, Toasts, Topbar, useNarrow } from "./components/Shell.jsx";
import { Spinner } from "./components/ui.jsx";
import { UpdateNotice } from "./components/UpdateNotice.jsx";
import Home from "./screens/Home.jsx";

const SCREENS = {
  team: lazy(() => import("./screens/Team.jsx")),
  train: lazy(() => import("./screens/Train.jsx")),
  sessions: lazy(() => import("./screens/Sessions.jsx")),
  plan: lazy(() => import("./screens/Plan.jsx")),
  review: lazy(() => import("./screens/Review.jsx")),
  activity: lazy(() => import("./screens/Activity.jsx")),
  setup: lazy(() => import("./screens/Setup.jsx")),
  settings: lazy(() => import("./screens/Settings.jsx")),
  help: lazy(() => import("./screens/Help.jsx")),
};

function Boot() {
  const { backend } = useApp();
  const failed = backend.phase === "failed";
  return (
    <div className="page"><div className="boot">
      {!failed && <Spinner label={backend.phase === "preparing" ? "Preparing the lab" : "Starting the lab"} />}
      <div>
        <h2>{failed ? "The lab engine did not start" : backend.phase === "preparing" ? "First start: setting up Python and PokeLab" : "Starting the lab engine"}</h2>
        <p className="muted">{failed ? backend.error : "This takes a minute or two the first time, then a few seconds."}</p>
      </div>
      {backend.log?.length > 0 && <pre className="pre-block">{backend.log.slice(-18).join("\n")}</pre>}
    </div></div>
  );
}

function Shell() {
  const { screen, ready } = useApp();
  const narrow = useNarrow();
  const [collapsed, setCollapsed] = useState(() => { try { return localStorage.getItem("pokelab.sidebar") === "collapsed"; } catch { return false; } });
  useEffect(() => { try { localStorage.setItem("pokelab.sidebar", collapsed ? "collapsed" : "open"); } catch { /* */ } }, [collapsed]);
  const S = SCREENS[screen];
  return (
    <div className="shell" data-collapsed={collapsed || narrow}>
      <Sidebar collapsed={collapsed || narrow} narrow={narrow} onToggle={() => setCollapsed((c) => !c)} />
      <main className="main">
        <Topbar />
        <div className="content" id="content" tabIndex={-1}>
          {!ready ? <Boot /> : (
            <Suspense fallback={<div className="page"><Spinner /></div>}>
              {S ? <S key={screen} /> : <Home />}
            </Suspense>
          )}
        </div>
      </main>
      <UpdateNotice />
      <Toasts />
    </div>
  );
}

export default function App() {
  return <AppProvider><Shell /></AppProvider>;
}
