"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { api, type Company } from "@/lib/api";
import RunButton from "./RunButton";
import StatusPill from "./StatusPill";

export default function PortfolioPage() {
  const [companies, setCompanies] = useState<Company[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tag, setTag] = useState("All");
  const [cohort, setCohort] = useState("All");

  const load = useCallback(() => {
    api<Company[]>("/companies").then(setCompanies).catch((e) => setError(e.message));
  }, []);
  useEffect(load, [load]);

  const tags = useMemo(() => ["All", ...Array.from(new Set((companies || []).flatMap((c) => c.tags))).sort()], [companies]);
  const cohorts = useMemo(() => ["All", ...Array.from(new Set((companies || []).map((c) => c.cohort))).sort()], [companies]);
  const shown = (companies || []).filter(
    (c) => (tag === "All" || c.tags.includes(tag)) && (cohort === "All" || c.cohort === cohort),
  );

  const total = (k: "approved" | "pending") => (companies || []).reduce((n, c) => n + (c.counts[k] || 0), 0);

  return (
    <>
      <h1>ajvc portfolio</h1>
      <p className="sub">
        Companies as listed on ajuniorvc.com/portfolio. Facts below come only from public pages, each with an exact
        quote, and appear only after a person approves them.
      </p>
      {error && <div className="error">Could not reach the API: {error}</div>}
      {companies && (
        <>
          <div className="row" style={{ marginBottom: 16 }}>
            <select value={tag} onChange={(e) => setTag(e.target.value)} aria-label="Filter by tag">
              {tags.map((t) => <option key={t} value={t}>{t === "All" ? "All tags" : t}</option>)}
            </select>
            <select value={cohort} onChange={(e) => setCohort(e.target.value)} aria-label="Filter by cohort">
              {cohorts.map((c) => <option key={c} value={c}>{c === "All" ? "All cohorts" : c}</option>)}
            </select>
            <span className="meta">
              {shown.length} companies · {total("approved")} approved facts · {total("pending")} waiting for review
            </span>
          </div>
          <div className="grid">
            {shown.map((c) => (
              <div className="card" key={c.slug}>
                <h3><Link href={`/companies/${c.slug}`}>{c.name}</Link></h3>
                <div className="meta">{c.city} · Cohort {c.cohort}</div>
                <p style={{ margin: "8px 0", fontSize: 14 }}>{c.one_liner}</p>
                <div className="tags">{c.tags.map((t) => <span className="tag" key={t}>{t}</span>)}</div>
                <div className="row meta" style={{ marginBottom: 10 }}>
                  <span>{c.counts.approved || 0} approved</span>·<span>{c.counts.pending || 0} pending</span>
                  {c.last_run && <StatusPill status={c.last_run.status} />}
                </div>
                <RunButton
                  slug={c.slug}
                  active={!!c.last_run && ["queued", "running"].includes(c.last_run.status)}
                  onDone={load}
                />
              </div>
            ))}
          </div>
        </>
      )}
    </>
  );
}
