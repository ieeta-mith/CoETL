"use client";

import Link from "next/link";
import { Copy, Download, Eye, History, LogOut, Pencil, Play } from "lucide-react";
import { roleLabel, workflowHref } from "@/lib/roles";
import type { SharedWorkflow } from "@/types/workflow";

const STATUS_CLASS: Record<string, string> = {
  draft: "badge-ghost",
  queued: "badge-info",
  running: "badge-info",
  success: "badge-success",
  completed: "badge-success",
  failed: "badge-error",
  paused: "badge-warning",
  up_for_retry: "badge-warning",
};

const formatDate = (value: string | null) => (value ? new Date(value).toLocaleString() : "Never");

// Whether and how it ran is part of the execution logs, which not every role may see.
const hidden = <span className="text-base-content/40">—</span>;

interface Props {
  workflows: SharedWorkflow[];
  busy: boolean;
  onCopy: (workflow: SharedWorkflow) => void;
  onDownload: (workflow: SharedWorkflow) => void;
  onLeave: (workflow: SharedWorkflow) => void;
}

// The workflows other people have shared with the caller, with only the actions their role allows.
export function SharedTable({ workflows, busy, onCopy, onDownload, onLeave }: Props) {
  return (
    <div className="overflow-x-auto rounded-box border border-base-300">
      <table className="table">
        <thead>
          <tr>
            <th>Name</th>
            <th>Shared by</th>
            <th>Your role</th>
            <th>Status</th>
            <th>Last run</th>
            <th className="text-right">Actions</th>
          </tr>
        </thead>
        <tbody>
          {workflows.map((workflow) => (
            <tr key={`${workflow.owner_id}~${workflow.slug}`} className="hover">
              <td className="font-medium">
                <Link href={workflowHref("viewer", workflow.slug, workflow.owner_id)} className="link link-hover">
                  {workflow.name}
                </Link>
              </td>
              <td className="max-w-48 truncate" title={workflow.shared_by ?? undefined}>
                {workflow.shared_by ?? "—"}
              </td>
              <td>
                <span className="badge badge-soft">{roleLabel(workflow.role)}</span>
              </td>
              <td>
                {workflow.permissions.logs && workflow.status ? <span className={`badge ${STATUS_CLASS[workflow.status] ?? "badge-ghost"}`}>{workflow.status}</span> : hidden}
              </td>
              <td>{workflow.permissions.logs ? formatDate(workflow.last_run) : hidden}</td>
              <td>
                <div className="flex justify-end gap-1">
                  {workflow.permissions.run && (
                    <Link href={workflowHref("execute", workflow.slug, workflow.owner_id)} className="btn btn-ghost btn-sm text-primary" aria-label={`Run ${workflow.name}`} title="Run">
                      <Play className="h-4 w-4" />
                    </Link>
                  )}
                  {workflow.permissions.logs && (
                    <Link href={workflowHref("history", workflow.slug, workflow.owner_id)} className="btn btn-ghost btn-sm" aria-label={`History of ${workflow.name}`} title="History">
                      <History className="h-4 w-4" />
                    </Link>
                  )}
                  {workflow.permissions.structure && (
                    <Link href={workflowHref("editor", workflow.slug, workflow.owner_id)} className="btn btn-ghost btn-sm" aria-label={`Edit ${workflow.name}`} title="Edit">
                      <Pencil className="h-4 w-4" />
                    </Link>
                  )}
                  <Link href={workflowHref("viewer", workflow.slug, workflow.owner_id)} className="btn btn-ghost btn-sm" aria-label={`View ${workflow.name}`} title="View">
                    <Eye className="h-4 w-4" />
                  </Link>
                  {workflow.permissions.copy && (
                    <button type="button" className="btn btn-ghost btn-sm" disabled={busy} aria-label={`Copy ${workflow.name} to your workflows`} title="Copy to your workflows" onClick={() => onCopy(workflow)}>
                      <Copy className="h-4 w-4" />
                    </button>
                  )}
                  {workflow.permissions.view && (
                    <button type="button" className="btn btn-ghost btn-sm" disabled={busy} aria-label={`Download ${workflow.name}`} title="Download" onClick={() => onDownload(workflow)}>
                      <Download className="h-4 w-4" />
                    </button>
                  )}
                  <button type="button" className="btn btn-ghost btn-sm text-error" disabled={busy} aria-label={`Stop having access to ${workflow.name}`} title="Leave" onClick={() => onLeave(workflow)}>
                    <LogOut className="h-4 w-4" />
                  </button>
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
