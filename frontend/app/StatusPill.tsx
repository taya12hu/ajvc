const CLASS: Record<string, string> = {
  done: "ok",
  approved: "ok",
  pending: "warn",
  running: "warn",
  queued: "warn",
  incomplete: "warn",
  failed: "bad",
  rejected: "bad",
  auto_rejected: "bad",
};

const LABEL: Record<string, string> = { auto_rejected: "auto-rejected (quote not on page)" };

export default function StatusPill({ status }: { status: string }) {
  return <span className={`pill ${CLASS[status] || "neutral"}`}>{LABEL[status] || status}</span>;
}
