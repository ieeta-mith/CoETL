import type { GrantableRole, Role } from "@/types/workflow";

// What each role is called and what it comes down to, in the words the sharing dialog uses.
export const ROLES: { role: GrantableRole; label: string; summary: string }[] = [
  { role: "editor", label: "Editor", summary: "Can change its structure and its values, run it, see its runs and results, and copy it." },
  { role: "executor", label: "Executor", summary: "Can change its values, run and schedule it, and see its runs and results. Cannot change its structure." },
  { role: "analyst", label: "Analyst", summary: "Can open it and copy it. Cannot see its runs or results." },
  { role: "viewer", label: "Viewer", summary: "Can open it. Cannot see its runs or results." },
];

export const roleLabel = (role: Role): string => (role === "owner" ? "Owner" : ROLES.find((r) => r.role === role)?.label ?? role);

// The query that names a workflow's owner when it is not the caller's own. Empty for one's own.
export const ownerQuery = (owner?: string): string => (owner ? `?owner=${encodeURIComponent(owner)}` : "");

// The same, to follow others already in a query string.
export const ownerParam = (owner?: string): string => (owner ? `&owner=${encodeURIComponent(owner)}` : "");

// A page address for a workflow: its owner is named only when it is someone else's.
export const workflowHref = (kind: "editor" | "execute" | "viewer" | "history", slug: string, owner?: string): string =>
  `/workflow/${kind}/${slug}${ownerQuery(owner)}`;
