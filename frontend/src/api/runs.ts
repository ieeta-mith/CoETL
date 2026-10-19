import { apiClient } from "@/services/api";
import type { RunRecord, TaskOutput, TaskRecord } from "@/types/runs";

const workflow = (slug: string) => `/api/workflows/${encodeURIComponent(slug)}`;

export const runsApi = {
  // A page of runs, latest first.
  list: (slug: string, limit = 20, offset = 0) =>
    apiClient.get<{ runs: RunRecord[]; total: number }>(`${workflow(slug)}/runs?limit=${limit}&offset=${offset}`),

  get: (slug: string, runId: string) =>
    apiClient.get<{ run: RunRecord; tasks: TaskRecord[] }>(`${workflow(slug)}/runs/${encodeURIComponent(runId)}`),

  // What one task returned, cut to a few rows. Asked for only when it is opened.
  output: (slug: string, runId: string, taskId: string) =>
    apiClient.get<TaskOutput>(`${workflow(slug)}/runs/${encodeURIComponent(runId)}/tasks/${encodeURIComponent(taskId)}/output`),

  // The latest run of each named workflow that has one.
  latest: (slugs: string[]) =>
    apiClient.get<Record<string, RunRecord>>(`/api/runs/latest?slugs=${slugs.map(encodeURIComponent).join(",")}`),
};
