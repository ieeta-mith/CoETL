"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { runsApi } from "@/api/runs";
import { sharingApi, workflowApi } from "@/api/workflows";
import { OrganizationTable } from "@/components/dashboard/OrganizationTable";
import { ShareDialog, type ShareTarget } from "@/components/dashboard/ShareDialog";
import { SharedTable } from "@/components/dashboard/SharedTable";
import { WorkflowTable } from "@/components/dashboard/WorkflowTable";
import { isActive } from "@/lib/runs";
import type { RunRecord } from "@/types/runs";
import type { OrganizationWorkflow, SharedWorkflow, WorkflowSummary } from "@/types/workflow";

// How often the runs on the page are looked at again while one of them is going.
const WATCH_MS = 5000;

const message = (err: unknown, fallback: string) => (err instanceof Error ? err.message : fallback);

export function WorkflowDashboard() {
  const router = useRouter();
  const [workflows, setWorkflows] = useState<WorkflowSummary[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ kind: "success" | "error"; text: string } | null>(null);
  const [pendingDelete, setPendingDelete] = useState<WorkflowSummary | null>(null);
  const confirmDialog = useRef<HTMLDialogElement>(null);
  const [sharing, setSharing] = useState<ShareTarget | null>(null);
  const [shared, setShared] = useState<SharedWorkflow[]>([]);
  const [organizational, setOrganizational] = useState<OrganizationWorkflow[]>([]);
  // What is being asked of an organization's workflow, until it is confirmed: deleting it, asking for it to
  // be deleted, or turning that request down or taking it back.
  const [pendingOrganization, setPendingOrganization] = useState<{ kind: "delete" | "request" | "keep"; workflow: OrganizationWorkflow } | null>(null);
  const organizationDialog = useRef<HTMLDialogElement>(null);
  const [pendingLeave, setPendingLeave] = useState<SharedWorkflow | null>(null);
  const leaveDialog = useRef<HTMLDialogElement>(null);
  // What Airflow says the latest run of each workflow on the page is. The status stored with a
  // workflow is a label from when it was last run from here; this is what actually happened since.
  const [latest, setLatest] = useState<Record<string, RunRecord>>({});
  // The workflows on the page being shown, which are the ones whose runs are looked up.
  const [onPage, setOnPage] = useState<string[]>([]);

  const load = useCallback(async () => {
    try {
      setWorkflows(await workflowApi.list());
    } catch (err) {
      setNotice({ kind: "error", text: message(err, "Could not load your workflows.") });
      setWorkflows((current) => current ?? []);
    }
  }, []);

  const loadShared = useCallback(async () => {
    try {
      setShared(await sharingApi.shared());
    } catch {
      // What others have shared is an addition to the page; their own workflows are still shown.
    }
  }, []);

  const loadOrganization = useCallback(async () => {
    try {
      setOrganizational(await workflowApi.listOrganization());
    } catch {
      // The same: the organizations' workflows are an addition to the page.
    }
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- loading data once the page is open
    load();
     
    loadShared();
     
    loadOrganization();
  }, [load, loadShared, loadOrganization]);

  const loadLatest = useCallback(async (slugs: string[]) => {
    try {
      const found = await runsApi.latest(slugs);
      setLatest((current) => ({ ...current, ...found }));
    } catch {
      // The stored status is shown instead; a dashboard that cannot reach the runs is still a dashboard.
    }
  }, []);

  useEffect(() => {
    if (onPage.length === 0) return;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- loading the runs of the page being shown
    loadLatest(onPage);
  }, [onPage, loadLatest]);

  // The state of what is shared with the caller, and of the organizations' workflows, is looked up the same
  // way, under "<owner>~<name>": the owner is whose namespace it is in.
  const sharedKeys = useMemo(
    () =>
      [...shared, ...organizational]
        .filter((w) => w.permissions.logs)
        .slice(0, 25)
        .map((w) => `${w.owner_id}~${w.slug}`),
    [shared, organizational]
  );
  useEffect(() => {
    if (sharedKeys.length === 0) return;
     
    runsApi.latest([], sharedKeys).then((found) => setLatest((current) => ({ ...current, ...found }))).catch(() => {});
  }, [sharedKeys]);

  const going = onPage.some((slug) => isActive(latest[slug]?.state ?? null));
  useEffect(() => {
    if (!going) return;
    const timer = setInterval(() => loadLatest(onPage), WATCH_MS);
    return () => clearInterval(timer);
  }, [going, onPage, loadLatest]);

  const shown = useMemo(
    () =>
      (workflows ?? []).map((workflow) => {
        const run = latest[workflow.slug];
        if (!run) return workflow;
        // A paused schedule is not a run's state, and is what the person most needs to see: the latest
        // run says nothing about whether the next one will start.
        const status = workflow.status === "paused" ? "paused" : run.state ?? workflow.status;
        return { ...workflow, status, last_run: run.start_date ?? run.run_after ?? workflow.last_run };
      }),
    [workflows, latest]
  );

  const sharedShown = useMemo(
    () =>
      shared.map((workflow) => {
        const run = latest[`${workflow.owner_id}~${workflow.slug}`];
        return run ? { ...workflow, status: workflow.status === "paused" ? "paused" : run.state ?? workflow.status, last_run: run.start_date ?? run.run_after ?? workflow.last_run } : workflow;
      }),
    [shared, latest]
  );

  const organizationShown = useMemo(
    () =>
      organizational.map((workflow) => {
        const run = latest[`${workflow.owner_id}~${workflow.slug}`];
        return run ? { ...workflow, status: workflow.status === "paused" ? "paused" : run.state ?? workflow.status, last_run: run.start_date ?? run.run_after ?? workflow.last_run } : workflow;
      }),
    [organizational, latest]
  );

  const act = async (work: () => Promise<void>, failure: string) => {
    setBusy(true);
    setNotice(null);
    try {
      await work();
    } catch (err) {
      setNotice({ kind: "error", text: message(err, failure) });
    } finally {
      setBusy(false);
    }
  };

  const copy = (workflow: WorkflowSummary) =>
    act(async () => {
      const copied = await workflowApi.copy(workflow.slug);
      // The list first, so what the message says has happened is what the table shows.
      await load();
      setNotice({ kind: "success", text: `Saved a copy as "${copied.name}".` });
    }, "Could not copy the workflow.");

  const download = (workflow: WorkflowSummary) =>
    act(async () => {
      const file = await workflowApi.download(workflow.slug);
      const url = URL.createObjectURL(file);
      const link = document.createElement("a");
      link.href = url;
      link.download = `${workflow.slug}.json`;
      link.click();
      URL.revokeObjectURL(url);
    }, "Could not download the workflow.");

  const upload = (file: File) =>
    act(async () => {
      const saved = await workflowApi.upload(file);
      router.push(`/workflow/editor/${saved.slug}`);
    }, "Could not upload the workflow.");

  const copyShared = (workflow: SharedWorkflow) =>
    act(async () => {
      const copied = await workflowApi.copy(workflow.slug, workflow.owner_id);
      await load();
      setNotice({ kind: "success", text: `Saved a copy as "${copied.name}" in your workflows.` });
    }, "Could not copy the workflow.");

  const downloadShared = (workflow: SharedWorkflow) =>
    act(async () => {
      const file = await workflowApi.download(workflow.slug, workflow.owner_id);
      const url = URL.createObjectURL(file);
      const link = document.createElement("a");
      link.href = url;
      link.download = `${workflow.slug}.json`;
      link.click();
      URL.revokeObjectURL(url);
    }, "Could not download the workflow.");

  const copyOrganization = (workflow: OrganizationWorkflow) =>
    act(async () => {
      const copied = await workflowApi.copy(workflow.slug, workflow.owner_id);
      await load();
      setNotice({ kind: "success", text: `Saved a copy as "${copied.name}" in your workflows.` });
    }, "Could not copy the workflow.");

  const downloadOrganization = (workflow: OrganizationWorkflow) =>
    act(async () => {
      const file = await workflowApi.download(workflow.slug, workflow.owner_id);
      const url = URL.createObjectURL(file);
      const link = document.createElement("a");
      link.href = url;
      link.download = `${workflow.slug}.json`;
      link.click();
      URL.revokeObjectURL(url);
    }, "Could not download the workflow.");

  const askOrganization = (kind: "delete" | "request" | "keep", workflow: OrganizationWorkflow) => {
    setPendingOrganization({ kind, workflow });
    organizationDialog.current?.showModal();
  };

  const confirmOrganization = () => {
    const pending = pendingOrganization;
    organizationDialog.current?.close();
    setPendingOrganization(null);
    if (!pending) return;
    const { kind, workflow } = pending;
    act(async () => {
      if (kind === "delete") {
        await workflowApi.remove(workflow.slug, workflow.owner_id);
        setNotice({ kind: "success", text: `Deleted "${workflow.name}".` });
      } else if (kind === "request") {
        await workflowApi.requestDeletion(workflow.slug, workflow.owner_id);
        setNotice({ kind: "success", text: `Asked an owner or admin of ${workflow.organization.name} to delete "${workflow.name}".` });
      } else {
        await workflowApi.withdrawDeletion(workflow.slug, workflow.owner_id);
        setNotice({ kind: "success", text: workflow.permissions.delete ? `Kept "${workflow.name}".` : `Took back the request to delete "${workflow.name}".` });
      }
      await loadOrganization();
    }, "Could not change the workflow.");
  };

  const askToLeave = (workflow: SharedWorkflow) => {
    setPendingLeave(workflow);
    leaveDialog.current?.showModal();
  };

  const leave = () => {
    const workflow = pendingLeave;
    leaveDialog.current?.close();
    setPendingLeave(null);
    if (!workflow) return;
    act(async () => {
      await sharingApi.remove(workflow.slug, workflow.entry_id, workflow.owner_id);
      await loadShared();
      setNotice({ kind: "success", text: `You no longer have access to "${workflow.name}".` });
    }, "Could not leave the workflow.");
  };

  const askToDelete = (workflow: WorkflowSummary) => {
    setPendingDelete(workflow);
    confirmDialog.current?.showModal();
  };

  const remove = () => {
    const workflow = pendingDelete;
    confirmDialog.current?.close();
    setPendingDelete(null);
    if (!workflow) return;
    act(async () => {
      await workflowApi.remove(workflow.slug);
      await load();
      setNotice({ kind: "success", text: `Deleted "${workflow.name}".` });
    }, "Could not delete the workflow.");
  };

  if (workflows === null) {
    return (
      <div className="flex h-64 items-center justify-center">
        <div className="loading loading-spinner loading-lg text-primary"></div>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-4">
      {notice && (
        <div role={notice.kind === "error" ? "alert" : "status"} className={`alert ${notice.kind === "error" ? "alert-error" : "alert-success"}`}>
          <span>{notice.text}</span>
        </div>
      )}

      <WorkflowTable workflows={shown} busy={busy} onCopy={copy} onDownload={download} onDelete={askToDelete} onShare={setSharing} onUpload={upload} onPage={setOnPage} />

      {organizational.length > 0 && (
        <section className="mt-4 flex flex-col gap-3">
          <h2 className="text-xl font-bold">Organization workflows</h2>
          <OrganizationTable
            workflows={organizationShown}
            busy={busy}
            onCopy={copyOrganization}
            onDownload={downloadOrganization}
            onShare={(workflow) => setSharing({ name: workflow.name, slug: workflow.slug, owner: workflow.owner_id, organization: workflow.organization.name })}
            onDelete={(workflow) => askOrganization("delete", workflow)}
            onRequestDeletion={(workflow) => askOrganization("request", workflow)}
            onWithdrawDeletion={(workflow) => askOrganization("keep", workflow)}
          />
        </section>
      )}

      {shared.length > 0 && (
        <section className="mt-4 flex flex-col gap-3">
          <h2 className="text-xl font-bold">Shared with you</h2>
          <SharedTable workflows={sharedShown} busy={busy} onCopy={copyShared} onDownload={downloadShared} onLeave={askToLeave} />
        </section>
      )}

      <ShareDialog workflow={sharing} onClose={() => setSharing(null)} />

      <dialog ref={organizationDialog} className="modal" onClose={() => setPendingOrganization(null)}>
        <div className="modal-box">
          <h3 className="text-lg font-bold">
            {pendingOrganization?.kind === "delete" && "Delete this workflow?"}
            {pendingOrganization?.kind === "request" && "Ask for this workflow to be deleted?"}
            {pendingOrganization?.kind === "keep" && (pendingOrganization.workflow.permissions.delete ? "Keep this workflow?" : "Take the request back?")}
          </h3>
          <p className="py-4">
            {pendingOrganization?.kind === "delete" && (
              <>
                <strong>{pendingOrganization.workflow.name}</strong>, which belongs to {pendingOrganization.workflow.organization.name}, and its compiled DAG will be removed for everyone. This cannot be undone.
              </>
            )}
            {pendingOrganization?.kind === "request" && (
              <>
                You made <strong>{pendingOrganization.workflow.name}</strong>, but it belongs to {pendingOrganization.workflow.organization.name}, so an owner or admin of the organization decides whether it is deleted. Until they do, it stays as it is.
              </>
            )}
            {pendingOrganization?.kind === "keep" && (
              pendingOrganization.workflow.permissions.delete ? (
                <>
                  <strong>{pendingOrganization.workflow.name}</strong> stays, and the request to delete it is cleared.
                </>
              ) : (
                <>
                  <strong>{pendingOrganization.workflow.name}</strong> is no longer up for deletion.
                </>
              )
            )}
          </p>
          <div className="modal-action">
            <button type="button" className="btn btn-ghost" onClick={() => organizationDialog.current?.close()}>
              Cancel
            </button>
            <button type="button" className={`btn ${pendingOrganization?.kind === "keep" ? "btn-primary" : "btn-error"}`} onClick={confirmOrganization}>
              {pendingOrganization?.kind === "delete" && "Delete"}
              {pendingOrganization?.kind === "request" && "Ask for deletion"}
              {pendingOrganization?.kind === "keep" && (pendingOrganization.workflow.permissions.delete ? "Keep it" : "Take it back")}
            </button>
          </div>
        </div>
        <form method="dialog" className="modal-backdrop">
          <button aria-label="Close">close</button>
        </form>
      </dialog>

      <dialog ref={leaveDialog} className="modal" onClose={() => setPendingLeave(null)}>
        <div className="modal-box">
          <h3 className="text-lg font-bold">Give up your access?</h3>
          <p className="py-4">
            You will no longer see <strong>{pendingLeave?.name}</strong>. Its owner can share it with you again.
          </p>
          <div className="modal-action">
            <button type="button" className="btn btn-ghost" onClick={() => leaveDialog.current?.close()}>
              Cancel
            </button>
            <button type="button" className="btn btn-error" onClick={leave}>
              Give up access
            </button>
          </div>
        </div>
        <form method="dialog" className="modal-backdrop">
          <button aria-label="Close">close</button>
        </form>
      </dialog>

      <dialog ref={confirmDialog} className="modal" onClose={() => setPendingDelete(null)}>
        <div className="modal-box">
          <h3 className="text-lg font-bold">Delete this workflow?</h3>
          <p className="py-4">
            <strong>{pendingDelete?.name}</strong> and its compiled DAG will be removed. This cannot be undone.
          </p>
          <div className="modal-action">
            <button type="button" className="btn btn-ghost" onClick={() => confirmDialog.current?.close()}>
              Cancel
            </button>
            <button type="button" className="btn btn-error" onClick={remove}>
              Delete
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
