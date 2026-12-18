import { createMemo, For, Show } from "solid-js";
import { useParams } from "@solidjs/router";
import { href } from "../router";
import { getJson } from "../lib/api";
import { createSort } from "../lib/sort";
import type { PlasmidMapPage } from "../lib/types";
import { Page } from "../components/Page";
import { Commas } from "../components/Bits";
import { PlasmidViewer } from "../components/plasmid/PlasmidViewer";
import { createViewer } from "../components/plasmid/viewer";

/** A plasmid map (a synthetase's, or any other) in the layout of the reporters page: left the synthetases whose sequence the map encodes and the map file's details; the rest is the shared viewer. */
export default function PlasmidMap() {
  const params = useParams();
  const data = createMemo(() => getJson<PlasmidMapPage>(`/api/ui/plasmid-maps/${params.id}`));
  return (
    <Page>
      <Show when={data()} keyed>{(page) => <Content page={page} />}</Show>
    </Page>
  );
}

function Content(props: { page: PlasmidMapPage }) {
  const page = props.page;
  const viewer = createViewer(page.viewer);
  const sort = createSort(() => page.synthetases, { name: (s) => s.name, primary: (s) => (s.is_primary ? 0 : 1) });
  const Th = (p: { key: string; title?: string; children: any }) => <th data-sort={p.key} title={p.title} class={sort.headerClass(p.key)} onClick={() => sort.toggle(p.key)}>{p.children}</th>;
  const m = page.map;
  return (
    <div class="rp-layout">
      <section class="rp-cell rp-list" aria-label="Synthetases">
        <div class="rp-cell-head"><h2>Synthetases <span class="muted-xs">{page.synthetases.length}</span></h2></div>
        <div class="rp-cell-body">
          <Show when={page.synthetases.length > 0} fallback={<p class="muted fs-85">No synthetase refers to this map.</p>}>
            <table class="sortable rp-table">
              <thead><tr><Th key="name">Name</Th><Th key="primary" title="the synthetase's sequence was read from this map">Source</Th></tr></thead>
              <tbody>
                <For each={sort.sorted()}>
                  {(s) => (
                    <tr>
                      <td><span class="org-dot rp-dot" style={{ "--organism-color": s.organism?.color ?? "#D9D5D2" }} title={s.organism?.name ?? "organism unknown"} /><a href={href(`/synthetases/${s.id}`)}>{s.name}</a></td>
                      <td>
                        <Show when={s.is_primary} fallback={<span class="muted-xs" title="the map's aaRS ORF equals the synthetase's sequence">same ORF</span>}>
                          <span class="pill tried" title="the synthetase's sequence was read from this map">primary</span>
                        </Show>
                      </td>
                    </tr>
                  )}
                </For>
              </tbody>
            </table>
          </Show>
        </div>
      </section>
      <div id="rp-workspace" class="rp-workspace">
        <section class="rp-cell rp-info" aria-label="Plasmid map details">
          <div class="rp-cell-head"><h2>{page.name}</h2></div>
          <div class="rp-cell-body fs-85">
            <table class="pm-facts">
              <tbody>
                <tr><td class="muted">Size</td><td>{m.bp.toLocaleString("en-US")} bp, {m.topology ?? "topology unknown"}</td></tr>
                <tr><td class="muted">Annotated</td><td>{m.n_features} features, {m.n_primers} primers</td></tr>
                <Show when={page.reporters.length > 0}>
                  <tr><td class="muted">Reporter</td><td><Commas items={page.reporters}>{(r) => <a href={href(`/reporters?reporter=${r.id}`)}>{r.name}</a>}</Commas></td></tr>
                </Show>
                <tr><td class="muted">Map file</td><td class="mono fs-75">{m.path}<Show when={m.mtime}><br /><span class="muted">file date {m.mtime}</span></Show></td></tr>
                <For each={m.properties}>{(p) => <tr><td class="muted">{p.name}</td><td>{p.value ?? "—"}</td></tr>}</For>
              </tbody>
            </table>
          </div>
        </section>
        <PlasmidViewer viewer={viewer} name={page.name} />
      </div>
    </div>
  );
}
