"use client";

import Link from "next/link";
import { orgRoleLabel } from "@/lib/orgRoles";
import type { OrganizationSummary } from "@/types/organization";

// The organizations the caller is in, with their role in each.
export function OrganizationList({ organizations }: { organizations: OrganizationSummary[] }) {
  if (organizations.length === 0) {
    return <p className="text-base-content/70">You are not in any organization yet. Create one, or ask an owner to add your email address.</p>;
  }
  return (
    <div className="overflow-x-auto rounded-box border border-base-300">
      <table className="table">
        <thead>
          <tr>
            <th>Name</th>
            <th>Your role</th>
            <th>Owner</th>
            <th>People</th>
          </tr>
        </thead>
        <tbody>
          {organizations.map((organization) => (
            <tr key={organization.id} className="hover">
              <td className="font-medium">
                <Link href={`/organizations/${organization.id}`} className="link link-hover">
                  {organization.name}
                </Link>
                {organization.description && <p className="max-w-md truncate text-sm font-normal text-base-content/60">{organization.description}</p>}
              </td>
              <td>
                <span className="badge badge-soft">{orgRoleLabel(organization.role)}</span>
                {organization.transfer.to_me && <span className="badge badge-warning ml-2">Offered to you</span>}
              </td>
              <td className="max-w-48 truncate" title={organization.owner_email}>
                {organization.owner_email}
              </td>
              <td>{organization.member_count ?? "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
