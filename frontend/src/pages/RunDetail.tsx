import { createMemo, createSignal, For, Show } from "solid-js";
import { useNavigate, useParams } from "@solidjs/router";
import { href } from "../router";
import { getJson, postForm } from "../lib/api";
import { controlLabel, fixed } from "../lib/format";
import type { RunPage } from "../lib/types";
import { Page } from "../components/Page";
import { AnalysisState } from "../components/Bits";
import { PlateDot } from "../components/PlateColor";

type BaselineView = "difference" | "fold";
const VIEW_KEY = "run-baseline-view";

function storedView(): BaselineView {
  try {
    return localStorage.getItem(VIEW_KEY) === "fold" ? "fold" : "difference";
  } catch {
    return "difference";
  }
}

export default function RunDetailPage() {
  const params = useParams();
  const [version, setVersion] = createSignal(0);
  const data = createMemo(() => (version(), getJson<RunPage>(`/api/ui/runs/${params.id}`)));
  return (
    <Page>
      <Detail page={data()} changed={() => setVersion(version() + 1)} />
    </Page>
  );
}

function Detail(props: { page: RunPage; changed: () => void }) {
  const navigate = useNavigate();
  const run = () => props.page.run;
  const [view, setViewState] = createSignal<BaselineView>(storedView());
  const [error, setError] = createSignal<string | null>(null);
  const setView = (next: BaselineView) => {
    setViewState(next);
    try {
      localStorage.setItem(VIEW_KEY, next);
    } catch {
      /* the choice is only not remembered */
    }
  };
  const act = async (path: string, form: Record<string, string>) => {
    setError(null);
    try {
      return await postForm<any>(`/api/ui/runs/${run().id}${path}`, form);
    } catch (e) {
      setError((e as Error).message);
      return undefined;
    } finally {
      props.changed();
    }
  };
  const [busy, setBusy] = createSignal(false);
  const chooseBaseline = async (baselineRunId: string) => {
    setBusy(true);
    try {
      await act("/baseline", { baseline_run_id: baselineRunId });
    } finally {
      setBusy(false);
    }
  };
  const remove = async () => {
    if (!confirm(`Delete this run and all ${props.page.measurements.length} of its well measurements? This cannot be undone.`)) return;
    const result = await act("/delete", {});
    if (result) navigate(href(`/plates/${result.plate_id}`));
  };
  const state = () => props.page.analysis_state;
  const wtLabel = () =>
    !run().od_normalized ? "WT GFP (plain RFU, not OD normalized)" : run().path_length_cm_used !== null ? "WT GFP/OD600 (1cm)" : "WT GFP/OD600 (raw OD600)";

  return (
    <>
      <p><a href={href(`/plates/${run().plate_id}`)}>← <PlateDot color={props.page.plate_color} />{props.page.plate_name}</a></p>
      <div class="page-header">
        <h1><PlateDot color={props.page.plate_color} />{props.page.plate_name} — {run().condition_label}</h1>
        <div class="header-actions">
          <a href={`/runs/${run().id}/report.pdf`} download><button type="button">Download report (PDF)</button></a>
          <button type="button" class="danger" onClick={remove}>Delete run</button>
        </div>
      </div>
      <p class="subtitle">
        {run().run_date}<Show when={run().operator}> · {run().operator}</Show>
      </p>
      <Show when={error()}><p class="error-banner">{error()}</p></Show>

      <div class="card">
        <table>
          <tbody>
            <tr><td>Plate reader</td><td>{run().plate_reader}</td></tr>
            <tr><td>Source file</td><td class="break-all">{run().source_filename ?? "—"}</td></tr>
            <tr><td>Stored file</td><td class="break-all">{run().stored_filename ?? "— (no copy stored)"}</td></tr>
            <tr><td>Path length used</td><td>{run().path_length_cm_used !== null ? `${fixed(run().path_length_cm_used, 4)} cm` : "— (not measured)"}</td></tr>
            <tr><td>{wtLabel()}</td><td>{fixed(run().wt_gfp_per_od600_1cm, 2)}</td></tr>
            <tr><td>Dilution factor</td><td>{run().dilution_factor || "—"}</td></tr>
            <tr><td>ncAA concentration</td><td>{run().ncaa_concentration_mm !== null ? `${run().ncaa_concentration_mm} mM` : "—"}</td></tr>
            <tr><td>Media</td><td>{run().media}</td></tr>
            <tr>
              <td>Incubation time</td>
              <td>
                <select aria-label="Incubation time with the ncAA" disabled={busy()} onChange={(e) => act("/incubation", { incubation_time: e.currentTarget.value })}>
                  <For each={props.page.incubation_options}>{(t) => <option value={t} selected={t === run().incubation_time}>{t}</option>}</For>
                </select>
              </td>
            </tr>
            <Show when={run().substrate_id !== null}>
              <tr>
                <td>Normalized against</td>
                <td><BaselinePicker page={props.page} busy={busy()} onChange={chooseBaseline} /></td>
              </tr>
            </Show>
            <Show when={run().notes}><tr><td>Notes</td><td>{run().notes}</td></tr></Show>
          </tbody>
        </table>
      </div>

      <div class={props.page.baseline_maps ? "map-pair" : ""}>
        <div class="card">
          <div class="card-header">
            <h2>Plate map</h2>
            <a class="card-action" href={`/runs/${run().id}/report/plate-map.pdf`} download><button type="button" class="secondary">Download PDF</button></a>
          </div>
          <div innerHTML={props.page.plate_map_svg} />
        </div>
        <Show when={props.page.baseline_maps}>
          {(maps) => (
            <div class="card" id="baseline-card">
              <div class="card-header">
                <h2>Against <a href={href(`/runs/${props.page.baseline_run_id}`)} title="The no-ncAA run this run is normalized against">no ncAA ({props.page.baseline_label})</a></h2>
                <div class="dash-toggle" role="group" aria-label="Value shown against the no-ncAA run">
                  <button type="button" class={view() === "difference" ? "dash-page-btn active" : "dash-page-btn"} aria-pressed={view() === "difference" ? "true" : "false"}
                          title="Activity relative to WT minus the no-ncAA run's" onClick={() => setView("difference")}>Difference</button>
                  <button type="button" class={view() === "fold" ? "dash-page-btn active" : "dash-page-btn"} aria-pressed={view() === "fold" ? "true" : "false"}
                          title="Activity relative to WT divided by the no-ncAA run's" onClick={() => setView("fold")}>Fold change</button>
                </div>
                <span class="card-action">
                  <a href={`/runs/${run().id}/report/plate-map-no-ncaa.pdf?view=${view()}`} download><button type="button" class="secondary">Download PDF</button></a>
                </span>
              </div>
              <div innerHTML={maps()[view()]} />
            </div>
          )}
        </Show>
      </div>

      <div class="card">
        <div class="card-header">
          <h2>Ranked activity</h2>
          <a class="card-action" href={`/runs/${run().id}/report/ranked.pdf`} download><button type="button" class="secondary">Download PDF</button></a>
        </div>
        <div innerHTML={props.page.ranked_svg} />
      </div>

      <div class="card">
        <div class="card-header">
          <h2>Per-well results ({props.page.measurements.length})</h2>
          <span class="card-action">
            In analysis set: <AnalysisState state={state()} />
            <span class="inline-form">
              <button type="button" class="secondary" disabled={state() === "all"} onClick={() => act("/analysis", { included: "1" })}>Include all</button>
              <button type="button" class="secondary" disabled={state() === "none" || !state()} onClick={() => act("/analysis", { included: "0" })}>Exclude all</button>
            </span>
          </span>
        </div>
        <div class="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Well</th><th>Role</th><th>Synthetase</th><th>GFP mean</th><th>OD600 mean</th>
                <th>{run().od_normalized ? "GFP/OD (1cm)" : "GFP (not OD normalized)"}</th><th>Relative to WT</th>
                <Show when={props.page.baseline_maps}>
                  <Show when={view() === "difference"} fallback={<th>Fold over no ncAA</th>}><th>Minus no ncAA</th></Show>
                </Show>
                <th>In analysis</th>
              </tr>
            </thead>
            <tbody>
              <For each={props.page.measurements}>
                {(m) => (
                  <tr id={`m${m.id}`}>
                    <td>{m.well}</td>
                    <td><span class="badge-role">{m.role}</span></td>
                    <td><Show when={m.synthetase}>{(s) => <a href={href(`/synthetases/${s().id}`)}>{s().name}</a>}</Show></td>
                    <td>{m.gfp_mean_rfu !== null ? fixed(m.gfp_mean_rfu, 1) : ""}</td>
                    <td>{m.od600_mean !== null ? fixed(m.od600_mean, 4) : ""}</td>
                    <td>{m.gfp_per_od600_1cm !== null ? fixed(m.gfp_per_od600_1cm, 2) : ""}</td>
                    <td>{m.relative_to_wt !== null ? fixed(m.relative_to_wt, 3) : ""}</td>
                    <Show when={props.page.baseline_maps}>
                      <Show when={view() === "difference"} fallback={<td>{m.relative_to_no_ncaa !== null ? fixed(m.relative_to_no_ncaa, 2) : ""}</td>}>
                        <td>{m.relative_to_wt_minus_no_ncaa !== null ? fixed(m.relative_to_wt_minus_no_ncaa, 3) : ""}</td>
                      </Show>
                    </Show>
                    <td>
                      <span class="inline-form">
                        <button type="button" class="secondary" title={`${m.in_analysis_set ? "Remove from" : "Add to"} the analysis set`}
                                onClick={() => act(`/measurements/${m.id}/analysis`, { included: m.in_analysis_set ? "0" : "1" })}>
                          {m.in_analysis_set ? "✓" : "—"}
                        </button>
                      </span>
                    </td>
                  </tr>
                )}
              </For>
            </tbody>
          </table>
        </div>
      </div>
    </>
  );
}

/** The run the activities are normalized against: one of the no-ncAA runs of the plate (same plate reader). */
function BaselinePicker(props: { page: RunPage; busy: boolean; onChange: (baselineRunId: string) => void }) {
  const current = () => props.page.baseline_run_id;
  return (
    <span class="inline-form">
      <select aria-label="No-ncAA run to normalize against" disabled={props.busy || props.page.baseline_options.length === 0} onChange={(e) => props.onChange(e.currentTarget.value)}>
        <Show when={current() === null}><option value="" selected disabled>{props.page.baseline_options.length ? "— choose a no-ncAA run —" : "— no no-ncAA run of this plate —"}</option></Show>
        {/* `selected` on each option: the options are made again when the page is fetched again, and a value set on the select before that is lost */}
        <For each={props.page.baseline_options}>{(r) => <option value={String(r.id)} selected={r.id === current()}>{controlLabel(r)}</option>}</For>
      </select>
      <Show when={current() !== null}>
        <a href={href(`/runs/${current()}`)}>view run {current()} →</a>
      </Show>
    </span>
  );
}
