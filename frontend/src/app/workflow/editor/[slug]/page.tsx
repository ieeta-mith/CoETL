"use client";

import { use } from "react";
import WorkflowEditor from "@/components/workflow/editor/WorkflowEditor";
import { withAuth } from "@/contexts/AuthContext";

function WorkflowEditorPage({ params, searchParams }: { params: Promise<{ slug: string }>; searchParams: Promise<{ owner?: string | string[] }> }) {
  const { slug } = use(params);
  // Whose workflow it is, when it is someone else's that was shared with the caller.
  const { owner } = use(searchParams);
  return (
    <main className="flex flex-1">
      <WorkflowEditor slug={slug} owner={Array.isArray(owner) ? owner[0] : owner} />
    </main>
  );
}

export default withAuth(WorkflowEditorPage);
