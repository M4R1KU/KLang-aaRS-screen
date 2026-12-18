import { createMemo, For, isPending, Show } from "solid-js";
import { useLocation } from "@solidjs/router";
import { href } from "../router";
import { getJson } from "../lib/api";
import { useSetQuery } from "../lib/query";
import { createSort } from "../lib/sort";
import { fixed } from "../lib/format";
import { stable } from "../lib/stable";
import type { AnalysisPage } from "../lib/types";
import { Page } from "../components/Page";
import { Organism } from "../components/Organism";
import { JobFilterForm } from "../components/JobFilterForm";

type Content = NonNullable<AnalysisPage["content"]>;
const signed = (value: number | null | undefined, digits = 2) => (value === null || value === undefined ? "—" : (value >= 0 ? "+" : "-") + Math.abs(value).toFixed(digits));
const sign = (value: number | null) => (value !== null && value > 0 ? "pos" : "neg");
const prob = (p: number | null) => (p === null ? "" : Number(p.toPrecision(2)).toString());

export default function Analysis() {
  const location = useLocation();
  const data = createMemo(() => getJson<AnalysisPage>(`/api/ui/analysis${location.search}`));
  const updating = () => isPending(() => data());
  return (
    <Page>
      <div class="dash-page">
        <h1>Analysis</h1>
        <p class="subtitle">
          Statistics over the pairs that were measured in the lab. The Boltz scores and structure metrics of each pair are compared with its measured activity relative to the sfGFP WT
          (the measurements in the analysis set). The pairs are read from the imported results and follow the same filters as the dashboard.
        </p>
        <div class="dash-layout">
          <aside class="dash-side" aria-label="Filters and options">
            <AnalysisFilters page={data()} form={data().form} busy={updating()} />
          </aside>
          <div class="dash-main">
            <Body page={data()} content={data().content} />
          </div>
        </div>
      </div>
    </Page>
  );
}

function AnalysisFilters(props: { page: AnalysisPage; form: NonNullable<AnalysisPage["form"]>; busy: boolean }) {
  const setQuery = useSetQuery();
  const options = () => props.page.options;
  const groups = stable(() => Object.entries(props.form.feature_groups ?? {}));
  const aggregates = stable(() => props.page.aggregate_choices);
  const scales = stable(() => props.page.scale_choices);
  const colours = stable(() => props.page.colour_choices);
  const components = stable(() => props.page.component_choices);
  const checked = (name: string) => options().features.length === 0 || options().features.includes(name);
  let list!: HTMLDivElement;
  // check all / uncheck all / only one group of the features; "uncheck all" updates nothing (the next tick sends the selection)
  const features = (which: string, event: Event) => {
    event.preventDefault();
    list.querySelectorAll<HTMLInputElement>('input[name="feature"]').forEach((box) => {
      const group = (box.closest(".an-feature-group") as HTMLElement).dataset.group;
      box.checked = which === "all" || (which !== "none" && group === which);
    });
    if (which !== "none") list.closest("form")!.dispatchEvent(new Event("change", { bubbles: true }));
  };
  return (
    <JobFilterForm id="an-filters" filters={props.page.filters} form={props.form} busy={props.busy} keep={[]}>
      <div class="dash-row">
        <span class="dash-label">Activity</span>
        <div class="dash-controls">
          <select name="aggregate" title="Some pairs were measured more than once" value={options().aggregate}>
            <For each={aggregates()}>{(c) => <option value={c.key}>a pair's activity: {c.label}</option>}</For>
          </select>
          <select name="scale" title="The activities are spread over two orders of magnitude: a log scale is the default" value={options().scale}>
            <For each={scales()}>{(c) => <option value={c.key}>scale: {c.label}</option>}</For>
          </select>
        </div>
      </div>
      <div class="dash-row">
        <span class="dash-label">Plot</span>
        <div class="dash-controls">
          <select name="colour" value={options().colour}>
            <For each={colours()}>{(c) => <option value={c.key}>colour by {c.label}</option>}</For>
          </select>
          <select name="pcx" value={String(options().pcx)}><For each={components()}>{(k) => <option value={String(k)}>x axis: PC{k}</option>}</For></select>
          <select name="pcy" value={String(options().pcy)}><For each={components()}>{(k) => <option value={String(k)}>y axis: PC{k}</option>}</For></select>
        </div>
      </div>
      <div class="dash-row">
        <span class="dash-label">Features</span>
        <div class="dash-controls an-features">
          <details class="an-feature-list">
            <summary class="clickable muted fs-85">Choose the scores and metrics that go into the PCA (all by default)</summary>
            <div ref={list}>
              <div class="an-feature-actions">
                <button type="button" class="btn-link" onClick={(e) => features("all", e)}>Check all</button>
                <button type="button" class="btn-link" onClick={(e) => features("none", e)} title="Clears the boxes without updating; tick the features to keep. With none ticked every feature is used">Uncheck all</button>
                <For each={groups()}>
                  {([key]) => <button type="button" class="btn-link" title={`Only: ${props.page.group_labels[key]}`} onClick={(e) => features(key, e)}>only {props.page.group_labels[key]?.split(" (")[0]}</button>}
                </For>
              </div>
              <For each={groups()}>
                {([key, list]) => (
                  <div class="an-feature-group" data-group={key}>
                    <strong>{props.page.group_labels[key]}</strong>
                    <For each={list}>
                      {([name, label]) => <label class="dash-check"><input type="checkbox" name="feature" value={name} checked={checked(name)} /> {label}</label>}
                    </For>
                  </div>
                )}
              </For>
            </div>
          </details>
          <a href={href("/analysis")} class="dash-reset" onClick={(e) => { e.preventDefault(); setQuery((q) => [...q.keys()].forEach((k) => q.delete(k))); }}>Reset filters</a>
        </div>
      </div>
    </JobFilterForm>
  );
}

function Body(props: { page: AnalysisPage; content: Content }) {
  const v = () => props.content;
  const desc = () => props.page.descriptions;
  return (
    <>
      <p class="dash-meta">{desc().length > 0 ? `Filters: ${desc().join("; ")}.` : "No filter."}</p>
      <Show when={!v().problem} fallback={<div class="card"><p>{v().problem}</p></div>}>
        <Results page={props.page} content={v()} />
      </Show>
    </>
  );
}

function Results(props: { page: AnalysisPage; content: Content }) {
  const v = () => props.content;
  const page = () => props.page;
  const colour = () => page().options.colour;
  const features = () => v().features ?? [];
  const sort = createSort(features, {
    feature: (f) => f.label,
    rho: (f) => f.rho ?? 0,
    p: (f) => f.p ?? 1,
  });
  const Th = (p: { key: string; children: any }) => <th data-sort={p.key} class={sort.headerClass(p.key)} onClick={() => sort.toggle(p.key)}>{p.children}</th>;
  const fig = (name: string) => v().figures?.[name] ?? "";
  const n = (value: number | undefined) => (value ?? 0).toLocaleString("en-US");

  return (
    <>
      <div class="dash-kpis">
        <div class="dash-kpi"><span class="dash-kpi-value">{n(v().n_pairs)}</span><span class="dash-kpi-label">measured pairs analysed</span></div>
        <div class="dash-kpi"><span class="dash-kpi-value">{v().n_synthetases}</span><span class="dash-kpi-label">synthetases</span></div>
        <div class="dash-kpi"><span class="dash-kpi-value">{v().n_substrates}</span><span class="dash-kpi-label">substrates</span></div>
        <div class="dash-kpi"><span class="dash-kpi-value">{v().n_features}</span><span class="dash-kpi-label">features (scores and metrics)</span></div>
        <div class="dash-kpi"><span class="dash-kpi-value">{v().components_for_80}</span><span class="dash-kpi-label">components for 80 % of the variance</span></div>
      </div>

      <h2 class="dash-h">Principal component analysis</h2>
      <div class="card an-findings">
        <strong>What it shows</strong>
        <ul><For each={v().findings}>{(text) => <li>{text}</li>}</For></ul>
        <p class="muted fs-85 m0">
          A PCA only describes how the features vary together; it does not look at the activity. The correlations of the components and of the features with the activity tell how much of that variation goes with it.
        </p>
      </div>

      <div class="an-top">
        <div>
          <div innerHTML={fig("scores")} />
          <Show when={colour() === "organism"}>
            <div class="an-legend">
              <For each={v().organisms}>{(o) => <span class="legend-item"><Organism organism={o.organism} label={o.name ?? "organism unknown"} /> <span class="muted-xs">{o.count}</span></span>}</For>
            </div>
          </Show>
          <Show when={colour() === "substrate"}>
            <div class="an-legend">
              <For each={v().substrates}>
                {(item) => <a class="legend-item an-legend-link" href={href(`/substrates/${item.item_id}`)}><span class="org-dot" style={{ "--organism-color": item.color }} />{item.label} <span class="muted-xs">{item.count}</span></a>}
              </For>
            </div>
          </Show>
          <Show when={colour() === "synthetase"}>
            <Show when={(v().synthetases?.length ?? 0) <= (v().max_legend ?? 0)} fallback={
              <p class="dash-note">
                {v().synthetases?.length} synthetases are too many for a legend: hover a dot for its synthetase (a dot opens its page), or filter by synthetase (up to {v().max_legend} get a legend). Every synthetase keeps its colour whatever the filters.
              </p>
            }>
              <div class="an-legend">
                <For each={v().synthetases}>
                  {(item) => <a class="legend-item an-legend-link" href={href(`/synthetases/${item.item_id}`)}><span class="org-dot" style={{ "--organism-color": item.color }} />{item.label} <span class="muted-xs">{item.count}</span></a>}
                </For>
              </div>
            </Show>
          </Show>
        </div>
        <div class="an-side"><div innerHTML={fig("scree")} /></div>
      </div>
      <p class="dash-note">
        The lines on the score plot are the loadings of the six features that matter most in the plotted plane, so they point to where a feature is high. Each dot is a measured pair; click one for its synthetase.
      </p>

      <h2 class="dash-h">Loadings</h2>
      <div innerHTML={fig("loadings")} />

      <div class="an-tables">
        <div class="card dash-table">
          <h2>Components against the activity</h2>
          <table>
            <thead><tr><th>Component</th><th>Variance</th><th>Together</th><th>Spearman with the activity</th><th>p</th></tr></thead>
            <tbody>
              <For each={v().components}>
                {(c) => (
                  <tr>
                    <td>PC{c.number}</td><td>{fixed(c.explained * 100, 1)} %</td><td>{fixed(c.cumulative * 100, 1)} %</td>
                    <td><Show when={c.rho !== null} fallback="—"><span class={sign(c.rho)}>{signed(c.rho)}</span></Show></td>
                    <td>{prob(c.p)}</td>
                  </tr>
                )}
              </For>
            </tbody>
          </table>
        </div>

        <div class="card dash-table">
          <h2>Each feature against the activity</h2>
          <table class="sortable">
            <thead><tr><Th key="feature">Feature</Th><Th key="rho">Spearman</Th><Th key="p">p</Th><th>PC{v().pcx}</th><th>PC{v().pcy}</th></tr></thead>
            <tbody>
              <For each={sort.sorted()}>
                {(f) => (
                  <tr>
                    <td title={page().group_labels[f.group]}>{f.label}</td>
                    <td><Show when={f.rho !== null} fallback="—"><span class={sign(f.rho)}>{signed(f.rho)}</span></Show></td>
                    <td>{prob(f.p)}</td><td>{signed(f.loading_x)}</td><td>{signed(f.loading_y)}</td>
                  </tr>
                )}
              </For>
            </tbody>
          </table>
          <p class="muted fs-80">
            Rank correlation over the {v().n_pairs} pairs; the p values assume independent pairs, which they are not (a synthetase or a substrate appears in many pairs), so read them as a ranking, not as significance.
          </p>
        </div>
      </div>

      <div class="card an-notes">
        <h2>Data and method</h2>
        <ul>
          <For each={v().notes}>{(text) => <li>{text}</li>}</For>
          <li>
            Activity: the plate-reader GFP/OD600 relative to the sfGFP WT of the same plate, {page().aggregates[page().options.aggregate]} for each pair, from the measurements in the analysis set (set per run or per well on the run page).
            Runs of different media or ncAA concentrations are not told apart.
          </li>
          <li>
            Features: the Boltz confidence scores and the structure metrics are averaged over the seeds of a pair (and over its campaigns, forms and states); the pair metrics say how well the seeds agree. Every feature is standardised (mean 0, spread 1) before the PCA,
            so a feature counts the same whatever its unit. A feature that fewer than half of the pairs have is left out; of the rest, pairs that lack one (for instance because their metrics are not calculated yet: <code>scripts/compute_boltz_metrics.py</code>) are left out.
          </li>
        </ul>
        <p class="m0"><a href={`/api/ui/analysis/data.csv?${v().query ?? ""}`}>Download the analysed pairs (activity, features, components) as CSV</a></p>
      </div>
    </>
  );
}
