import { TaskMenu } from "@/components/workflow/TaskMenu";

export function Sidebar({ onAddComponent }: { onAddComponent: (content: string) => void }) {
  return (
    <aside className="w-64 shrink-0 overflow-y-auto">
      <TaskMenu onAddComponent={onAddComponent} />
    </aside>
  );
}
