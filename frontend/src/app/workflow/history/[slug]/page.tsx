"use client";

import { use } from "react";
import WorkflowHistory from "@/components/workflow/history/WorkflowHistory";
import { withAuth } from "@/contexts/AuthContext";

function WorkflowHistoryPage({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = use(params);
  return (
    <main className="flex flex-1">
      <WorkflowHistory slug={slug} />
    </main>
  );
}

export default withAuth(WorkflowHistoryPage);
