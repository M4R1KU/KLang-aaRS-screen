import { createEffect, createMemo, createSignal, For, onSettled, Show } from "solid-js";
import { useParams, useSearchParams } from "@solidjs/router";
import { href } from "../router";
import { getJson } from "../lib/api";
import { capitalize, fixed } from "../lib/format";
import type { PlateDetail, WellPanel } from "../lib/types";
import { Page } from "../components/Page";
import { Organism } from "../components/Organism";
import { AnalysisState } from "../components/Bits";
import { PlateDot } from "../components/PlateColor";

const COLUMNS = Array.from({ length: 12 }, (_, i) => i + 1);

export default function PlateDetailPage() {
  const params = useParams();
  const [search, setSearch] = useSearchParams();
  const plate = createMemo(() => getJson<PlateDetail>(`/api/ui/plates/${params.id}`));
  const panel = createMemo(() => (search.well ? getJson<WellPanel>(`/api/ui/plates/${params.id}/wells/${search.well}`) : null));
  const selected = () => (typeof search.well === "string" ? search.well.toUpperCase() : undefined);
  const select = (well: string | undefined) => setSearch({ well }, { replace: true });

  // on a narrow screen the panel is an overlay: lock the page behind it
  createEffect(selected, (well) => {
    document.body.classList.toggle("panel-locked", !!well);
    return () => document.body.classList.remove("panel-locked");
  });
  onSettled(() => {
    const onKey = (event: KeyboardEvent) => event.key === "Escape" && select(undefined);
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  });

  return (
    <Page>
      <Header plate={plate()} />
      <div class={selected() ? "plate-page panel-open" : "plate-page"}>
        <div class="plate-main">
          <Layout plate={plate()} selected={selected()} onSelect={select} />
          <Runs plate={plate()} />
        </div>
        <div class="plate-backdrop" onClick={() => select(undefined)} />
        <aside class="plate-side card" aria-label="Well details">
          <button type="button" class="panel-close secondary" aria-label="Close well details" onClick={() => select(undefined)}>×</button>
          <div id="well-panel" aria-live="polite">
            <Show
              when={selected()}
              fallback={
                <>
                  <h2>Well details</h2>
                  <p class="muted">Click a well to see its synthetase, reporters and measurements here. Change the layout with Edit plate.</p>
                </>
              }
            >
              <Show when={panel()}>{(p) => <WellDetails plateId={Number(params.id)} panel={p()} />}</Show>
            </Show>
          </div>
        </aside>
      </div>
    </Page>
  );
}

function Header(props: { plate: PlateDetail }) {
  return (
    <>
      <p><a href={href("/plates")}>← All plates</a></p>
      <div class="page-header">
        <h1><PlateDot color={props.plate.color} />{props.plate.name}<Show when={props.plate.abbreviation}> <span class="badge-role">{props.plate.abbreviation}</span></Show></h1>
        <a class="edit-button" href={href(`/plates/${props.plate.id}/edit`)}><button type="button">Edit plate</button></a>
      </div>
      <p class="subtitle">{props.plate.format}-well plate layout<Show when={props.plate.owner}> · owner {props.plate.owner}</Show>{props.plate.is_cryostock ? "" : " · not a cryostock plate"}{props.plate.show_in_upload ? "" : " · not offered in the upload form"}</p>
      <Show when={props.plate.notes}><p class="mt0">{props.plate.notes}</p></Show>
      <Show when={props.plate.no_primary_reporter.length > 0}>
        <p class="pp-problem">⚠ No primary reporter in {props.plate.no_primary_reporter.length} well{props.plate.no_primary_reporter.length === 1 ? "" : "s"} ({props.plate.no_primary_reporter.slice(0, 8).join(", ")}{props.plate.no_primary_reporter.length > 8 ? ", …" : ""}): the tRNA of a prediction comes from it. <a href={href(`/plates/${props.plate.id}/edit`)}>Set it in the plate editor.</a></p>
      </Show>
      <Show when={props.plate.problems.length > 0}>
        <p class="pp-problem">⚠ Not ready for an upload: {props.plate.problems.join("; ")}. <a href={href(`/plates/${props.plate.id}/edit`)}>Fix it in the plate editor.</a></p>
      </Show>
    </>
  );
}

function Layout(props: { plate: PlateDetail; selected: string | undefined; onSelect: (well: string) => void }) {
  const legend = () => props.plate.legend;
  return (
    <div class="card">
      <h2>Layout</h2>
      <div class="plate-grid">
        <div />
        <For each={COLUMNS}>{(col) => <div class="text-center muted-xxs">{col}</div>}</For>
        <For each={props.plate.grid}>
          {(row, r) => (
            <>
              <div class="muted-xxs flex-center">{"ABCDEFGH"[r()]}</div>
              <For each={row}>
                {(cell) => (
                  <button
                    type="button"
                    class={`well kind-${cell.kind}${cell.faded ? " faded" : ""}${cell.well === props.selected ? " selected" : ""}`}
                    title={cell.title}
                    aria-label={cell.title}
                    style={cell.color ? { "--organism-color": cell.color } : undefined}
                    onClick={() => props.onSelect(cell.well)}
                  >
                    <span class="well-id">{cell.well}</span>
                    <Show when={cell.label}><span class="well-name">{cell.label}</span></Show>
                  </button>
                )}
              </For>
            </>
          )}
        </For>
      </div>

      <div class="plate-legend" aria-label="Colour legend">
        <Show when={legend().organisms.length > 0}>
          <div class="legend-group">
            <span class="legend-title">Origin organism of the synthetase</span>
            <For each={legend().organisms}>
              {(e) => <span class="legend-item"><span class="swatch kind-construct" style={{ "--organism-color": e.color }} />{e.label} <span class="muted-xs">{e.count}</span></span>}
            </For>
          </div>
        </Show>
        <div class="legend-group">
          <span class="legend-title">Wells without a synthetase</span>
          <For each={legend().kinds}>
            {(e) => <span class="legend-item"><span class={`swatch kind-${e.kind}`} />{e.label} <span class="muted-xs">{e.count}</span></span>}
          </For>
          <Show when={legend().faded > 0}>
            <span class="legend-item">
              <span class="swatch kind-construct faded" style={{ "--organism-color": "var(--text-muted)" }} />paler = synthetase well not measured <span class="muted-xs">{legend().faded}</span>
            </span>
          </Show>
        </div>
      </div>
      <p class="muted fs-85">Click a well for its synthetase, reporters and measurements. The layout is changed in the plate editor (Edit plate).</p>
    </div>
  );
}

function Runs(props: { plate: PlateDetail }) {
  return (
    <div class="card">
      <h2>Runs on this plate ({props.plate.runs.length})</h2>
      <Show when={props.plate.runs.length > 0} fallback={<p class="muted">No runs uploaded for this plate yet. <a href={href("/runs/upload")}>Upload one</a>.</p>}>
        <table>
          <thead><tr><th>Date</th><th>Condition</th><th>Substrate</th><th>Media</th><th>Incubation</th><th>Operator</th><th>Source file</th><th>In analysis</th></tr></thead>
          <tbody>
            <For each={props.plate.runs}>
              {(r) => (
                <tr>
                  <td><a href={href(`/runs/${r.id}`)}>{r.run_date}</a></td>
                  <td>{r.condition_label}</td>
                  <td>{r.substrate ?? "—"}</td>
                  <td>{r.media}</td>
                  <td>{r.incubation_time}</td>
                  <td>{r.operator ?? ""}</td>
                  <td>{r.source_filename ?? ""}</td>
                  <td><AnalysisState state={r.analysis} /></td>
                </tr>
              )}
            </For>
          </tbody>
        </table>
      </Show>
    </div>
  );
}

function WellDetails(props: { plateId: number; panel: WellPanel }) {
  const p = () => props.panel;
  const serves = () => (p().row?.control_rows ? `rows ${p().row!.control_rows}` : "every row");

  return (
    <>
      <div class="card-header">
        <h2>Well {p().well}</h2>
        <Show when={p().row} fallback={<span class="badge-role">not in the layout</span>}>
          <span class="badge-role">{p().row!.role.replaceAll("_", " ")}</span>
        </Show>
      </div>

      <Show
        when={p().synthetase}
        fallback={
          <Show
            when={p().row?.control_label}
            fallback={
              <Show when={p().row} fallback={<p class="muted">{p().well} is not part of this plate's layout. Add it as a control or an empty well below.</p>}>
                <p class="muted">No synthetase in this well.</p>
              </Show>
            }
          >
            <h3 class="panel-h">Content</h3>
            <p class="mt0">{p().row!.control_label} <span class="muted">(wild-type reporter control, no synthetase)</span></p>
          </Show>
        }
      >
        {(s) => (
          <>
            <h3 class="panel-h">Synthetase</h3>
            <table class="panel-table">
              <tbody>
                <tr><td>Name</td><td><a href={href(`/synthetases/${s().id}`)}>{s().name}</a><Show when={s().is_wildtype}> <span class="badge-role">wt</span></Show></td></tr>
                <Show when={s().alias_names}><tr><td>Also called</td><td>{s().alias_names}</td></tr></Show>
                <tr><td>Organism</td><td><Show when={s().organism} fallback={<span class="muted">not recorded</span>}><Organism organism={s().organism} /></Show></td></tr>
                <tr><td>Scaffold</td><td>{s().scaffold_name}<Show when={s().scaffold_variant}> <span class="muted">({s().scaffold_variant})</span></Show></td></tr>
                <tr><td>Oligomeric state</td><td>{capitalize(s().oligomeric_state)}</td></tr>
                <tr><td>Mutations</td><td>{s().mutation_string}</td></tr>
                <tr><td>Sequence</td><td><Show when={s().sequence_length} fallback={<span class="muted">none on record</span>}>{s().sequence_length} aa</Show></td></tr>
                <Show when={s().lab_comments}><tr><td>Lab comments</td><td>{s().lab_comments}</td></tr></Show>
              </tbody>
            </table>
          </>
        )}
      </Show>

      <Show when={p().row && (p().row!.role === "path_control" || p().row!.role === "wt_control")}>
        <p class="fs-85">Used for <strong>{serves()}</strong>.</p>
      </Show>

      <Show when={p().reporters.length > 0}>
        <h3 class="panel-h">Reporters</h3>
        <table class="panel-table">
          <tbody>
            <For each={p().reporters}>
              {(r) => (
                <tr>
                  <td>{r.is_primary ? "Primary reporter" : "Secondary reporter"}</td>
                  <td>
                    <a href={href(`/reporters?reporter=${r.reporter_id}`)}>{r.reporter_name}</a>
                    <Show when={r.trna}>{(t) => <><br /><span class="muted">tRNA {t().lab_class ?? "?"}, {t().length} nt</span></>}</Show>
                  </td>
                </tr>
              )}
            </For>
          </tbody>
        </table>
      </Show>

      <Show when={p().row}>
        <h3 class="panel-h">Measurements ({p().measurements.length})</h3>
        <Show when={p().measurements.length > 0} fallback={<p class="muted fs-85">Never measured.</p>}>
          <table class="panel-table panel-measure">
            <thead><tr><th>Run</th><th>Substrate</th><th>Media</th><th>vs WT</th><th>vs no ncAA</th><th>In analysis</th></tr></thead>
            <tbody>
              <For each={p().measurements}>
                {(m) => (
                  <tr>
                    <td><a href={href(`/runs/${m.run_id}`)}>{m.run_date}</a></td>
                    <td>{m.substrate ?? "no ncAA"}</td>
                    <td>{m.media}</td>
                    <td>{fixed(m.relative_to_wt, 3)}</td>
                    <td>{fixed(m.relative_to_no_ncaa, 2)}</td>
                    <td><AnalysisState state={m.analysis} /></td>
                  </tr>
                )}
              </For>
            </tbody>
          </table>
        </Show>
      </Show>

      <p class="fs-85 mt8-only"><a href={href(`/plates/${props.plateId}/edit?well=${p().well}`)}>Change this well in the plate editor</a></p>
    </>
  );
}
