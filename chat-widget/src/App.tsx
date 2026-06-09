import { useEffect, useState } from "react";
import { ChatPanel } from "./components/ChatPanel";
import { DemoPanel } from "./demo/DemoPanel";
import { config } from "./config";

function useDemoRoute(): boolean {
  const [demo, setDemo] = useState(() => {
    if (config.demoMode) return true;
    if (typeof window === "undefined") return false;
    return window.location.hash === "#demo";
  });
  useEffect(() => {
    const onHash = () => setDemo(window.location.hash === "#demo" || config.demoMode);
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  return demo;
}

export function App() {
  const demo = useDemoRoute();
  return demo ? <DemoPanel /> : <ChatPanel />;
}
