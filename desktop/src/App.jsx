import { lazy, Suspense, useEffect, useState } from "react";
import { CircleCheck, CircleDashed, CircleX, LoaderCircle, RefreshCw } from "lucide-react";
import { AppProvider, useApp } from "./state/store.jsx";
import { Sidebar, Toasts, Topbar, useNarrow } from "./components/Shell.jsx";
import { Button, ICON, Spinner } from "./components/ui.jsx";
import { UpdateNotice } from "./components/UpdateNotice.jsx";
import { IconProvider } from "./lib/dex.js";
import { LegalityProvider } from "./components/Legality.jsx";
import TrainHome from "./screens/TrainHome.jsx";
import Training from "./screens/Training.jsx";
import { DiscordPresence } from "./lib/discord.js";
import { CloseGuard } from "./components/CloseGuard.jsx";
import { Notifier } from "./components/Notifier.jsx";
import { ErrorBoundary, lazyRetry } from "./components/ErrorBoundary.jsx";

const SCREENS = {
  training: Training,                         // bundled: opening a training must not wait for a download
  teams: lazy(lazyRetry(() => import("./screens/Teams.jsx"))),
  library: lazy(lazyRetry(() => import("./screens/Library.jsx"))),
  review: lazy(lazyRetry(() => import("./screens/Review.jsx"))),
  help: lazy(lazyRetry(() => import("./screens/Help.jsx"))),
  settings: lazy(lazyRetry(() => import("./screens/Settings.jsx"))),
  // expert tools
  xtrain: lazy(lazyRetry(() => import("./screens/Train.jsx"))),
  sessions: lazy(lazyRetry(() => import("./screens/Sessions.jsx"))),
  plan: lazy(lazyRetry(() => import("./screens/Plan.jsx"))),
  activity: lazy(lazyRetry(() => import("./screens/Activity.jsx"))),
  setup: lazy(lazyRetry(() => import("./screens/Setup.jsx"))),
  team: lazy(lazyRetry(() => import("./screens/Team.jsx"))),
};

/** The lab engine itself is starting (first start: its own Python). */
function Boot() {
  const { backend } = useApp();
  const failed = backend.phase === "failed";
  return (
    <div className="page"><div className="boot">
      {!failed && <Spinner label="Starting" />}
      <div>
        <h2>{failed ? "PokéLab could not start" : "Getting PokéLab ready"}</h2>
        <p className="muted">{failed ? backend.error : backend.phase === "preparing" ? "First start: setting up PokéLab on this computer. This takes a minute or two, once." : "Starting…"}</p>
      </div>
      {failed && backend.log?.length > 0 && <pre className="pre-block">{backend.log.slice(-14).join("\n")}</pre>}
    </div></div>
  );
}

const STEP_ICON = { done: CircleCheck, running: LoaderCircle, failed: CircleX, skipped: CircleCheck, pending: CircleDashed };

/** Components install themselves; this only shows how far it is. */
function SetupScreen() {
  const { setup, retrySetup } = useApp();
  const [details, setDetails] = useState(false);
  const steps = setup?.steps || [];
  const done = steps.filter((s) => s.status === "done" || s.status === "skipped").length;
  const failed = setup?.phase === "failed";
  return (
    <div className="page"><div className="boot setup">
      <div>
        <h2>{failed ? "Setup stopped" : "Getting PokéLab ready"}</h2>
        <p className="muted">{failed ? "Something went wrong while installing. Check the internet connection and try again." : "PokéLab is installing the battle simulator and everything it needs. This happens once and takes a few minutes; there is nothing to choose."}</p>
      </div>
      <div className="progress" role="progressbar" aria-valuenow={done} aria-valuemin={0} aria-valuemax={steps.length || 5}>
        <span style={{ width: `${Math.max(4, (100 * done) / (steps.length || 5))}%` }} />
      </div>
      <ul className="setup__steps">
        {steps.map((s) => {
          const I = STEP_ICON[s.status] || CircleDashed;
          return (
            <li key={s.name} className={`setup__step is-${s.status}`}>
              <I {...ICON} className={s.status === "running" ? "spin" : ""} aria-hidden="true" />
              <span>{s.title}</span>
            </li>
          );
        })}
      </ul>
      {failed && <p className="neg">{setup.error}</p>}
      <div className="actions" style={{ justifyContent: "center" }}>
        {failed && <Button variant="primary" icon={RefreshCw} onClick={retrySetup}>Try again</Button>}
        <button type="button" className="linkbtn" onClick={() => setDetails((d) => !d)}>{details ? "Hide details" : "Show details"}</button>
      </div>
      {details && <pre className="pre-block">{(setup?.log || []).slice(-20).join("\n")}</pre>}
    </div></div>
  );
}

function Shell() {
  const { screen, params, engineUp, setup, setScreen, backend } = useApp();
  const narrow = useNarrow();
  const [collapsed, setCollapsed] = useState(() => { try { return localStorage.getItem("pokelab.sidebar") === "collapsed"; } catch { return false; } });
  useEffect(() => { try { localStorage.setItem("pokelab.sidebar", collapsed ? "collapsed" : "open"); } catch { /* */ } }, [collapsed]);
  // Fetch the other screens' code while idle, so switching screens shows no loading flash.
  useEffect(() => {
    const t = setTimeout(() => {
      for (const f of [() => import("./screens/Teams.jsx"), () => import("./screens/Library.jsx"), () => import("./screens/Settings.jsx"), () => import("./screens/Help.jsx")]) f().catch(() => {});
    }, 2500);
    return () => clearTimeout(t);
  }, []);
  const S = SCREENS[screen];
  const ready = engineUp && setup?.phase === "ready";
  return (
    <IconProvider ready={ready}>
     <LegalityProvider ready={ready}>
      <div className="shell" data-collapsed={collapsed || narrow}>
        <Sidebar collapsed={collapsed || narrow} narrow={narrow} onToggle={() => setCollapsed((c) => !c)} />
        <main className="main">
          <Topbar />
          <div className="content" id="content" tabIndex={-1}>
            {!engineUp ? <Boot /> : !ready ? <SetupScreen /> : (
              <ErrorBoundary screen={screen} resetKey={screen + JSON.stringify(params)} version={backend.version}
                onHome={screen === "home" ? null : () => setScreen("home")}>
                <Suspense fallback={<div className="page page--loading"><Spinner label="Opening" /></div>}>
                  {S ? <S key={screen} /> : <TrainHome />}
                </Suspense>
              </ErrorBoundary>
            )}
          </div>
        </main>
        <UpdateNotice />
        <Toasts />
        <DiscordPresence screen={screen} ready={ready} />
        <CloseGuard />
        <Notifier />
      </div>
     </LegalityProvider>
    </IconProvider>
  );
}

export default function App() {
  return (
    <ErrorBoundary variant="root" screen="app">
      <AppProvider><Shell /></AppProvider>
    </ErrorBoundary>
  );
}
