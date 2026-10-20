"use client";

import Link from "next/link";
import { Copy, Download, Eye, History, Pencil, Play, Share2, Trash2, Undo2 } from "lucide-react";
import { roleLabel, workflowHref } from "@/lib/roles";
import type { OrganizationWorkflow } from "@/types/workflow";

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
  workflows: OrganizationWorkflow[];
  busy: boolean;
  onCopy: (workflow: OrganizationWorkflow) => void;
  onDownload: (workflow: OrganizationWorkflow) => void;
  onShare: (workflow: OrganizationWorkflow) => void;
  // Delete it, which is the organization's owner's and admins'.
  onDelete: (workflow: OrganizationWorkflow) => void;
  // Its creator asks for that, and takes the request back; an owner or admin turns it down the same way.
  onRequestDeletion: (workflow: OrganizationWorkflow) => void;
  onWithdrawDeletion: (workflow: OrganizationWorkflow) => void;
}

// The workflows that belong to organizations the caller is in, with only the actions their standing allows.
export function OrganizationTable({ workflows, busy, onCopy, onDownload, onShare, onDelete, onRequestDeletion, onWithdrawDeletion }: Props) {
  return (
    <div className="overflow-x-auto rounded-box border border-base-300">
      <table className="table">
        <thead>
          <tr>
            <th>Name</th>
            <th>Organization</th>
            <th>Your role</th>
            <th>Status</th>
            <th>Last run</th>
            <th className="text-right">Actions</th>
          </tr>
        </thead>
        <tbody>
          {workflows.map((workflow) => {
            const permissions = workflow.permissions;
            const href = (kind: "editor" | "execute" | "viewer" | "history") => workflowHref(kind, workflow.slug, workflow.owner_id);
            return (
              <tr key={`${workflow.owner_id}~${workflow.slug}`} className="hover">
                <td className="font-medium">
                  <Link href={href("viewer")} className="link link-hover">
                    {workflow.name}
                  </Link>
                  {workflow.deletion_requested_at && (
                    <span className="badge badge-warning badge-soft ml-2" title={`Asked for on ${formatDate(workflow.deletion_requested_at)}`}>
                      Deletion requested
                    </span>
                  )}
                </td>
                <td className="max-w-48 truncate" title={workflow.organization.name}>
                  {workflow.organization.name}
                </td>
                <td>
                  <span className="badge badge-soft">{roleLabel(workflow.role)}</span>
                </td>
                <td>{permissions.logs && workflow.status ? <span className={`badge ${STATUS_CLASS[workflow.status] ?? "badge-ghost"}`}>{workflow.status}</span> : hidden}</td>
                <td>{permissions.logs ? formatDate(workflow.last_run) : hidden}</td>
                <td>
                  <div className="flex justify-end gap-1">
                    {permissions.run && (
                      <Link href={href("execute")} className="btn btn-ghost btn-sm text-primary" aria-label={`Run ${workflow.name}`} title="Run">
                        <Play className="h-4 w-4" />
                      </Link>
                    )}
                    {permissions.logs && (
                      <Link href={href("history")} className="btn btn-ghost btn-sm" aria-label={`History of ${workflow.name}`} title="History">
                        <History className="h-4 w-4" />
                      </Link>
                    )}
                    {permissions.structure && (
                      <Link href={href("editor")} className="btn btn-ghost btn-sm" aria-label={`Edit ${workflow.name}`} title="Edit">
                        <Pencil className="h-4 w-4" />
                      </Link>
                    )}
                    {permissions.view && (
                      <Link href={href("viewer")} className="btn btn-ghost btn-sm" aria-label={`View ${workflow.name}`} title="View">
                        <Eye className="h-4 w-4" />
                      </Link>
                    )}
                    {permissions.share && (
                      <button type="button" className="btn btn-ghost btn-sm" disabled={busy} aria-label={`Share ${workflow.name}`} title="Roles" onClick={() => onShare(workflow)}>
                        <Share2 className="h-4 w-4" />
                      </button>
                    )}
                    {permissions.copy && (
                      <button type="button" className="btn btn-ghost btn-sm" disabled={busy} aria-label={`Copy ${workflow.name} to your workflows`} title="Copy to your workflows" onClick={() => onCopy(workflow)}>
                        <Copy className="h-4 w-4" />
                      </button>
                    )}
                    {permissions.view && (
                      <button type="button" className="btn btn-ghost btn-sm" disabled={busy} aria-label={`Download ${workflow.name}`} title="Download" onClick={() => onDownload(workflow)}>
                        <Download className="h-4 w-4" />
                      </button>
                    )}
                    {/* The creator asks; the organization's owner and admins decide. */}
                    {permissions.request_deletion && !workflow.deletion_requested_at && (
                      <button type="button" className="btn btn-ghost btn-sm text-error" disabled={busy} aria-label={`Ask for ${workflow.name} to be deleted`} title="Ask for it to be deleted" onClick={() => onRequestDeletion(workflow)}>
                        <Trash2 className="h-4 w-4" />
                      </button>
                    )}
                    {workflow.deletion_requested_at && (permissions.request_deletion || permissions.delete) && (
                      <button type="button" className="btn btn-ghost btn-sm" disabled={busy} aria-label={permissions.delete ? `Keep ${workflow.name}` : `Take back the request to delete ${workflow.name}`} title={permissions.delete ? "Keep it: turn the request down" : "Take the request back"} onClick={() => onWithdrawDeletion(workflow)}>
                        <Undo2 className="h-4 w-4" />
                      </button>
                    )}
                    {permissions.delete && (
                      <button type="button" className="btn btn-ghost btn-sm text-error" disabled={busy} aria-label={`Delete ${workflow.name}`} title="Delete" onClick={() => onDelete(workflow)}>
                        <Trash2 className="h-4 w-4" />
                      </button>
                    )}
                  </div>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
