import { createMemo, For, isPending, Show } from "solid-js";
import { useSearchParams } from "@solidjs/router";
import { href } from "../router";
import { getJson } from "../lib/api";
import { createSort } from "../lib/sort";
import { stable } from "../lib/stable";
import type { SynthetaseList } from "../lib/types";
import { Page } from "../components/Page";
import { Organism } from "../components/Organism";
import { PlateDot } from "../components/PlateColor";

const FILTERS = ["q", "scaffold", "group", "sequence", "plasmid_map"] as const;

export default function Synthetases() {
  const [search, setSearch] = useSearchParams();
  const data = createMemo(() => getJson<SynthetaseList>("/api/ui/synthetases", Object.fromEntries(FILTERS.map((key) => [key, search[key]]))));
  const updating = () => isPending(() => data());
  const scaffolds = stable(() => data().scaffolds);
  const groupKinds = stable(() => data().group_kinds);

  let timer: ReturnType<typeof setTimeout> | undefined;
  const typed = (value: string) => {
    clearTimeout(timer);
    timer = setTimeout(() => setSearch({ q: value }), 200);
  };

  return (
    <Page>
      <div class="page-header">
        <h1>Synthetases</h1>
        <div class="header-actions">
          <a href={href("/synthetases/atlas")}>
            <button type="button" title="The synthetases as dots, placed by the similarity of their sequences as seen by the protein language model ESMC">Atlas</button>
          </a>
          <a href={href("/synthetases/mutation-map")}>
            <button type="button" title="Every mutation of every synthetase, one map per parent scaffold">Mutation maps</button>
          </a>
        </div>
      </div>
      <p class="subtitle">
        {data().items.length} of {data().total} synthetases<Show when={updating()}> <span class="muted">· updating…</span></Show>
      </p>

      <div class="toolbar">
        <input type="search" name="q" placeholder="Search name, alias, mutation (e.g. M241F)..." value={search.q ?? ""} onInput={(e) => typed(e.currentTarget.value)} />
        <select name="scaffold" value={search.scaffold ?? ""} onChange={(e) => setSearch({ scaffold: e.currentTarget.value })}>
          <option value="">Scaffold: any</option>
          <For each={scaffolds()}>{(s) => <option value={String(s.id)}>{s.name}{s.organism ? ` (${s.organism})` : ""}</option>}</For>
        </select>
        <select name="group" value={search.group ?? ""} onChange={(e) => setSearch({ group: e.currentTarget.value })}>
          <option value="">Group: any</option>
          <For each={groupKinds()}>{(g) => <option value={g.kind}>In a group: {g.text.toLowerCase()}</option>}</For>
        </select>
        <select name="sequence" value={search.sequence ?? ""} onChange={(e) => setSearch({ sequence: e.currentTarget.value })}>
          <option value="">Sequence: any</option>
          <option value="yes">Has a sequence</option>
          <option value="no">No sequence</option>
        </select>
        <select name="plasmid_map" value={search.plasmid_map ?? ""} onChange={(e) => setSearch({ plasmid_map: e.currentTarget.value })}
                title="a plasmid map of the synthetase itself (reporter plasmids do not count)">
          <option value="">Plasmid map: any</option>
          <option value="yes">Has a plasmid map</option>
          <option value="no">No plasmid map</option>
        </select>
      </div>

      <SynthetaseTable items={data().items} />
    </Page>
  );
}

function SynthetaseTable(props: { items: SynthetaseList["items"] }) {
  const sort = createSort(() => props.items, {
    name: (s) => s.name,
    scaffold: (s) => s.scaffold_name,
    organism: (s) => s.organism?.name,
    mutations: (s) => s.mutation_string,
    plates: (s) => s.plates.map((p) => p.label).join(", "),
    tried: (s) => s.tried,
  });
  const Th = (p: { key: string; children: any }) => (
    <th data-sort={p.key} class={sort.headerClass(p.key)} onClick={() => sort.toggle(p.key)}>{p.children}</th>
  );
  return (
    <div class="table-scroll">
      <table class="sortable">
        <thead>
          <tr>
            <Th key="name">Name</Th><Th key="scaffold">Scaffold</Th><Th key="organism">Organism</Th>
            <Th key="mutations">Mutations</Th><Th key="plates">Plates</Th><Th key="tried">Substrates tried</Th>
          </tr>
        </thead>
        <tbody>
          <For each={sort.sorted()} fallback={<tr><td class="empty-row" colspan="6">No synthetases match.</td></tr>}>
            {(s) => (
              <tr>
                <td>
                  <a href={href(`/synthetases/${s.id}`)}>{s.name}</a>
                  <Show when={s.is_wildtype}> <span class="badge-role">wt</span></Show>
                  <Show when={!s.has_sequence}> <span class="badge-role" title="this synthetase has no protein sequence">no sequence</span></Show>
                </td>
                <td>{s.scaffold_name}</td>
                <td><Show when={s.organism}><Organism organism={s.organism} /></Show></td>
                <td>{s.mutation_string}</td>
                <td>
                  <For each={s.plates}>{(p) => <><a href={href(`/plates/${p.id}`)}><span class="badge-role"><PlateDot color={p.color} />{p.label}</span></a>{" "}</>}</For>
                </td>
                <td>{s.tried}</td>
              </tr>
            )}
          </For>
        </tbody>
      </table>
    </div>
  );
}
