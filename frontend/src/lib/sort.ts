import { createMemo, createSignal } from "solid-js";

export type SortValue = string | number | null | undefined;
export type SortDirection = "asc" | "desc";

function compare(a: SortValue, b: SortValue): number {
  const empty = (value: SortValue) => value === null || value === undefined || value === "";
  if (empty(a) && empty(b)) return 0;
  if (empty(a)) return -1;
  if (empty(b)) return 1;
  if (typeof a === "number" && typeof b === "number") return a - b;
  const af = Number(a), bf = Number(b);
  if (!Number.isNaN(af) && !Number.isNaN(bf)) return af - bf; // numeric text sorts as a number, like the old sortable tables
  return String(a).localeCompare(String(b), undefined, { numeric: true, sensitivity: "base" });
}

/** Click-to-sort state for a table: `keys` gives the sort value of every column of a row; the rows stay in their given order until a header is clicked. */
export function createSort<T>(rows: () => T[], keys: Record<string, (row: T) => SortValue>) {
  const [state, setState] = createSignal<{ key: string; direction: SortDirection } | null>(null);
  const sorted = createMemo(() => {
    const current = state();
    const list = rows();
    const key = current && keys[current.key];
    if (!current || !key) return list;
    const sign = current.direction === "desc" ? -1 : 1;
    return [...list].sort((a, b) => sign * compare(key(a), key(b)));
  });
  const toggle = (key: string) =>
    setState((current) => (current?.key === key && current.direction === "asc" ? { key, direction: "desc" } : { key, direction: "asc" }));
  const headerClass = (key: string) => {
    const current = state();
    return current?.key === key ? (current.direction === "desc" ? "sorted-desc" : "sorted-asc") : undefined;
  };
  return { sorted, toggle, headerClass };
}

export type Sort = ReturnType<typeof createSort>;
