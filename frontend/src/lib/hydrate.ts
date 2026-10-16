import { Registry } from "@/components/airflow-tasks/Registry";
import type { WorkflowComponent } from "@/components/airflow-tasks/types";
import type { StoredTask } from "@/types/workflow";

// A stored task holds what was submitted. The editor also shows each field's placeholder, which
// lives in the registry, so a task read back is put together from the two: the stored values, with
// the registry's wording. A task whose component the registry no longer offers is kept as stored,
// and named, rather than dropped without a word.
export function hydrateTasks(tasks: StoredTask[]): { items: WorkflowComponent[]; unavailable: string[] } {
  const unavailable: string[] = [];

  const items = tasks.map((task): WorkflowComponent => {
    const definition = Registry[task.content];
    if (!definition) unavailable.push(task.content);

    const defaults = new Map((definition?.defaultConfig ?? []).map((field) => [field.name, field]));
    return {
      id: task.id,
      content: task.content,
      type: task.type,
      subtype: task.subtype || undefined,
      dependencies: task.dependencies,
      config: task.config.map((field) => {
        const known = defaults.get(field.name);
        return {
          ...(known ?? { name: field.name, type: "string" as const }),
          name: field.name,
          value: field.value === null || field.value === undefined ? "" : String(field.value),
          type: (field.type as WorkflowComponent["config"][number]["type"]) ?? known?.type ?? "string",
          ...(field.options ? { options: field.options } : {}),
        };
      }),
    };
  });

  return { items, unavailable };
}
