import { useEffect, useState } from "react";
import { apiText } from "../lib/api.js";
import { Card } from "../components/ui.jsx";

export default function Help() {
  const [html, setHtml] = useState(null);
  useEffect(() => { apiText("/api/doc/how-to-read-the-numbers").then(setHtml).catch(() => setHtml("<p>Could not load the guide.</p>")); }, []);
  return (
    <div className="page">
      <Card flush>{html ? <iframe className="report-frame" title="Reading the numbers" srcDoc={html} sandbox="" style={{ height: "78vh" }} /> : <p className="muted">Loading…</p>}</Card>
    </div>
  );
}
