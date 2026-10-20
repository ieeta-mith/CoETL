"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Trash2 } from "lucide-react";
import { sharingApi } from "@/api/workflows";
import { ROLES } from "@/lib/roles";
import type { Collaborator, GrantableRole } from "@/types/workflow";

const message = (err: unknown, fallback: string) => (err instanceof Error ? err.message : fallback);
const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

// What the dialog needs to know about the workflow it is for.
export interface ShareTarget {
  name: string;
  slug: string;
  // Whose namespace it is in, when it is not the caller's own: an organization's workflow is always in the
  // organization's, and the caller manages who has a role on it without being its owner.
  owner?: string;
  // The organization it belongs to, if it does: it is only shared with the people in it.
  organization?: string;
}

interface Props {
  // The workflow being shared, or null while the dialog is closed.
  workflow: ShareTarget | null;
  onClose: () => void;
}

// Who a workflow is shared with, and as what. Sharing is by email address: it is not checked against
// the accounts that exist, so whoever signs in with that address has the access, now or later. A
// workflow of an organization can only be shared with the people who belong to it.
export function ShareDialog({ workflow, onClose }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [people, setPeople] = useState<Collaborator[]>([]);
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<GrantableRole>("viewer");
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const slug = workflow?.slug;
  const owner = workflow?.owner;

  const load = useCallback(async () => {
    if (!slug) return;
    try {
      setPeople((await sharingApi.collaborators(slug, owner)).collaborators);
      setError("");
    } catch (err) {
      setError(message(err, "Could not load who this is shared with."));
    } finally {
      setLoading(false);
    }
  }, [slug, owner]);

  useEffect(() => {
    const element = dialog.current;
    if (!element) return;
    if (workflow && !element.open) {
       
      setLoading(true);
      setPeople([]);
      setEmail("");
      setRole("viewer");
      setError("");
      element.showModal();
      load();
    } else if (!workflow && element.open) {
      element.close();
    }
  }, [workflow, load]);

  const act = async (work: () => Promise<void>, failure: string) => {
    setBusy(true);
    setError("");
    try {
      await work();
      await load();
    } catch (err) {
      setError(message(err, failure));
    } finally {
      setBusy(false);
    }
  };

  const add = (event: React.FormEvent) => {
    event.preventDefault();
    const address = email.trim();
    if (!EMAIL.test(address)) {
      setError("Enter an email address.");
      return;
    }
    if (!slug) return;
    act(async () => {
      await sharingApi.add(slug, address, role, owner);
      setEmail("");
    }, "Could not share the workflow.");
  };

  return (
    <dialog ref={dialog} className="modal" onClose={onClose} aria-labelledby="share-title">
      <div className="modal-box max-w-xl">
        <h3 id="share-title" className="text-lg font-bold">
          Share {workflow?.name}
        </h3>
        <p className="mt-1 text-sm text-base-content/70">
          {workflow?.organization
            ? `Give a role on this workflow to someone in ${workflow.organization}, by email address. Their place in the organization decides how far it can go: a viewer of the organization can only be a viewer here.`
            : "Share by email address. Whoever signs in with that address gets the access, whether or not they already have an account."}
        </p>

        <form className="mt-4 flex flex-wrap items-end gap-2" onSubmit={add} noValidate>
          <div className="flex min-w-48 flex-1 flex-col gap-1">
            <label htmlFor="share-email" className="text-sm">
              Email address
            </label>
            <input id="share-email" type="email" className="input input-bordered w-full" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="name@example.com" disabled={busy} />
          </div>
          <div className="flex flex-col gap-1">
            <label htmlFor="share-role" className="text-sm">
              Role
            </label>
            <select id="share-role" className="select select-bordered" value={role} onChange={(e) => setRole(e.target.value as GrantableRole)} disabled={busy}>
              {ROLES.map((r) => (
                <option key={r.role} value={r.role}>
                  {r.label}
                </option>
              ))}
            </select>
          </div>
          <button type="submit" className="btn btn-primary" disabled={busy}>
            Share
          </button>
        </form>
        <p className="mt-1 text-xs text-base-content/60">{ROLES.find((r) => r.role === role)?.summary}</p>

        {error && (
          <p role="alert" className="mt-3 text-sm text-error">
            {error}
          </p>
        )}

        <div className="mt-4">
          <h4 className="mb-2 text-sm font-semibold uppercase tracking-wide text-base-content/60">Shared with</h4>
          {loading ? (
            <span className="loading loading-spinner loading-sm" />
          ) : people.length === 0 ? (
            <p className="text-sm text-base-content/60">No one yet.</p>
          ) : (
            <ul className="flex flex-col gap-2">
              {people.map((person) => (
                <li key={person.id} className="flex items-center justify-between gap-2 rounded border border-base-300 p-2">
                  <span className="min-w-0 truncate text-sm" title={person.email}>
                    {person.email}
                  </span>
                  <span className="flex items-center gap-1">
                    <select
                      className="select select-sm select-bordered"
                      aria-label={`Role of ${person.email}`}
                      value={person.role}
                      disabled={busy}
                      onChange={(e) => slug && act(async () => void (await sharingApi.changeRole(slug, person.id, e.target.value as GrantableRole, owner)), "Could not change the role.")}
                    >
                      {ROLES.map((r) => (
                        <option key={r.role} value={r.role}>
                          {r.label}
                        </option>
                      ))}
                    </select>
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm text-error"
                      aria-label={`Stop sharing with ${person.email}`}
                      title="Stop sharing"
                      disabled={busy}
                      onClick={() => slug && act(async () => void (await sharingApi.remove(slug, person.id, owner)), "Could not stop sharing.")}
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="modal-action">
          <button type="button" className="btn" onClick={onClose}>
            Done
          </button>
        </div>
      </div>
      <form method="dialog" className="modal-backdrop">
        <button aria-label="Close" onClick={onClose}>
          close
        </button>
      </form>
    </dialog>
  );
}
