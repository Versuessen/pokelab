import React from "react";
import ReactDOM from "react-dom/client";
import "./styles/tokens.css";
import "./styles/base.css";
import "./styles/layout.css";
import "./styles/components.css";
import "./styles/pokelab.css";
import App from "./App.jsx";
import { installGlobalErrorLog } from "./components/ErrorBoundary.jsx";

installGlobalErrorLog();

ReactDOM.createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);
