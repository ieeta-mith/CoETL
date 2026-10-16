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
export function toSubmission(name: string, items: WorkflowComponent[]): WorkflowSubmission {
  return {
    dag_id: name,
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

  remove: (slug: string) => apiClient.delete<{ status: string; message: string }>(path(slug)),
  copy: (slug: string) => apiClient.post<Saved>(`${path(slug)}/copy`),
  download: (slug: string) => apiClient.download(`${path(slug)}/download`),
  upload: (file: File) => apiClient.upload<Saved>("/api/workflows/upload", file),
};
