import { createMemo, For, Show } from "solid-js";
import { useNavigate, useSearchParams } from "@solidjs/router";
import { href } from "../router";
import { getJson } from "../lib/api";
import { createSort } from "../lib/sort";
import type { PlateListItem } from "../lib/types";
import { Page } from "../components/Page";
import { PlateMini } from "../components/PlateMini";
import { PlateDot } from "../components/PlateColor";

const FILTERS = ["q", "owner", "kind", "upload", "ready"] as const;
const NO_OWNER = "none"; // the value of the owner filter for the plates that have none

export default function Plates() {
  const [search, setSearch] = useSearchParams();
  const plates = createMemo(() => getJson<PlateListItem[]>("/api/ui/plates"));
  const view = () => (search.view === "table" ? "table" : "cards"); // cards are the default
  const owners = () => [...new Set(plates().map((p) => p.owner).filter((o): o is string => !!o))].sort((a, b) => a.localeCompare(b));
  const hasUnowned = () => plates().some((p) => !p.owner);

  const shown = createMemo(() => {
    const q = String(search.q ?? "").trim().toLowerCase();
    return plates().filter((p) => {
      if (q && ![p.name, p.abbreviation, p.owner].some((text) => text?.toLowerCase().includes(q))) return false;
      if (search.owner && (search.owner === NO_OWNER ? !!p.owner : p.owner !== search.owner)) return false;
      if (search.kind === "cryostock" && !p.is_cryostock) return false;
      if (search.kind === "other" && p.is_cryostock) return false;
      if (search.upload === "offered" && !p.show_in_upload) return false;
      if (search.upload === "hidden" && p.show_in_upload) return false;
      if (search.ready === "ready" && p.problems.length > 0) return false;
      if (search.ready === "not_ready" && p.problems.length === 0) return false;
      return true;
    });
  });
  const filtered = () => FILTERS.some((key) => search[key]);
  let timer: ReturnType<typeof setTimeout> | undefined;
  const typed = (value: string) => {
    clearTimeout(timer);
    timer = setTimeout(() => setSearch({ q: value || undefined }), 200);
  };
  const setView = (next: "cards" | "table") => setSearch({ view: next === "table" ? "table" : undefined });

  return (
    <Page>
      <div class={view() === "table" ? "plates-page plates-wide" : "plates-page"}>
        <div class="page-header">
          <h1>Plates</h1>
          <a class="edit-button" href={href("/plates/new")}><button type="button">+ New plate</button></a>
        </div>
        <p class="subtitle">{shown().length} of {plates().length} plate{plates().length === 1 ? "" : "s"}</p>
        <div class="toolbar">
          <input type="search" name="q" placeholder="Search name, abbreviation, owner..." value={search.q ?? ""} onInput={(e) => typed(e.currentTarget.value)} />
          <select name="owner" value={search.owner ?? ""} onChange={(e) => setSearch({ owner: e.currentTarget.value || undefined })}>
            <option value="">Owner: any</option>
            <For each={owners()}>{(o) => <option value={o}>{o}</option>}</For>
            <Show when={hasUnowned()}><option value={NO_OWNER}>no owner</option></Show>
          </select>
          <select name="kind" value={search.kind ?? ""} onChange={(e) => setSearch({ kind: e.currentTarget.value || undefined })}>
            <option value="">Plates: all</option>
            <option value="cryostock">Cryostock plates</option>
            <option value="other">Other plates</option>
          </select>
          <select name="upload" value={search.upload ?? ""} onChange={(e) => setSearch({ upload: e.currentTarget.value || undefined })}>
            <option value="">Upload form: any</option>
            <option value="offered">Offered</option>
            <option value="hidden">Not offered</option>
          </select>
          <select name="ready" value={search.ready ?? ""} onChange={(e) => setSearch({ ready: e.currentTarget.value || undefined })}>
            <option value="">Ready for upload: any</option>
            <option value="ready">Ready</option>
            <option value="not_ready">Not ready</option>
          </select>
          <Show when={filtered()}>
            <button type="button" class="secondary" onClick={() => setSearch(Object.fromEntries(FILTERS.map((key) => [key, undefined])))}>Clear filters</button>
          </Show>
          <div class="view-toggle" role="group" aria-label="View">
            <button type="button" class={view() === "cards" ? "on" : ""} aria-pressed={view() === "cards" ? "true" : "false"} onClick={() => setView("cards")}>Cards</button>
            <button type="button" class={view() === "table" ? "on" : ""} aria-pressed={view() === "table" ? "true" : "false"} onClick={() => setView("table")}>Table</button>
          </div>
        </div>
        <Show when={view() === "cards"} fallback={<PlateTable items={shown()} />}>
          <div class="plates-grid">
            <For each={shown()} fallback={<p class="muted">No plates match.</p>}>
              {(p) => (
                <a class="plate-tile" href={href(`/plates/${p.id}`)} style={{ "--plate-color": p.color }}>
                  <PlateMini cells={p.cells} animate={false} />
                  <h2>
                    {p.name}
                    <Show when={p.abbreviation}> <span class="badge-role" title="the token of the run folder names">{p.abbreviation}</span></Show>
                  </h2>
                  <p class="subtitle m0">
                    {p.format}-well · {p.n_wells} wells · {p.n_runs} run(s) uploaded<Show when={p.last_run}> · last {p.last_run}</Show>{p.is_cryostock ? "" : " · not a cryostock plate"}{p.show_in_upload ? "" : " · not offered in the upload form"}
                  </p>
                  <Show when={p.owner}><p class="subtitle m0">owner {p.owner}</p></Show>
                  <Show when={p.problems.length > 0}><p class="pp-problem m0" title={p.problems.join("; ")}>⚠ not ready for an upload: {p.problems[0]}</p></Show>
                </a>
              )}
            </For>
          </div>
        </Show>
      </div>
    </Page>
  );
}

function PlateTable(props: { items: PlateListItem[] }) {
  const navigate = useNavigate();
  const sort = createSort(() => props.items, {
    name: (p) => p.name,
    abbreviation: (p) => p.abbreviation,
    owner: (p) => p.owner,
    wells: (p) => p.n_wells,
    runs: (p) => p.n_runs,
    last: (p) => p.last_run,
    cryostock: (p) => (p.is_cryostock ? 1 : 0),
    upload: (p) => (p.show_in_upload ? 1 : 0),
    ready: (p) => (p.problems.length === 0 ? 1 : 0),
  });
  const Th = (p: { key: string; children: any }) => (
    <th data-sort={p.key} class={sort.headerClass(p.key)} onClick={() => sort.toggle(p.key)}>{p.children}</th>
  );
  // a click anywhere on the row opens the plate; a link in the row keeps its own target
  const open = (id: number) => (event: MouseEvent) => {
    if ((event.target as HTMLElement).closest("a")) return;
    navigate(href(`/plates/${id}`));
  };
  return (
    <div class="table-scroll">
      <table class="sortable runs-table">
        <thead>
          <tr>
            <th class="col-plate-mini">Layout</th>
            <Th key="name">Name</Th><Th key="abbreviation">Abbreviation</Th><Th key="owner">Owner</Th><Th key="wells">Wells</Th><Th key="runs">Runs</Th><Th key="last">Last run</Th>
            <Th key="cryostock">Cryostock</Th><Th key="upload">Upload form</Th><Th key="ready">Ready for upload</Th>
          </tr>
        </thead>
        <tbody>
          <For each={sort.sorted()} fallback={<tr><td class="empty-row" colspan="10">No plates match.</td></tr>}>
            {(p) => (
              <tr class="clickable-row" onClick={open(p.id)}>
                <td class="col-plate-mini"><div class="plate-mini-cell"><PlateMini cells={p.cells} animate={false} /></div></td>
                <td class="nowrap"><PlateDot color={p.color} /><a href={href(`/plates/${p.id}`)}>{p.name}</a></td>
                <td>{p.abbreviation ? <span class="badge-role">{p.abbreviation}</span> : "—"}</td>
                <td>{p.owner ?? "—"}</td>
                <td>{p.n_wells}</td>
                <td>{p.n_runs}</td>
                <td class="nowrap">{p.last_run ?? "—"}</td>
                <td>{p.is_cryostock ? "✓" : "—"}</td>
                <td>{p.show_in_upload ? <span class="pill tried">offered</span> : <span class="pill not-tried">not offered</span>}</td>
                <td>
                  <Show when={p.problems.length > 0} fallback={<span class="pill tried">ready</span>}>
                    <span class="pp-problem" title={p.problems.join("; ")}>⚠ {p.problems[0]}</span>
                  </Show>
                </td>
              </tr>
            )}
          </For>
        </tbody>
      </table>
    </div>
  );
}
