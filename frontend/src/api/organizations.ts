import { apiClient } from "@/services/api";
import type { GrantableOrgRole, Member, OrganizationDetail, OrganizationSummary } from "@/types/organization";

const path = (id: string) => `/api/organizations/${encodeURIComponent(id)}`;

export const organizationApi = {
  list: () => apiClient.get<OrganizationSummary[]>("/api/organizations"),
  get: (id: string) => apiClient.get<OrganizationDetail>(path(id)),
  create: (name: string, description: string | null) =>
    apiClient.post<OrganizationSummary>("/api/organizations", { name, description }),

  // Only what is sent is changed; a description sent as null is cleared.
  update: (id: string, values: { name?: string; description?: string | null }) =>
    apiClient.put<OrganizationDetail>(path(id), values),
  remove: (id: string) => apiClient.delete<{ status: string }>(path(id)),

  // People belong by email address and a role. The address is not looked up.
  add: (id: string, email: string, role: GrantableOrgRole) => apiClient.post<Member>(`${path(id)}/members`, { email, role }),
  changeRole: (id: string, entry: number, role: GrantableOrgRole) => apiClient.put<Member>(`${path(id)}/members/${entry}`, { role }),
  // Someone who manages people takes anyone they manage out; anyone gives up their own place.
  removeMember: (id: string, entry: number) => apiClient.delete<{ status: string }>(`${path(id)}/members/${entry}`),

  // Ownership changes hands when the member it is offered to takes it.
  offer: (id: string, entry: number) => apiClient.post<OrganizationDetail>(`${path(id)}/transfer`, { entry }),
  withdraw: (id: string) => apiClient.delete<OrganizationDetail>(`${path(id)}/transfer`),
  accept: (id: string) => apiClient.post<OrganizationDetail>(`${path(id)}/transfer/accept`),
};
