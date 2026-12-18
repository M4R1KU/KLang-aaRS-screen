import { createMemo, For, Show } from "solid-js";
import { useParams } from "@solidjs/router";
import { href } from "../router";
import { getJson } from "../lib/api";
import type { ReferencePage } from "../lib/types";
import { Page } from "../components/Page";
import { Commas } from "../components/Bits";

export default function ReferenceDetail() {
  const params = useParams();
  const data = createMemo(() => getJson<ReferencePage>(`/api/ui/references/${params.id}`));
  return (
    <Page>
      <p><a href={href("/references")}>← All references</a></p>
      <h1>Reference {data().id}</h1>
      <p class="subtitle">{data().citation_type.replaceAll("_", " ")}<Show when={data().accession}> · {data().accession}</Show></p>
      <div class="card">
        <p class="mt0">{data().citation_text}</p>
        <Show when={data().url_or_doi}><p><a href={data().url_or_doi!} target="_blank">{data().url_or_doi}</a></p></Show>
      </div>
      <Show when={data().synthetases.length > 0}>
        <div class="card">
          <h2>Synthetases ({data().synthetases.length})</h2>
          <table>
            <thead><tr><th>Synthetase</th><th>Role</th></tr></thead>
            <tbody><For each={data().synthetases}>{(s) => <tr><td><a href={href(`/synthetases/${s.id}`)}>{s.name}</a></td><td>{s.role ?? "—"}</td></tr>}</For></tbody>
          </table>
        </div>
      </Show>
      <Show when={data().substrates.length > 0}>
        <div class="card">
          <h2>Substrates ({data().substrates.length})</h2>
          <p class="m0"><Commas items={data().substrates}>{(s) => <a href={href(`/substrates/${s.id}`)}>{s.label}</a>}</Commas></p>
        </div>
      </Show>
    </Page>
  );
}
