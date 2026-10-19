// How runs and their states are put on a page.

const BADGE: Record<string, string> = {
  success: "badge-success",
  failed: "badge-error",
  running: "badge-info",
  queued: "badge-warning",
  up_for_retry: "badge-warning",
  skipped: "badge-ghost",
};

export const badgeClass = (state: string | null) => BADGE[state ?? ""] ?? "badge-ghost";

// A run still going: the page keeps looking at it until it is not.
export const isActive = (state: string | null) => state === "queued" || state === "running" || state === "up_for_retry";

export const stateLabel = (state: string | null) => (state ?? "waiting").replace(/_/g, " ");

export const runKind = (type: string) =>
  type === "manual" ? "Started by you" : type === "scheduled" ? "Scheduled" : type.replace(/_/g, " ");

export function formatWhen(value: string | null): string {
  return value ? new Date(value).toLocaleString() : "—";
}

export function formatDuration(seconds: number | null): string {
  if (seconds === null || seconds === undefined) return "—";
  if (seconds < 60) return `${seconds.toFixed(seconds < 10 ? 1 : 0)} s`;
  const minutes = Math.floor(seconds / 60);
  return `${minutes} min ${Math.round(seconds - minutes * 60)} s`;
}
