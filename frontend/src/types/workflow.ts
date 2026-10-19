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

export type Role = "owner" | "editor" | "executor" | "analyst" | "viewer";
export type GrantableRole = Exclude<Role, "owner">;

// What the caller may do with a workflow, as the API says, so a page offers only what will work.
export interface Permissions {
  // View the structure: its tasks and how they connect.
  view: boolean;
  // Access execution logs: the history of its runs and how each task went.
  logs: boolean;
  // View sensitive data: what a task returned.
  results: boolean;
  // Execute it, now or on a schedule, and pause that schedule.
  run: boolean;
  // Modify the values its tasks run with. Not their number, kind or order.
  parameters: boolean;
  // Edit the structure: add, remove and reorder tasks.
  structure: boolean;
  copy: boolean;
  // Download its results: the same data as viewing it, so the same roles.
  download_results: boolean;
  delete: boolean;
  share: boolean;
}

export interface Collaborator {
  id: number;
  email: string;
  role: GrantableRole;
  created_at: string;
}

// A workflow someone else shared with the caller.
export interface SharedWorkflow {
  id: number;
  name: string;
  slug: string;
  // How it last ran: null for a role that may not see the execution logs.
  status: string | null;
  last_edit: string;
  last_run: string | null;
  owner_id: string;
  shared_by: string | null;
  // The caller's own entry, which is theirs to give up.
  entry_id: number;
  role: Role;
  permissions: Permissions;
}

export interface WorkflowDetail extends WorkflowSummary {
  owner_id: string;
  role: Role;
  permissions: Permissions;
  schedule: string | null;
  start_date: string | null;
  // Whether the schedule is paused; null when there is no schedule or Airflow could not say.
  paused: boolean | null;
  tasks: StoredTask[];
}
