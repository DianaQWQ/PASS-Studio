import type { TableView } from "./workspace";

export function SampleQuality({ samples }: { samples: unknown }) {
  if (!Array.isArray(samples) || !samples.length) return null;
  const rows = samples as Record<string, string | number>[];
  const data: TableView = {
    path: "",
    sheets: [],
    sheet: "",
    header_row: 1,
    offset: 0,
    limit: rows.length,
    total: rows.length,
    read_rows: rows.length,
    scan_limit: rows.length,
    truncated: false,
    column_truncated: false,
    columns: ["样本", "分组", "正值", "零值", "缺失", "缺失率 (%)"],
    rows: rows.map((row) => [
      row.sample || row.column,
      row.group,
      row.positive,
      row.zeros,
      row.missing,
      row.missing_percent,
    ]),
  };
  return (
    <div className="full-sample-quality">
      <p className="table-scope">完整输入的样本质量</p>
      <DataTable data={data} label="完整样本质量" />
    </div>
  );
}

export default function DataTable({
  data,
  onSort,
  sortColumn = -1,
  direction = "asc",
  label = "数据预览",
}: {
  data: TableView;
  onSort?: (column: number) => void;
  sortColumn?: number;
  direction?: string;
  label?: string;
}) {
  return (
    <div
      className="data-grid-scroll"
      tabIndex={0}
      aria-label={label + "滚动区域"}
    >
      <table className="data-grid" aria-label={label}>
        <thead>
          <tr>
            <th className="row-number">#</th>
            {data.columns.map((name, index) => (
              <th
                key={index}
                aria-sort={
                  sortColumn === index
                    ? direction === "asc"
                      ? "ascending"
                      : "descending"
                    : "none"
                }
              >
                {onSort ? (
                  <button
                    onClick={() => onSort(index)}
                    aria-label={"按" + name + "排序"}
                  >
                    {name}
                    {sortColumn === index
                      ? direction === "asc"
                        ? " ↑"
                        : " ↓"
                      : ""}
                  </button>
                ) : (
                  name
                )}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {data.rows.map((row, index) => (
            <tr key={data.offset + index}>
              <td className="row-number">{data.offset + index + 1}</td>
              {data.columns.map((_, column) => (
                <td
                  key={column}
                  className={
                    typeof row[column] === "number" ? "numeric-cell" : ""
                  }
                  title={String(row[column] ?? "")}
                >
                  {row[column] === null || row[column] === undefined ? (
                    <span className="missing-cell">—</span>
                  ) : (
                    String(row[column])
                  )}
                </td>
              ))}
            </tr>
          ))}
          {!data.rows.length && (
            <tr>
              <td colSpan={data.columns.length + 1}>没有匹配的数据。</td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}
