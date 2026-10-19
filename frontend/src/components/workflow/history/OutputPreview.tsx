import type { Preview } from "@/types/runs";

// A task's result as the server cut it down: a table shows its first rows and how many there were.
export function OutputPreview({ preview }: { preview: Preview }) {
  switch (preview.kind) {
    case "empty":
      return <p className="text-sm text-base-content/60">The task returned nothing.</p>;

    case "too_large":
      return <p className="text-sm text-base-content/60">The result is too large to show here.</p>;

    case "text":
      return (
        <div>
          <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-words rounded bg-base-200 p-2 text-xs">{preview.text}</pre>
          {preview.truncated && <p className="mt-1 text-xs text-base-content/60">Only the start is shown.</p>}
        </div>
      );

    case "table":
      return (
        <div>
          <div className="max-h-72 overflow-auto rounded border border-base-300">
            <table className="table table-xs table-pin-rows">
              <thead>
                <tr>
                  {preview.columns.map((column) => (
                    <th key={column}>{column}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {preview.rows.map((row, i) => (
                  <tr key={i}>
                    {row.map((cell, j) => (
                      <td key={j} className="max-w-64 truncate" title={cell === null ? undefined : String(cell)}>
                        {cell === null ? <span className="text-base-content/40">—</span> : String(cell)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-1 text-xs text-base-content/60">
            {preview.rows.length < preview.total_rows
              ? `Showing the first ${preview.rows.length} of ${preview.total_rows} rows.`
              : `${preview.total_rows} ${preview.total_rows === 1 ? "row" : "rows"}.`}
            {preview.hidden_columns > 0 && ` ${preview.hidden_columns} more columns are not shown.`}
          </p>
        </div>
      );

    case "mapping":
      return (
        <div className="flex flex-col gap-3">
          {Object.entries(preview.entries).map(([name, entry]) => (
            <section key={name}>
              <h5 className="mb-1 text-xs font-semibold uppercase tracking-wide text-base-content/60">{name}</h5>
              <OutputPreview preview={entry} />
            </section>
          ))}
          {preview.hidden_entries > 0 && <p className="text-xs text-base-content/60">{preview.hidden_entries} more entries are not shown.</p>}
        </div>
      );
  }
}
