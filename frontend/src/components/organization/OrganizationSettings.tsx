"use client";

import { useState } from "react";
import type { OrganizationDetail } from "@/types/organization";

interface Props {
  organization: OrganizationDetail;
  busy: boolean;
  onSave: (values: { name: string; description: string | null }) => void;
}

// The name and description. Everyone in the organization can read them; the owner and admins change them.
export function OrganizationSettings({ organization, busy, onSave }: Props) {
  const [name, setName] = useState(organization.name);
  const [description, setDescription] = useState(organization.description ?? "");
  const editable = organization.permissions.settings;
  const unchanged = name.trim() === organization.name && (description.trim() || null) === organization.description;

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    if (!name.trim()) return;
    onSave({ name: name.trim(), description: description.trim() || null });
  };

  return (
    <form onSubmit={submit} className="flex flex-col gap-3" noValidate>
      <div className="flex flex-col gap-1">
        <label htmlFor="settings-name" className="text-sm">
          Name
        </label>
        <input id="settings-name" className="input input-bordered w-full" maxLength={100} value={name} onChange={(e) => setName(e.target.value)} disabled={!editable || busy} />
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor="settings-description" className="text-sm">
          Description
        </label>
        <textarea id="settings-description" className="textarea textarea-bordered w-full" maxLength={500} rows={2} value={description} onChange={(e) => setDescription(e.target.value)} disabled={!editable || busy} />
      </div>
      {editable ? (
        <div>
          <button type="submit" className="btn btn-primary" disabled={busy || unchanged || !name.trim()}>
            Save
          </button>
        </div>
      ) : (
        <p className="text-sm text-base-content/60">Only the owner and admins can change these.</p>
      )}
    </form>
  );
}
