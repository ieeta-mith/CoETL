"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { workflowApi } from "@/api/workflows";
import { WorkflowTable } from "@/components/dashboard/WorkflowTable";
import type { WorkflowSummary } from "@/types/workflow";

const message = (err: unknown, fallback: string) => (err instanceof Error ? err.message : fallback);

export function WorkflowDashboard() {
  const router = useRouter();
  const [workflows, setWorkflows] = useState<WorkflowSummary[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ kind: "success" | "error"; text: string } | null>(null);
  const [pendingDelete, setPendingDelete] = useState<WorkflowSummary | null>(null);
  const confirmDialog = useRef<HTMLDialogElement>(null);

  const load = useCallback(async () => {
    try {
      setWorkflows(await workflowApi.list());
    } catch (err) {
      setNotice({ kind: "error", text: message(err, "Could not load your workflows.") });
      setWorkflows((current) => current ?? []);
    }
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- loading data once the page is open
    load();
  }, [load]);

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

      <WorkflowTable workflows={workflows} busy={busy} onCopy={copy} onDownload={download} onDelete={askToDelete} onUpload={upload} />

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
