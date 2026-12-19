"use client";

import { useEffect, useId, useRef, useState } from "react";

let initialized = false;

export function Mermaid({ chart, label }: { chart: string; label: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const id = useId().replace(/:/g, "");
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let cancelled = false;
    (async () => {
      const m = (await import("mermaid")).default;
      if (!initialized) {
        m.initialize({
          startOnLoad: false, securityLevel: "strict", theme: "base", fontFamily: "var(--font-geist), system-ui, sans-serif",
          themeVariables: {
            background: "#F6F7FB", primaryColor: "#E2E0FB", primaryBorderColor: "#5B51E0", primaryTextColor: "#1B1F2E",
            secondaryColor: "#D5ECE8", tertiaryColor: "#E6E9F2", lineColor: "#555C73", textColor: "#1B1F2E", noteBkgColor: "#F4E7CF", noteTextColor: "#1B1F2E",
            actorBkg: "#E2E0FB", actorBorder: "#5B51E0", signalColor: "#1B1F2E", labelBoxBkgColor: "#E6E9F2",
          },
        });
        initialized = true;
      }
      try {
        const { svg } = await m.render(`m${id}`, chart);
        if (!cancelled && ref.current) ref.current.innerHTML = svg;
      } catch (e) {
        if (!cancelled) setErr(e instanceof Error ? e.message : "Diagram failed to render");
      }
    })();
    return () => { cancelled = true; };
  }, [chart, id]);
  return (
    <figure className="overflow-x-auto rounded-[12px] border border-border bg-surface p-4" aria-label={label}>
      {err ? <pre className="text-[12px] text-danger-ink">{err}</pre> : <div ref={ref} className="flex justify-center [&_svg]:h-auto [&_svg]:max-w-full" role="img" aria-label={label} />}
      <figcaption className="sr-only">{label}</figcaption>
    </figure>
  );
}
