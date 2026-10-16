"use client";

import { WorkflowDashboard } from "@/components/dashboard/WorkflowDashboard";
import { withAuth } from "@/contexts/AuthContext";

function DashboardPage() {
  return (
    <main className="mx-auto w-full max-w-6xl flex-1 p-6">
      <h1 className="mb-4 text-3xl font-bold">Your workflows</h1>
      <WorkflowDashboard />
    </main>
  );
}

export default withAuth(DashboardPage);
