import { createMemo, For, Show } from "solid-js";
import { useSearchParams } from "@solidjs/router";
import { href } from "../router";
import { getJson } from "../lib/api";
import { createSort } from "../lib/sort";
import type { ReporterListItem, ReporterWorkspace } from "../lib/types";
import { Page } from "../components/Page";
import { Organism } from "../components/Organism";
import { Commas } from "../components/Bits";
import { PlasmidViewer } from "../components/plasmid/PlasmidViewer";
import { createViewer, type Viewer } from "../components/plasmid/viewer";

type List = { reporters: ReporterListItem[]; selected_id: number | null };

/** Three columns that fill the window: left the reporters and the selected one's details, middle its plasmid map and the sequence, right the features and the selected feature's details. */
export default function Reporters() {
  const [search, setSearch] = useSearchParams();
  const list = createMemo(() => getJson<List>("/api/ui/reporters"));
  const selectedId = () => {
    const wanted = Number(search.reporter);
    return list().reporters.some((r) => r.id === wanted) ? wanted : list().selected_id;
  };
  const workspace = createMemo(() => (selectedId() ? getJson<ReporterWorkspace>(`/api/ui/reporters/${selectedId()}`) : null));
  const sort = createSort(() => list().reporters, { name: (r) => r.name, wells: (r) => r.n_wells });
  const Th = (p: { key: string; title?: string; class?: string; children: any }) => (
    <th data-sort={p.key} title={p.title} class={`${p.class ?? ""} ${sort.headerClass(p.key) ?? ""}`.trim() || undefined} onClick={() => sort.toggle(p.key)}>{p.children}</th>
  );
  return (
    <Page>
      <div class="rp-layout">
        <section class="rp-cell rp-list" aria-label="Reporter plasmids">
          <div class="rp-cell-head"><h2>Reporter plasmids <span class="muted-xs">{list().reporters.length}</span></h2></div>
          <div class="rp-cell-body">
            <table class="sortable rp-table">
              <thead><tr><Th key="name">Name</Th><Th key="wells" class="num" title="wells on the plates that carry this reporter">Wells</Th></tr></thead>
              <tbody>
                <For each={sort.sorted()}>
                  {(r) => (
                    <tr id={`reporter-${r.id}`} class={["clickable", "reporter-row", { selected: r.id === selectedId() }]} onClick={() => setSearch({ reporter: String(r.id) })}>
                      <td>
                        <Show when={r.organism} fallback={<span class="rp-dot-none" />}>
                          <span class="org-dot rp-dot" style={{ "--organism-color": r.organism!.color }} title={`${r.organism!.name} (tRNA ${r.lab_class})`} />
                        </Show>
                        {r.name}
                        <Show when={!r.plasmid_map_id}> <span class="muted-xs" title="no plasmid map file is linked">(no map)</span></Show>
                      </td>
                      <td class="num">{r.n_wells}</td>
                    </tr>
                  )}
                </For>
              </tbody>
            </table>
          </div>
        </section>
        <div id="rp-workspace" class="rp-workspace">
          <Show when={workspace()} keyed fallback={<section class="rp-cell rp-info"><p class="muted">No reporter plasmids.</p></section>}>
            {(ws) => <Workspace ws={ws} />}
          </Show>
        </div>
      </div>
    </Page>
  );
}

function Workspace(props: { ws: ReporterWorkspace }) {
  const viewer = props.ws.viewer ? createViewer(props.ws.viewer) : null;
  return (
    <>
      <Info ws={props.ws} viewer={viewer} />
      <Show when={viewer} fallback={<><section class="rp-cell rp-middle"><p class="muted">No plasmid map file is linked to this reporter.</p></section><section class="rp-cell rp-right" /></>}>
        {(v) => <PlasmidViewer viewer={v()} name={props.ws.reporter.name} />}
      </Show>
    </>
  );
}

function Info(props: { ws: ReporterWorkspace; viewer: Viewer | null }) {
  const r = () => props.ws.reporter;
  const m = () => props.ws.map;
  return (
    <section class="rp-cell rp-info" data-reporter-id={r().id} aria-label="Reporter details">
      <div class="rp-cell-head">
        <h2>
          <Show when={r().organism}><span class="org-dot rp-dot" style={{ "--organism-color": r().organism!.color }} title={r().organism!.name} /></Show>
          {r().name}
        </h2>
      </div>
      <div class="rp-cell-body fs-85">
        <Show when={r().description}><p class="mt0">{r().description}</p></Show>
        <Show when={r().notes}><p class="muted">{r().notes}</p></Show>
        <table class="pm-facts">
          <tbody>
            <Show when={r().aliases.length > 0}><tr><td class="muted">Also called</td><td>{r().aliases.join(", ")}</td></tr></Show>
            <Show when={r().plasmid_list_id}><tr><td class="muted">Plasmid list</td><td>{r().plasmid_list_id}</td></tr></Show>
            <tr><td class="muted">Organism</td><td>{r().organism?.name ?? "—"}</td></tr>
            <tr>
              <td class="muted">tRNA</td>
              <td>
                <Show when={r().trna} fallback="—">
                  {(t) => (
                    <>
                      {t().lab_class ?? "?"}, {t().length} nt{" "}
                      <Show when={r().trna_verified !== null}>
                        <Show when={r().trna_verified} fallback={<span class="pill not-tried" title="not compared with the PylT of the synthetase maps">not checked</span>}>
                          <span class="pill tried" title="the tRNA was compared with the Mb / Ma PylT of the synthetase maps">checked</span>
                        </Show>
                      </Show>
                      <Show when={r().trna_feature_name && props.viewer}>
                        <br /><span class="muted">feature</span>{" "}
                        <a href="#" class="pm-select-name" onClick={(e) => { e.preventDefault(); props.viewer!.selectByName(r().trna_feature_name!); }}>{r().trna_feature_name}</a>
                      </Show>
                      <details><summary class="clickable muted fs-80">sequence</summary><span class="mono fs-75">{t().sequence}</span></details>
                    </>
                  )}
                </Show>
              </td>
            </tr>
            <tr>
              <td class="muted">Wells</td>
              <td>{r().n_wells}<Show when={props.ws.plates.length > 0}> <span class="muted">on</span> <For each={props.ws.plates}>{(p) => <><span class="badge-role">{p}</span>{" "}</>}</For></Show></td>
            </tr>
            <Show when={m()}>
              {(map) => (
                <>
                  <tr><td class="muted">Size</td><td>{map().bp.toLocaleString("en-US")} bp, {map().topology ?? "topology unknown"}</td></tr>
                  <tr><td class="muted">Annotated</td><td>{map().n_features} features, {map().n_primers} primers</td></tr>
                  <Show when={props.ws.shared_with.length > 0}>
                    <tr><td class="muted">Same map as</td><td><Commas items={props.ws.shared_with}>{(s) => <a href={href(`/reporters?reporter=${s.id}`)}>{s.name}</a>}</Commas></td></tr>
                  </Show>
                  <tr>
                    <td class="muted">Map file</td>
                    <td class="mono fs-75">
                      {map().path}<Show when={r().map_confidence}> <span class="muted">(match: {r().map_confidence})</span></Show>
                      <Show when={map().mtime}><br /><span class="muted">file date {map().mtime}</span></Show>
                    </td>
                  </tr>
                </>
              )}
            </Show>
          </tbody>
        </table>
      </div>
    </section>
  );
}
