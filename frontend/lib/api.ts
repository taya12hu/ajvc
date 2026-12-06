export const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export type Counts = Partial<Record<"pending" | "approved" | "rejected" | "auto_rejected", number>>;

export type Run = {
  id: number;
  company_slug: string;
  status: "queued" | "running" | "done" | "incomplete" | "failed";
  model: string;
  started_at: string | null;
  finished_at: string | null;
  pages_fetched: number;
  not_found: string[];
  error: string | null;
};

export type Company = {
  slug: string;
  name: string;
  city: string;
  cohort: string;
  one_liner: string;
  tags: string[];
  ajvc_profile_url: string;
  counts: Counts;
  last_run: Run | null;
};

export type Fact = {
  id: number;
  company_slug: string;
  company_name: string;
  run_id: number;
  field: string;
  value: string;
  source_url: string;
  quote: string;
  snapshot_id: number | null;
  status: "pending" | "approved" | "rejected" | "auto_rejected";
  check_notes: string[];
  created_at: string;
  reviewed_at: string | null;
};

export type CompanyDetail = Company & { approved_facts: Fact[]; runs: Run[] };

export type AskResult = {
  answer: string;
  citations: { id: number; company: string; field: string; value: string; source_url: string; quote: string }[];
  removed_citations: number[];
  note: string | null;
};

export type AuditRow = {
  id: number;
  at: string;
  actor: string;
  action: string;
  entity: string;
  entity_id: number | null;
  details: Record<string, unknown>;
};

export type Snapshot = {
  id: number;
  run_id: number;
  url: string;
  fetched_at: string;
  http_status: number;
  text_sha256: string;
  text: string;
};

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    cache: "no-store",
  });
  if (!res.ok) {
    let detail = `${res.status}`;
    try {
      const body = await res.json();
      detail = body.detail ? String(typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail)) : detail;
    } catch {}
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export const FIELD_LABELS: Record<string, string> = {
  website: "Website",
  what_they_do: "What they do",
  target_customers: "Target customers",
  founder: "Founders",
  founded_year: "Founded",
  headquarters: "Headquarters",
  product: "Products",
  open_role: "Open roles",
  news: "News",
};

/** Reviewer-facing grouping of the agent's fields, in display order. */
export const CATEGORIES: { key: string; label: string; fields: string[] }[] = [
  { key: "overview", label: "Company overview", fields: ["what_they_do", "website", "founded_year"] },
  { key: "founders", label: "Founders", fields: ["founder"] },
  { key: "location", label: "Location", fields: ["headquarters"] },
  { key: "customers", label: "Customers", fields: ["target_customers"] },
  { key: "products", label: "Products", fields: ["product"] },
  { key: "hiring", label: "Hiring", fields: ["open_role"] },
  { key: "news", label: "Announcements", fields: ["news"] },
];

export function categoryOf(field: string): { key: string; label: string } {
  return CATEGORIES.find((c) => c.fields.includes(field)) || { key: "other", label: "Other" };
}

/** What each field means, in the words the agent is given (backend/app/agent.py FIELD_HELP). */
export const FIELD_HINTS: Record<string, string> = {
  website: "The company's own website",
  what_they_do: "What the company does, in one sentence",
  target_customers: "Who they sell to",
  founder: "One person per fact, as 'Name - role'",
  founded_year: "Year founded, only if a page states it",
  headquarters: "City of headquarters",
  product: "One named product or service per fact",
  open_role: "One current job opening per fact",
  news: "One news item per fact: headline and date as shown",
};

/** The quote check's notes (backend/app/grounding.py) in plain words for a reviewer. */
export function plainCheckNote(note: string, field?: string): string {
  if (note.startsWith("most words in the value do not appear in the quote")) {
    if (field === "website") {
      return "A web address rarely appears inside a sentence, so the quote can't show it. Open the source and check it is the company's own site.";
    }
    return "The claim is worded differently from the quote. Make sure it doesn't add anything the quote doesn't say.";
  }
  const nums = note.match(/^numbers in value not found in quote: (.+)$/);
  if (nums) return `The claim contains numbers that are not in the quote (${nums[1]}). Check where they came from.`;
  return note;
}

/** "dialflo.ai/about" from "https://www.dialflo.ai/about" */
export function shortUrl(url: string): string {
  try {
    const u = new URL(url);
    const path = u.pathname === "/" ? "" : u.pathname.replace(/\/$/, "");
    const shown = u.hostname.replace(/^www\./, "") + path;
    return shown.length > 60 ? shown.slice(0, 57) + "…" : shown;
  } catch {
    return url;
  }
}

/** The backend stores UTC. SQLite drops the timezone, so a timestamp without one is read as UTC
 * (otherwise the browser would treat it as local time and show it hours off). */
export function parseTs(ts: string): Date {
  return new Date(/(Z|[+-]\d\d:?\d\d)$/.test(ts) ? ts : ts + "Z");
}

export function fmt(ts: string | null): string {
  return ts ? parseTs(ts).toLocaleString() : "-";
}

/** "6 Dec, 11:15" */
export function fmtShort(ts: string | null): string {
  return ts
    ? parseTs(ts).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })
    : "-";
}
