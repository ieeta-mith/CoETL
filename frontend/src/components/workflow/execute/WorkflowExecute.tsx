"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { ArrowLeft, History, Pause, Play } from "lucide-react";
import { toSubmission, workflowApi, type Execution } from "@/api/workflows";
import type { TaskConfig, WorkflowComponent } from "@/components/airflow-tasks/types";
import type { Permissions, Role } from "@/types/workflow";
import { ConfigSidebar } from "@/components/workflow/ConfigSidebar";
import { ExecutableTask } from "@/components/workflow/execute/ExecutableTask";
import { useToast } from "@/contexts/ToastContext";
import { DEFAULT_SELECTIONS, type CronSelections } from "@/lib/cron";
import { hydrateTasks } from "@/lib/hydrate";
import { roleLabel, workflowHref } from "@/lib/roles";
import { describeSchedule, scheduleProblem, toPayload, type Schedule } from "@/lib/schedule";
import { colorForType } from "@/lib/taskColor";
import { hasProblems, validateTasks, type Problems } from "@/lib/validate";

// How a run that the API stopped waiting for is put to the person: not as a success, not as a failure.
const OUTCOME: Record<string, { kind: "success" | "error" | "info"; text: string }> = {
  success: { kind: "success", text: "The workflow ran and finished." },
  failed: { kind: "error", text: "The workflow ran and failed." },
};
const STILL_RUNNING = { kind: "info", text: "The workflow was still running when this page stopped waiting." } as const;

// Opened with a saved workflow, this is where its values are filled in and where it is run: now,
// once at a chosen time, or on a repeating schedule.
export default function WorkflowExecute({ slug, owner }: { slug: string; owner?: string }) {
  const toast = useToast();
  const [name, setName] = useState("");
  const [items, setItems] = useState<WorkflowComponent[]>([]);
  const [unavailable, setUnavailable] = useState<string[]>([]);
  const [current, setCurrent] = useState<string | null>(null);
  const [paused, setPaused] = useState<boolean | null>(null);
  // What the caller may do. Their own workflow they may do everything with; one shared with them,
  // only what their role allows, which the API enforces as well.
  const [role, setRole] = useState<Role>("owner");
  const [permissions, setPermissions] = useState<Permissions | null>(null);
  // The organization the workflow belongs to, if it does: its input files are the organization's.
  const [organization, setOrganization] = useState<string | undefined>(undefined);
  const [pausing, setPausing] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");

  const [schedule, setSchedule] = useState<Schedule>({ mode: "now" });
  const [selections, setSelections] = useState<CronSelections>(DEFAULT_SELECTIONS);
  const [problems, setProblems] = useState<Problems>({});
  const [scheduleError, setScheduleError] = useState("");
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState<{ kind: "success" | "error" | "info"; text: string } | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    let cancelled = false;
    workflowApi
      .get(slug, owner)
      .then((workflow) => {
        if (cancelled) return;
        const { items: tasks, unavailable: missing } = hydrateTasks(workflow.tasks);
        setName(workflow.name);
        setItems(tasks);
        setUnavailable(missing);
        setCurrent(workflow.schedule);
        setPaused(workflow.paused);
        setRole(workflow.role);
        setPermissions(workflow.permissions);
        setOrganization(workflow.organization?.id);
      })
      .catch((err) => {
        if (!cancelled) setLoadError(err instanceof Error ? err.message : "Could not load the workflow.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [slug, owner]);

  // Running a workflow takes the right to execute it and to modify its parameters, which the roles that
  // may do one may do the other; changing its structure is the editor's, on another page.
  const canChange = (permissions?.run && permissions?.parameters) ?? false;
  const isOwner = role === "owner";

  const changeTask = (id: string, config: TaskConfig) => {
    setItems((all) => all.map((task) => (task.id === id ? { ...task, config } : task)));
    // A field that was wrong is not shown as wrong while it is being corrected.
    setProblems((all) => (all[id] ? { ...all, [id]: {} } : all));
  };

  const review = () => {
    const found = validateTasks(items);
    const timing = scheduleProblem(schedule);
    setProblems(found);
    setScheduleError(timing ?? "");
    setResult(null);
    if (hasProblems(found) || timing) {
      toast("Some fields need attention before the workflow can run.", "error");
      return;
    }
    dialog.current?.showModal();
  };

  const togglePause = async () => {
    setPausing(true);
    try {
      const outcome = paused ? await workflowApi.resume(slug, owner) : await workflowApi.pause(slug, owner);
      setPaused(outcome.paused);
      toast(outcome.paused ? "The schedule is paused." : "The schedule is running again.", "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not change the schedule.", "error");
    } finally {
      setPausing(false);
    }
  };

  const run = async () => {
    dialog.current?.close();
    setRunning(true);
    setResult(null);
    try {
      const when = toPayload(schedule);
      const outcome: Execution = await workflowApi.execute(slug, toSubmission(name, items, when), owner);
      setCurrent(when.schedule);
      // Choosing a schedule lets a paused one run again; having none leaves nothing to pause.
      setPaused(when.schedule ? false : null);
      // The connection's password is stored with Airflow now; it need not stay in this page.
      setItems((all) => all.map((task) => ({ ...task, config: task.config.map((f) => (f.type === "password" ? { ...f, value: "" } : f)) })));

      if (outcome.run) {
        const shown = OUTCOME[outcome.run.state] ?? STILL_RUNNING;
        setResult(shown);
        toast(shown.text, shown.kind);
      } else {
        const text = outcome.mode === "later" ? "The workflow is scheduled to run once." : "The workflow is scheduled to repeat.";
        setResult({ kind: "success", text });
        toast(text, "success");
      }
    } catch (err) {
      const text = err instanceof Error ? err.message : "The workflow could not be run.";
      setResult({ kind: "error", text });
      toast(text, "error");
    } finally {
      setRunning(false);
    }
  };

  if (loading) {
    return (
      <div className="flex h-[calc(100vh-4rem)] flex-1 items-center justify-center">
        <div className="loading loading-spinner loading-lg"></div>
      </div>
    );
  }

  if (loadError) {
    return (
      <div className="flex h-[calc(100vh-4rem)] flex-1 flex-col items-center justify-center gap-4 p-4">
        <div role="alert" className="alert alert-error max-w-lg">
          <span>{loadError}</span>
        </div>
        <Link href="/dashboard" className="btn">
          Back to your workflows
        </Link>
      </div>
    );
  }

  return (
    <div className="mx-auto flex w-full max-w-7xl flex-1 flex-col gap-4 p-4">
      <div className="flex items-center justify-between gap-4">
        <div className="flex items-center gap-2">
          <Link href="/dashboard" className="btn btn-ghost btn-square" aria-label="Back to your workflows" title="Your workflows">
            <ArrowLeft className="h-5 w-5" />
          </Link>
          <h1 className="text-2xl font-bold">{name}</h1>
        </div>
        <div className="flex gap-2">
          {permissions?.logs && (
            <Link href={workflowHref("history", slug, owner)} className="btn btn-ghost">
              <History className="h-4 w-4" />
              History
            </Link>
          )}
          <button type="button" className="btn btn-primary" disabled={!canChange || running || items.length === 0 || unavailable.length > 0} onClick={review}>
            {running ? <span className="loading loading-spinner loading-sm" /> : <Play className="h-4 w-4" />}
            {running ? "Running..." : "Run"}
          </button>
        </div>
      </div>

      {!isOwner && (
        <div role="status" className="alert alert-soft">
          <span>
            This workflow is shared with you as {roleLabel(role)}.{" "}
            {canChange
              ? "You can change its values and run it, but the files and database connections it uses are the owner's to add or change."
              : "You can look at its structure; you cannot run it."}
          </span>
        </div>
      )}

      {/* Always here, so the control does not appear and vanish: it works on a schedule, and says why it cannot when there is none. */}
      {canChange && (
        <div role="status" className={`alert ${current ? "alert-info alert-soft" : "alert-soft"}`}>
          <span>
            {!current ? (
              "This workflow has no schedule."
            ) : (
              <>
                This workflow is scheduled (<code>{current}</code>).{" "}
                {paused
                  ? "The schedule is paused, so it starts no runs until you resume it."
                  : "Running it with another schedule replaces that one."}
              </>
            )}
          </span>
          <button
            type="button"
            className="btn btn-sm"
            disabled={!current || paused === null || pausing || running}
            title={current ? undefined : "Choose a schedule and run the workflow to have something to pause"}
            onClick={togglePause}
          >
            {pausing ? <span className="loading loading-spinner loading-xs" /> : paused ? <Play className="h-4 w-4" /> : <Pause className="h-4 w-4" />}
            {paused ? "Resume" : "Pause"}
          </button>
        </div>
      )}

      {unavailable.length > 0 && (
        <div role="alert" className="alert alert-warning">
          <span>
            This workflow uses components that are no longer available ({[...new Set(unavailable)].join(", ")}). Remove them in the editor before running it.
          </span>
        </div>
      )}

      {result && (
        <div role={result.kind === "error" ? "alert" : "status"} className={`alert ${result.kind === "error" ? "alert-error" : result.kind === "success" ? "alert-success" : "alert-info"}`}>
          <span>{result.text}</span>
          {permissions?.logs && (
            <Link href={workflowHref("history", slug, owner)} className="link">
              See the run
            </Link>
          )}
        </div>
      )}

      <div className="flex flex-col gap-4 lg:flex-row lg:items-start">
        {canChange && (
          <div className="flex flex-col gap-1">
            <ConfigSidebar schedule={schedule} selections={selections} onSchedule={setSchedule} onSelections={setSelections} disabled={running} />
            {scheduleError && <p className="text-sm text-error">{scheduleError}</p>}
          </div>
        )}

        <section className="flex min-w-0 flex-1 flex-col gap-4">
          {items.map((task, index) => (
            <div key={task.id} className="card bg-base-100 shadow-md" style={{ borderLeft: `4px solid ${colorForType(task.type)}` }}>
              <div className="card-body gap-4 p-4">
                <div className="flex items-start justify-between gap-2">
                  <h2 className="text-lg font-semibold">{task.content}</h2>
                  <span className="badge text-white" style={{ backgroundColor: colorForType(task.type) }}>
                    {task.type}
                  </span>
                </div>
                <ExecutableTask
                  task={task}
                  earlier={items.slice(0, index)}
                  problems={problems[task.id] ?? {}}
                  disabled={running || !canChange}
                  ownerOnly={!isOwner}
                  connectionsLocked={!(permissions?.set_connections ?? false)}
                  connectionsNote={organization ? "Only the organization's owner and admins can change this." : undefined}
                  onChange={(config) => changeTask(task.id, config)}
                  onUpload={async (file) => (await workflowApi.uploadFile(file, organization)).filename}
                />
              </div>
            </div>
          ))}
        </section>
      </div>

      <dialog ref={dialog} className="modal" aria-labelledby="confirm-title">
        <div className="modal-box">
          <h3 id="confirm-title" className="text-lg font-bold">
            Run {name}?
          </h3>
          <p className="py-4">{describeSchedule(schedule)}.</p>
          <div className="modal-action">
            <form method="dialog">
              <button className="btn btn-ghost">Cancel</button>
            </form>
            <button type="button" className="btn btn-primary" onClick={run}>
              Confirm
            </button>
          </div>
        </div>
        <form method="dialog" className="modal-backdrop">
          <button aria-label="Close">close</button>
        </form>
      </dialog>
    </div>
  );
}
