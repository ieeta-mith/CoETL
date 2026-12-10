// A cron expression built from what a person picks, one list of values per field.

export interface CronOption {
  value: number;
  label: string;
}

export type CronKey = "minute" | "hour" | "dayOfMonth" | "month" | "dayOfWeek";

export interface CronField {
  key: CronKey;
  label: string;
  options: CronOption[];
}

const numbers = (from: number, to: number): CronOption[] =>
  Array.from({ length: to - from + 1 }, (_, i) => ({ value: from + i, label: String(from + i).padStart(2, "0") }));

const named = (names: string[], first: number): CronOption[] =>
  names.map((label, i) => ({ value: first + i, label }));

export const CRON_FIELDS: CronField[] = [
  { key: "minute", label: "Minute", options: numbers(0, 59) },
  { key: "hour", label: "Hour", options: numbers(0, 23) },
  { key: "dayOfMonth", label: "Day of month", options: numbers(1, 31).map((o) => ({ ...o, label: String(o.value) })) },
  { key: "month", label: "Month", options: named(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1) },
  { key: "dayOfWeek", label: "Day of week", options: named(["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"], 0) },
];

export type CronSelections = Record<CronKey, number[]>;

// Nothing picked in a field means "every", so a new schedule has to say when. Starting from every
// minute would run the workflow sixty times an hour for anyone who did not look.
export const DEFAULT_SELECTIONS: CronSelections = { minute: [0], hour: [9], dayOfMonth: [], month: [], dayOfWeek: [] };

// One field of the expression: "*" for none or all, otherwise the values, with a run of three or
// more in a row written as a range.
export function cronPart(selected: number[], total: number): string {
  const values = [...new Set(selected)].sort((a, b) => a - b);
  if (values.length === 0 || values.length === total) return "*";

  const parts: string[] = [];
  for (let i = 0; i < values.length; ) {
    let j = i;
    while (j + 1 < values.length && values[j + 1] === values[j] + 1) j += 1;
    if (j - i >= 2) parts.push(`${values[i]}-${values[j]}`);
    else for (let k = i; k <= j; k += 1) parts.push(String(values[k]));
    i = j + 1;
  }
  return parts.join(",");
}

export function buildCron(selections: CronSelections): string {
  return CRON_FIELDS.map((field) => cronPart(selections[field.key], field.options.length)).join(" ");
}
