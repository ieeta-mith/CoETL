"use client";

import { useEffect, useRef, useState } from "react";
import { ChevronDown } from "lucide-react";
import { buildCron, CRON_FIELDS, type CronField, type CronKey, type CronSelections } from "@/lib/cron";

interface Props {
  selections: CronSelections;
  onChange: (selections: CronSelections) => void;
}

// Picks the minutes, hours, days and months a workflow repeats on. A field with nothing picked
// means every value of it.
export default function CronBuilder({ selections, onChange }: Props) {
  const expression = buildCron(selections);

  return (
    <div className="flex flex-col gap-2">
      {CRON_FIELDS.map((field) => (
        <MultiSelect
          key={field.key}
          field={field}
          selected={selections[field.key]}
          onChange={(values) => onChange({ ...selections, [field.key as CronKey]: values })}
        />
      ))}
      <p className="text-sm">
        <span className="text-base-content/60">Schedule: </span>
        <code>{expression}</code>
      </p>
      <a
        href={`https://crontab.guru/#${expression.replace(/ /g, "_")}`}
        target="_blank"
        rel="noreferrer"
        className="link link-accent self-end text-sm"
      >
        ↗ Preview on crontab.guru
      </a>
    </div>
  );
}

function MultiSelect({ field, selected, onChange }: { field: CronField; selected: number[]; onChange: (values: number[]) => void }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const close = (event: MouseEvent) => {
      if (box.current && !box.current.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, []);

  const names = field.options.filter((o) => selected.includes(o.value)).map((o) => o.label);
  const summary = names.length === 0 ? `Every ${field.label.toLowerCase()}` : names.length <= 3 ? names.join(", ") : `${names.slice(0, 2).join(", ")} +${names.length - 2}`;

  const toggle = (value: number) =>
    onChange(selected.includes(value) ? selected.filter((v) => v !== value) : [...selected, value]);

  return (
    <div className="relative" ref={box}>
      <span className="mb-1 block text-sm">{field.label}</span>
      <button
        type="button"
        className="input input-bordered flex w-full items-center justify-between text-left"
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        onKeyDown={(e) => e.key === "Escape" && setOpen(false)}
      >
        <span className={names.length === 0 ? "text-base-content/60" : ""}>{summary}</span>
        <ChevronDown className={`h-4 w-4 transition-transform ${open ? "rotate-180" : ""}`} />
      </button>

      {open && (
        <div role="listbox" aria-multiselectable className="absolute z-50 mt-1 max-h-60 w-full overflow-y-auto rounded-box border border-base-300 bg-base-100 p-2 shadow-lg">
          <label className="flex cursor-pointer items-center gap-2 rounded p-2 hover:bg-base-200">
            <input type="checkbox" className="checkbox checkbox-sm" checked={selected.length === 0} onChange={() => onChange([])} />
            <span>Every {field.label.toLowerCase()}</span>
          </label>
          {field.options.map((option) => (
            <label key={option.value} className="flex cursor-pointer items-center gap-2 rounded p-2 hover:bg-base-200">
              <input type="checkbox" className="checkbox checkbox-sm" checked={selected.includes(option.value)} onChange={() => toggle(option.value)} />
              <span>{option.label}</span>
            </label>
          ))}
        </div>
      )}
    </div>
  );
}
