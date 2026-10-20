import type { GrantableOrgRole, OrgRole } from "@/types/organization";

// What each role is called and what it comes down to, in the words the member list uses.
export const ORG_ROLES: { role: GrantableOrgRole; label: string; summary: string }[] = [
  { role: "admin", label: "Admin", summary: "Can change the organization's settings, and add, change and remove admins, managers, members and viewers." },
  { role: "manager", label: "Manager", summary: "Can add, change and remove members and viewers." },
  { role: "member", label: "Member", summary: "Belongs to the organization. Cannot change who is in it." },
  { role: "viewer", label: "Viewer", summary: "Belongs to the organization, with the narrowest access. Cannot change who is in it." },
];

export const orgRoleLabel = (role: OrgRole): string => (role === "owner" ? "Owner" : ORG_ROLES.find((r) => r.role === role)?.label ?? role);
