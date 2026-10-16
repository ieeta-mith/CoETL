"use client";

import { use } from "react";
import WorkflowEditor from "@/components/workflow/editor/WorkflowEditor";
import { withAuth } from "@/contexts/AuthContext";

function WorkflowEditorPage({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = use(params);
  return (
    <main className="flex flex-1">
      <WorkflowEditor slug={slug} />
    </main>
  );
}

export default withAuth(WorkflowEditorPage);
