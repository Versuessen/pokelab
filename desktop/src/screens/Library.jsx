import { useState } from "react";
import { emptyTeam, formatLabel } from "../lib/dex.js";
import { useDiscord } from "../lib/discord.js";
import { useApp } from "../state/store.jsx";
import { FormatPicker, formatName } from "../components/FormatPicker.jsx";
import { LibraryBrowser, libraryToSets } from "../components/LibraryBrowser.jsx";
import { useApi } from "../components/lab.jsx";
import { Button, Card, Dialog, Tabs } from "../components/ui.jsx";
import { MetaOverview } from "../components/MetaOverview.jsx";

/** Browse what people play in a format; start a training from any team. */
export default function Library() {
  const { draft, setDraft, setScreen } = useApp();
  const [format, setFormat] = useState(draft?.format || "gen9championsbssregmd");
  const [pick, setPick] = useState(false);
  const [tab, setTabRaw] = useState(() => { try { return localStorage.getItem("pokelab.libraryTab") || "teams"; } catch { return "teams"; } });
  const setTab = (t) => { setTabRaw(t); try { localStorage.setItem("pokelab.libraryTab", t); } catch { /* */ } };
  const { data } = useApi("/api/formats");
  useDiscord({ kind: tab === "meta" ? "meta" : "library", format_name: formatLabel(formatName(data?.formats, format)) });
  return (
    <div className="page">
      <Card title={formatName(data?.formats, format)} actions={<Button variant="ghost" onClick={() => setPick(true)}>Change format</Button>}>
        <Tabs label="Library view" value={tab} onChange={setTab} options={[["teams", "Teams"], ["meta", "Meta"]]} />
        {tab === "meta" ? <MetaOverview format={format} /> : <LibraryBrowser format={format} useLabel="Train with this team"
          onUse={(d) => {
            setDraft({ ...(draft || {}), format, team: libraryToSets(d).concat(emptyTeam()).slice(0, 6), locks: {}, opponents: { kind: "meta", keys: [] }, time: draft?.time || "done" });
            setScreen("home");
          }} />}
      </Card>
      <Dialog open={pick} onClose={() => setPick(false)} wide title="Choose a format" className="dialog--tall">
        <FormatPicker value={format} onChange={(f) => { setFormat(f); setPick(false); }} />
      </Dialog>
    </div>
  );
}
