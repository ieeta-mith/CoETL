export type OrgRole = "owner" | "admin" | "manager" | "member" | "viewer";
export type GrantableOrgRole = Exclude<OrgRole, "owner">;

// What the caller may do in an organization, as the API says, so a page offers only what will work.
export interface OrgPermissions {
  delete: boolean;
  transfer: boolean;
  settings: boolean;
  assign_admin: boolean;
  manage_admins: boolean;
  manage_managers: boolean;
  manage_members: boolean;
  manage_viewers: boolean;
  workflow_permissions: boolean;
  analytics: boolean;
  create_workflows: boolean;
  edit_workflows: boolean;
  execute_workflows: boolean;
  view_workflows: boolean;
  download_results: boolean;
}

// Whether the organization is being handed over. `to` is shown to those who can see who is in it, and
// to the person it is offered to; `to_me` says the caller is that person.
export interface Transfer {
  pending: boolean;
  to: string | null;
  to_me: boolean;
}

export interface OrganizationSummary {
  id: string;
  name: string;
  description: string | null;
  owner_email: string;
  created_at: string;
  role: OrgRole;
  permissions: OrgPermissions;
  // The roles the caller may give.
  can_grant: GrantableOrgRole[];
  // Only those who manage people can count them.
  member_count: number | null;
  // The caller's own place in it; the owner has none.
  entry_id: number | null;
  transfer: Transfer;
}

export interface Member {
  // Null for the owner, who is not a place that can be changed.
  id: number | null;
  email: string;
  role: OrgRole;
  invited_by_email: string | null;
  created_at: string;
}

export interface OrganizationDetail extends OrganizationSummary {
  // Everyone, for those who manage people; null for everyone else.
  members: Member[] | null;
}
