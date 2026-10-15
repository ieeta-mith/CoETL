"use client";

import { useState } from "react";
import { WorkflowComponent } from "@/components/airflow-tasks/types";
import { Registry } from "@/components/airflow-tasks/Registry";
import { Sidebar } from "@/components/workflow/Sidebar";
import { WorkflowCanvas } from "@/components/workflow/WorkflowCanvas";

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
  };

  return (
    <div className="flex h-[calc(100vh-4rem)] flex-1 gap-4 p-4">
      <Sidebar onAddComponent={addComponent} />
      <section className="flex-1 overflow-y-auto">
        <WorkflowCanvas
          workflowItems={workflowItems}
          setWorkflowItems={setWorkflowItems}
        />
      </section>
    </div>
  );
}
