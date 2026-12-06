"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  api, CATEGORIES, categoryOf, FIELD_HINTS, FIELD_LABELS, fmt, fmtShort, plainCheckNote, shortUrl,
  type Company, type Fact,
} from "@/lib/api";

type Status = Fact["status"];
type StatusFilter = Status | "all";
type CheckFilter = "all" | "clean" | "warning" | "failed";

const STATUS_LABEL: Record<Status, string> = {
  pending: "Needs review",
  approved: "Approved",
  rejected: "Rejected",
  auto_rejected: "Failed quote check",
};
const FIELD_ORDER = CATEGORIES.flatMap((c) => c.fields);
// Fields with one true value per company. Founders, products, open roles and news can have several.
const SINGLE_VALUE_FIELDS = new Set(["website", "what_they_do", "founded_year", "headquarters"]);

/** What the automatic quote check said about a fact. There is no confidence score in this system;
 * this is the only automatic signal, so it is shown as what it is. */
function checkResult(f: Fact): Exclude<CheckFilter, "all"> {
  if (f.status === "auto_rejected") return "failed";
  return f.check_notes.length ? "warning" : "clean";
}

function shortNote(note: string, field: string): string {
  if (note.startsWith("most words in the value")) return field === "website" ? "URL not in quote" : "Wording differs from quote";
  if (note.startsWith("numbers in value")) return "Numbers not in quote";
  return "Check note";
}

// ---------------------------------------------------------------- overview

function Overview({ facts, researched, statusFilter, setStatus }: {
  facts: Fact[];
  researched: number;
  statusFilter: StatusFilter;
  setStatus: (s: StatusFilter) => void;
}) {
  const n = (s: Status) => facts.filter((f) => f.status === s).length;
  const pending = n("pending");
  const card = (s: Status, value: number, label: string, sub: string, extra = "") => (
    <button
      className={`stat ${extra} ${statusFilter === s ? "selected" : ""}`}
      onClick={() => setStatus(s)}
      aria-pressed={statusFilter === s}
    >
      <span className="stat-num">{value}</span>
      <span className="stat-label">{label}</span>
      <span className="stat-sub">{sub}</span>
    </button>
  );
  return (
    <section aria-label="Review progress">
      <div className="pipeline">
        <div className="stat static">
          <span className="stat-num">{researched}</span>
          <span className="stat-label">Companies researched</span>
          <span className="stat-sub">The AI read their public pages</span>
        </div>
        <span className="flow-arrow" aria-hidden>→</span>
        {card("pending", pending, "Awaiting your review", "Facts that passed the quote check", pending ? "attention" : "")}
        <span className="flow-arrow" aria-hidden>→</span>
        {card("approved", n("approved"), "Approved", "On the verified profile, searchable in Ask", "good")}
        <span className="flow-gap" aria-hidden />
        {card("rejected", n("rejected"), "Rejected", "Kept out of the profile", "muted")}
        {card("auto_rejected", n("auto_rejected"), "Failed quote check", "Removed by code before review", "muted")}
      </div>
      <p className="next-step">
        {pending > 0 ? (
          <>
            <b>Next step:</b> {pending} fact{pending > 1 ? "s" : ""} need{pending > 1 ? "" : "s"} your decision. For each one,
            check that the quote really says what the fact says, then approve or reject it.
          </>
        ) : facts.length > 0 ? (
          <><b>All caught up.</b> Approved facts are on the company profiles and can be searched in <Link href="/ask">Ask</Link>.</>
        ) : (
          <>
            <b>Nothing to review yet.</b> Go to <Link href="/">Portfolio</Link>, open a company and click <b>Run agent</b>.
            The facts it finds will appear here.
          </>
        )}
      </p>
    </section>
  );
}

// ---------------------------------------------------------------- filters

type Filters = { q: string; company: string; category: string; status: StatusFilter; check: CheckFilter };
const DEFAULT_FILTERS: Filters = { q: "", company: "all", category: "all", status: "pending", check: "all" };

function Toolbar({ filters, set, companies, shown, total }: {
  filters: Filters;
  set: (f: Partial<Filters>) => void;
  companies: { slug: string; name: string }[];
  shown: number;
  total: number;
}) {
  const changed = JSON.stringify(filters) !== JSON.stringify(DEFAULT_FILTERS);
  return (
    <div className="toolbar">
      <input
        type="search" placeholder="Search companies, facts or quotes" value={filters.q}
        onChange={(e) => set({ q: e.target.value })} aria-label="Search"
      />
      <select value={filters.company} onChange={(e) => set({ company: e.target.value })} aria-label="Company">
        <option value="all">All companies</option>
        {companies.map((c) => <option key={c.slug} value={c.slug}>{c.name}</option>)}
      </select>
      <select value={filters.category} onChange={(e) => set({ category: e.target.value })} aria-label="Category">
        <option value="all">All categories</option>
        {CATEGORIES.map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}
      </select>
      <select value={filters.status} onChange={(e) => set({ status: e.target.value as StatusFilter })} aria-label="Review status">
        {(Object.keys(STATUS_LABEL) as Status[]).map((s) => <option key={s} value={s}>{STATUS_LABEL[s]}</option>)}
        <option value="all">Any status</option>
      </select>
      <select value={filters.check} onChange={(e) => set({ check: e.target.value as CheckFilter })} aria-label="Quote check result">
        <option value="all">Any quote check result</option>
        <option value="clean">Quote check: no warnings</option>
        <option value="warning">Quote check: has a warning</option>
        <option value="failed">Quote check: failed</option>
      </select>
      <span className="toolbar-count">
        {shown === total ? `${shown} fact${shown === 1 ? "" : "s"}` : `${shown} of ${total} facts`}
        {changed && <> · <button className="link-button" onClick={() => set(DEFAULT_FILTERS)}>Reset filters</button></>}
      </span>
    </div>
  );
}

// ---------------------------------------------------------------- one fact

function FactRow({ fact, busy, open, toggle, onDecide }: {
  fact: Fact;
  busy: boolean;
  open: boolean;
  toggle: () => void;
  onDecide: (f: Fact, d: "approve" | "reject") => void;
}) {
  const saved = fact.snapshot_id ? `/snapshots/${fact.snapshot_id}?q=${encodeURIComponent(fact.quote)}` : null;
  const check = checkResult(fact);
  return (
    <div className={`fact-row s-${fact.status}`}>
      <div className="fact-main">
        <div className="fact-value">{fact.value}</div>
        <blockquote className="fact-quote">“{fact.quote}”</blockquote>
        <div className="fact-meta">
          <a href={fact.source_url} target="_blank" rel="noreferrer">{shortUrl(fact.source_url)} ↗</a>
          <span>Found {fmtShort(fact.created_at)}</span>
          {check !== "clean" && fact.check_notes.map((n) => (
            <span key={n} className={`flag ${check}`}>{check === "failed" ? "Failed quote check" : shortNote(n, fact.field)}</span>
          ))}
          <button className="link-button" onClick={toggle} aria-expanded={open}>{open ? "Hide details" : "Details"}</button>
        </div>
        {open && (
          <dl className="fact-details">
            <dt>Quote check</dt>
            <dd>
              {check === "clean" && "Passed: the quote appears word for word on the saved page, and the fact uses the quote's words."}
              {check === "warning" && (
                <>Passed: the quote appears word for word on the saved page. But:
                  <ul>{fact.check_notes.map((n) => <li key={n} title={n}>{plainCheckNote(n, fact.field)}</li>)}</ul>
                </>
              )}
              {check === "failed" && (
                <>Failed, so this fact was never sent for review:
                  <ul>{fact.check_notes.map((n) => <li key={n}>{n}</li>)}</ul>
                </>
              )}
            </dd>
            <dt>Evidence</dt>
            <dd>
              <a href={fact.source_url} target="_blank" rel="noreferrer">{fact.source_url}</a>
              {saved && <><br /><Link href={saved}>Saved copy of the page with the quote highlighted</Link> (the exact text the check used)</>}
            </dd>
            <dt>Field</dt>
            <dd>{FIELD_LABELS[fact.field] || fact.field}: {FIELD_HINTS[fact.field]}</dd>
            <dt>Found</dt>
            <dd>{fmt(fact.created_at)} in agent run #{fact.run_id} · fact F{fact.id}</dd>
            {fact.reviewed_at && (<><dt>Reviewed</dt><dd>{fmt(fact.reviewed_at)} (see <Link href="/audit">Audit log</Link>)</dd></>)}
          </dl>
        )}
      </div>
      <div className="fact-actions">
        {fact.status === "pending" ? (
          <>
            <button onClick={() => onDecide(fact, "approve")} disabled={busy}>{busy ? "Saving…" : "Approve"}</button>
            <button className="danger" onClick={() => onDecide(fact, "reject")} disabled={busy}>Reject</button>
          </>
        ) : (
          <span className={`status-tag s-${fact.status}`}>{fact.status === "approved" ? "✓ " : fact.status === "rejected" ? "✗ " : ""}{STATUS_LABEL[fact.status]}</span>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- one company

function CompanySection({ company, facts, allFacts, open, toggle, children }: {
  company: { slug: string; name: string; one_liner: string };
  facts: Fact[];
  allFacts: Fact[];
  open: boolean;
  toggle: () => void;
  children: ReactNode;
}) {
  const pending = allFacts.filter((f) => f.status === "pending").length;
  const approved = allFacts.filter((f) => f.status === "approved").length;
  return (
    <section className="company">
      <div className="company-bar">
        <button className="company-toggle" onClick={toggle} aria-expanded={open}>
          <span className={`chev ${open ? "open" : ""}`} aria-hidden>›</span>
          <span className="company-name">{company.name}</span>
          <span className="company-one">{company.one_liner}</span>
        </button>
        <div className="company-counts">
          {pending > 0 ? <span className="count attention">{pending} to review</span> : <span className="count good">All reviewed</span>}
          <span className="count">{approved} approved</span>
          <Link href={`/companies/${company.slug}`}>Profile</Link>
        </div>
      </div>
      {open && <div className="company-body">{children}</div>}
      {!open && <div className="company-collapsed meta">{facts.length} fact{facts.length === 1 ? "" : "s"} hidden. Click the company name to show them.</div>}
    </section>
  );
}

// ---------------------------------------------------------------- page

export default function ReviewPage() {
  const [facts, setFacts] = useState<Fact[] | null>(null);
  const [companies, setCompanies] = useState<Company[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [filters, setFilters] = useState<Filters>(DEFAULT_FILTERS);
  const [busy, setBusy] = useState<Set<number>>(new Set());
  const [decidedNow, setDecidedNow] = useState<Set<number>>(new Set());
  const [openCompanies, setOpenCompanies] = useState<Record<string, boolean>>({});
  const [openDetails, setOpenDetails] = useState<Set<number>>(new Set());
  const [toast, setToast] = useState<{ kind: "ok" | "bad" | "error"; text: ReactNode } | null>(null);
  const toastTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const load = useCallback(() => {
    Promise.all([api<Fact[]>("/facts"), api<Company[]>("/companies")])
      .then(([fs, cs]) => { setFacts(fs); setCompanies(cs); })
      .catch((e) => setError(`Could not load the review queue: ${e.message}`));
  }, []);
  useEffect(load, [load]);

  function showToast(t: NonNullable<typeof toast>) {
    setToast(t);
    if (toastTimer.current) clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setToast(null), 6000);
  }

  function setF(p: Partial<Filters>) {
    setFilters((f) => ({ ...f, ...p }));
    if (p.status !== undefined) setDecidedNow(new Set()); // a new status view starts clean
  }

  async function decide(fact: Fact, decision: "approve" | "reject") {
    setBusy((b) => new Set(b).add(fact.id));
    try {
      const updated = await api<Fact>(`/facts/${fact.id}/${decision}`, { method: "POST" });
      setFacts((fs) => (fs || []).map((f) => (f.id === fact.id ? updated : f)));
      setDecidedNow((d) => new Set(d).add(fact.id));
      const label = FIELD_LABELS[fact.field] || fact.field;
      const value = fact.value.replace(/[.\s]+$/, "");
      showToast(decision === "approve"
        ? { kind: "ok", text: <>Approved <b>{label}: {value}</b>. It is now on <Link href={`/companies/${fact.company_slug}`}>{fact.company_name}'s profile</Link> and searchable in Ask.</> }
        : { kind: "bad", text: <>Rejected <b>{label}: {value}</b>. It won't appear on the profile. The decision is in the audit log.</> });
    } catch (e) {
      showToast({ kind: "error", text: <>Could not save your decision on “{fact.value}”: {(e as Error).message}. Nothing was changed.</> });
    } finally {
      setBusy((b) => { const n = new Set(b); n.delete(fact.id); return n; });
    }
  }

  const all = facts || [];
  const companyBySlug = useMemo(() => new Map((companies || []).map((c) => [c.slug, c])), [companies]);
  const researched = (companies || []).filter((c) => c.last_run).length;
  const companyOptions = useMemo(() => {
    const slugs = Array.from(new Set(all.map((f) => f.company_slug)));
    return slugs.map((s) => ({ slug: s, name: companyBySlug.get(s)?.name || s })).sort((a, b) => a.name.localeCompare(b.name));
  }, [all, companyBySlug]);

  const shown = useMemo(() => {
    const q = filters.q.trim().toLowerCase();
    return all.filter((f) => {
      // Facts decided in this view stay visible so the reviewer sees the result of their click.
      const statusOk = filters.status === "all" || f.status === filters.status
        || (filters.status === "pending" && decidedNow.has(f.id));
      if (!statusOk) return false;
      if (filters.company !== "all" && f.company_slug !== filters.company) return false;
      if (filters.category !== "all" && categoryOf(f.field).key !== filters.category) return false;
      if (filters.check !== "all" && checkResult(f) !== filters.check) return false;
      if (!q) return true;
      return [f.company_name, f.value, f.quote, f.source_url, FIELD_LABELS[f.field] || f.field, categoryOf(f.field).label]
        .some((s) => s.toLowerCase().includes(q));
    });
  }, [all, filters, decidedNow]);

  // company -> category -> facts, companies with pending work first
  const groups = useMemo(() => {
    const byCompany = new Map<string, Fact[]>();
    for (const f of shown) byCompany.set(f.company_slug, [...(byCompany.get(f.company_slug) || []), f]);
    return Array.from(byCompany.entries())
      .map(([slug, fs]) => {
        const cats = CATEGORIES.map((c) => ({
          ...c,
          facts: fs.filter((f) => c.fields.includes(f.field))
            .sort((a, b) => FIELD_ORDER.indexOf(a.field) - FIELD_ORDER.indexOf(b.field) || a.id - b.id),
        })).filter((c) => c.facts.length);
        const other = fs.filter((f) => !FIELD_ORDER.includes(f.field));
        if (other.length) cats.push({ key: "other", label: "Other", fields: [], facts: other });
        const c = companyBySlug.get(slug);
        return {
          company: { slug, name: c?.name || fs[0].company_name, one_liner: c?.one_liner || "" },
          facts: fs,
          cats,
          pending: all.filter((f) => f.company_slug === slug && f.status === "pending").length,
        };
      })
      .sort((a, b) => (b.pending > 0 ? 1 : 0) - (a.pending > 0 ? 1 : 0) || a.company.name.localeCompare(b.company.name));
  }, [shown, all, companyBySlug]);

  const isOpen = (slug: string, pending: number) => openCompanies[slug] ?? (pending > 0 || groups.length <= 3);

  return (
    <div className="review">
      <header className="review-head">
        <h1>Review queue</h1>
        <p className="sub">
          The AI suggests facts about each company, with the exact sentence it found them in. A fact only goes on the
          company's verified profile, and into Ask, after a person approves it here.
        </p>
      </header>

      {error && <div className="error">{error} <button className="link-button" onClick={() => { setError(null); load(); }}>Try again</button></div>}
      {!facts && !error && <p className="meta">Loading…</p>}

      {facts && (
        <>
          <Overview facts={all} researched={researched} statusFilter={filters.status} setStatus={(s) => setF({ status: s })} />
          {all.length > 0 && (
            <Toolbar filters={filters} set={setF} companies={companyOptions} shown={shown.length}
                     total={all.length} />
          )}

          {all.length > 0 && shown.length === 0 && (
            <div className="empty">
              {filters.status === "pending" && !filters.q && filters.company === "all" && filters.category === "all" && filters.check === "all"
                ? <>No facts are waiting for review. <button className="link-button" onClick={() => setF({ status: "all" })}>Show all facts</button></>
                : <>No facts match these filters. <button className="link-button" onClick={() => setF(DEFAULT_FILTERS)}>Reset filters</button></>}
            </div>
          )}

          {groups.map((g) => {
            const open = isOpen(g.company.slug, g.pending);
            return (
              <CompanySection key={g.company.slug} company={g.company} facts={g.facts}
                allFacts={all.filter((f) => f.company_slug === g.company.slug)} open={open}
                toggle={() => setOpenCompanies((o) => ({ ...o, [g.company.slug]: !open }))}>
                {g.cats.map((c) => {
                  const fields = Array.from(new Set(c.facts.map((f) => f.field)));
                  return (
                    <div className="category" key={c.key}>
                      <div className="category-head">
                        <h3>{c.label}</h3>
                        <span className="meta">{c.facts.length}</span>
                      </div>
                      {fields.map((field) => {
                        const fs = c.facts.filter((f) => f.field === field);
                        const pendingHere = fs.filter((f) => f.status === "pending").length;
                        // Look at all of this company's facts, not just the filtered ones, for an approved value.
                        const approvedHere = all.find((f) => f.company_slug === g.company.slug && f.field === field && f.status === "approved");
                        const competing = SINGLE_VALUE_FIELDS.has(field) && (pendingHere > 1 || (pendingHere > 0 && !!approvedHere));
                        return (
                          <div className="field-group" key={field}>
                            {(fields.length > 1 || competing) && (
                              <div className="field-head">
                                <span className="field-name">{FIELD_LABELS[field] || field}</span>
                                {competing && (
                                  <span className="repeat-hint">
                                    {approvedHere
                                      ? <>Already approved for this company: “{approvedHere.value}”. Reject these unless one is more accurate.</>
                                      : <>{pendingHere} suggestions for the same thing. Approve the best one and reject the others.</>}
                                  </span>
                                )}
                              </div>
                            )}
                            {fs.map((f) => (
                              <FactRow
                                key={f.id} fact={f} busy={busy.has(f.id)} open={openDetails.has(f.id)}
                                toggle={() => setOpenDetails((s) => { const n = new Set(s); if (n.has(f.id)) n.delete(f.id); else n.add(f.id); return n; })}
                                onDecide={decide}
                              />
                            ))}
                          </div>
                        );
                      })}
                    </div>
                  );
                })}
              </CompanySection>
            );
          })}
        </>
      )}

      {toast && (
        <div className={`toast ${toast.kind}`} role="status" aria-live="polite">
          <span>{toast.text}</span>
          <button className="link-button" onClick={() => setToast(null)} aria-label="Dismiss">Dismiss</button>
        </div>
      )}
    </div>
  );
}
