"use client";

import { useState } from "react";
import { organizationApi } from "@/api/organizations";
import type { OrganizationDetail } from "@/types/organization";

interface Props {
  organization: OrganizationDetail;
  busy: boolean;
  act: (work: () => Promise<void>, failure: string) => void;
}

// Handing the organization to someone else. It is offered to a member and becomes theirs when they accept
// it, so no one is made an owner without knowing; the owner stays on as an admin.
export function OwnershipPanel({ organization, busy, act }: Props) {
  const people = (organization.members ?? []).filter((m) => m.id !== null);
  const [entry, setEntry] = useState("");

  if (organization.transfer.pending) {
    return (
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm">
          Offered to <strong>{organization.transfer.to ?? "a member"}</strong>. It becomes theirs when they accept, and you stay on as an admin.
        </p>
        <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={() => act(async () => void (await organizationApi.withdraw(organization.id)), "Could not take the offer back.")}>
          Withdraw the offer
        </button>
      </div>
    );
  }

  if (people.length === 0) {
    return <p className="text-sm text-base-content/60">Add someone to the organization first; ownership is offered to a member.</p>;
  }

  return (
    <form
      className="flex flex-wrap items-end gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (!entry) return;
        act(async () => {
          await organizationApi.offer(organization.id, Number(entry));
          setEntry("");
        }, "Could not offer the organization.");
      }}
    >
      <div className="flex min-w-48 flex-1 flex-col gap-1">
        <label htmlFor="transfer-to" className="text-sm">
          Offer ownership to
        </label>
        <select id="transfer-to" className="select select-bordered w-full" value={entry} onChange={(e) => setEntry(e.target.value)} disabled={busy}>
          <option value="">Choose a member</option>
          {people.map((m) => (
            <option key={m.id} value={m.id as number}>
              {m.email}
            </option>
          ))}
        </select>
      </div>
      <button type="submit" className="btn" disabled={busy || !entry}>
        Offer
      </button>
    </form>
  );
}
