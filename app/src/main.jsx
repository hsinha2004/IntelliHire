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

// The browser's own translation moves text into new <font> tags. React then asks to remove or insert next to a node that
// is no longer where it put it, which threw and left a blank page. Act on the tag that now stands in that place instead.
const childHolding = (parent, node) => {
  while (node && node.parentNode !== parent) node = node.parentNode;
  return node;
};
const { insertBefore, removeChild } = Node.prototype;
Node.prototype.insertBefore = function (node, before) {
  return insertBefore.call(this, node, before && childHolding(this, before));
};
Node.prototype.removeChild = function (node) {
  const held = childHolding(this, node);
  if (held) removeChild.call(this, held);
  return node;
};

ReactDOM.createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);
