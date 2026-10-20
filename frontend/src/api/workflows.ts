import { apiClient } from "@/services/api";
import type { WorkflowComponent } from "@/components/airflow-tasks/types";
import { ownerQuery } from "@/lib/roles";
import type {
  Collaborator,
  GrantableRole,
  OrganizationWorkflow,
  SharedWorkflow,
  WorkflowDetail,
  WorkflowSummary,
} from "@/types/workflow";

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

// The query that makes something an organization's instead of the caller's own.
const organizationQuery = (organization?: string): string => (organization ? `?organization=${encodeURIComponent(organization)}` : "");

// `owner` names whose namespace the workflow is in when it is not the caller's own: the person who
// shared it, or the organization it belongs to. It is left out for the caller's own.
export const workflowApi = {
  list: () => apiClient.get<WorkflowSummary[]>("/api/workflows/all"),
  get: (slug: string, owner?: string) => apiClient.get<WorkflowDetail>(`${path(slug)}${ownerQuery(owner)}`),

  // Save a new workflow and compile it, as the caller's own or as an organization's. A name already
  // taken there is refused.
  create: (submission: WorkflowSubmission, organization?: string) =>
    apiClient.post<Saved>(`/api/workflows/new${organizationQuery(organization)}`, submission),

  // Replace a workflow's tasks and compile it again.
  update: (slug: string, submission: WorkflowSubmission, owner?: string) =>
    apiClient.put<Saved>(`${path(slug)}${ownerQuery(owner)}`, submission),

  // Save the values, compile, and run now or leave it to its schedule. Can take a minute or more.
  execute: (slug: string, submission: WorkflowSubmission, owner?: string) =>
    apiClient.post<Execution>(`${path(slug)}/execute${ownerQuery(owner)}`, submission),

  // Store an input file for the user's workflows to read, or an organization's; answers with the name it
  // is stored under.
  uploadFile: (file: File, organization?: string) =>
    apiClient.upload<{ status: string; filename: string; size: number }>(`/api/workflows/file_input${organizationQuery(organization)}`, file),

  // Stop a schedule from starting runs, or let it again. Runs started by hand are not affected.
  pause: (slug: string, owner?: string) =>
    apiClient.post<{ status: string; paused: boolean }>(`${path(slug)}/schedule/pause${ownerQuery(owner)}`),
  resume: (slug: string, owner?: string) =>
    apiClient.post<{ status: string; paused: boolean }>(`${path(slug)}/schedule/resume${ownerQuery(owner)}`),

  remove: (slug: string, owner?: string) =>
    apiClient.delete<{ status: string; message: string }>(`${path(slug)}${ownerQuery(owner)}`),

  // The creator of an organization's workflow cannot delete it: they ask, and an owner or admin of the
  // organization agrees by deleting it or turns it down by withdrawing the request.
  requestDeletion: (slug: string, owner: string) =>
    apiClient.post<{ status: string; deletion_requested_at: string | null }>(`${path(slug)}/deletion-request${ownerQuery(owner)}`),
  withdrawDeletion: (slug: string, owner: string) =>
    apiClient.delete<{ status: string; deletion_requested_at: string | null }>(`${path(slug)}/deletion-request${ownerQuery(owner)}`),

  // The organization workflows the caller has a way into, whichever organization they are in.
  listOrganization: () => apiClient.get<OrganizationWorkflow[]>("/api/organization-workflows"),
  copy: (slug: string, owner?: string) => apiClient.post<Saved>(`${path(slug)}/copy${ownerQuery(owner)}`),
  download: (slug: string, owner?: string) => apiClient.download(`${path(slug)}/download${ownerQuery(owner)}`),
  upload: (file: File, organization?: string) =>
    apiClient.upload<Saved>(`/api/workflows/upload${organizationQuery(organization)}`, file),
};

export const sharingApi = {
  // The workflows other people have shared with the caller.
  shared: () => apiClient.get<SharedWorkflow[]>("/api/shared"),

  // Who a workflow is shared with, for whoever manages that. `owner` names the namespace it is in when it
  // is not the caller's own (an organization's workflow is always in the organization's).
  collaborators: (slug: string, owner?: string) =>
    apiClient.get<{ collaborators: Collaborator[] }>(`${path(slug)}/collaborators${ownerQuery(owner)}`),
  add: (slug: string, email: string, role: GrantableRole, owner?: string) =>
    apiClient.post<Collaborator>(`${path(slug)}/collaborators${ownerQuery(owner)}`, { email, role }),
  changeRole: (slug: string, entry: number, role: GrantableRole, owner?: string) =>
    apiClient.put<Collaborator>(`${path(slug)}/collaborators/${entry}${ownerQuery(owner)}`, { role }),
  // Whoever manages the roles ends anyone's; a collaborator gives up their own, naming the owner.
  remove: (slug: string, entry: number, owner?: string) =>
    apiClient.delete<{ status: string }>(`${path(slug)}/collaborators/${entry}${ownerQuery(owner)}`),
};
