"use client";

import { useState } from "react";
import { api, type AskResult } from "@/lib/api";

export default function AskPage() {
  const [q, setQ] = useState("");
  const [res, setRes] = useState<AskResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (q.trim().length < 3) return;
    setBusy(true);
    setError(null);
    setRes(null);
    try {
      setRes(await api<AskResult>("/ask", { method: "POST", body: JSON.stringify({ question: q }) }));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <h1>Ask the fact book</h1>
      <p className="sub">
        Answers use approved facts only and must cite them. Citations to facts that don&apos;t exist are removed by code, and
        an answer with no valid citation is not shown.
      </p>
      <form onSubmit={submit} className="row">
        <input
          type="text"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="e.g. Which companies build AI products for recruitment?"
          style={{ flex: 1, minWidth: 280 }}
        />
        <button disabled={busy}>{busy ? "Thinking…" : "Ask"}</button>
      </form>
      {error && <div className="error">{error}</div>}
      {res && (
        <div className="card" style={{ marginTop: 16 }}>
          <p style={{ marginTop: 0, whiteSpace: "pre-wrap" }}>{res.answer}</p>
          {res.note && <div className="notice">{res.note}</div>}
          {res.removed_citations.length > 0 && (
            <div className="pill warn">Removed citations to facts that don&apos;t exist: {res.removed_citations.map((i) => `F${i}`).join(", ")}</div>
          )}
          {res.citations.length > 0 && (
            <>
              <h2 style={{ fontSize: 15 }}>Cited facts</h2>
              {res.citations.map((c) => (
                <div className="fact" key={c.id}>
                  <div className="meta">F{c.id} · {c.company} · {c.field}</div>
                  <div className="value">{c.value}</div>
                  <div className="quote">“{c.quote}”</div>
                  <a className="meta" href={c.source_url} target="_blank" rel="noreferrer">Source page</a>
                </div>
              ))}
            </>
          )}
        </div>
      )}
    </>
  );
}
