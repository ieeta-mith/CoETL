import { Registry } from "@/components/airflow-tasks/Registry";

const NO_SUBTYPE = "_no_subtype";

// Task names grouped by type, then by subtype, in the order the registry lists them.
const groupTasksByType = () => {
  const grouped: Record<string, Record<string, string[]>> = {};

  for (const [taskName, task] of Object.entries(Registry)) {
    const type = task.type || "Unknown";
    const subtype = task.subtype ?? NO_SUBTYPE;

    grouped[type] ??= {};
    grouped[type][subtype] ??= [];
    grouped[type][subtype].push(taskName);
  }

  return Object.entries(grouped).map(([type, subtypes]) => ({
    name: type,
    subtypes: Object.entries(subtypes).map(([name, items]) => ({
      name: name === NO_SUBTYPE ? null : name,
      items,
    })),
  }));
};

interface TaskMenuProps {
  onAddComponent: (item: string) => void;
}

export function TaskMenu({ onAddComponent }: TaskMenuProps) {
  const categories = groupTasksByType();

  const taskButton = (item: string) => (
    <li key={item}>
      <button type="button" onClick={() => onAddComponent(item)}>
        {item}
      </button>
    </li>
  );

  return (
    <ul className="menu w-full rounded-box bg-base-200 text-base">
      {categories.map((category) => (
        <li key={category.name}>
          <details>
            <summary>{category.name}</summary>
            <ul>
              {category.subtypes.map((sub) =>
                sub.name ? (
                  <li key={sub.name}>
                    <details>
                      <summary>{sub.name}</summary>
                      <ul>{sub.items.map(taskButton)}</ul>
                    </details>
                  </li>
                ) : (
                  sub.items.map(taskButton)
                )
              )}
            </ul>
          </details>
        </li>
      ))}
    </ul>
  );
}
