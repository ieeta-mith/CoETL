"use client";

import WorkflowEditor from "@/components/workflow/editor/WorkflowEditor";
import { withAuth } from "@/contexts/AuthContext";

function WorkflowEditorPage() {
  return (
    <main className="flex flex-1">
      <WorkflowEditor />
    </main>
  );
}

export default withAuth(WorkflowEditorPage);
