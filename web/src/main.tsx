import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./styles.css";
import { App } from "./App";
import { bootstrapOfficeRuntime } from "./lib/officeLoader";

async function mount(): Promise<void> {
  await bootstrapOfficeRuntime();
  const rootEl = document.getElementById("root");
  if (rootEl) {
    createRoot(rootEl).render(
      <StrictMode>
        <App />
      </StrictMode>,
    );
  }
}

void mount();
