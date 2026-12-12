import {
  ColumnDef,
  RowData,
  createSortedRowModel,
  flexRender,
  rowSortingFeature,
  sortFns,
  tableFeatures,
  useTable,
} from "@tanstack/react-table";
import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import { ReactNode } from "react";
import { cn } from "../../lib/utils.ts";

export const dataTableFeatures = tableFeatures({
  rowSortingFeature,
  sortedRowModel: createSortedRowModel(),
  sortFns,
});

export type DataTableFeatures = typeof dataTableFeatures;
export type DataTableColumnDef<TData extends RowData> = ColumnDef<DataTableFeatures, TData>;

interface DataTableProps<TData extends RowData> {
  data: TData[];
  columns: DataTableColumnDef<TData>[];
  loading?: boolean;
  emptyState: ReactNode;
  onRowClick?: (row: TData) => void;
  isRowSelected?: (row: TData) => boolean;
  getRowId?: (row: TData, index: number) => string;
}

export function DataTable<TData extends RowData>({
  data,
  columns,
  loading = false,
  emptyState,
  onRowClick,
  isRowSelected,
  getRowId,
}: DataTableProps<TData>) {
  const table = useTable(
    {
      features: dataTableFeatures,
      columns,
      data,
      getRowId,
      initialState: {
        sorting: [],
      },
    },
    (state) => state
  );

  const rows = table.getRowModel().rows;

  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-left text-[13px]">
        <thead>
          {table.getHeaderGroups().map((headerGroup) => (
            <tr key={headerGroup.id} className="border-b border-zinc-200/80 bg-zinc-50/70">
              {headerGroup.headers.map((header) => {
                const canSort = header.column.getCanSort();
                const sorted = header.column.getIsSorted();
                return (
                  <th
                    key={header.id}
                    scope="col"
                    className="h-9 px-3.5 text-[11px] font-medium uppercase tracking-wider text-zinc-500 select-none"
                  >
                    {header.isPlaceholder ? null : canSort ? (
                      <button
                        type="button"
                        onClick={header.column.getToggleSortingHandler()}
                        className="inline-flex items-center gap-1 hover:text-zinc-900 cursor-pointer"
                      >
                        <span>
                          {flexRender(header.column.columnDef.header, header.getContext())}
                        </span>
                        {sorted === "asc" ? (
                          <ArrowUp className="h-3 w-3 text-zinc-800" strokeWidth={1.75} />
                        ) : sorted === "desc" ? (
                          <ArrowDown className="h-3 w-3 text-zinc-800" strokeWidth={1.75} />
                        ) : (
                          <ArrowUpDown className="h-3 w-3 text-zinc-400" strokeWidth={1.5} />
                        )}
                      </button>
                    ) : (
                      flexRender(header.column.columnDef.header, header.getContext())
                    )}
                  </th>
                );
              })}
            </tr>
          ))}
        </thead>
        <tbody className="divide-y divide-zinc-200/70">
          {loading && data.length === 0 ? (
            Array.from({ length: 4 }).map((_, idx) => (
              <tr key={`skeleton-${idx}`}>
                <td colSpan={columns.length} className="px-3.5 py-3">
                  <div className="h-4 w-full animate-pulse rounded bg-zinc-100" />
                </td>
              </tr>
            ))
          ) : rows.length === 0 ? (
            <tr>
              <td colSpan={columns.length} className="px-3.5 py-8 text-center text-zinc-500">
                {emptyState}
              </td>
            </tr>
          ) : (
            rows.map((row) => {
              const original = row.original;
              const selected = isRowSelected ? isRowSelected(original) : false;
              return (
                <tr
                  key={row.id}
                  onClick={onRowClick ? () => onRowClick(original) : undefined}
                  className={cn(
                    "transition-colors",
                    onRowClick && "cursor-pointer hover:bg-zinc-50/90",
                    selected && "bg-zinc-100/80"
                  )}
                >
                  {row.getAllCells().map((cell) => (
                    <td key={cell.id} className="px-3.5 py-2.5 align-middle text-zinc-800">
                      {flexRender(cell.column.columnDef.cell, cell.getContext())}
                    </td>
                  ))}
                </tr>
              );
            })
          )}
        </tbody>
      </table>
    </div>
  );
}
