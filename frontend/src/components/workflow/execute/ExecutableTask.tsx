"use client";

import { useRef, useState } from "react";
import { Paperclip } from "lucide-react";
import type { ConfigField, TaskConfig, WorkflowComponent } from "@/components/airflow-tasks/types";

// The most an input file can weigh; the API holds to the same figure.
const MAX_FILE_MIB = 25;
const FILE_TYPES = ".csv,.tsv,.txt,.json";

interface Props {
  task: WorkflowComponent;
  // The tasks above this one: the only ones whose output it can take.
  earlier: WorkflowComponent[];
  problems: Record<string, string>;
  disabled?: boolean;
  // The workflow is someone else's: the files and database connections it uses stay theirs to add or change.
  ownerOnly?: boolean;
  // The caller may not set up the database connections it uses, whoever's the workflow is; `connectionsNote`
  // says who may, for an organization's, where it is not the workflow's owner.
  connectionsLocked?: boolean;
  connectionsNote?: string;
  onChange: (config: TaskConfig) => void;
  // Stores a file and answers with the name it is stored under.
  onUpload: (file: File) => Promise<string>;
}

const isTrue = (value: string) => value.trim().toLowerCase() === "true";
const showSeparator = (value: string) => (value === "\t" ? "Tab" : value === "," ? "Comma ( , )" : value === ";" ? "Semicolon ( ; )" : value);

// The fields of one task, to be filled in before it runs.
// A connection's details are what sends the owner's data somewhere; its name is only a reference to one.
const CONNECTION_DETAILS = new Set(["conn type", "host", "schema", "login", "password", "port"]);

const OWNER_NOTE = "Only the owner can change this.";

export function ExecutableTask({ task, earlier, problems, disabled, ownerOnly, connectionsLocked, connectionsNote, onChange, onUpload }: Props) {
  const set = (name: string, value: string) =>
    onChange(task.config.map((field) => (field.name === name ? { ...field, value } : field)));

  return (
    <div className="grid min-w-0 grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
      {task.config.map((field) => {
        const fileLocked = ownerOnly && field.type === "file";
        const connectionLocked = connectionsLocked && task.content === "Create connection" && CONNECTION_DETAILS.has(field.name);
        return (
          <Field
            key={field.name}
            id={`${task.id}-${field.name}`}
            field={field}
            earlier={earlier}
            problem={problems[field.name]}
            disabled={disabled || fileLocked || connectionLocked}
            lockedNote={fileLocked ? OWNER_NOTE : connectionLocked ? connectionsNote ?? OWNER_NOTE : undefined}
            onChange={(value) => set(field.name, value)}
            onUpload={onUpload}
          />
        );
      })}
    </div>
  );
}

interface FieldProps {
  id: string;
  field: ConfigField;
  earlier: WorkflowComponent[];
  problem?: string;
  disabled?: boolean;
  lockedNote?: string;
  onChange: (value: string) => void;
  onUpload: (file: File) => Promise<string>;
}

function Field({ id, field, earlier, problem, disabled, lockedNote, onChange, onUpload }: FieldProps) {
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState("");
  const picker = useRef<HTMLInputElement>(null);

  const describedBy = `${id}-note`;
  const error = uploadError || problem;
  const common = { id, disabled, "aria-describedby": describedBy, "aria-invalid": Boolean(error) };
  const border = error ? "input-error select-error" : "";

  const upload = async (file: File) => {
    setUploadError("");
    if (file.size > MAX_FILE_MIB * 1024 * 1024) {
      setUploadError(`A file can be at most ${MAX_FILE_MIB} MiB.`);
      return;
    }
    setUploading(true);
    try {
      onChange(await onUpload(file));
    } catch (err) {
      // The file is not stored, so the field keeps whatever it held: nothing pretends it was sent.
      setUploadError(err instanceof Error ? err.message : "The file could not be uploaded.");
    } finally {
      setUploading(false);
    }
  };

  let control: React.ReactNode;
  switch (field.type) {
    case "file":
      control = (
        <div className="flex items-center gap-2">
          <input
            ref={picker}
            type="file"
            accept={FILE_TYPES}
            className="hidden"
            tabIndex={-1}
            aria-label={`${field.name} file`}
            onChange={(e) => {
              const file = e.target.files?.[0];
              e.target.value = "";
              if (file) void upload(file);
            }}
          />
          <button type="button" id={id} aria-describedby={describedBy} className="btn btn-sm" disabled={disabled || uploading} onClick={() => picker.current?.click()}>
            {uploading ? <span className="loading loading-spinner loading-xs" /> : <Paperclip className="h-4 w-4" />}
            {uploading ? "Uploading..." : field.value ? "Replace" : "Choose a file"}
          </button>
          <span className="min-w-0 truncate text-sm" title={field.value}>
            {field.value || "No file chosen"}
          </span>
        </div>
      );
      break;
    case "boolean":
      control = (
        <input
          {...common}
          type="checkbox"
          className="toggle toggle-primary"
          checked={isTrue(field.value)}
          onChange={(e) => onChange(e.target.checked ? "True" : "False")}
        />
      );
      break;
    case "select":
      control = (
        <select {...common} className={`select select-bordered w-full ${border}`} value={field.value} onChange={(e) => onChange(e.target.value)}>
          {!(field.options ?? []).includes(field.value) && <option value={field.value}>{field.value || "Choose..."}</option>}
          {(field.options ?? []).map((option) => (
            <option key={option} value={option}>
              {showSeparator(option)}
            </option>
          ))}
        </select>
      );
      break;
    case "task_reference": {
      const wanted = field.value.startsWith("$ref:") ? field.value : "";
      control = (
        <select {...common} className={`select select-bordered w-full ${border}`} value={wanted} onChange={(e) => onChange(e.target.value)}>
          <option value="">{earlier.length === 0 ? "No earlier task to take it from" : "Choose a task..."}</option>
          {earlier.map((task) => (
            <option key={task.id} value={`$ref:${task.id}`}>
              {task.content} ({task.id})
            </option>
          ))}
        </select>
      );
      break;
    }
    case "password":
      control = (
        <input {...common} type="password" autoComplete="new-password" className={`input input-bordered w-full ${border}`} value={field.value} onChange={(e) => onChange(e.target.value)} />
      );
      break;
    default:
      control = <input {...common} type="text" className={`input input-bordered w-full ${border}`} value={field.value} onChange={(e) => onChange(e.target.value)} />;
  }

  return (
    <div className="flex min-w-0 flex-col gap-1">
      <label htmlFor={id} className="text-sm font-semibold uppercase tracking-wide text-base-content/60">
        {field.name}
        {field.required && <span className="ml-1 text-error">*</span>}
      </label>
      {control}
      <span id={describedBy} className={`text-xs ${error ? "text-error" : "text-base-content/60"}`}>
        {error || lockedNote || field.placeholder || "\u00a0"}
      </span>
    </div>
  );
}
