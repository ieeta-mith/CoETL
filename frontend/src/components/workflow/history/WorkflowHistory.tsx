"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { ArrowLeft, Play, RefreshCw } from "lucide-react";
import { runsApi } from "@/api/runs";
import { workflowApi } from "@/api/workflows";
import { RunDetails } from "@/components/workflow/history/RunDetails";
import { RunsList } from "@/components/workflow/history/RunsList";
import { isActive } from "@/lib/runs";
import { workflowHref } from "@/lib/roles";
import type { Permissions } from "@/types/workflow";
import type { RunRecord, TaskRecord } from "@/types/runs";

const PAGE = 20;
// How often a run that is still going is looked at again.
const WATCH_MS = 5000;

const message = (err: unknown, fallback: string) => (err instanceof Error ? err.message : fallback);

// The runs of one workflow, and for the one picked, how it went and what each task returned.
export default function WorkflowHistory({ slug, owner }: { slug: string; owner?: string }) {
  const [name, setName] = useState("");
  const [permissions, setPermissions] = useState<Permissions | null>(null);
  const [runs, setRuns] = useState<RunRecord[]>([]);
  const [total, setTotal] = useState(0);
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<{ run: RunRecord; tasks: TaskRecord[] } | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState("");
  const [detailError, setDetailError] = useState("");

  const refresh = useCallback(async () => {
    try {
      const [workflow, page] = await Promise.all([workflowApi.get(slug, owner), runsApi.list(slug, PAGE, 0, owner)]);
      setName(workflow.name);
      setPermissions(workflow.permissions);
      setRuns(page.runs);
      setTotal(page.total);
      setSelected((current) => current ?? page.runs[0]?.dag_run_id ?? null);
      setError("");
    } catch (err) {
      setError(message(err, "Could not load the history."));
    } finally {
      setLoading(false);
    }
  }, [slug, owner]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- loading data once the page is open
    refresh();
  }, [refresh]);

  const loadDetail = useCallback(
    async (runId: string) => {
      try {
        setDetail(await runsApi.get(slug, runId, owner));
        setDetailError("");
      } catch (err) {
        setDetailError(message(err, "Could not load the run."));
      }
    },
    [slug, owner]
  );

  useEffect(() => {
    if (!selected) return;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- loading the run that was picked
    loadDetail(selected);
  }, [selected, loadDetail]);

  // A run that has not finished is looked at again until it has, with the list beside it.
  const watching = runs.some((run) => isActive(run.state)) || (detail !== null && isActive(detail.run.state));
  useEffect(() => {
    if (!watching) return;
    const timer = setInterval(() => {
      refresh();
      if (selected) loadDetail(selected);
    }, WATCH_MS);
    return () => clearInterval(timer);
  }, [watching, selected, refresh, loadDetail]);

  const more = async () => {
    setLoadingMore(true);
    try {
      const page = await runsApi.list(slug, PAGE, runs.length, owner);
      setRuns((current) => [...current, ...page.runs]);
      setTotal(page.total);
    } catch (err) {
      setError(message(err, "Could not load more runs."));
    } finally {
      setLoadingMore(false);
    }
  };

  if (!loading && permissions && !permissions.logs) {
    return (
      <div className="flex h-[calc(100vh-4rem)] flex-1 flex-col items-center justify-center gap-4 p-4">
        <div role="alert" className="alert alert-warning max-w-lg">
          <span>Your role on this workflow does not include its runs.</span>
        </div>
        <Link href="/dashboard" className="btn">
          Back to your workflows
        </Link>
      </div>
    );
  }

  if (loading) {
    return (
      <div className="flex h-[calc(100vh-4rem)] flex-1 items-center justify-center">
        <div className="loading loading-spinner loading-lg"></div>
      </div>
    );
  }

  return (
    <div className="mx-auto flex w-full max-w-6xl flex-1 flex-col gap-4 p-4">
      <div className="flex items-center justify-between gap-4">
        <div className="flex items-center gap-2">
          <Link href="/dashboard" className="btn btn-ghost btn-square" aria-label="Back to your workflows" title="Your workflows">
            <ArrowLeft className="h-5 w-5" />
          </Link>
          <h1 className="text-2xl font-bold">{name ? `History of ${name}` : "History"}</h1>
        </div>
        <div className="flex gap-2">
          <button type="button" className="btn btn-ghost" onClick={refresh}>
            <RefreshCw className="h-4 w-4" />
            Refresh
          </button>
          {name && permissions?.run && (
            <Link href={workflowHref("execute", slug, owner)} className="btn btn-primary">
              <Play className="h-4 w-4" />
              Run
            </Link>
          )}
        </div>
      </div>

      {error && (
        <div role="alert" className="alert alert-error">
          <span>{error}</span>
        </div>
      )}

      {!error && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-[22rem_1fr]">
          <RunsList runs={runs} total={total} selected={selected} loadingMore={loadingMore} onSelect={setSelected} onMore={more} />
          <div>
            {detailError && (
              <div role="alert" className="alert alert-error">
                <span>{detailError}</span>
              </div>
            )}
            {!detailError && detail && detail.run.dag_run_id === selected && <RunDetails slug={slug} owner={owner} canSeeResults={permissions?.results ?? false} run={detail.run} tasks={detail.tasks} />}
          </div>
        </div>
      )}
    </div>
  );
}
