import type { WorkflowComponent } from "@/components/airflow-tasks/types";

// Problems by task id, then by field name. Empty when the workflow can be run.
export type Problems = Record<string, Record<string, string>>;

// What the API will refuse is repeated here only so the person is told which field, before waiting.
export function validateTasks(items: WorkflowComponent[]): Problems {
  const problems: Problems = {};

  items.forEach((task, index) => {
    const earlier = new Set(items.slice(0, index).map((item) => item.id));

    for (const field of task.config) {
      const value = field.value ?? "";
      let message: string | undefined;

      if (field.required && value.trim() === "") {
        message = field.validation?.message ?? `${field.name} is required`;
      } else if (value !== "" && field.type === "task_reference") {
        if (!value.startsWith("$ref:") || !earlier.has(value.slice("$ref:".length))) {
          message = "Choose a task that comes before this one";
        }
      } else if (value !== "" && field.validation?.pattern && !new RegExp(field.validation.pattern).test(value)) {
        message = field.validation.message ?? `${field.name} is not in the right form`;
      } else if (value !== "" && field.type === "select" && field.options && !field.options.includes(value)) {
        message = "Choose one of the options";
      }

      if (message) (problems[task.id] ??= {})[field.name] = message;
    }
  });

  return problems;
}

export const hasProblems = (problems: Problems) => Object.keys(problems).length > 0;
