import { createMemo, createSignal, For, Show } from "solid-js";
import { href } from "../router";
import { getJson } from "../lib/api";
import { createSort } from "../lib/sort";
import type { MutationMap, MutationMaps } from "../lib/types";
import { Page } from "../components/Page";
import { Organism } from "../components/Organism";

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

/** The mutation maps, laid out like the admin page: the parent scaffolds in a list on the left, the map of the chosen one on the right. The map fills the height of the window and is the
 *  only thing that scrolls (both ways, its header and name columns stay), so the page itself does not scroll as well. */
export default function MutationMapPage() {
  const data = createMemo(() => getJson<MutationMaps>("/api/ui/mutation-map"));
  return (
    <Page>
      <Maps data={data()} />
    </Page>
  );
}

function Maps(props: { data: MutationMaps }) {
  const [chosen, setChosen] = createSignal(location.hash.replace(/^#scaffold-/, ""));
  const current = () => props.data.maps.find((m) => String(m.scaffold.id) === chosen()) ?? props.data.maps[0];
  const choose = (id: number, event: Event) => {
    event.preventDefault();
    setChosen(String(id));
    history.replaceState(null, "", `#scaffold-${id}`);
  };
  return (
    <div class="mm-page">
      <div class="mm-head">
        <p><a href={href("/synthetases")}>← All synthetases</a></p>
        <h1>Mutation maps</h1>
        <p class="subtitle">One map per parent scaffold: the scaffolds have different background sequences, so positions are only comparable inside one map.</p>
      </div>
      <div class="mm-layout">
        <nav class="admin-list mm-list" aria-label="Parent scaffolds">
          <div class="admin-group">Parent scaffolds</div>
          <For each={props.data.maps}>
            {(m) => (
              <a href={`#scaffold-${m.scaffold.id}`} class={current() === m ? "admin-item active" : "admin-item"} onClick={(e) => choose(m.scaffold.id, e)}>
                <span class="status-dot" style={{ background: m.scaffold.organism?.color ?? "var(--border)" }} />
                <span class="admin-item-title">{m.scaffold.name}</span>
                <Show when={m.n_mismatches > 0}><span class="mm-warn" title={`${plural(m.n_mismatches, "mutation")} not agreeing with the stored sequences`}>!</span></Show>
                <span class="admin-item-when">{m.rows.length}</span>
              </a>
            )}
          </For>
          <details class="mm-help">
            <summary>How to read a map</summary>
            <p class="muted fs-85">
              A column is a mutated position (wild-type residue above, the number in the scaffold's numbering below, then how many synthetases mutate it); a row is a synthetase.
            </p>
            <div class="mm-legend mm-legend-stack">
              <For each={props.data.class_labels}>{(c) => <span><i class={`mm-cell mm-aa-${c.key}`}>X</i> {c.text}</span>}</For>
              <span><i class="mm-cell mm-aa-polar">X</i> designed mutation</span>
              <span><i class="mm-cell mm-aa-polar mm-bg">X</i> background mutation (the lab writes it in brackets)</span>
              <span><i class="mm-cell mm-aa-polar mm-bad">X</i> does not agree with the stored sequences (hover)</span>
            </div>
          </details>
        </nav>
        <div class="mm-main">
          <Show when={current()}>{(m) => <ScaffoldSection map={m()} />}</Show>
        </div>
      </div>
    </div>
  );
}

function ScaffoldSection(props: { map: MutationMap }) {
  const m = () => props.map;
  const hasColumns = () => m().columns.length > 0 || m().loop_columns.length > 0;
  const loopKey = (loop: [number, number]) => `${loop[0]}-${loop[1]}`;
  const sort = createSort(() => m().rows, { name: (r) => r.name, n: (r) => r.total });
  const Th = (p: { key: string; title?: string; class: string; children: any }) => (
    <th class={`${p.class} ${sort.headerClass(p.key) ?? ""}`.trim()} data-sort={p.key} title={p.title} onClick={() => sort.toggle(p.key)}>{p.children}</th>
  );
  return (
    <section class="mm-section">
      <h2>{m().scaffold.name}<Show when={m().scaffold.organism}> <span class="fs-85"><Organism organism={m().scaffold.organism} /></span></Show></h2>
      <p class="muted fs-85">
        {plural(m().rows.length, "synthetase")} · {plural(m().n_mutations, "mutation")} at {plural(m().columns.length, "position")}
        <Show when={m().loop_columns.length > 0}> · {plural(m().loop_columns.length, "loop swap region")}</Show>
        {" "}· background sequence:{" "}
        <Show when={m().reference_name} fallback="none (no wild-type synthetase with a sequence), so the wild-type residue is the one the mutations record">
          {m().reference_name} ({m().reference_length} aa, the scaffold's wild-type synthetase)
        </Show>
        <Show when={m().n_mismatches > 0}>
          {" "}· <span class="mm-warn">{plural(m().n_mismatches, "mutation")} {m().n_mismatches === 1 ? "does" : "do"} not agree with the stored sequences (dashed)</span>
        </Show>
      </p>
      <Show when={hasColumns()} fallback={<p class="muted">No synthetase of this scaffold has a mutation.</p>}>
        <div class="mm-trackwrap" innerHTML={m().track} />
        <div class="table-scroll mm-scroll">
          <table class="mm-table sortable">
            <thead>
              <tr>
                <Th key="name" class="mm-name">Synthetase</Th>
                <Th key="n" class="mm-total" title="mutations (+ loop swaps)">n</Th>
                <For each={m().columns}>
                  {(c) => <th class="mm-col" title={c.tooltip}><span class="mm-wt">{c.wildtype ?? "?"}</span><span class="mm-pos">{c.position}</span><span class="mm-n">{c.n}</span></th>}
                </For>
                <For each={m().loop_columns}>
                  {(l) => <th class="mm-col mm-loopcol" title={`loop swap ${loopKey(l)}`}><span class="mm-wt">loop</span><span class="mm-pos">{l[0]}–{l[1]}</span></th>}
                </For>
              </tr>
            </thead>
            <tbody>
              <For each={sort.sorted()}>
                {(row) => (
                  <tr>
                    <td class="mm-name">
                      <a href={href(`/synthetases/${row.synthetase_id}`)}>{row.name}</a>
                      <Show when={row.is_wildtype} fallback={<Show when={!row.has_sequence}> <span class="muted" title="no sequence on record">?</span></Show>}> <span class="badge-role">wt</span></Show>
                    </td>
                    <td class="mm-total">{row.total}</td>
                    <For each={m().columns}>
                      {(c) => {
                        const cell = row.cells[String(c.position)];
                        return cell ? (
                          <td class={`mm-cell mm-aa-${cell.class}${cell.designed ? "" : " mm-bg"}${cell.mismatch ? " mm-bad" : ""}`}
                              title={`${row.name}: ${c.wildtype ?? "?"}${c.position}${cell.mutant} (${cell.designed ? "designed" : "background"})${cell.note ? ` - ${cell.note}` : ""}`}>{cell.mutant}</td>
                        ) : <td class="mm-empty" />;
                      }}
                    </For>
                    <For each={m().loop_columns}>
                      {(l) => {
                        const motif = row.loops[loopKey(l)];
                        return motif !== undefined
                          ? <td class="mm-cell mm-loopcell" title={`${row.name}: loop ${l[0]}-${l[1]} replaced by ${motif}`}>{motif}</td>
                          : <td class="mm-empty mm-loopcol" />;
                      }}
                    </For>
                  </tr>
                )}
              </For>
            </tbody>
          </table>
        </div>
      </Show>
    </section>
  );
}
