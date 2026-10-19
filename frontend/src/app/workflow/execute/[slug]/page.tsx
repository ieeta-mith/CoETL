"use client";

import { use } from "react";
import WorkflowExecute from "@/components/workflow/execute/WorkflowExecute";
import { withAuth } from "@/contexts/AuthContext";

function WorkflowExecutePage({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = use(params);
  return (
    <main className="flex flex-1">
      <WorkflowExecute slug={slug} />
    </main>
  );
}

export default withAuth(WorkflowExecutePage);
