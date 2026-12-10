import { Component } from "react";
import { ClipboardCopy, Home, RefreshCw } from "lucide-react";
import { api } from "../lib/api.js";

/** Send a front-end error to the lab engine's log (data/logs/ui-errors.log). Best effort. */
export function reportError(kind, error, extra = {}) {
  try {
    const e = error instanceof Error ? error : new Error(String(error?.reason ?? error?.message ?? error));
    api("POST", "/api/client-error", {
      kind, message: e.message, stack: String(e.stack || "").slice(0, 4000),
      screen: extra.screen || null, component: String(extra.componentStack || "").slice(0, 3000),
      agent: navigator.userAgent,
    }).catch(() => {});
  } catch { /* never throw from the error reporter */ }
}

let installed = false;
/** Uncaught errors and rejected promises outside React's render go to the log too. */
export function installGlobalErrorLog() {
  if (installed || typeof window === "undefined") return;
  installed = true;
  window.addEventListener("error", (ev) => reportError("window", ev.error || ev.message));
  window.addEventListener("unhandledrejection", (ev) => reportError("promise", ev.reason));
}

/**
 * Catches a render error in one screen so the rest of the app keeps working.
 * `variant="root"` is the last line of defence around the whole window.
 */
export class ErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { error: null, info: null, copied: false };
  }
  static getDerivedStateFromError(error) { return { error }; }
  componentDidCatch(error, info) {
    this.setState({ info });
    reportError(this.props.variant === "root" ? "root" : "screen", error, { screen: this.props.screen, componentStack: info?.componentStack });
  }
  componentDidUpdate(prev) {
    if (this.state.error && prev.resetKey !== this.props.resetKey) this.setState({ error: null, info: null, copied: false });
  }
  details() {
    const { error, info } = this.state;
    return [`PokéLab ${this.props.version || ""} · screen: ${this.props.screen || "-"}`, String(error?.stack || error),
      info?.componentStack ? `Components:${info.componentStack}` : ""].join("\n\n").trim();
  }
  render() {
    const { error, copied } = this.state;
    if (!error) return this.props.children;
    const chunk = /dynamically imported module|Importing a module script failed|error loading dynamically/i.test(String(error?.message));
    const copy = async () => {
      try { await navigator.clipboard.writeText(this.details()); this.setState({ copied: true }); } catch { /* clipboard blocked */ }
    };
    return (
      <div className={this.props.variant === "root" ? "crash crash--root" : "page"}>
        <section className="card crash__card" role="alert">
          <h2 className="card__title">{chunk ? "This screen could not be loaded" : "Something went wrong on this screen"}</h2>
          <p className="muted">
            {chunk ? "Part of the app did not load. Reloading the window usually fixes this."
              : "The rest of PokéLab still works, and no training was affected. The details below were saved to the log in the data folder (logs/ui-errors.log)."}
          </p>
          <p className="crash__msg mono small">{String(error?.message || error)}</p>
          <div className="actions">
            {chunk || this.props.variant === "root"
              ? <button type="button" className="btn btn--primary" onClick={() => location.reload()}><RefreshCw size={16} strokeWidth={1.5} aria-hidden="true" /> Reload</button>
              : <button type="button" className="btn btn--primary" onClick={() => this.setState({ error: null, info: null })}><RefreshCw size={16} strokeWidth={1.5} aria-hidden="true" /> Try again</button>}
            {this.props.onHome && <button type="button" className="btn" onClick={this.props.onHome}><Home size={16} strokeWidth={1.5} aria-hidden="true" /> Back to Train</button>}
            <button type="button" className="btn btn--ghost" onClick={copy}><ClipboardCopy size={16} strokeWidth={1.5} aria-hidden="true" /> {copied ? "Copied" : "Copy details"}</button>
          </div>
          <details className="crash__details">
            <summary className="muted small">Technical details</summary>
            <pre className="pre-block">{this.details()}</pre>
          </details>
        </section>
      </div>
    );
  }
}

/** React.lazy with one retry: a chunk that failed to load once (a slow first start) usually loads the second time. */
export function lazyRetry(factory) {
  return () => factory().catch(() => new Promise((r) => setTimeout(r, 400)).then(factory));
}
