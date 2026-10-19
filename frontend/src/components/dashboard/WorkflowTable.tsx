"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, Copy, Download, Eye, History, Pencil, Play, Share2, Trash2, Upload } from "lucide-react";
import type { WorkflowSummary } from "@/types/workflow";

type SortKey = "name" | "status" | "last_edit" | "last_run";

const PAGE_SIZE = 10;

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

interface Props {
  workflows: WorkflowSummary[];
  busy: boolean;
  onCopy: (workflow: WorkflowSummary) => void;
  onDownload: (workflow: WorkflowSummary) => void;
  onDelete: (workflow: WorkflowSummary) => void;
  onShare: (workflow: WorkflowSummary) => void;
  onUpload: (file: File) => void;
  // Told which workflows are on the page being shown, so their latest runs can be looked up.
  onPage?: (slugs: string[]) => void;
}

export function WorkflowTable({ workflows, busy, onCopy, onDownload, onDelete, onShare, onUpload, onPage }: Props) {
  const [filter, setFilter] = useState("");
  const [sortKey, setSortKey] = useState<SortKey>("last_edit");
  const [descending, setDescending] = useState(true);
  const [page, setPage] = useState(0);
  const fileInput = useRef<HTMLInputElement>(null);

  const rows = useMemo(() => {
    const needle = filter.trim().toLowerCase();
    const matching = workflows.filter(
      (w) => !needle || [w.name, w.status].some((text) => text.toLowerCase().includes(needle))
    );
    const direction = descending ? -1 : 1;
    // A workflow that has never run sorts as the oldest.
    const value = (w: WorkflowSummary) => (sortKey === "last_run" ? w.last_run ?? "" : w[sortKey]);
    return [...matching].sort((a, b) => (value(a) < value(b) ? -direction : value(a) > value(b) ? direction : 0));
  }, [workflows, filter, sortKey, descending]);

  const pages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
  const current = Math.min(page, pages - 1);
  const visible = rows.slice(current * PAGE_SIZE, (current + 1) * PAGE_SIZE);

  const shown = visible.map((w) => w.slug).join(",");
  useEffect(() => {
    if (shown) onPage?.(shown.split(","));
  }, [shown, onPage]);

  const sortBy = (key: SortKey) => {
    if (key === sortKey) setDescending(!descending);
    else {
      setSortKey(key);
      setDescending(key !== "name");
    }
  };

  const header = (key: SortKey, label: string) => (
    <th>
      <button type="button" className="inline-flex items-center gap-1 font-semibold" onClick={() => sortBy(key)}>
        {label}
        {sortKey === key && (descending ? <ArrowDown className="h-3 w-3" /> : <ArrowUp className="h-3 w-3" />)}
      </button>
    </th>
  );

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <label className="sr-only" htmlFor="workflow-filter">
          Filter workflows
        </label>
        <input
          id="workflow-filter"
          className="input input-bordered w-full max-w-sm"
          placeholder="Filter by name or status..."
          value={filter}
          onChange={(e) => {
            setFilter(e.target.value);
            setPage(0);
          }}
        />
        <div className="flex gap-2">
          <Link href="/workflow/editor" className="btn btn-soft btn-primary">
            Create workflow
          </Link>
          <input
            ref={fileInput}
            type="file"
            accept=".json,application/json"
            className="hidden"
            aria-label="Workflow file"
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) onUpload(file);
              e.target.value = "";
            }}
          />
          <button type="button" className="btn btn-soft btn-secondary" disabled={busy} onClick={() => fileInput.current?.click()}>
            <Upload className="mr-2 h-4 w-4" />
            Upload workflow
          </button>
        </div>
      </div>

      <div className="overflow-x-auto rounded-box border border-base-300">
        <table className="table">
          <thead>
            <tr>
              {header("name", "Name")}
              {header("status", "Status")}
              {header("last_edit", "Last edit")}
              {header("last_run", "Last run")}
              <th className="text-right">Actions</th>
            </tr>
          </thead>
          <tbody>
            {visible.length === 0 ? (
              <tr>
                <td colSpan={5} className="py-10 text-center text-base-content/60">
                  {workflows.length === 0 ? "You have no workflows yet." : "No workflow matches the filter."}
                </td>
              </tr>
            ) : (
              visible.map((workflow) => (
                <tr key={workflow.id} className="hover">
                  <td className="font-medium">
                    <Link href={`/workflow/editor/${workflow.slug}`} className="link link-hover">
                      {workflow.name}
                    </Link>
                  </td>
                  <td>
                    <span className={`badge ${STATUS_CLASS[workflow.status] ?? "badge-ghost"}`}>{workflow.status}</span>
                  </td>
                  <td>{formatDate(workflow.last_edit)}</td>
                  <td>{formatDate(workflow.last_run)}</td>
                  <td>
                    <div className="flex justify-end gap-1">
                      <Link href={`/workflow/execute/${workflow.slug}`} className="btn btn-ghost btn-sm text-primary" aria-label={`Run ${workflow.name}`} title="Run">
                        <Play className="h-4 w-4" />
                      </Link>
                      <Link href={`/workflow/history/${workflow.slug}`} className="btn btn-ghost btn-sm" aria-label={`History of ${workflow.name}`} title="History">
                        <History className="h-4 w-4" />
                      </Link>
                      <Link href={`/workflow/editor/${workflow.slug}`} className="btn btn-ghost btn-sm" aria-label={`Edit ${workflow.name}`} title="Edit">
                        <Pencil className="h-4 w-4" />
                      </Link>
                      <Link href={`/workflow/viewer/${workflow.slug}`} className="btn btn-ghost btn-sm" aria-label={`View ${workflow.name}`} title="View">
                        <Eye className="h-4 w-4" />
                      </Link>
                      <button type="button" className="btn btn-ghost btn-sm" disabled={busy} aria-label={`Share ${workflow.name}`} title="Share" onClick={() => onShare(workflow)}>
                        <Share2 className="h-4 w-4" />
                      </button>
                      <button type="button" className="btn btn-ghost btn-sm" disabled={busy} aria-label={`Duplicate ${workflow.name}`} title="Duplicate" onClick={() => onCopy(workflow)}>
                        <Copy className="h-4 w-4" />
                      </button>
                      <button type="button" className="btn btn-ghost btn-sm" disabled={busy} aria-label={`Download ${workflow.name}`} title="Download" onClick={() => onDownload(workflow)}>
                        <Download className="h-4 w-4" />
                      </button>
                      <button type="button" className="btn btn-ghost btn-sm text-error" disabled={busy} aria-label={`Delete ${workflow.name}`} title="Delete" onClick={() => onDelete(workflow)}>
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </div>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {pages > 1 && (
        <div className="flex items-center justify-end gap-2">
          <span className="text-sm text-base-content/70">
            Page {current + 1} of {pages}
          </span>
          <button type="button" className="btn btn-sm" disabled={current === 0} aria-label="Previous page" onClick={() => setPage(current - 1)}>
            <ChevronLeft className="h-4 w-4" />
          </button>
          <button type="button" className="btn btn-sm" disabled={current >= pages - 1} aria-label="Next page" onClick={() => setPage(current + 1)}>
            <ChevronRight className="h-4 w-4" />
          </button>
        </div>
      )}
    </div>
  );
}
