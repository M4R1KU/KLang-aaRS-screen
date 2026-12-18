import { createMemo, For, isPending, Show } from "solid-js";
import { useNavigate, useSearchParams } from "@solidjs/router";
import { href } from "../router";
import { getJson } from "../lib/api";
import { createSort } from "../lib/sort";
import { stable } from "../lib/stable";
import { fixed } from "../lib/format";
import type { RunList } from "../lib/types";
import { Page } from "../components/Page";
import { AnalysisState } from "../components/Bits";
import { PlateDot } from "../components/PlateColor";

const FILTERS = ["q", "plate", "kind", "media", "plate_reader", "analysis"] as const;

export default function Runs() {
  const [search, setSearch] = useSearchParams();
  const data = createMemo(() => getJson<RunList>("/api/ui/runs", Object.fromEntries(FILTERS.map((key) => [key, search[key]]))));
  const updating = () => isPending(() => data());
  const plates = stable(() => data().plates);
  const media = stable(() => data().media_options);
  const readers = stable(() => data().plate_reader_options);

  let timer: ReturnType<typeof setTimeout> | undefined;
  const typed = (value: string) => {
    clearTimeout(timer);
    timer = setTimeout(() => setSearch({ q: value }), 200);
  };
  const filtered = () => FILTERS.some((key) => search[key]);

  return (
    <Page>
      <div class="page-header">
        <h1>Runs</h1>
        <a class="edit-button" href={href("/runs/upload")}><button type="button">+ Upload run</button></a>
      </div>
      <p class="subtitle">
        {data().items.length} of {data().total} plate-reader runs. Click a run to see its wells, plate map and ranking.<Show when={updating()}> <span class="muted">· updating…</span></Show>
      </p>
      <div class="toolbar">
        <input type="search" name="q" placeholder="Search plate, substrate, condition, file, operator..." value={search.q ?? ""} onInput={(e) => typed(e.currentTarget.value)} />
        <select name="plate" value={search.plate ?? ""} onChange={(e) => setSearch({ plate: e.currentTarget.value })}>
          <option value="">Plate: any</option>
          <For each={plates()}>{(p) => <option value={String(p.id)}>{p.name}</option>}</For>
        </select>
        <select name="kind" value={search.kind ?? ""} onChange={(e) => setSearch({ kind: e.currentTarget.value })}>
          <option value="">Runs: all</option>
          <option value="ncaa">With a substrate</option>
          <option value="baseline">No ncAA (baselines)</option>
        </select>
        <select name="media" value={search.media ?? ""} onChange={(e) => setSearch({ media: e.currentTarget.value })}>
          <option value="">Medium: any</option>
          <For each={media()}>{(m) => <option value={m}>{m}</option>}</For>
        </select>
        <select name="plate_reader" value={search.plate_reader ?? ""} onChange={(e) => setSearch({ plate_reader: e.currentTarget.value })}>
          <option value="">Plate reader: any</option>
          <For each={readers()}>{(r) => <option value={r}>{r}</option>}</For>
        </select>
        <select name="analysis" value={search.analysis ?? ""} onChange={(e) => setSearch({ analysis: e.currentTarget.value })}>
          <option value="">In analysis: any</option>
          <option value="all">All wells</option>
          <option value="partial">Some wells</option>
          <option value="none">None</option>
        </select>
        <Show when={filtered()}>
          <button type="button" class="secondary" onClick={() => setSearch(Object.fromEntries(FILTERS.map((key) => [key, undefined])))}>Clear filters</button>
        </Show>
      </div>
      <RunTable items={data().items} />
    </Page>
  );
}

function RunTable(props: { items: RunList["items"] }) {
  const navigate = useNavigate();
  const sort = createSort(() => props.items, {
    date: (r) => r.run_date,
    plate: (r) => r.plate_name,
    substrate: (r) => r.substrate_label ?? "",
    condition: (r) => r.condition_label,
    conc: (r) => r.ncaa_concentration_mm,
    media: (r) => r.media,
    incubation: (r) => r.incubation_time,
    reader: (r) => r.plate_reader,
    constructs: (r) => r.n_constructs,
    best: (r) => r.best_relative_to_wt,
    analysis: (r) => (r.analysis === "all" ? 2 : r.analysis === "partial" ? 1 : 0),
  });
  const Th = (p: { key: string; children: any }) => (
    <th data-sort={p.key} class={sort.headerClass(p.key)} onClick={() => sort.toggle(p.key)}>{p.children}</th>
  );
  // a click anywhere on the row opens the run; a link in the row keeps its own target
  const open = (id: number) => (event: MouseEvent) => {
    if ((event.target as HTMLElement).closest("a")) return;
    navigate(href(`/runs/${id}`));
  };
  return (
    <div class="table-scroll">
      <table class="sortable runs-table">
        <thead>
          <tr>
            <Th key="date">Date</Th><Th key="plate">Plate</Th><Th key="substrate">Substrate</Th><Th key="condition">Condition</Th><Th key="conc">ncAA (mM)</Th>
            <Th key="media">Medium</Th><Th key="incubation">Incubation</Th><Th key="reader">Reader</Th><Th key="constructs">Constructs</Th><Th key="best">Best vs WT</Th><Th key="analysis">In analysis</Th>
          </tr>
        </thead>
        <tbody>
          <For each={sort.sorted()} fallback={<tr><td class="empty-row" colspan="11">No runs match.</td></tr>}>
            {(r) => (
              <tr class="clickable-row" onClick={open(r.id)} title={r.source_filename ? `${r.source_filename}${r.operator ? ` · ${r.operator}` : ""}` : (r.operator ?? undefined)}>
                <td class="nowrap"><a href={href(`/runs/${r.id}`)}>{r.run_date}</a></td>
                <td class="nowrap"><PlateDot color={r.plate_color} /><a href={href(`/plates/${r.plate_id}`)}>{r.plate_name}</a></td>
                <td class="nowrap">
                  <Show when={r.substrate_id !== null} fallback={<span class="pill not-tried" title="A run without a substrate: the baseline other runs are normalized against">no ncAA</span>}>
                    <a href={href(`/substrates/${r.substrate_id}`)}>{r.substrate_label}</a>
                  </Show>
                </td>
                <td>{r.condition_label}</td>
                <td>{r.ncaa_concentration_mm ?? "—"}</td>
                <td class="nowrap">{r.media}</td>
                <td class="nowrap">{r.incubation_time}</td>
                <td>{r.plate_reader}</td>
                <td>{r.n_constructs}</td>
                <td class="nowrap">
                  <Show when={r.best_relative_to_wt !== null} fallback="—">
                    {fixed(r.best_relative_to_wt, 3)} <span class="muted fs-85">{r.best_synthetase}</span>
                  </Show>
                </td>
                <td><AnalysisState state={r.analysis} /></td>
              </tr>
            )}
          </For>
        </tbody>
      </table>
    </div>
  );
}
