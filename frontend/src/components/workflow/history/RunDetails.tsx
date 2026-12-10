import { TaskResults } from "@/components/workflow/history/TaskResults";
import { badgeClass, formatDuration, formatWhen, runKind, stateLabel } from "@/lib/runs";
import type { RunRecord, TaskRecord } from "@/types/runs";

interface Props {
  slug: string;
  owner?: string;
  canSeeResults: boolean;
  run: RunRecord;
  tasks: TaskRecord[];
}

// One run: when it happened, how long it took, and how each of its tasks went.
export function RunDetails({ slug, owner, canSeeResults, run, tasks }: Props) {
  const facts: [string, string][] = [
    ["Started", formatWhen(run.start_date ?? run.run_after)],
    ["Finished", formatWhen(run.end_date)],
    ["Took", formatDuration(run.duration)],
    ["How", runKind(run.run_type)],
  ];

  return (
    <div className="flex flex-col gap-4">
      <section className="rounded-box border border-base-300 p-4">
        <div className="mb-3 flex items-center justify-between gap-2">
          <h2 className="font-semibold">Run</h2>
          <span className={`badge ${badgeClass(run.state)}`}>{stateLabel(run.state)}</span>
        </div>
        <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm">
          {facts.map(([label, value]) => (
            <div key={label}>
              <dt className="text-xs uppercase tracking-wide text-base-content/60">{label}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
      </section>

      <section className="rounded-box border border-base-300 p-4">
        <h2 className="mb-3 font-semibold">Tasks</h2>
        {tasks.length === 0 ? <p className="text-sm text-base-content/60">No task has started yet.</p> : <TaskResults key={run.dag_run_id} slug={slug} owner={owner} canSeeResults={canSeeResults} runId={run.dag_run_id} tasks={tasks} />}
      </section>
    </div>
  );
}
