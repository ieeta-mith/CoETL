// The colour a kind of task is drawn in, wherever tasks are shown.
const COLORS: Record<string, string> = {
  Extraction: "#3b82f6",
  Transformation: "#10b981",
  Loading: "#f59e0b",
};

export const colorForType = (type: string): string => COLORS[type] ?? "#6b7280";
