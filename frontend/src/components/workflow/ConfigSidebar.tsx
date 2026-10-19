"use client";

import CronBuilder from "@/components/workflow/CronBuilder";
import { buildCron, DEFAULT_SELECTIONS, type CronSelections } from "@/lib/cron";
import { localInputValue, nextHour, type Schedule } from "@/lib/schedule";

interface Props {
  schedule: Schedule;
  selections: CronSelections;
  onSchedule: (schedule: Schedule) => void;
  onSelections: (selections: CronSelections) => void;
  disabled?: boolean;
}

const MODES = [
  { mode: "now", label: "Now" },
  { mode: "later", label: "Once" },
  { mode: "recurring", label: "Repeat" },
] as const;

// When the workflow runs: at once, once at a chosen time, or on a repeating schedule.
export function ConfigSidebar({ schedule, selections, onSchedule, onSelections, disabled }: Props) {
  const choose = (mode: Schedule["mode"]) => {
    if (mode === schedule.mode) return;
    if (mode === "now") onSchedule({ mode });
    else if (mode === "later") onSchedule({ mode, at: nextHour() });
    else onSchedule({ mode, cron: buildCron(selections.minute.length ? selections : DEFAULT_SELECTIONS) });
  };

  return (
    <aside className="flex w-full flex-col gap-4 rounded-box border border-base-200 bg-base-100 p-4 shadow-lg lg:w-72 lg:shrink-0">
      <h2 className="text-lg font-bold">Schedule</h2>

      <div role="tablist" aria-label="When to run" className="tabs tabs-box">
        {MODES.map(({ mode, label }) => (
          <button
            key={mode}
            type="button"
            role="tab"
            aria-selected={schedule.mode === mode}
            disabled={disabled}
            className={`tab flex-1 ${schedule.mode === mode ? "tab-active font-bold" : ""}`}
            onClick={() => choose(mode)}
          >
            {label}
          </button>
        ))}
      </div>

      {schedule.mode === "now" && <p className="text-sm text-base-content/70">The workflow runs as soon as you confirm. Any schedule it had is removed.</p>}

      {schedule.mode === "later" && (
        <label className="flex flex-col gap-1">
          <span className="text-sm">Run on</span>
          <input
            type="datetime-local"
            className="input input-bordered w-full"
            value={schedule.at}
            min={localInputValue(new Date())}
            disabled={disabled}
            onChange={(e) => onSchedule({ mode: "later", at: e.target.value })}
          />
          <span className="text-xs text-base-content/60">In your local time.</span>
        </label>
      )}

      {schedule.mode === "recurring" && (
        <CronBuilder
          selections={selections}
          onChange={(next) => {
            onSelections(next);
            onSchedule({ mode: "recurring", cron: buildCron(next) });
          }}
        />
      )}
    </aside>
  );
}
