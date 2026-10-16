"use client";

import {
  DndContext,
  closestCenter,
  PointerSensor,
  KeyboardSensor,
  useSensor,
  useSensors,
  DragOverlay,
  DragStartEvent,
  DragEndEvent,
} from "@dnd-kit/core";
import {
  arrayMove,
  SortableContext,
  sortableKeyboardCoordinates,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable";
import { restrictToVerticalAxis } from "@dnd-kit/modifiers";
import { useState } from "react";

import { SortableItem } from "@/components/workflow/SortableItem";
import { WorkflowComponent } from "@/components/airflow-tasks/types";

export function WorkflowCanvas({
  workflowItems,
  setWorkflowItems,
  readOnly = false,
}: {
  workflowItems: WorkflowComponent[];
  setWorkflowItems: (items: WorkflowComponent[]) => void;
  readOnly?: boolean;
}) {
  const [activeItem, setActiveItem] = useState<WorkflowComponent | null>(null);

  const sensors = useSensors(
    useSensor(PointerSensor),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates })
  );

  const handleDragStart = (event: DragStartEvent) => {
    if (readOnly) return;
    const item = workflowItems.find((i) => i.id === event.active.id);
    if (item) setActiveItem(item);
  };

  const handleDragEnd = (event: DragEndEvent) => {
    if (readOnly) return;
    const { active, over } = event;
    // Dropped outside the list: nothing to reorder.
    if (over && active.id !== over.id) {
      const oldIndex = workflowItems.findIndex((i) => i.id === active.id);
      const newIndex = workflowItems.findIndex((i) => i.id === over.id);
      setWorkflowItems(arrayMove(workflowItems, oldIndex, newIndex));
    }
    setActiveItem(null);
  };

  return (
    <DndContext
      sensors={sensors}
      collisionDetection={closestCenter}
      onDragStart={handleDragStart}
      onDragEnd={handleDragEnd}
      onDragCancel={() => setActiveItem(null)}
      modifiers={[restrictToVerticalAxis]}
    >
      <SortableContext
        items={workflowItems.map((item) => item.id)}
        strategy={verticalListSortingStrategy}
      >
        <div className="flex h-full flex-1 flex-col space-y-4 bg-base-100">
          {workflowItems.length === 0 ? (
            <div className="flex h-full items-center justify-center rounded-lg border-2 border-dashed border-base-300 text-base-content/60">
              {readOnly ? "This workflow has no tasks." : "Select a task from the sidebar to begin."}
            </div>
          ) : (
            workflowItems.map((item) => (
              <SortableItem
                key={item.id}
                item={item}
                readOnly={readOnly}
                onRemove={(id) =>
                  setWorkflowItems(workflowItems.filter((i) => i.id !== id))
                }
              />
            ))
          )}
        </div>
      </SortableContext>

      <DragOverlay>
        {activeItem && (
          <SortableItem item={activeItem} isOverlay onRemove={() => {}} />
        )}
      </DragOverlay>
    </DndContext>
  );
}
