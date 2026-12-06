"use client";

import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { api, fmt, FIELD_LABELS, type CompanyDetail, type Fact } from "@/lib/api";
import FactView from "../../FactView";
import RunButton from "../../RunButton";
import StatusPill from "../../StatusPill";

export default function CompanyPage() {
  const { slug } = useParams<{ slug: string }>();
  const [c, setC] = useState<CompanyDetail | null>(null);
  const [rejectedAuto, setRejectedAuto] = useState<Fact[]>([]);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api<CompanyDetail>(`/companies/${slug}`).then(setC).catch((e) => setError(e.message));
    api<Fact[]>(`/facts?company=${slug}&status=auto_rejected`).then(setRejectedAuto).catch(() => {});
  }, [slug]);
  useEffect(load, [load]);

  if (error) return <div className="error">{error}</div>;
  if (!c) return <p className="meta">Loading…</p>;

  const byField: Record<string, Fact[]> = {};
  for (const f of c.approved_facts) (byField[f.field] ||= []).push(f);
  const lastDone = c.runs.find((r) => r.status === "done");

  return (
    <>
      <h1>{c.name}</h1>
      <p className="sub">
        {c.city} · Cohort {c.cohort} · {c.one_liner}{" "}
        <a href={c.ajvc_profile_url} target="_blank" rel="noreferrer">ajvc profile</a>
      </p>
      <div className="row" style={{ marginBottom: 8 }}>
        <RunButton slug={c.slug} active={c.runs.some((r) => ["queued", "running"].includes(r.status))} onDone={load} />
        <span className="meta">
          {c.counts.approved || 0} approved · {c.counts.pending || 0} pending review · {c.counts.rejected || 0} rejected ·{" "}
          {c.counts.auto_rejected || 0} auto-rejected
        </span>
      </div>

      <h2>Approved facts</h2>
      {c.approved_facts.length === 0 ? (
        <div className="notice">No approved facts yet. Run the agent, then approve facts in the review queue.</div>
      ) : (
        <div className="card">
          {Object.keys(FIELD_LABELS).filter((k) => byField[k]).map((k) => (
            <div className="fact" key={k}>
              <div className="meta" style={{ textTransform: "uppercase", letterSpacing: "0.04em" }}>{FIELD_LABELS[k]}</div>
              {byField[k].map((f) => <div key={f.id} style={{ marginTop: 6 }}><FactView fact={f} /></div>)}
            </div>
          ))}
        </div>
      )}

      {lastDone && lastDone.not_found.length > 0 && (
        <>
          <h2>Not found in the last completed run</h2>
          <p className="meta">The agent reported it could not find these on any page it fetched, so they are left empty.</p>
          <div className="tags">{lastDone.not_found.map((f) => <span className="tag" key={f}>{FIELD_LABELS[f] || f}</span>)}</div>
        </>
      )}

      {rejectedAuto.length > 0 && (
        <>
          <h2>Auto-rejected by the quote check</h2>
          <p className="meta">The model proposed these, but the quote was not on the page it cited, so they were never treated as facts.</p>
          <div className="card">
            {rejectedAuto.map((f) => (
              <div className="fact" key={f.id}>
                <div className="meta">{FIELD_LABELS[f.field] || f.field}</div>
                <FactView fact={f} />
              </div>
            ))}
          </div>
        </>
      )}

      <h2>Runs</h2>
      {c.runs.length === 0 ? (
        <p className="meta">No runs yet.</p>
      ) : (
        <table>
          <thead><tr><th>#</th><th>Status</th><th>Model</th><th>Started</th><th>Pages</th><th>Notes</th></tr></thead>
          <tbody>
            {c.runs.map((r) => (
              <tr key={r.id}>
                <td>{r.id}</td>
                <td><StatusPill status={r.status} /></td>
                <td><code>{r.model || "-"}</code></td>
                <td>{fmt(r.started_at)}</td>
                <td>{r.pages_fetched}</td>
                <td className="meta">{r.error || ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}
