import React from "react";
import { TaskConfig } from "@/components/airflow-tasks/types";

interface BaseTaskProps {
  config: TaskConfig;
  onUpdate: (newConfig: TaskConfig) => void;
}

export const BaseTask: React.FC<BaseTaskProps> = ({ config }) => {
  return (
    <div className="grid min-w-0 grid-cols-1 gap-4 rounded-lg bg-base-100 p-4 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4">
      {config.map((field) => (
        <div
          key={field.name}
          className="flex flex-col rounded border border-base-300 bg-base-100 p-3 shadow-sm"
        >
          <span className="mb-1 text-sm font-semibold uppercase tracking-wide text-base-content/60">
            {field.name}
          </span>
          <span className="whitespace-pre-line break-normal text-sm">
            {field.type === "file"
              ? `📎 ${field.value || "No file uploaded"}`
              : field.value || "-"}
          </span>
        </div>
      ))}
    </div>
  );
};
