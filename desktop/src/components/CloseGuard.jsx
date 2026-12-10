/**
 * Closing the window while a training battles: ask first. Closing stops the lab
 * engine; trainings save and pause on their own (they notice their parent is
 * gone) and "Continue training" picks them up next time.
 */
import { useEffect, useRef, useState } from "react";
import { inTauri } from "../lib/api.js";
import { useApp } from "../state/store.jsx";
import { Button, Dialog } from "./ui.jsx";

export function CloseGuard() {
  const { running, pauseTask } = useApp();
  const [ask, setAsk] = useState(false);
  const battling = running.filter((t) => ["running", "resuming"].includes(t.status) && ["auto", "resume"].includes(t.kind));
  const ref = useRef(battling);
  ref.current = battling;

  useEffect(() => {
    if (!inTauri) return undefined;
    let off = null, gone = false;
    import("@tauri-apps/api/window").then(({ getCurrentWindow }) => {
      if (gone) return;
      getCurrentWindow().onCloseRequested((e) => {
        if (ref.current.length) { e.preventDefault(); setAsk(true); }
      }).then((f) => { off = f; });
    }).catch(() => {});
    return () => { gone = true; if (off) off(); };
  }, []);

  const close = async () => {
    setAsk(false);
    await Promise.all(ref.current.map((t) => pauseTask(t.id).catch(() => {})));
    await new Promise((r) => setTimeout(r, 1200));         // let them save
    const { getCurrentWindow } = await import("@tauri-apps/api/window");
    await getCurrentWindow().destroy();
  };
  const n = battling.length;
  return (
    <Dialog open={ask} onClose={() => setAsk(false)} title={n === 1 ? "A training is running" : `${n} trainings are running`}
      footer={<>
        <Button onClick={() => setAsk(false)}>Keep PokéLab open</Button>
        <Button variant="primary" onClick={close}>Pause and close</Button>
      </>}>
      <p>Trainings only run while PokéLab is open. Closing pauses {n === 1 ? "it" : "them"} with every battle so far saved; <b>Continue training</b> picks up where {n === 1 ? "it" : "they"} stopped.</p>
    </Dialog>
  );
}
