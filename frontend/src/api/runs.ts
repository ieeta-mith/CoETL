import { apiClient } from "@/services/api";
import { ownerParam, ownerQuery } from "@/lib/roles";
import type { RunRecord, TaskOutput, TaskRecord } from "@/types/runs";

const workflow = (slug: string) => `/api/workflows/${encodeURIComponent(slug)}`;

// `owner` names whose workflow it is when it was shared with the caller; it is left out for their own.
export const runsApi = {
  // A page of runs, latest first.
  list: (slug: string, limit = 20, offset = 0, owner?: string) =>
    apiClient.get<{ runs: RunRecord[]; total: number }>(`${workflow(slug)}/runs?limit=${limit}&offset=${offset}${ownerParam(owner)}`),

  get: (slug: string, runId: string, owner?: string) =>
    apiClient.get<{ run: RunRecord; tasks: TaskRecord[] }>(`${workflow(slug)}/runs/${encodeURIComponent(runId)}${ownerQuery(owner)}`),

  // What one task returned, cut to a few rows. Asked for only when it is opened.
  output: (slug: string, runId: string, taskId: string, owner?: string) =>
    apiClient.get<TaskOutput>(
      `${workflow(slug)}/runs/${encodeURIComponent(runId)}/tasks/${encodeURIComponent(taskId)}/output${ownerQuery(owner)}`
    ),

  // The latest run of each named workflow that has one. Shared ones are named "<owner>~<name>".
  latest: (slugs: string[], shared: string[] = []) => {
    const query = [slugs.length ? `slugs=${slugs.map(encodeURIComponent).join(",")}` : "", shared.length ? `shared=${shared.map(encodeURIComponent).join(",")}` : ""];
    return apiClient.get<Record<string, RunRecord>>(`/api/runs/latest?${query.filter(Boolean).join("&")}`);
  },
};
