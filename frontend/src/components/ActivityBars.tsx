import { For } from "solid-js";
import { href } from "../router";
import { fixed } from "../lib/format";

/** `path`: the page of the partner, written like the router paths (`/substrates/3`). */
export type BarRow = { path: string; label: string; best: number | null; runs: number };

/** The best result of every partner (a substrate on the page of a synthetase, a synthetase on that of a substrate): the best of its runs, strongest first, with how many runs it has. */
export function bestRows<T extends { relative_to_wt: number | null }>(results: T[], partner: (result: T) => { id: number; label: string }, path: string): BarRow[] {
  const rows = new Map<number, BarRow>();
  for (const r of results) {
    const p = partner(r);
    const row = rows.get(p.id) ?? { path: `${path}/${p.id}`, label: p.label, best: null, runs: 0 };
    row.runs += 1;
    if (r.relative_to_wt !== null && (row.best === null || r.relative_to_wt > row.best)) row.best = r.relative_to_wt;
    rows.set(p.id, row);
  }
  return [...rows.values()].sort((a, b) => (b.best ?? -1) - (a.best ?? -1));
}

/** Bars of the best activity per partner, on one scale (the strongest one = the full width). */
export function ActivityBars(props: { rows: BarRow[] }) {
  const top = () => Math.max(...props.rows.map((r) => r.best ?? 0), 0.0001);
  return (
    <div class="bars">
      <For each={props.rows}>
        {(r) => (
          <>
            <a href={href(r.path)} class="bar-label" title={r.label}>{r.label}</a>
            <div class="bar-track"><div class="bar-fill" style={{ width: `${Math.max(0, ((r.best ?? 0) / top()) * 100)}%` }} /></div>
            <span class="bar-value" title={`${r.runs} run${r.runs === 1 ? "" : "s"}`}>{fixed(r.best, 3)}</span>
          </>
        )}
      </For>
    </div>
  );
}
