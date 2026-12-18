import { createMemo, For, isPending, Show } from "solid-js";
import { useSearchParams } from "@solidjs/router";
import { href } from "../router";
import { getJson } from "../lib/api";
import { createSort } from "../lib/sort";
import { stable } from "../lib/stable";
import type { ReferenceList } from "../lib/types";
import { Page } from "../components/Page";

export default function References() {
  const [search, setSearch] = useSearchParams();
  const data = createMemo(() => getJson<ReferenceList>("/api/ui/references", { q: search.q, citation_type: search.citation_type }));
  const updating = () => isPending(() => data());
  const types = stable(() => data().citation_types);
  let timer: ReturnType<typeof setTimeout> | undefined;
  const typed = (value: string) => {
    clearTimeout(timer);
    timer = setTimeout(() => setSearch({ q: value }), 200);
  };
  return (
    <Page>
      <h1>References</h1>
      <p class="subtitle">{data().items.length} of {data().total} references<Show when={updating()}> <span class="muted">· updating…</span></Show></p>
      <div class="toolbar">
        <input type="search" name="q" placeholder="Search citation, DOI, accession..." value={search.q ?? ""} onInput={(e) => typed(e.currentTarget.value)} />
        <select name="citation_type" value={search.citation_type ?? ""} onChange={(e) => setSearch({ citation_type: e.currentTarget.value })}>
          <option value="">Type: any</option>
          <For each={types()}>{(t) => <option value={t}>{t.replaceAll("_", " ")}</option>}</For>
        </select>
      </div>
      <ReferenceTable items={data().items} />
    </Page>
  );
}

function ReferenceTable(props: { items: ReferenceList["items"] }) {
  const sort = createSort(() => props.items, {
    citation: (r) => r.citation_text,
    type: (r) => r.citation_type,
    synthetases: (r) => r.n_synthetases,
    substrates: (r) => r.n_substrates,
  });
  const Th = (p: { key: string; children: any }) => (
    <th data-sort={p.key} class={sort.headerClass(p.key)} onClick={() => sort.toggle(p.key)}>{p.children}</th>
  );
  return (
    <div class="table-scroll">
      <table class="sortable">
        <thead><tr><Th key="citation">Citation</Th><Th key="type">Type</Th><Th key="synthetases">Synthetases</Th><Th key="substrates">Substrates</Th></tr></thead>
        <tbody>
          <For each={sort.sorted()} fallback={<tr><td class="empty-row" colspan="4">No references match.</td></tr>}>
            {(r) => (
              <tr>
                <td>
                  <a href={href(`/references/${r.id}`)}>{r.citation_text}</a>
                  <Show when={r.url_or_doi}> <a href={r.url_or_doi!} target="_blank" title="open">↗</a></Show>
                  <Show when={r.accession}> <span class="muted">{r.accession}</span></Show>
                </td>
                <td>{r.citation_type.replaceAll("_", " ")}</td>
                <td>{r.n_synthetases || ""}</td>
                <td>{r.n_substrates || ""}</td>
              </tr>
            )}
          </For>
        </tbody>
      </table>
    </div>
  );
}
