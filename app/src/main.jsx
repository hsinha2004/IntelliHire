import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import "./index.css";

// After a deploy, a page opened before it asks for files that are gone: load the new version. Once, so a real outage can't loop.
window.addEventListener("vite:preloadError", (event) => {
  if (Date.now() - Number(sessionStorage.getItem("reloadedAt")) < 30000) return;
  sessionStorage.setItem("reloadedAt", Date.now());
  event.preventDefault();
  window.location.reload();
});

ReactDOM.createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);
