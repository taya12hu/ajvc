"use client";

import { useParams, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { api, fmt, type Snapshot } from "@/lib/api";

// Mirrors the backend's normalising closely enough to highlight the quote for a reader.
// The real check is done on the server (backend/app/grounding.py).
function norm(s: string) {
  return s.normalize("NFKC").replace(/[‘’‛′]/g, "'").replace(/[“”‟]/g, '"')
    .replace(/[–—−]/g, "-").toLowerCase();
}

function Highlighted({ text, quote }: { text: string; quote: string | null }) {
  if (!quote) return <>{text}</>;
  // Match the quote with flexible whitespace so line breaks in the page don't hide it.
  const words = norm(quote).trim().split(/\s+/).map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const m = new RegExp(words.join("\\s+")).exec(norm(text));
  if (!m) return <>{text}</>;
  return (
    <>
      {text.slice(0, m.index)}
      <mark>{text.slice(m.index, m.index + m[0].length)}</mark>
      {text.slice(m.index + m[0].length)}
    </>
  );
}

function SnapshotView() {
  const { id } = useParams<{ id: string }>();
  const q = useSearchParams().get("q");
  const [s, setS] = useState<Snapshot | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<Snapshot>(`/snapshots/${id}`).then(setS).catch((e) => setError(e.message));
  }, [id]);

  if (error) return <div className="error">{error}</div>;
  if (!s) return <p className="meta">Loading…</p>;
  return (
    <>
      <h1>Stored page copy</h1>
      <p className="sub">
        <a href={s.url} target="_blank" rel="noreferrer">{s.url}</a> · fetched {fmt(s.fetched_at)} · HTTP {s.http_status} ·
        SHA-256 <code>{s.text_sha256.slice(0, 12)}…</code>. This is the exact text the quote check used, even if the live
        page has changed since.
      </p>
      <pre className="snapshot"><Highlighted text={s.text} quote={q} /></pre>
    </>
  );
}

export default function SnapshotPage() {
  return (
    <Suspense fallback={<p className="meta">Loading…</p>}>
      <SnapshotView />
    </Suspense>
  );
}
