"use client";

import { useEffect, useState } from "react";
import { api, fmt, type AuditRow } from "@/lib/api";

export default function AuditPage() {
  const [rows, setRows] = useState<AuditRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [actor, setActor] = useState("all");

  useEffect(() => {
    api<AuditRow[]>("/audit?limit=500").then(setRows).catch((e) => setError(e.message));
  }, []);

  const shown = (rows || []).filter((r) => actor === "all" || r.actor === actor);

  return (
    <>
      <h1>Audit log</h1>
      <p className="sub">Every action by the agent, the system and reviewers, newest first.</p>
      {error && <div className="error">{error}</div>}
      <div className="row" style={{ marginBottom: 12 }}>
        <select value={actor} onChange={(e) => setActor(e.target.value)} aria-label="Filter by actor">
          <option value="all">All actors</option>
          <option value="agent">Agent</option>
          <option value="human">Human</option>
          <option value="system">System</option>
        </select>
      </div>
      {rows && (
        <table>
          <thead><tr><th>When</th><th>Actor</th><th>Action</th><th>Entity</th><th>Details</th></tr></thead>
          <tbody>
            {shown.map((r) => (
              <tr key={r.id}>
                <td className="meta">{fmt(r.at)}</td>
                <td>{r.actor}</td>
                <td>{r.action}</td>
                <td>{r.entity}{r.entity_id ? ` #${r.entity_id}` : ""}</td>
                <td><code style={{ wordBreak: "break-word" }}>{JSON.stringify(r.details)}</code></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}
