"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowLeft, Pencil } from "lucide-react";
import { workflowApi } from "@/api/workflows";
import { WorkflowCanvas } from "@/components/workflow/WorkflowCanvas";
import type { WorkflowComponent } from "@/components/airflow-tasks/types";
import { hydrateTasks } from "@/lib/hydrate";
import { roleLabel, workflowHref } from "@/lib/roles";
import type { WorkflowDetail } from "@/types/workflow";

// A workflow laid out as the editor shows it, with nothing on it that can be changed.
export default function WorkflowViewer({ slug, owner }: { slug: string; owner?: string }) {
  const [name, setName] = useState("");
  const [items, setItems] = useState<WorkflowComponent[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [detail, setDetail] = useState<WorkflowDetail | null>(null);

  useEffect(() => {
    let cancelled = false;
    workflowApi
      .get(slug, owner)
      .then((workflow) => {
        if (cancelled) return;
        setName(workflow.name);
        setDetail(workflow);
        setItems(hydrateTasks(workflow.tasks).items);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "Could not load the workflow.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [slug, owner]);

  if (loading) {
    return (
      <div className="flex h-[calc(100vh-4rem)] flex-1 items-center justify-center">
        <div className="loading loading-spinner loading-lg"></div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="flex h-[calc(100vh-4rem)] flex-1 flex-col items-center justify-center gap-4 p-4">
        <div role="alert" className="alert alert-error max-w-lg">
          <span>{error}</span>
        </div>
        <Link href="/dashboard" className="btn">
          Back to your workflows
        </Link>
      </div>
    );
  }

  return (
    <div className="mx-auto flex w-full max-w-5xl flex-1 flex-col gap-4 p-4">
      <div className="flex items-center justify-between gap-4">
        <div className="flex items-center gap-2">
          <Link href="/dashboard" className="btn btn-ghost btn-square" aria-label="Back to your workflows" title="Your workflows">
            <ArrowLeft className="h-5 w-5" />
          </Link>
          <h1 className="text-2xl font-bold">{name}</h1>
        </div>
        <div className="flex items-center gap-2">
          {detail && detail.role !== "owner" && <span className="badge badge-soft">Shared with you as {roleLabel(detail.role)}</span>}
          {detail?.permissions.run && (
            <Link href={workflowHref("execute", slug, owner)} className="btn btn-ghost">
              Run
            </Link>
          )}
          {detail?.permissions.logs && (
            <Link href={workflowHref("history", slug, owner)} className="btn btn-ghost">
              History
            </Link>
          )}
          {detail?.permissions.structure && (
            <Link href={workflowHref("editor", slug, owner)} className="btn btn-primary">
              <Pencil className="mr-2 h-4 w-4" />
              Edit
            </Link>
          )}
        </div>
      </div>
      <WorkflowCanvas workflowItems={items} setWorkflowItems={setItems} readOnly />
    </div>
  );
}
