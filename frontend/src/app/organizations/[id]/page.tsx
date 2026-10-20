"use client";

import { use } from "react";
import OrganizationDetails from "@/components/organization/OrganizationDetails";
import { withAuth } from "@/contexts/AuthContext";

function OrganizationPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return (
    <main className="mx-auto w-full max-w-5xl flex-1 p-6">
      <OrganizationDetails id={id} />
    </main>
  );
}

export default withAuth(OrganizationPage);
