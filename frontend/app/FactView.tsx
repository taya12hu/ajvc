import Link from "next/link";
import type { Fact } from "@/lib/api";

/** One fact with its exact quote and links to the live source and the stored copy the check used. */
export default function FactView({ fact, showCompany = false }: { fact: Fact; showCompany?: boolean }) {
  const stored = fact.snapshot_id
    ? `/snapshots/${fact.snapshot_id}?q=${encodeURIComponent(fact.quote)}`
    : null;
  return (
    <div>
      {showCompany && (
        <div className="meta">
          <Link href={`/companies/${fact.company_slug}`}>{fact.company_name}</Link> · {fact.field} · F{fact.id}
        </div>
      )}
      <div className="value">{fact.value}</div>
      <div className="quote">“{fact.quote}”</div>
      <div className="meta row">
        <a href={fact.source_url} target="_blank" rel="noreferrer">Source page</a>
        {stored && <>· <Link href={stored}>Stored copy used for the check</Link></>}
      </div>
      {fact.check_notes.length > 0 && (
        <div className="row" style={{ marginTop: 6 }}>
          {fact.check_notes.map((n) => (
            <span key={n} className={`pill ${fact.status === "auto_rejected" ? "bad" : "warn"}`}>{n}</span>
          ))}
        </div>
      )}
    </div>
  );
}
