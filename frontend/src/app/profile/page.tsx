"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { organizationApi } from "@/api/organizations";
import { Notice, PasswordRules } from "@/components/auth/AuthCard";
import { useAuth, withAuth } from "@/contexts/AuthContext";
import { orgRoleLabel } from "@/lib/orgRoles";
import { apiClient } from "@/services/api";
import type { OrganizationSummary } from "@/types/organization";

function ProfilePage() {
  const { user, token, login } = useAuth();
  const [fullName, setFullName] = useState(user?.full_name ?? "");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ kind: "success" | "error"; text: string } | null>(null);
  const [organizations, setOrganizations] = useState<OrganizationSummary[] | null>(null);

  useEffect(() => {
    organizationApi
      .list()
      .then(setOrganizations)
      // The organizations are an addition to the page; the account settings still work without them.
      .catch(() => setOrganizations([]));
  }, []);

  if (!user) return null;

  const nameChanged = fullName.trim() !== (user.full_name ?? "");

  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    setNotice(null);
    if (password && password !== confirmPassword) {
      setNotice({ kind: "error", text: "The passwords do not match." });
      return;
    }
    const changes: { full_name?: string; password?: string } = {};
    if (nameChanged) changes.full_name = fullName.trim();
    if (password) changes.password = password;
    if (Object.keys(changes).length === 0) return;

    setBusy(true);
    try {
      await apiClient.put("/api/auth/update-profile", changes);
      if (changes.full_name && token) login(token, { ...user, full_name: changes.full_name });
      setPassword("");
      setConfirmPassword("");
      setNotice({ kind: "success", text: "Saved." });
    } catch (err) {
      setNotice({ kind: "error", text: err instanceof Error ? err.message : "Could not save your changes." });
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="mx-auto w-full max-w-3xl flex-1 p-6">
      <h1 className="mb-6 text-3xl font-bold">Your profile</h1>

      <section className="mb-10">
        <h2 className="mb-3 text-xl font-bold">Organizations</h2>
        {organizations === null ? (
          <span className="loading loading-spinner loading-sm" />
        ) : organizations.length === 0 ? (
          <p className="text-base-content/70">
            You are not in any organization. <Link href="/organizations" className="link link-primary">Create one</Link>.
          </p>
        ) : (
          <ul className="flex flex-col gap-2">
            {organizations.map((organization) => (
              <li key={organization.id} className="flex items-center justify-between gap-2 rounded border border-base-300 p-3">
                <Link href={`/organizations/${organization.id}`} className="link link-hover min-w-0 truncate font-medium">
                  {organization.name}
                </Link>
                <span className="badge badge-soft">{orgRoleLabel(organization.role)}</span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section>
        <h2 className="mb-3 text-xl font-bold">Account</h2>
        {notice && <Notice kind={notice.kind}>{notice.text}</Notice>}
        <form onSubmit={save} className="flex flex-col gap-4" noValidate>
          <div className="flex flex-col gap-1">
            <label htmlFor="profile-email" className="text-sm">
              Email
            </label>
            <input id="profile-email" className="input input-bordered w-full" value={user.email} readOnly disabled />
          </div>
          <div className="flex flex-col gap-1">
            <label htmlFor="profile-name" className="text-sm">
              Full name
            </label>
            <input id="profile-name" className="input input-bordered w-full" maxLength={100} autoComplete="name" value={fullName} onChange={(e) => setFullName(e.target.value)} disabled={busy} />
          </div>
          <div className="flex flex-col gap-1">
            <label htmlFor="profile-password" className="text-sm">
              New password <span className="text-base-content/60">(leave blank to keep it)</span>
            </label>
            <input id="profile-password" type="password" autoComplete="new-password" className="input input-bordered w-full" value={password} onChange={(e) => setPassword(e.target.value)} disabled={busy} />
            <PasswordRules />
          </div>
          <div className="flex flex-col gap-1">
            <label htmlFor="profile-confirm" className="text-sm">
              Confirm new password
            </label>
            <input id="profile-confirm" type="password" autoComplete="new-password" className="input input-bordered w-full" value={confirmPassword} onChange={(e) => setConfirmPassword(e.target.value)} disabled={busy} />
          </div>
          <div>
            <button type="submit" className="btn btn-primary" disabled={busy || (!nameChanged && !password)}>
              {busy ? "Saving..." : "Save"}
            </button>
          </div>
        </form>
      </section>
    </main>
  );
}

export default withAuth(ProfilePage);
