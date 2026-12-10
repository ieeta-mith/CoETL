"use client";

import { useState } from "react";
import { runsApi } from "@/api/runs";
import { OutputPreview } from "@/components/workflow/history/OutputPreview";
import { badgeClass, formatDuration, stateLabel } from "@/lib/runs";
import type { TaskOutput, TaskRecord } from "@/types/runs";

interface Props {
  slug: string;
  owner?: string;
  canSeeResults: boolean;
  runId: string;
  tasks: TaskRecord[];
}

// How each task of a run went. A task's output is fetched when it is asked for, one task at a time,
// so opening a run does not carry the data of every task to the browser.
export function TaskResults({ slug, owner, canSeeResults, runId, tasks }: Props) {
  return (
    <div className="flex flex-col gap-3">
      {tasks.map((task) => (
        <TaskRow key={task.task_id} slug={slug} owner={owner} canSeeResults={canSeeResults} runId={runId} task={task} />
      ))}
    </div>
  );
}

function TaskRow({ slug, owner, canSeeResults, runId, task }: { slug: string; owner?: string; canSeeResults: boolean; runId: string; task: TaskRecord }) {
  const [output, setOutput] = useState<TaskOutput | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [open, setOpen] = useState(false);

  const toggle = async () => {
    if (open) {
      setOpen(false);
      return;
    }
    setOpen(true);
    setError("");
    setLoading(true);
    try {
      // Read again each time it is opened: a task that was still running has its result by now.
      setOutput(await runsApi.output(slug, runId, task.task_id, owner));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load the result.");
    } finally {
      setLoading(false);
    }
  };

  // What a task returned is the data the workflow worked on, and not every role is shown it.
  const done = task.state === "success" && canSeeResults;

  return (
    <div className="rounded border border-base-300 p-3">
      <div className="flex items-center justify-between gap-2">
        <div className="min-w-0">
          <span className="font-medium">{task.task_id}</span>
          <span className="ml-2 text-xs text-base-content/60">{formatDuration(task.duration)}</span>
        </div>
        <div className="flex items-center gap-2">
          <span className={`badge ${badgeClass(task.state)}`}>{stateLabel(task.state)}</span>
          {done && (
            <button type="button" className="btn btn-xs" aria-expanded={open} onClick={toggle}>
              {open ? "Hide result" : "Show result"}
            </button>
          )}
        </div>
      </div>

      {open && (
        <div className="mt-3">
          {loading && <span className="loading loading-spinner loading-sm" />}
          {error && (
            <p role="alert" className="text-sm text-error">
              {error}
            </p>
          )}
          {!loading && !error && output && (output.preview ? <OutputPreview preview={output.preview} /> : <p className="text-sm text-base-content/60">The task returned nothing.</p>)}
        </div>
      )}
    </div>
  );
}
