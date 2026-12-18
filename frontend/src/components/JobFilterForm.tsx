import { For, Show, untrack, type Element } from "solid-js";
import { useSetQuery } from "../lib/query";
import { stable } from "../lib/stable";
import type { FilterFormData, JobFilters } from "../lib/types";
import { Organism } from "./Organism";

/** The names of the filters that are not view options: a change of any of them . */
const FILTER_NAMES = ["organism", "campaign", "substrate_form", "oligomeric_state", "synthetase", "substrate", "derived_from", "wildtype", "measured", "outdated", "complete_only"];

/**
 * The filter form of the dashboard and the analysis page: three rows of job filters (the same on both pages) and the rows the page adds as
 * `children`. A change is written into the address bar (the address holds the filter state); the page reads its data from there. The fields
 * keep what the user typed: they only start from the address when the form is made (`resetKey` makes it again).
 */
export function JobFilterForm(props: {
  id: string;
  filters: JobFilters;
  form: FilterFormData;
  busy: boolean;
  /** query keys that are not part of the form but stay in the address (view options) */
  keep: string[];
  children?: Element;
}) {
  const setQuery = useSetQuery();
  const initial = untrack(() => props.filters);
  const form = stable(() => props.form);
  let formElement!: HTMLFormElement;
  let timer: ReturnType<typeof setTimeout> | undefined;

  const apply = () => {
    const data = new FormData(formElement);
    // no feature ticked means every feature to the server: tick them all so the boxes show what was used
    const boxes = [...formElement.querySelectorAll<HTMLInputElement>('input[name="feature"]')];
    if (boxes.length > 0 && !boxes.some((box) => box.checked)) {
      boxes.forEach((box) => (box.checked = true));
      data.delete("feature");
      boxes.forEach((box) => data.append("feature", box.value));
    }
    setQuery((query) => {
      const kept = props.keep.map((key) => [key, query.get(key)] as const);
      [...query.keys()].forEach((key) => query.delete(key));
      for (const [key, value] of data.entries()) {
        if (typeof value === "string" && value !== "") query.append(key, value);
      }
      for (const [key, value] of kept) if (value) query.set(key, value);
    });
  };
  const typed = () => {
    clearTimeout(timer);
    timer = setTimeout(apply, 400);
  };

  return (
    <form id={props.id} ref={formElement} class="dash-filters card" onSubmit={(e) => { e.preventDefault(); apply(); }}
          onChange={(e) => { if (!(e.target as HTMLElement).classList.contains("dash-text")) apply(); }}
          onInput={(e) => { if ((e.target as HTMLElement).classList.contains("dash-text")) typed(); }}>
      <div class="dash-row">
        <span class="dash-label">Origin organism</span>
        <div class="dash-controls">
          <For each={form().organisms}>
            {(o) => (
              <label class="dash-check">
                <input type="checkbox" name="organism" value={o.value} checked={initial.organisms.includes(o.value)} />{" "}
                <Organism organism={o.organism} label={o.value} /> <span class="dash-count">{o.count}</span>
              </label>
            )}
          </For>
        </div>
      </div>
      <div class="dash-row">
        <span class="dash-label">Synthetase / substrate</span>
        <div class="dash-controls">
          <input type="search" class="dash-text" name="synthetase" placeholder="synthetase name contains..." value={initial.synthetase} />
          <input type="search" class="dash-text" name="substrate" placeholder="substrate contains..." value={initial.substrate} />
          <select name="derived_from" title="The amino acid the substrate is built on" value={initial.derived_from}>
            <option value="">any parent amino acid</option>
            <For each={form().parents}>{([parent, count]) => <option value={parent}>derived from {parent.replaceAll("_", " ")} ({count})</option>}</For>
          </select>
          <select name="wildtype" value={initial.wildtype}>
            <For each={form().wildtype_choices}>{(c) => <option value={c.key}>wild-type: {c.label}</option>}</For>
          </select>
          <select name="outdated" title="Jobs whose protein sequence or tRNA no longer matches the synthetase's" value={initial.outdated}>
            <For each={form().outdated_choices}>{(c) => <option value={c.key}>outdated jobs: {c.label}</option>}</For>
          </select>
        </div>
      </div>
      <div class="dash-row">
        <span class="dash-label">Run</span>
        <div class="dash-controls">
          <select name="campaign" value={initial.campaign}>
            <option value="">any campaign</option>
            <For each={form().campaigns}>{([name, count]) => <option value={name}>{name} ({count})</option>}</For>
          </select>
          <select name="substrate_form" value={initial.substrate_form}>
            <option value="">any substrate form</option>
            <For each={form().forms}>{([name, count]) => <option value={name}>{name} ({count})</option>}</For>
          </select>
          <select name="oligomeric_state" value={initial.oligomeric_state}>
            <option value="">any oligomeric state</option>
            <For each={form().states}>{([name, count]) => <option value={name}>{name} ({count})</option>}</For>
          </select>
          <label class="dash-check"><input type="checkbox" name="complete_only" value="1" checked={initial.complete_only} /> complete jobs only</label>
        </div>
      </div>
      {props.children}
      <Show when={props.busy}><span class="dash-busy">updating...</span></Show>
    </form>
  );
}

export { FILTER_NAMES };
