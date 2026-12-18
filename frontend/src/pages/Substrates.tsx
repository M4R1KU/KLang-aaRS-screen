import { createMemo, createSignal, For, isPending, Show } from "solid-js";
import { useSearchParams } from "@solidjs/router";
import { href } from "../router";
import { getJson } from "../lib/api";
import { createSort } from "../lib/sort";
import { stable } from "../lib/stable";
import { fixed } from "../lib/format";
import type { SubstrateList } from "../lib/types";
import { Page } from "../components/Page";
import { PlateBadge } from "../components/PlateColor";

const FILTERS = ["q", "tried", "ordering_tier"] as const;
const STORAGE_KEY = "substrates.showStructureCol";

function storedShowStructures(): boolean {
  try {
    return localStorage.getItem(STORAGE_KEY) !== "0";
  } catch {
    return true;
  }
}

export default function Substrates() {
  const [search, setSearch] = useSearchParams();
  const data = createMemo(() => getJson<SubstrateList>("/api/ui/substrates", Object.fromEntries(FILTERS.map((key) => [key, search[key]]))));
  const updating = () => isPending(() => data());
  const tiers = stable(() => data().ordering_tiers);
  const [showStructures, setShowStructures] = createSignal(storedShowStructures());

  let timer: ReturnType<typeof setTimeout> | undefined;
  const typed = (value: string) => {
    clearTimeout(timer);
    timer = setTimeout(() => setSearch({ q: value }), 200);
  };
  const toggleStructures = (show: boolean) => {
    setShowStructures(show);
    try {
      localStorage.setItem(STORAGE_KEY, show ? "1" : "0");
    } catch {
      /* private mode: the choice is just not remembered */
    }
  };

  return (
    <Page>
      <h1>Substrates</h1>
      <p class="subtitle">
        {data().items.length} of {data().total} candidate substrates<Show when={updating()}> <span class="muted">· updating…</span></Show>
      </p>
      <div class="toolbar">
        <input type="search" name="q" placeholder="Search name, abbreviation, CAS..." value={search.q ?? ""} onInput={(e) => typed(e.currentTarget.value)} />
        <select name="tried" value={search.tried ?? ""} onChange={(e) => setSearch({ tried: e.currentTarget.value })}>
          <option value="">Tried: any</option>
          <option value="true">Already tried</option>
          <option value="false">Not tried yet</option>
        </select>
        <select name="ordering_tier" value={search.ordering_tier ?? ""} onChange={(e) => setSearch({ ordering_tier: e.currentTarget.value })}>
          <option value="">Ordering tier: any</option>
          <For each={tiers()}>{(tier) => <option value={tier}>{tier}</option>}</For>
        </select>
        <label class="checkbox-toggle">
          <input type="checkbox" checked={showStructures()} onChange={(e) => toggleStructures(e.currentTarget.checked)} />
          Show structures
        </label>
      </div>
      <SubstrateTable items={data().items} showStructures={showStructures()} />
    </Page>
  );
}

function SubstrateTable(props: { items: SubstrateList["items"]; showStructures: boolean }) {
  const sort = createSort(() => props.items, {
    abbreviation: (s) => s.abbreviation,
    full_name: (s) => s.full_name,
    derived_from: (s) => s.derived_from,
    cas: (s) => s.cas_number,
    price: (s) => s.price_chf_per_g,
    ordering_tier: (s) => s.ordering_tier,
    tried: (s) => s.plates.length,
  });
  const Th = (p: { key: string; children: any }) => (
    <th data-sort={p.key} class={sort.headerClass(p.key)} onClick={() => sort.toggle(p.key)}>{p.children}</th>
  );
  return (
    <div class="table-scroll">
      <table id="substrate-table" class={props.showStructures ? "sortable" : "sortable hide-structure-col"}>
        <thead>
          <tr>
            <th class="col-structure">Structure</th>
            <Th key="abbreviation">Abbreviation</Th><Th key="full_name">Full name</Th><Th key="derived_from">Derived from</Th>
            <Th key="cas">CAS</Th><Th key="price">Price</Th><Th key="ordering_tier">Ordering tier</Th><Th key="tried">Tried on</Th>
          </tr>
        </thead>
        <tbody>
          <For each={sort.sorted()} fallback={<tr><td class="empty-row" colspan="8">No substrates match.</td></tr>}>
            {(s) => (
              <tr>
                <td class="col-structure">
                  <Show when={s.structure_image_path}>
                    <a href={href(`/substrates/${s.id}`)}><img class="structure-thumb" src={`/structures/${s.structure_image_path}`} alt="" /></a>
                  </Show>
                </td>
                <td><a href={href(`/substrates/${s.id}`)}>{s.abbreviation ?? "—"}</a></td>
                <td><a href={href(`/substrates/${s.id}`)}>{s.full_name}</a></td>
                <td>{s.derived_from?.replaceAll("_", " ") ?? ""}</td>
                <td>{s.cas_number ?? ""}</td>
                <td>{s.price_chf_per_g ? `${fixed(s.price_chf_per_g, 2)} CHF/g` : "—"}</td>
                <td>{s.ordering_tier ?? ""}</td>
                <td class="nowrap">
                  <For each={s.plates} fallback={<span class="pill not-tried">not tried</span>}>
                    {(b) => <><PlateBadge color={b.color} label={b.label} title={b.title} />{" "}</>}
                  </For>
                </td>
              </tr>
            )}
          </For>
        </tbody>
      </table>
    </div>
  );
}
