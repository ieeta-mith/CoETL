// A run of a workflow, as the API lists it. Times are ISO-8601 in UTC, or null before they happen.
export interface RunRecord {
  dag_run_id: string;
  run_type: string;
  state: string | null;
  logical_date: string | null;
  run_after: string | null;
  start_date: string | null;
  end_date: string | null;
  duration: number | null;
}

export interface TaskRecord {
  task_id: string;
  state: string | null;
  start_date: string | null;
  end_date: string | null;
  duration: number | null;
  try_number: number | null;
}

export type Cell = string | number | boolean | null;

// A task's result, cut down on the server to something that fits on a page.
export type Preview =
  | { kind: "empty" }
  | { kind: "text"; text: string; truncated: boolean }
  | { kind: "too_large" }
  | { kind: "table"; columns: string[]; rows: Cell[][]; total_rows: number; hidden_columns: number }
  | { kind: "mapping"; entries: Record<string, Preview>; hidden_entries: number };

export interface TaskOutput {
  task_id: string;
  has_output: boolean;
  preview: Preview | null;
}
