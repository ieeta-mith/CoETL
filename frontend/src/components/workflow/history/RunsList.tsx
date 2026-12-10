import { badgeClass, formatDuration, formatWhen, runKind, stateLabel } from "@/lib/runs";
import type { RunRecord } from "@/types/runs";

interface Props {
  runs: RunRecord[];
  total: number;
  selected: string | null;
  loadingMore: boolean;
  onSelect: (runId: string) => void;
  onMore: () => void;
}

// The runs of a workflow, latest first.
export function RunsList({ runs, total, selected, loadingMore, onSelect, onMore }: Props) {
  if (runs.length === 0) {
    return <p className="rounded-box border border-base-300 p-6 text-center text-base-content/60">This workflow has not run yet.</p>;
  }

  return (
    <div className="flex flex-col gap-2">
      <ul className="flex flex-col gap-2" aria-label="Runs">
        {runs.map((run) => (
          <li key={run.dag_run_id}>
            <button
              type="button"
              aria-current={run.dag_run_id === selected}
              onClick={() => onSelect(run.dag_run_id)}
              className={`flex w-full items-center justify-between gap-2 rounded-box border p-3 text-left hover:bg-base-200 ${
                run.dag_run_id === selected ? "border-primary bg-base-200" : "border-base-300"
              }`}
            >
              <span className="min-w-0">
                <span className="block truncate text-sm font-medium">{formatWhen(run.start_date ?? run.run_after)}</span>
                <span className="block text-xs text-base-content/60">
                  {runKind(run.run_type)} · {formatDuration(run.duration)}
                </span>
              </span>
              <span className={`badge ${badgeClass(run.state)}`}>{stateLabel(run.state)}</span>
            </button>
          </li>
        ))}
      </ul>
      {runs.length < total && (
        <button type="button" className="btn btn-sm self-center" disabled={loadingMore} onClick={onMore}>
          {loadingMore ? "Loading..." : `Show older runs (${total - runs.length} more)`}
        </button>
      )}
    </div>
  );
}
