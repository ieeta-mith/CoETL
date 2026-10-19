// A workflow as the API lists it.
export interface WorkflowSummary {
  id: number;
  name: string;
  slug: string;
  status: string;
  created_at: string;
  last_edit: string;
  last_run: string | null;
}

// A task as it is stored: what the editor submitted, without the display hints the registry adds.
export interface StoredTask {
  id: string;
  content: string;
  type: string;
  subtype?: string | null;
  config: { name: string; value: string | number | boolean | null; type?: string; options?: string[] }[];
  dependencies?: string[];
}

export interface WorkflowDetail extends WorkflowSummary {
  schedule: string | null;
  start_date: string | null;
  // Whether the schedule is paused; null when there is no schedule or Airflow could not say.
  paused: boolean | null;
  tasks: StoredTask[];
}
