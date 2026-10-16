"use client";

import { useState } from "react";
import { Settings } from "lucide-react";
import { WorkflowComponent } from "@/components/airflow-tasks/types";
import { Registry } from "@/components/airflow-tasks/Registry";
import { Sidebar } from "@/components/workflow/Sidebar";
import { WorkflowCanvas } from "@/components/workflow/WorkflowCanvas";
import { toSubmission, workflowApi } from "@/api/workflows";

// A workflow's name becomes part of the DAG's id, so it is held to what that can carry.
const NAME_PATTERN = /^[a-zA-Z0-9\s]*$/;

// A task id becomes a name in the generated DAG, so it has to be unique within the workflow and
// stay readable: the slug of the task's label plus the lowest number not already taken.
const nextTaskId = (content: string, taken: Set<string>) => {
  const base = content.trim().replace(/[\s-]+/g, "_").toLowerCase();
  let n = 1;
  while (taken.has(`${base}_${n}`)) n += 1;
  return `${base}_${n}`;
};

export default function WorkflowEditor() {
  const [workflowItems, setWorkflowItems] = useState<WorkflowComponent[]>([]);
  const [workflowName, setWorkflowName] = useState("");
  const [nameError, setNameError] = useState("");
  const [compiling, setCompiling] = useState(false);
  const [result, setResult] = useState<{ kind: "success" | "error"; message: string } | null>(null);

  const addComponent = (content: string) => {
    const taskDef = Registry[content];
    const newItem: WorkflowComponent = {
      id: nextTaskId(content, new Set(workflowItems.map((item) => item.id))),
      content,
      type: taskDef.type,
      subtype: taskDef.subtype,
      config: taskDef.defaultConfig.map((field) => ({ ...field })),
    };
    setWorkflowItems([...workflowItems, newItem]);
    setResult(null);
  };

  const changeName = (value: string) => {
    if (NAME_PATTERN.test(value)) {
      setWorkflowName(value);
      setNameError("");
    } else {
      setNameError("A workflow name can only contain letters, numbers and spaces.");
    }
  };

  const compile = async () => {
    if (!workflowName.trim()) {
      setNameError("A workflow name is required.");
      return;
    }

    setCompiling(true);
    setResult(null);
    try {
      const response = await workflowApi.submitWorkflow(
        toSubmission(workflowName.trim(), workflowItems)
      );
      setResult({ kind: "success", message: `${response.message}: ${response.dag_id}` });
    } catch (err) {
      setResult({
        kind: "error",
        message: err instanceof Error ? err.message : "Failed to compile the workflow.",
      });
    } finally {
      setCompiling(false);
    }
  };

  return (
    <div className="flex h-[calc(100vh-4rem)] flex-1 gap-4 p-4">
      <Sidebar onAddComponent={addComponent} />
      <div className="flex flex-1 flex-col gap-4 overflow-hidden">
        <div className="flex items-start justify-between gap-4">
          <div className="flex flex-col gap-1">
            <label htmlFor="workflow-name" className="sr-only">
              Workflow name
            </label>
            <input
              id="workflow-name"
              type="text"
              placeholder="Nameless workflow"
              maxLength={100}
              className={`input input-bordered w-full max-w-md text-lg ${nameError ? "input-error" : ""}`}
              value={workflowName}
              onChange={(e) => changeName(e.target.value)}
            />
            {nameError && <span className="text-sm text-error">{nameError}</span>}
          </div>

          <button
            type="button"
            className="btn btn-primary"
            disabled={workflowItems.length === 0 || compiling}
            onClick={compile}
          >
            <Settings className="mr-2 h-4 w-4" />
            {compiling ? "Compiling..." : "Compile"}
          </button>
        </div>

        {result && (
          <div
            role={result.kind === "error" ? "alert" : "status"}
            className={`alert ${result.kind === "error" ? "alert-error" : "alert-success"}`}
          >
            <span>{result.message}</span>
          </div>
        )}

        <section className="flex-1 overflow-y-auto">
          <WorkflowCanvas workflowItems={workflowItems} setWorkflowItems={setWorkflowItems} />
        </section>
      </div>
    </div>
  );
}
