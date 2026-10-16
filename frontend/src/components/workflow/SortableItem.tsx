import { useSortable } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { X, GripVertical } from "lucide-react";
import { WorkflowComponent } from "@/components/airflow-tasks/types";

type Props = {
  item: WorkflowComponent;
  onRemove: (id: string) => void;
  isOverlay?: boolean;
  readOnly?: boolean;
};

export const SortableItem: React.FC<Props> = ({
  item,
  onRemove,
  isOverlay = false,
  readOnly = false,
}) => {
  const { attributes, listeners, setNodeRef, transform, transition } =
    useSortable({ id: item.id, disabled: readOnly });
  const style = {
    transform: CSS.Transform.toString(transform),
    transition,
    borderLeft: `4px solid ${getColorForType(item.type)}`,
    opacity: isOverlay ? 0.8 : 1,
    cursor: isOverlay ? "grabbing" : "default",
    zIndex: isOverlay ? 999 : "auto",
  };

  return (
    <div ref={setNodeRef} style={style} className="card mb-2 bg-base-100 shadow-md">
      <div className="card-body p-4">
        <div className="mb-2 flex items-start justify-between">
          <div className="text-lg font-semibold">{item.content}</div>
          {!isOverlay && !readOnly && (
            <div className="flex gap-2">
              <button
                type="button"
                aria-label={`Reorder ${item.content}`}
                className="btn btn-xs btn-soft btn-secondary cursor-grab"
                {...listeners}
                {...attributes}
              >
                <GripVertical className="h-4 w-4" />
              </button>
              <button
                type="button"
                aria-label={`Remove ${item.content}`}
                className="btn btn-xs btn-error btn-soft"
                onClick={() => onRemove(item.id)}
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          )}
        </div>
        <div className="grid min-w-0 grid-cols-1 gap-4 rounded-lg bg-base-100 p-4 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4">
          {item.config.map((field) => (
            <div
              key={field.name}
              className="flex flex-col rounded border border-base-300 bg-base-100 p-3 shadow-sm"
            >
              <span className="mb-1 text-sm font-semibold uppercase tracking-wide text-base-content/60">
                {field.name}
              </span>
              <span className="whitespace-pre-line break-normal text-sm">
                {field.placeholder || `Enter ${field.name.toLowerCase()}`}
              </span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};

function getColorForType(type: string): string {
  const colors: Record<string, string> = {
    Extraction: "#3b82f6",
    Transformation: "#10b981",
    Loading: "#f59e0b",
  };
  return colors[type] || "#6b7280";
}
