import { createEffect, createMemo, createSignal, Errored, For, isPending, Loading, onCleanup, Show } from "solid-js";
import { getJson } from "../lib/api";
import type { PairFilterOptions, PairFilterPreview } from "../lib/types";

/** The filter's value as the job creator reads it (`--select`): only what differs from the defaults. */
type Filter = {
  organisms?: string[];
  scaffolds?: string[];
  wildtype?: string;
  synthetase?: string;
  substrate?: string;
  derived_from?: string[];
  substrate_name?: string;
  lab?: string;
  literature?: string;
  jobs?: string;
};

const DEFAULTS: Required<Pick<Filter, "wildtype" | "substrate" | "lab" | "literature" | "jobs">> = { wildtype: "any", substrate: "with", lab: "any", literature: "any", jobs: "any" };
const PRESET_LABELS: Record<string, string> = {
  tested: "Tested in the lab",
  all: "Every pair",
  without_jobs: "No Boltz job yet",
  tested_without_jobs: "Tested, no job yet",
  literature_activity: "Literature calls",
  no_substrate: "No substrate",
  no_substrate_without_jobs: "No substrate, no job yet",
  no_substrate_scaffolds: "Parent scaffolds, no substrate",
  outdated_jobs: "Outdated jobs",
  missing_predictions: "Missing predictions",
};

function parse(text: string): Filter {
  try {
    const raw = JSON.parse(text || "{}");
    return raw && typeof raw === "object" && !Array.isArray(raw) ? (raw as Filter) : {};
  } catch {
    return {};
  }
}

/** A filter without the values that are the default, as the text the form keeps. */
function write(filter: Filter): string {
  const clean: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(filter)) {
    const empty = value === undefined || value === "" || (Array.isArray(value) && value.length === 0) || DEFAULTS[key as keyof typeof DEFAULTS] === value;
    if (!empty) clean[key] = value;
  }
  return JSON.stringify(clean);
}

const same = (a: Filter, b: Filter) => write(a) === write(b);

/**
 * The pair selector of the job creator as a filter that is built from parts on three levels (the synthetase, the substrate, the pair itself). Every level left alone lets everything
 * through. While it is edited the page asks the server how many pairs the filter selects (`/api/ui/admin/pair-filter/preview`): the count does not depend on whether the pairs have a
 * job in the campaign, because job folders that exist are left as they are when the jobs are made. `value` is the filter as JSON text, `onChange` gets the new text.
 */
export function PairFilterBuilder(props: { value: string; onChange: (value: string) => void; campaign: string }) {
  const options = createMemo(() => getJson<PairFilterOptions>("/api/ui/admin/pair-filter/options"));
  return (
    <Errored fallback={(error) => <div class="error-banner">The filter options could not be read: {String(error)}</div>}>
      <Loading fallback={<p class="loading-note">Reading the synthetases and substrates…</p>}>
        <Builder options={options()} value={props.value} onChange={props.onChange} campaign={props.campaign} />
      </Loading>
    </Errored>
  );
}

function Builder(props: { options: PairFilterOptions; value: string; onChange: (value: string) => void; campaign: string }) {
  const filter = createMemo(() => parse(props.value));
  const set = (patch: Filter) => props.onChange(write({ ...filter(), ...patch }));
  const toggle = (key: "organisms" | "scaffolds" | "derived_from", name: string) => {
    const current = filter()[key] ?? [];
    set({ [key]: current.includes(name) ? current.filter((n) => n !== name) : [...current, name] });
  };
  const substrate = () => filter().substrate ?? DEFAULTS.substrate;
  const noSubstrate = () => substrate() === "without"; // the substrate, lab and literature filters do not apply to jobs without a substrate
  const choose = (key: "wildtype" | "substrate" | "lab" | "literature" | "jobs", value: string) => {
    // jobs without any substrate have no parent amino acid, name, lab result or literature call: those are cleared, so they do not come back unseen
    if (key === "substrate" && value === "without") set({ substrate: value, derived_from: [], substrate_name: "", lab: "any", literature: "any" });
    else set({ [key]: value });
  };

  // the count is asked for a moment after the last change
  const [asked, setAsked] = createSignal({ select: props.value, campaign: props.campaign });
  let timer: ReturnType<typeof setTimeout> | undefined;
  createEffect(
    () => [props.value, props.campaign] as const,
    ([select, campaign]) => {
      clearTimeout(timer);
      timer = setTimeout(() => setAsked({ select, campaign }), 250);
    },
  );
  onCleanup(() => clearTimeout(timer));
  const preview = createMemo(() => getJson<PairFilterPreview>("/api/ui/admin/pair-filter/preview", asked()));
  const waiting = () => isPending(() => preview()) || asked().select !== props.value || asked().campaign !== props.campaign;
  const choices = (key: keyof PairFilterOptions["choices"]) => props.options.choices[key];
  const activeIn = (level: "synthetase" | "substrate" | "pair") => {
    const f = filter();
    if (level === "synthetase") return [f.organisms?.length, f.scaffolds?.length, f.wildtype && f.wildtype !== "any", f.synthetase].filter(Boolean).length;
    if (level === "substrate") return [f.substrate && f.substrate !== "with", f.derived_from?.length, f.substrate_name].filter(Boolean).length;
    return [f.lab && f.lab !== "any", f.literature && f.literature !== "any", f.jobs && f.jobs !== "any"].filter(Boolean).length;
  };
  const Select = (p: { name: "wildtype" | "substrate" | "lab" | "literature" | "jobs"; label: string; disabled?: boolean }) => (
    <label class="pf-row">
      <span>{p.label}</span>
      <select value={filter()[p.name] ?? DEFAULTS[p.name]} disabled={p.disabled} onChange={(e) => choose(p.name, e.currentTarget.value)}>
        <For each={choices(p.name)}>{(c) => <option value={c.key}>{c.label}</option>}</For>
      </select>
    </label>
  );
  const Chips = (p: { name: "organisms" | "scaffolds" | "derived_from"; label: string; items: { name: string; count: number }[]; disabled?: boolean }) => (
    <div class="pf-row">
      <span>{p.label}</span>
      <div class="chips pf-chips">
        <For each={p.items}>
          {(item) => (
            <button type="button" class={(filter()[p.name] ?? []).includes(item.name) ? "chip active" : "chip"} disabled={p.disabled} aria-pressed={(filter()[p.name] ?? []).includes(item.name) ? "true" : "false"}
                    onClick={() => toggle(p.name, item.name)}>
              {item.name} <span class="pf-chip-n">{item.count}</span>
            </button>
          )}
        </For>
      </div>
    </div>
  );
  const Text = (p: { name: "synthetase" | "substrate_name"; label: string; placeholder: string; disabled?: boolean }) => (
    <label class="pf-row">
      <span>{p.label}</span>
      <input type="text" value={filter()[p.name] ?? ""} placeholder={p.placeholder} disabled={p.disabled} onInput={(e) => set({ [p.name]: e.currentTarget.value })} />
    </label>
  );

  return (
    <div class="pf">
      <div class="pf-presets">
        <span class="pf-presets-label">Start from</span>
        <For each={props.options.presets}>
          {(preset) => (
            <button type="button" class={same(preset.filter as Filter, filter()) ? "chip active" : "chip"} onClick={() => props.onChange(write(preset.filter as Filter))}
                    title="Replace the filter by this one (the fixed selectors of the job creator)">
              {PRESET_LABELS[preset.name] ?? preset.name}
            </button>
          )}
        </For>
      </div>

      <div class={waiting() ? "pf-summary busy" : "pf-summary"} aria-live="polite">
        <Errored fallback={(error) => <span class="error-banner">{String(error)}</span>}>
          <Loading fallback={<span class="muted">Counting the pairs…</span>}>
            <Summary preview={preview()} />
          </Loading>
        </Errored>
      </div>

      <div class="pf-levels">
        <fieldset class="pf-level">
          <legend>Synthetase <Show when={activeIn("synthetase") > 0}><span class="pf-active">{activeIn("synthetase")} set</span></Show></legend>
          <Chips name="organisms" label="Origin organism" items={props.options.organisms} />
          <Chips name="scaffolds" label="Parent scaffold" items={props.options.scaffolds} />
          <Select name="wildtype" label="Wild type" />
          <Text name="synthetase" label="Name contains" placeholder="e.g. a synthetase name" />
        </fieldset>

        <fieldset class="pf-level">
          <legend>Substrate <Show when={activeIn("substrate") > 0}><span class="pf-active">{activeIn("substrate")} set</span></Show></legend>
          <Select name="substrate" label="Substrate" />
          <Chips name="derived_from" label="Parent amino acid" items={props.options.derived_from} disabled={noSubstrate()} />
          <Text name="substrate_name" label="Name contains" placeholder="abbreviation or full name" disabled={noSubstrate()} />
          <Show when={noSubstrate()}>
            <p class="muted-xs pf-note">One job per synthetase with only the protein and its tRNA: no ncAA, no ATP, no Mg²⁺. The substrate, lab and literature filters do not apply.</p>
          </Show>
          <Show when={substrate() === "either"}>
            <p class="muted-xs pf-note">A filter on the parent amino acid, the substrate name, the lab results or the literature leaves out the jobs without a substrate.</p>
          </Show>
        </fieldset>

        <fieldset class="pf-level">
          <legend>The pair <Show when={activeIn("pair") > 0}><span class="pf-active">{activeIn("pair")} set</span></Show></legend>
          <Select name="lab" label="Lab results" disabled={noSubstrate()} />
          <Select name="literature" label="Literature" disabled={noSubstrate()} />
          <Select name="jobs" label="Boltz jobs" />
          <Show when={filter().jobs === "outdated" || filter().jobs === "missing"}>
            <p class="muted-xs pf-note">
              The pairs are those of the jobs in campaign <b>{props.campaign.trim() || props.options.default_campaign}</b> (the campaign below); they are made again as they were (same form, state and seeds).
              Choose "with or without a substrate" to include the jobs that have no substrate.
            </p>
          </Show>
        </fieldset>
      </div>
    </div>
  );
}

function Summary(props: { preview: PairFilterPreview }) {
  const p = () => props.preview;
  const number = (n: number) => n.toLocaleString("en-US");
  const steps = () => p().levels;
  return (
    <>
      <div class="pf-count">
        <span class="pf-count-n">{number(p().count)}</span>
        <span class="pf-count-unit">{p().count === 1 ? "pair" : "pairs"}</span>
        <span class="muted">
          <Show when={p().count > 0}>
            from {number(p().n_synthetases)} {p().n_synthetases === 1 ? "synthetase" : "synthetases"}
            <Show when={p().n_substrates > 0}> and {number(p().n_substrates)} {p().n_substrates === 1 ? "substrate" : "substrates"}</Show>
          </Show>
        </span>
      </div>
      <p class="pf-desc">{p().description}</p>
      <Show when={steps().length > 1}>
        <div class="pf-funnel">
          <For each={steps()}>
            {(step, i) => (
              <>
                <Show when={i() > 0}><span class="pf-arrow" aria-hidden="true">→</span></Show>
                <span class="pf-step"><b>{number(step.count)}</b> {step.label}</span>
              </>
            )}
          </For>
        </div>
      </Show>
      <Show when={p().left_out_total > 0}>
        <p class="muted-xs pf-left">
          {number(p().left_out_total)} more matching {p().left_out_total === 1 ? "pair cannot" : "pairs cannot"} be made and {p().left_out_total === 1 ? "is" : "are"} not counted:{" "}
          <For each={p().left_out}>{(item, i) => <>{i() > 0 ? ", " : ""}{number(item.count)} × {item.reason}</>}</For>.
        </p>
      </Show>
      <p class="muted-xs pf-left">
        The count includes pairs that already have a job in the campaign: job folders that exist are left as they are when the jobs are made.
        <Show when={p().examples.length > 0}> For example {p().examples.join(", ")}{p().count > p().examples.length ? ", …" : ""}.</Show>
      </p>
    </>
  );
}
