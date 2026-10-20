"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { organizationApi } from "@/api/organizations";
import { CreateOrganizationForm } from "@/components/organization/CreateOrganizationForm";
import { OrganizationList } from "@/components/organization/OrganizationList";
import { withAuth } from "@/contexts/AuthContext";
import type { OrganizationSummary } from "@/types/organization";

function OrganizationsPage() {
  const router = useRouter();
  const [organizations, setOrganizations] = useState<OrganizationSummary[] | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      setOrganizations(await organizationApi.list());
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load your organizations.");
      setOrganizations((current) => current ?? []);
    }
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- loading data once the page is open
    load();
  }, [load]);

  return (
    <main className="mx-auto w-full max-w-5xl flex-1 p-6">
      <h1 className="mb-4 text-3xl font-bold">Organizations</h1>

      {error && (
        <div role="alert" className="alert alert-error mb-4">
          <span>{error}</span>
        </div>
      )}

      {organizations === null ? (
        <div className="flex h-40 items-center justify-center">
          <div className="loading loading-spinner loading-lg text-primary"></div>
        </div>
      ) : (
        <OrganizationList organizations={organizations} />
      )}

      <section className="mt-8 max-w-xl">
        <h2 className="mb-3 text-xl font-bold">Create an organization</h2>
        <CreateOrganizationForm onCreated={(created) => router.push(`/organizations/${created.id}`)} />
      </section>
    </main>
  );
}

export default withAuth(OrganizationsPage);
