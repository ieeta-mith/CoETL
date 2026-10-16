import { apiClient } from "@/services/api";
import type { WorkflowComponent } from "@/components/airflow-tasks/types";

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

export const workflowApi = {
  // Compile a workflow into a DAG for the signed-in user.
  submitWorkflow(submission: WorkflowSubmission) {
    return apiClient.post<{ status: string; message: string; dag_id: string }>(
      "/api/workflows/new",
      submission
    );
  },
};
