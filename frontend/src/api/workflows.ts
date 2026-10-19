import { apiClient } from "@/services/api";
import type { WorkflowComponent } from "@/components/airflow-tasks/types";
import type { WorkflowDetail, WorkflowSummary } from "@/types/workflow";

export interface WorkflowSubmission {
  dag_id: string;
  tasks: {
    id: string;
    content: string;
    type: string;
    subtype: string;
    config: { name: string; value: string; type: string; options?: string[] }[];
    dependencies: string[];
  }[];
  // When it runs. Absent from a workflow that has none; present on one that is being run.
  schedule?: string | null;
  start_date?: string | null;
}

export interface Execution {
  status: string;
  message: string;
  dag_id: string;
  mode: "now" | "later" | "recurring";
  run: { dag_run_id: string; state: string } | null;
}

interface Saved {
  status: string;
  message: string;
  dag_id: string;
  name: string;
  slug: string;
}

// What the API takes. A reference to another task's output is a plain string by the time it is
// compiled: the compiler recognises it by its `$ref:` prefix, not by the field's type.
export function toSubmission(
  name: string,
  items: WorkflowComponent[],
  when: { schedule?: string | null; start_date?: string | null } = {}
): WorkflowSubmission {
  return {
    dag_id: name,
    ...(when.schedule ? { schedule: when.schedule, start_date: when.start_date ?? null } : {}),
    tasks: items.map((item) => ({
      id: item.id,
      content: item.content,
      type: item.type,
      subtype: item.subtype || "",
      config: item.config.map((field) => ({
        name: field.name,
        value: field.value || "",
        type: field.type === "task_reference" ? "string" : field.type || "string",
        ...(field.options && field.options.length > 0 ? { options: field.options } : {}),
      })),
      dependencies: item.dependencies || [],
    })),
  };
}

const path = (slug: string) => `/api/workflows/${encodeURIComponent(slug)}`;

export const workflowApi = {
  list: () => apiClient.get<WorkflowSummary[]>("/api/workflows/all"),
  get: (slug: string) => apiClient.get<WorkflowDetail>(path(slug)),

  // Save a new workflow and compile it. A name the user already has is refused.
  create: (submission: WorkflowSubmission) => apiClient.post<Saved>("/api/workflows/new", submission),

  // Replace a workflow's tasks and compile it again.
  update: (slug: string, submission: WorkflowSubmission) => apiClient.put<Saved>(path(slug), submission),

  // Save the values, compile, and run now or leave it to its schedule. Can take a minute or more.
  execute: (slug: string, submission: WorkflowSubmission) =>
    apiClient.post<Execution>(`${path(slug)}/execute`, submission),

  // Store an input file for the user's workflows to read; answers with the name it is stored under.
  uploadFile: (file: File) => apiClient.upload<{ status: string; filename: string; size: number }>("/api/workflows/file_input", file),

  // Stop a schedule from starting runs, or let it again. Runs started by hand are not affected.
  pause: (slug: string) => apiClient.post<{ status: string; paused: boolean }>(`${path(slug)}/schedule/pause`),
  resume: (slug: string) => apiClient.post<{ status: string; paused: boolean }>(`${path(slug)}/schedule/resume`),

  remove: (slug: string) => apiClient.delete<{ status: string; message: string }>(path(slug)),
  copy: (slug: string) => apiClient.post<Saved>(`${path(slug)}/copy`),
  download: (slug: string) => apiClient.download(`${path(slug)}/download`),
  upload: (file: File) => apiClient.upload<Saved>("/api/workflows/upload", file),
};
