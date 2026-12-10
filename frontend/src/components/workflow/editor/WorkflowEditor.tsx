"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowLeft, Settings } from "lucide-react";
import { WorkflowComponent } from "@/components/airflow-tasks/types";
import { Registry } from "@/components/airflow-tasks/Registry";
import { Sidebar } from "@/components/workflow/Sidebar";
import { WorkflowCanvas } from "@/components/workflow/WorkflowCanvas";
import { organizationApi } from "@/api/organizations";
import { toSubmission, workflowApi } from "@/api/workflows";
import { hydrateTasks } from "@/lib/hydrate";
import { ownerQuery, workflowHref } from "@/lib/roles";
import type { OrganizationSummary } from "@/types/organization";

// A workflow's name becomes part of the DAG's id, so it is held to what that can carry.
const NAME_PATTERN = /^[a-zA-Z0-9\s]*$/;

// A task id becomes a name in the generated DAG, so it has to be unique within the workflow and
// stay readable: the slug of the task's label plus the lowest number not already taken.
const nextTaskId = (content: string, taken: Set<string>) => {
  const base = content.trim().replace(/[\s-]+/g, "_").toLowerCase();
  let n = 1;
  while (taken.has(`${base}_${n}`)) n += 1;
  return `${base}_${n}`;
};

type Notice = { kind: "success" | "error"; message: string };

// Opened with a slug, the editor loads that workflow and saving replaces it; opened without one it
// starts empty and the first save creates it. Either way the name is fixed once the workflow exists,
// and so is whose it is: the person's own, or one of the organizations they may make workflows in.
export default function WorkflowEditor({ slug: initialSlug, owner: initialOwner }: { slug?: string; owner?: string }) {
  const [slug, setSlug] = useState(initialSlug);
  // Whose namespace the workflow is in when it is not the caller's own: it is set once an organization's
  // workflow has been created, so that saving it again finds it.
  const [owner, setOwner] = useState(initialOwner);
  // Where a new workflow belongs: "" for the caller's own, or an organization's id.
  const [organizationId, setOrganizationId] = useState("");
  // The organizations the caller may make workflows in, and the one an existing workflow belongs to.
  const [organizations, setOrganizations] = useState<OrganizationSummary[]>([]);
  const [belongsTo, setBelongsTo] = useState<string | null>(null);
  const [workflowItems, setWorkflowItems] = useState<WorkflowComponent[]>([]);
  const [workflowName, setWorkflowName] = useState("");
  const [nameError, setNameError] = useState("");
  const [loading, setLoading] = useState(!!initialSlug);
  const [loadError, setLoadError] = useState("");
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [unavailable, setUnavailable] = useState<string[]>([]);
  // Compiling again replaces the DAG, so a workflow that has a schedule has to be sent with it or
  // editing it would quietly stop it. The schedule itself is set where the workflow is run.
  const [canEdit, setCanEdit] = useState(true);
  const [when, setWhen] = useState<{ schedule: string | null; start_date: string | null }>({ schedule: null, start_date: null });

  const editing = slug !== undefined;

  useEffect(() => {
    if (initialSlug) return;
    let cancelled = false;
    organizationApi
      .list()
      // Belonging to an organization is optional: a person with none, or with none they may make workflows
      // in, simply makes personal ones.
      .then((found) => {
        if (!cancelled) setOrganizations(found.filter((organization) => organization.permissions.create_workflows));
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [initialSlug]);

  useEffect(() => {
    if (!initialSlug) return;
    let cancelled = false;
    workflowApi
      .get(initialSlug, initialOwner)
      .then((workflow) => {
        if (cancelled) return;
        const { items, unavailable: missing } = hydrateTasks(workflow.tasks);
        setBelongsTo(workflow.organization?.name ?? null);
        setWorkflowName(workflow.name);
        setWorkflowItems(items);
        setUnavailable(missing);
        setWhen({ schedule: workflow.schedule, start_date: workflow.start_date });
        setCanEdit(workflow.permissions.structure);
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
  }, [initialSlug, initialOwner]);

  const addComponent = (content: string) => {
    const taskDef = Registry[content];
    const newItem: WorkflowComponent = {
      id: nextTaskId(content, new Set(workflowItems.map((item) => item.id))),
      content,
      type: taskDef.type,
      subtype: taskDef.subtype,
      config: taskDef.defaultConfig.map((field) => ({ ...field })),
    };
    setWorkflowItems([...workflowItems, newItem]);
    setNotice(null);
  };

  const changeName = (value: string) => {
    if (NAME_PATTERN.test(value)) {
      setWorkflowName(value);
      setNameError("");
    } else {
      setNameError("A workflow name can only contain letters, numbers and spaces.");
    }
  };

  const save = async () => {
    if (!workflowName.trim()) {
      setNameError("A workflow name is required.");
      return;
    }

    setSaving(true);
    setNotice(null);
    try {
      const submission = toSubmission(workflowName.trim(), workflowItems, when);
      const saved = slug ? await workflowApi.update(slug, submission, owner) : await workflowApi.create(submission, organizationId || undefined);
      if (!slug) {
        // Now it exists: the address says so, and the next save replaces it instead of creating it.
        const namespace = organizationId || undefined;
        setSlug(saved.slug);
        setOwner(namespace);
        setBelongsTo(organizations.find((organization) => organization.id === organizationId)?.name ?? null);
        window.history.replaceState(null, "", `/workflow/editor/${saved.slug}${ownerQuery(namespace)}`);
      }
      setNotice({ kind: "success", message: `${saved.message}: ${saved.dag_id}` });
    } catch (err) {
      setNotice({ kind: "error", message: err instanceof Error ? err.message : "Failed to compile the workflow." });
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return (
      <div className="flex h-[calc(100vh-4rem)] flex-1 items-center justify-center">
        <div className="loading loading-spinner loading-lg"></div>
      </div>
    );
  }

  if (!canEdit) {
    return (
      <div className="flex h-[calc(100vh-4rem)] flex-1 flex-col items-center justify-center gap-4 p-4">
        <div role="alert" className="alert alert-warning max-w-lg">
          <span>You can open this workflow but not change its structure.</span>
        </div>
        <Link href={workflowHref("viewer", initialSlug ?? "", initialOwner)} className="btn">
          Open it
        </Link>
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
    <div className="flex h-[calc(100vh-4rem)] flex-1 gap-4 p-4">
      <Sidebar onAddComponent={addComponent} />
      <div className="flex flex-1 flex-col gap-4 overflow-hidden">
        <div className="flex items-start justify-between gap-4">
          <div className="flex items-start gap-2">
            <Link href="/dashboard" className="btn btn-ghost btn-square" aria-label="Back to your workflows" title="Your workflows">
              <ArrowLeft className="h-5 w-5" />
            </Link>
            <div className="flex flex-col gap-1">
              <label htmlFor="workflow-name" className="sr-only">
                Workflow name
              </label>
              <input
                id="workflow-name"
                type="text"
                placeholder="Nameless workflow"
                maxLength={100}
                // A workflow keeps the name it was made with: it is part of its DAG's id.
                readOnly={editing}
                className={`input input-bordered w-full max-w-md text-lg ${nameError ? "input-error" : ""}`}
                value={workflowName}
                onChange={(e) => changeName(e.target.value)}
              />
              {nameError && <span className="text-sm text-error">{nameError}</span>}
              {/* Whose it is is said when it is made and cannot be changed after: its files and connections are theirs. */}
              {editing ? (
                <span className="badge badge-soft self-start" data-testid="workflow-belongs-to">
                  {belongsTo ? `Organization: ${belongsTo}` : "Personal workflow"}
                </span>
              ) : (
                <div className="flex items-center gap-2">
                  <label htmlFor="workflow-belongs-to" className="text-sm text-base-content/70">
                    Belongs to
                  </label>
                  <select
                    id="workflow-belongs-to"
                    className="select select-bordered select-sm"
                    value={organizationId}
                    onChange={(e) => setOrganizationId(e.target.value)}
                    disabled={saving}
                  >
                    <option value="">Me (personal workflow)</option>
                    {organizations.map((organization) => (
                      <option key={organization.id} value={organization.id}>
                        {organization.name} (organization)
                      </option>
                    ))}
                  </select>
                </div>
              )}
            </div>
          </div>

          <button type="button" className="btn btn-primary" disabled={workflowItems.length === 0 || saving} onClick={save}>
            <Settings className="mr-2 h-4 w-4" />
            {saving ? "Compiling..." : "Compile"}
          </button>
        </div>

        {unavailable.length > 0 && (
          <div role="alert" className="alert alert-warning">
            <span>
              This workflow uses components that are no longer available ({[...new Set(unavailable)].join(", ")}). They are kept
              as they were saved, and compiling the workflow again will be refused until they are removed.
            </span>
          </div>
        )}

        {notice && (
          <div role={notice.kind === "error" ? "alert" : "status"} className={`alert ${notice.kind === "error" ? "alert-error" : "alert-success"}`}>
            <span>{notice.message}</span>
          </div>
        )}

        <section className="flex-1 overflow-y-auto">
          <WorkflowCanvas workflowItems={workflowItems} setWorkflowItems={setWorkflowItems} />
        </section>
      </div>
    </div>
  );
}
