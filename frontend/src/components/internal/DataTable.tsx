import React from "react";
import { SkeletonBlock } from "./InternalStates";

export interface DataTableColumn<T> {
  readonly key: string;
  readonly header: React.ReactNode;
  readonly render: (row: T) => React.ReactNode;
  readonly align?: "left" | "center" | "right";
  readonly width?: string;
}

export interface DataTableProps<T> {
  readonly columns: ReadonlyArray<DataTableColumn<T>>;
  readonly rows: ReadonlyArray<T>;
  readonly getRowKey: (row: T, index: number) => string | number;
  readonly caption?: string;
  readonly ariaLabel?: string;
  readonly isLoading?: boolean;
  readonly loadingRowCount?: number;
  readonly emptyTitle?: string;
  readonly emptyDescription?: string;
  readonly onRowClick?: (row: T) => void;
}

/**
 * Reusable generic DataTable primitive for Internal Platform modules.
 * Strictly renders caller-supplied columns and rows; contains zero business logic or mock rows.
 */
export function DataTable<T>({
  columns,
  rows,
  getRowKey,
  caption,
  ariaLabel,
  isLoading = false,
  loadingRowCount = 5,
  emptyTitle = "Chưa có dữ liệu hiển thị",
  emptyDescription = "Không tìm thấy bản ghi phù hợp với điều kiện hiện tại.",
  onRowClick,
}: DataTableProps<T>): React.ReactElement {
  const alignClass = (align?: "left" | "center" | "right"): string => {
    if (align === "right") return "mip-ui-align-right";
    if (align === "center") return "mip-ui-align-center";
    return "";
  };

  return (
    <div className="mip-ui-table-card">
      <div className="mip-ui-table-scroll">
        <table className="mip-ui-table" aria-label={caption ? undefined : ariaLabel}>
          {caption && <caption>{caption}</caption>}
          <thead>
            <tr>
              {columns.map((column) => (
                <th
                  key={column.key}
                  scope="col"
                  className={alignClass(column.align)}
                  style={column.width ? { width: column.width } : undefined}
                >
                  {column.header}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {isLoading ? (
              Array.from({ length: loadingRowCount }).map((_, rowIndex) => (
                <tr key={`skeleton-${rowIndex}`} aria-busy="true">
                  {columns.map((column) => (
                    <td key={`${column.key}-${rowIndex}`}>
                      <SkeletonBlock height="16px" width="80%" />
                    </td>
                  ))}
                </tr>
              ))
            ) : rows.length === 0 ? (
              <tr>
                <td colSpan={Math.max(columns.length, 1)} className="mip-ui-table-empty">
                  <div className="stack-sm" role="status">
                    <strong style={{ color: "var(--mip-int-text)" }}>{emptyTitle}</strong>
                    <span>{emptyDescription}</span>
                  </div>
                </td>
              </tr>
            ) : (
              rows.map((row, index) => {
                const key = getRowKey(row, index);
                const clickable = Boolean(onRowClick);
                return (
                  <tr
                    key={key}
                    className={clickable ? "mip-ui-table-row-clickable" : undefined}
                    onClick={onRowClick ? () => onRowClick(row) : undefined}
                    tabIndex={clickable ? 0 : undefined}
                    onKeyDown={
                      onRowClick
                        ? (event) => {
                            if (event.key === "Enter" || event.key === " ") {
                              event.preventDefault();
                              onRowClick(row);
                            }
                          }
                        : undefined
                    }
                  >
                    {columns.map((column) => (
                      <td key={column.key} className={alignClass(column.align)}>
                        {column.render(row)}
                      </td>
                    ))}
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

