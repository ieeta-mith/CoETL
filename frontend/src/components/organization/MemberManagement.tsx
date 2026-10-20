"use client";

import { useState } from "react";
import { LogOut, Trash2 } from "lucide-react";
import { organizationApi } from "@/api/organizations";
import { ORG_ROLES, orgRoleLabel } from "@/lib/orgRoles";
import type { GrantableOrgRole, Member, OrganizationDetail } from "@/types/organization";

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

interface Props {
  organization: OrganizationDetail;
  busy: boolean;
  // Runs a change and shows the organization again afterwards; says why if it fails.
  act: (work: () => Promise<void>, failure: string) => void;
  // Asks before someone is taken out, or leaves.
  onRemove: (member: Member, own: boolean) => void;
  onError: (text: string) => void;
}

// Who is in the organization and as what. People are added by email address: it is not checked against
// the accounts that exist, so whoever signs in with that address belongs, now or later.
export function MemberManagement({ organization, busy, act, onRemove, onError }: Props) {
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<GrantableOrgRole>(organization.can_grant.at(-1) ?? "viewer");
  const grantable = ORG_ROLES.filter((r) => organization.can_grant.includes(r.role));

  const add = (event: React.FormEvent) => {
    event.preventDefault();
    const address = email.trim();
    if (!EMAIL.test(address)) {
      onError("Enter an email address.");
      return;
    }
    act(async () => {
      await organizationApi.add(organization.id, address, role);
      setEmail("");
    }, "Could not add that address.");
  };

  return (
    <div className="flex flex-col gap-4">
      {grantable.length > 0 && (
        <div>
          <form className="flex flex-wrap items-end gap-2" onSubmit={add} noValidate>
            <div className="flex min-w-48 flex-1 flex-col gap-1">
              <label htmlFor="member-email" className="text-sm">
                Email address
              </label>
              <input id="member-email" type="email" className="input input-bordered w-full" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="name@example.com" disabled={busy} />
            </div>
            <div className="flex flex-col gap-1">
              <label htmlFor="member-role" className="text-sm">
                Role
              </label>
              <select id="member-role" className="select select-bordered" value={role} onChange={(e) => setRole(e.target.value as GrantableOrgRole)} disabled={busy}>
                {grantable.map((r) => (
                  <option key={r.role} value={r.role}>
                    {r.label}
                  </option>
                ))}
              </select>
            </div>
            <button type="submit" className="btn btn-primary" disabled={busy}>
              Add
            </button>
          </form>
          <p className="mt-1 text-xs text-base-content/60">{grantable.find((r) => r.role === role)?.summary}</p>
        </div>
      )}

      <div className="overflow-x-auto rounded-box border border-base-300">
        <table className="table">
          <thead>
            <tr>
              <th>Person</th>
              <th>Role</th>
              <th>Added by</th>
              <th className="text-right">Actions</th>
            </tr>
          </thead>
          <tbody>
            {(organization.members ?? []).map((member) => {
              const own = member.id !== null && member.id === organization.entry_id;
              const manageable = member.id !== null && organization.can_grant.includes(member.role as GrantableOrgRole);
              return (
                <tr key={member.id ?? "owner"} className="hover">
                  <td className="max-w-64 truncate" title={member.email}>
                    {member.email}
                    {own && <span className="badge badge-ghost ml-2">You</span>}
                  </td>
                  <td>
                    {manageable ? (
                      <select
                        className="select select-sm select-bordered"
                        aria-label={`Role of ${member.email}`}
                        value={member.role}
                        disabled={busy}
                        onChange={(e) => act(async () => void (await organizationApi.changeRole(organization.id, member.id as number, e.target.value as GrantableOrgRole)), "Could not change the role.")}
                      >
                        {grantable.map((r) => (
                          <option key={r.role} value={r.role}>
                            {r.label}
                          </option>
                        ))}
                      </select>
                    ) : (
                      <span className="badge badge-soft">{orgRoleLabel(member.role)}</span>
                    )}
                  </td>
                  <td className="max-w-48 truncate" title={member.invited_by_email ?? undefined}>
                    {member.invited_by_email ?? "—"}
                  </td>
                  <td>
                    <div className="flex justify-end gap-1">
                      {own ? (
                        <button type="button" className="btn btn-ghost btn-sm text-error" disabled={busy} aria-label="Leave the organization" title="Leave" onClick={() => onRemove(member, true)}>
                          <LogOut className="h-4 w-4" />
                        </button>
                      ) : (
                        manageable && (
                          <button type="button" className="btn btn-ghost btn-sm text-error" disabled={busy} aria-label={`Remove ${member.email}`} title="Remove" onClick={() => onRemove(member, false)}>
                            <Trash2 className="h-4 w-4" />
                          </button>
                        )
                      )}
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
