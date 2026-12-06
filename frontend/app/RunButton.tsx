"use client";

import { useState } from "react";
import { api, type Run } from "@/lib/api";

const ACTIVE = ["queued", "running"];

export default function RunButton({ slug, active, onDone }: { slug: string; active?: boolean; onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function start() {
    setBusy(true);
    setError(null);
    try {
      let run = await api<Run>(`/companies/${slug}/runs`, { method: "POST" });
      while (ACTIVE.includes(run.status)) {
        await new Promise((r) => setTimeout(r, 2000));
        run = await api<Run>(`/runs/${run.id}`);
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
      onDone();
    }
  }

  return (
    <span>
      <button className="secondary" onClick={start} disabled={busy || active}>
        {busy || active ? "Agent running…" : "Run agent"}
      </button>
      {error && <span className="pill bad" style={{ marginLeft: 8 }}>{error}</span>}
    </span>
  );
}
