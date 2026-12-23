import { Component, StrictMode, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./styles.css";

// A bug while drawing a page would otherwise leave it blank.
class Catch extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <main className="center" role="alert">
        <h1>Something went wrong</h1>
        <p>Your saved trades are safe. Reload the page to carry on.</p>
        <button onClick={() => { window.location.hash = "#/"; window.location.reload(); }}>Reload TradeBook</button>
      </main>
    );
  }
}

// People could once save their own Gemini key here. It's a secret, so don't leave it behind.
// shortcut: only clears browsers that come back before then; delete this in mid-2027
try {
  sessionStorage.removeItem("gemini-key");
  localStorage.removeItem("gemini-key");
} catch {
  // storage is blocked, so nothing was kept
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Catch>
      <App />
    </Catch>
  </StrictMode>,
);
