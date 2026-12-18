import { createMemo, createSignal, For, isPending, Loading, Show } from "solid-js";
import { useLocation } from "@solidjs/router";
import { href } from "../router";
import { getJson } from "../lib/api";
import { useSetQuery } from "../lib/query";
import { fixed } from "../lib/format";
import { stable } from "../lib/stable";
import type { DashboardMetrics, DashboardPage } from "../lib/types";
import { Page } from "../components/Page";
import { JobFilterForm } from "../components/JobFilterForm";

const n = (value: number) => value.toLocaleString("en-US");
type Content = NonNullable<DashboardPage["content"]>;

export default function Dashboard() {
  const location = useLocation();
  const data = createMemo(() => getJson<DashboardPage>(`/api/ui/dashboard${location.search}`));
  const updating = () => isPending(() => data());
  return (
    <Page>
      <div class="dash-page">
        <h1>Dashboard</h1>
        <p class="subtitle">The Boltz-2 screen at a glance, read from the imported results. The graphs follow the filters on the left.</p>
        <div class="dash-layout">
          <aside class="dash-side" aria-label="Filters">
            <DashboardFilters page={data()} busy={updating()} />
          </aside>
          <div class="dash-main">
            <Body page={data()} content={data().content} />
          </div>
        </div>
      </div>
    </Page>
  );
}

function DashboardFilters(props: { page: DashboardPage; busy: boolean }) {
  const setQuery = useSetQuery();
  const measured = stable(() => props.page.form.measured_choices);
  const colours = stable(() => props.page.colour_choices);
  const scores = stable(() => props.page.score_choices);
  return (
    <JobFilterForm id="dash-filters" filters={props.page.filters} form={props.page.form} busy={props.busy} keep={["xscale"]}>
      <div class="dash-row">
        <span class="dash-label">Lab results</span>
        <div class="dash-controls">
          <select name="measured" value={props.page.filters.measured}>
            <For each={measured()}>{(c) => <option value={c.key}>pairs: {c.label}</option>}</For>
          </select>
        </div>
      </div>
      <div class="dash-row">
        <span class="dash-label">Colour the diagrams by</span>
        <div class="dash-controls">
          <select name="colour_by" title="An attribute of the pair: the histograms are stacked by it and the pair diagrams get its colours" value={props.page.filters.colour_by}>
            <For each={colours()}>{(c) => <option value={c.key}>{c.label}</option>}</For>
          </select>
        </div>
      </div>
      <div class="dash-row">
        <span class="dash-label">Score for the pair graphs</span>
        <div class="dash-controls">
          <select name="score" title="Top pairs, consistency, heat map, rankings and predicted against measured" value={props.page.filters.score}>
            <For each={scores()}>{(c) => <option value={c.key}>{c.label}</option>}</For>
          </select>
          <a href={href("/")} class="dash-reset" onClick={(e) => { e.preventDefault(); setQuery((q) => [...q.keys()].forEach((k) => q.delete(k))); }}>Reset filters</a>
        </div>
      </div>
    </JobFilterForm>
  );
}

function Body(props: { page: DashboardPage; content: Content }) {
  const setQuery = useSetQuery();
  const location = useLocation();
  const v = () => props.content;
  const filters = () => props.page.filters;
  const desc = () => props.page.descriptions;
  const figures = (...names: string[]) => names.map((name) => v().figures[name] ?? "").join("");
  // the histograms of the structure metrics are over a million values for the whole screen: they are asked for when a folded section is opened (and again when the filters change while it is open)
  const [metricsWanted, setMetricsWanted] = createSignal(false);
  const metrics = createMemo(() => (metricsWanted() ? getJson<DashboardMetrics>(`/api/ui/dashboard/metrics${location.search}`) : null));

  return (
    <>
      <p class="dash-meta">Showing {n(v().kpis.jobs)} of {n(v().n_jobs_total)} jobs{desc().length > 0 ? ` matching: ${desc().join("; ")}` : " (no filter)"}.</p>
      <Show when={v().kpis.jobs > 0} fallback={<div class="card"><p>No job matches these filters.</p></div>}>
        <div class="dash-kpis">
          <div class="dash-kpi"><span class="dash-kpi-value">{n(v().kpis.jobs)}</span><span class="dash-kpi-label">jobs</span></div>
          <div class="dash-kpi"><span class="dash-kpi-value">{n(v().kpis.predictions)}</span><span class="dash-kpi-label">predictions</span></div>
          <div class="dash-kpi"><span class="dash-kpi-value">{v().kpis.synthetases}</span><span class="dash-kpi-label">synthetases</span></div>
          <div class="dash-kpi"><span class="dash-kpi-value">{v().kpis.substrates}</span><span class="dash-kpi-label">substrates</span></div>
        </div>

        <Show when={v().colour}>
          {(colour) => (
            <div class="dash-legend" aria-label={`Colours: ${colour().label}`}>
              <span class="dash-count">coloured by {colour().label}:</span>
              <For each={colour().legend}>
                {(item) => <span class="dash-legend-item"><i style={{ background: item.color }} />{item.label} <span class="dash-count">{n(item.n)}</span></span>}
              </For>
            </div>
          )}
        </Show>

        <h2 class="dash-h">Scores of the predictions</h2>
        <div class="dash-grid" innerHTML={v().score_figures.join("")} />
        <details class="dash-fold" id="dash-metrics" onToggle={(e) => { if (e.currentTarget.open) setMetricsWanted(true); }}>
          <summary class="dash-h">Metrics calculated from the structures <span class="muted">(click to show; they take a few seconds to read)</span></summary>
          <Show when={metricsWanted()}>
            <Loading fallback={<p class="loading-note">Reading the structure metrics…</p>}>
              <div class="dash-grid" innerHTML={(metrics()?.metric_figures ?? []).join("")} />
            </Loading>
          </Show>
        </details>
        <details class="dash-fold" id="dash-plip" onToggle={(e) => { if (e.currentTarget.open) setMetricsWanted(true); }}>
          <summary class="dash-h">PLIP interactions of the ncAA-AMP <span class="muted">(click to show)</span></summary>
          <p class="dash-note">Protein-ligand interactions found by PLIP in the two active sites (mean of the sites) for the whole ligand and for the ncAA side chain alone.</p>
          <Show when={metricsWanted()}>
            <Loading fallback={<p class="loading-note">Reading the structure metrics…</p>}>
              <div class="dash-grid" innerHTML={(metrics()?.plip_figures ?? []).join("")} />
            </Loading>
          </Show>
        </details>

        <h2 class="dash-h">Per pair: {v().score_label}</h2>
        <p class="dash-note">A job is a synthetase / substrate pair in one campaign, form and state. The score is the one chosen on the left.</p>
        <div innerHTML={figures("top_jobs")} />
        <Show when={v().least_consistent.length > 0}>
          <h3 class="dash-h3">Least consistent between seeds (at least 3 predictions)</h3>
          <div class="table-scroll dash-table">
            <table>
              <thead><tr><th>Pair</th><th>Predictions</th><th>Mean</th><th>Lowest</th><th>Highest</th><th>Range</th></tr></thead>
              <tbody>
                <For each={v().least_consistent}>
                  {(s) => (
                    <tr>
                      <td><a href={href(`/synthetases/${s.synthetase_id}`)}>{s.label}</a></td><td>{s.n}</td>
                      <td>{fixed(s.mean, 3)}</td><td>{fixed(s.low, 3)}</td><td>{fixed(s.high, 3)}</td><td>{fixed(s.spread, 3)}</td>
                    </tr>
                  )}
                </For>
              </tbody>
            </table>
          </div>
        </Show>

        <div class="dash-grid dash-rank">
          <RankingTable title="Synthetases (mean of their pairs)" head="Synthetase" rows={v().synthetase_ranking} link="/synthetases" />
          <RankingTable title="Substrates (mean of their pairs)" head="Substrate" rows={v().substrate_ranking} link="/substrates" />
        </div>

        <div class="dash-title-row">
          <h2 class="dash-h">Predicted against measured</h2>
          <div class="dash-toggle" role="group" aria-label="x axis scale"><span class="dash-count">x axis</span>
            <For each={props.page.xscale_choices}>
              {(c) => (
                <button type="button" class={c.key === filters().xscale ? "dash-page-btn active" : "dash-page-btn"} disabled={c.key === filters().xscale}
                        onClick={() => setQuery((q) => q.set("xscale", c.key))}>{c.label}</button>
              )}
            </For>
          </div>
        </div>
        <div innerHTML={figures("scatter")} />
        <p class="dash-note">{v().correlation_note} The measured value is the best relative activity of the pair over all its plate-reader runs (the concentrations are not separated).</p>
      </Show>
    </>
  );
}

function RankingTable(props: { title: string; head: string; rows: Content["synthetase_ranking"]; link: string }) {
  return (
    <div>
      <h3 class="dash-h3">{props.title}</h3>
      <div class="table-scroll dash-table">
        <table>
          <thead><tr><th>{props.head}</th><th>Pairs</th><th>Mean</th><th>Best pair</th></tr></thead>
          <tbody>
            <For each={props.rows}>
              {(r) => <tr><td><a href={href(`${props.link}/${r.id}`)}>{r.name}</a></td><td>{r.n_pairs}</td><td>{fixed(r.mean, 3)}</td><td>{fixed(r.best, 3)}</td></tr>}
            </For>
          </tbody>
        </table>
      </div>
    </div>
  );
}
