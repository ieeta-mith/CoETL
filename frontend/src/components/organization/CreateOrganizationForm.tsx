"use client";

import { useState } from "react";
import { organizationApi } from "@/api/organizations";
import type { OrganizationSummary } from "@/types/organization";

interface Props {
  onCreated: (organization: OrganizationSummary) => void;
}

// Whoever makes an organization owns it.
export function CreateOrganizationForm({ onCreated }: Props) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!name.trim()) {
      setError("Give the organization a name.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const created = await organizationApi.create(name.trim(), description.trim() || null);
      setName("");
      setDescription("");
      onCreated(created);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create the organization.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit} className="flex flex-col gap-3" noValidate>
      <div className="flex flex-col gap-1">
        <label htmlFor="organization-name" className="text-sm">
          Name
        </label>
        <input id="organization-name" className="input input-bordered w-full" maxLength={100} value={name} onChange={(e) => setName(e.target.value)} disabled={busy} />
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor="organization-description" className="text-sm">
          Description <span className="text-base-content/60">(optional)</span>
        </label>
        <textarea id="organization-description" className="textarea textarea-bordered w-full" maxLength={500} rows={2} value={description} onChange={(e) => setDescription(e.target.value)} disabled={busy} />
      </div>
      {error && (
        <p role="alert" className="text-sm text-error">
          {error}
        </p>
      )}
      <div>
        <button type="submit" className="btn btn-primary" disabled={busy}>
          {busy ? "Creating..." : "Create organization"}
        </button>
      </div>
    </form>
  );
}
