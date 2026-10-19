// When a workflow is to run, as the execute page holds it and as the API takes it.

export type Schedule =
  | { mode: "now" }
  // `at` is what a datetime-local input holds: a local date and time, with no offset.
  | { mode: "later"; at: string }
  | { mode: "recurring"; cron: string };

export interface SchedulePayload {
  schedule: string | null;
  start_date: string | null;
}

// The API reads the time as UTC, so a local time is sent with its offset resolved rather than
// left for the server to guess a time zone for.
export function toPayload(schedule: Schedule): SchedulePayload {
  switch (schedule.mode) {
    case "now":
      return { schedule: null, start_date: null };
    case "later":
      return { schedule: "@once", start_date: new Date(schedule.at).toISOString() };
    case "recurring":
      return { schedule: schedule.cron, start_date: null };
  }
}

// Why a schedule cannot be used, or null if it can.
export function scheduleProblem(schedule: Schedule, now = new Date()): string | null {
  if (schedule.mode !== "later") return null;
  const when = new Date(schedule.at);
  if (!schedule.at || Number.isNaN(when.getTime())) return "Choose the date and time the workflow should run.";
  if (when <= now) return "Choose a time that has not passed yet.";
  return null;
}

export function describeSchedule(schedule: Schedule): string {
  switch (schedule.mode) {
    case "now":
      return "Run it now";
    case "later":
      return `Run it once, on ${new Date(schedule.at).toLocaleString()}`;
    case "recurring":
      return `Run it on the schedule ${schedule.cron}`;
  }
}

// The value a datetime-local input takes: a local time to the minute.
export function localInputValue(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

export function nextHour(now = new Date()): string {
  const next = new Date(now);
  next.setHours(now.getHours() + 1, 0, 0, 0);
  return localInputValue(next);
}
