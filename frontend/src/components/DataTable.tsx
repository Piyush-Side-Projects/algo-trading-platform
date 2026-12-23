// Dense, sortable table on TanStack Table v9 with a sticky header. Wider than its box, it scrolls sideways instead of
// being cut off; `scroll={false}` when the parent already scrolls (the rail, whose header sticks to it).
import { ArrowDown, ArrowUp } from "lucide-react";
import {
  createColumnHelper, createSortedRowModel, rowSortingFeature, sortFn_alphanumeric, sortFn_basic, tableFeatures, useTable,
  type ColumnDef, type RowData, type SortingState,
} from "@tanstack/react-table";
import { cn } from "@/lib/utils";

export const tableFeaturesDesk = tableFeatures({
  rowSortingFeature,
  sortedRowModel: createSortedRowModel(),
  sortFns: { alphanumeric: sortFn_alphanumeric, basic: sortFn_basic },
});
type F = typeof tableFeaturesDesk;

export const columnHelper = <T extends RowData>() => createColumnHelper<F, T>();

// Per-column layout hints read by the table.
export interface ColMeta { align?: "left" | "right"; numeric?: boolean; width?: number; truncate?: boolean; wrap?: boolean } // wrap: long text shows in full on more lines

interface Props<T extends RowData> {
  data: T[];
  columns: ColumnDef<F, T, any>[]; // eslint-disable-line @typescript-eslint/no-explicit-any
  initialSort?: SortingState;
  rowKey: (row: T) => string;
  selectedKey?: string | null;
  onRowClick?: (row: T) => void;
  empty?: React.ReactNode;
  className?: string;
  scroll?: boolean;
  dense?: boolean; // tighter cell padding for the 260px rail
}

export default function DataTable<T extends RowData>({ data, columns, initialSort = [], rowKey, selectedKey, onRowClick, empty, className, dense, scroll = true }: Props<T>) {
  const table = useTable({
    features: tableFeaturesDesk, columns, data,
    initialState: { sorting: initialSort },
    getRowId: (row: T) => rowKey(row),
  });
  const rows = table.getRowModel().rows;

  const body = (
    <table className={cn("w-full border-collapse text-[12px]", className)}>
      <thead className="sticky top-0 z-10 bg-panel">
        {table.getHeaderGroups().map((g) => (
          <tr key={g.id}>
            {g.headers.map((h) => {
              const meta = (h.column.columnDef.meta ?? {}) as ColMeta;
              const sorted = h.column.getIsSorted();
              const canSort = h.column.getCanSort();
              return (
                <th key={h.id} style={meta.width ? { width: meta.width } : undefined}
                  aria-sort={sorted === "asc" ? "ascending" : sorted === "desc" ? "descending" : undefined}
                  className={cn("label h-7 border-b border-hairline font-medium", dense ? "px-1.5" : "px-2", " whitespace-nowrap", meta.align === "right" || meta.numeric ? "text-right" : "text-left")}>
                  {h.isPlaceholder ? null : canSort ? (
                    <button type="button" onClick={h.column.getToggleSortingHandler()}
                      className={cn("inline-flex items-center gap-1 uppercase tracking-[0.06em] transition-colors hover:text-fg-2", sorted && "text-fg-2")}>
                      <table.FlexRender header={h} />
                      {sorted === "asc" ? <ArrowUp size={11} strokeWidth={1.5} /> : sorted === "desc" ? <ArrowDown size={11} strokeWidth={1.5} /> : null}
                    </button>
                  ) : <table.FlexRender header={h} />}
                </th>
              );
            })}
          </tr>
        ))}
      </thead>
      <tbody>
        {rows.length === 0 && (
          <tr><td colSpan={columns.length} className="px-2 py-6 text-center text-fg-3">{empty ?? "Nothing to show."}</td></tr>
        )}
        {rows.map((r) => {
          const key = r.id;
          return (
            <tr key={key} onClick={onRowClick ? () => onRowClick(r.original) : undefined}
              aria-selected={selectedKey === key || undefined}
              className={cn("border-b border-hairline transition-colors", onRowClick && "cursor-pointer hover:bg-elevated",
                selectedKey === key && "bg-cta-tint hover:bg-cta-tint")}>
              {r.getAllCells().map((c) => {
                const meta = (c.column.columnDef.meta ?? {}) as ColMeta;
                return (
                  <td key={c.id} className={cn("h-8", meta.wrap ? "py-1.5 leading-snug break-words" : "whitespace-nowrap", dense ? "px-1.5" : "px-2", meta.truncate && "max-w-0 overflow-hidden", (meta.align === "right" || meta.numeric) && "text-right", meta.numeric && "num")}>
                    <table.FlexRender cell={c} />
                  </td>
                );
              })}
            </tr>
          );
        })}
      </tbody>
    </table>
  );
  return scroll ? <div className="overflow-x-auto">{body}</div> : body;
}
