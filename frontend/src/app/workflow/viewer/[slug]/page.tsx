"use client";

import { use } from "react";
import WorkflowViewer from "@/components/workflow/viewer/WorkflowViewer";
import { withAuth } from "@/contexts/AuthContext";

function WorkflowViewerPage({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = use(params);
  return (
    <main className="flex flex-1">
      <WorkflowViewer slug={slug} />
    </main>
  );
}

export default withAuth(WorkflowViewerPage);
