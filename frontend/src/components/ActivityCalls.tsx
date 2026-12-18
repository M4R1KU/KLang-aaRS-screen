import { createSignal, For, Show } from "solid-js";
import { href } from "../router";
import { fixed, unscore } from "../lib/format";
import type { ActivityCall } from "../lib/types";
import { ReferenceLink } from "./Bits";

const numberText = (value: number | null) => (value === null ? "" : Math.abs(value) >= 100 || Number.isInteger(value) ? String(Math.round(value * 100) / 100) : fixed(value, 2));

/**
 * What the papers found: a row per partner and paper (active / inactive), with the number the paper gives and the measurement behind it.
 * `by` names what a row is about: "substrate" on the page of a synthetase, "synthetase" on the page of a substrate.
 */
export function ActivityCalls(props: { calls: ActivityCall[]; by: "substrate" | "synthetase" }) {
  const [filter, setFilter] = createSignal<"all" | "active" | "inactive">("all");
  const [open, setOpen] = createSignal<Set<number>>(new Set());
  const toggle = (id: number) => {
    const next = new Set(open());
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setOpen(next);
  };
  const count = (outcome: "active" | "inactive") => props.calls.filter((c) => c.outcome === outcome).length;
  const shown = () => (filter() === "all" ? props.calls : props.calls.filter((c) => c.outcome === filter()));
  const partners = () => new Set(props.calls.map((c) => (props.by === "substrate" ? c.substrate_id : c.synthetase_id))).size;
  const papers = () => new Set(props.calls.map((c) => c.reference.id)).size;
  const range = (m: ActivityCall["measurements"][number]) => (m.lower_value !== null || m.upper_value !== null ? ` (${numberText(m.lower_value)}–${numberText(m.upper_value)})` : "");
  const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;
  const subject = () => (props.by === "substrate" ? "synthetase" : "substrate");

  return (
    <Show when={props.calls.length > 0} fallback={<div class="card"><p class="muted mt0">No literature calls are on record for this {subject()}.</p></div>}>
      <div class="card">
        <h2>What the papers found <span class="muted-xs">{props.calls.length}</span></h2>
        <p class="muted mt0">
          {plural(props.calls.length, "call")} on {plural(partners(), props.by)} from {plural(papers(), "paper")}:{" "}
          {props.by === "substrate" ? "a paper says the substrate is incorporated with the synthetase (active) or is not (inactive)" : "a paper says the substrate is incorporated with this synthetase (active) or is not (inactive)"}.
          The numbers differ from paper to paper (each has its own metric) and are not comparable; the plate-reader results of the lab are under Screening.
        </p>
        <div class="chips chips-tight">
          <button type="button" class={filter() === "all" ? "chip designed" : "chip"} onClick={() => setFilter("all")}>all {props.calls.length}</button>
          <button type="button" class={filter() === "active" ? "chip designed" : "chip"} onClick={() => setFilter("active")}>active {count("active")}</button>
          <button type="button" class={filter() === "inactive" ? "chip designed" : "chip"} onClick={() => setFilter("inactive")}>inactive {count("inactive")}</button>
        </div>
        <table>
          <thead><tr><th>{props.by === "substrate" ? "Substrate" : "Synthetase"}</th><th>Call</th><th>Reported value</th><th>Paper</th><th></th></tr></thead>
          <tbody>
            <For each={shown()}>
              {(c) => (
                <>
                  <tr>
                    <td>
                      <Show when={props.by === "substrate"} fallback={<a href={href(`/synthetases/${c.synthetase_id}`)}>{c.synthetase_name}</a>}>
                        <a href={href(`/substrates/${c.substrate_id}`)} title={c.substrate_full_name}>{c.substrate_label}</a>
                      </Show>
                    </td>
                    <td class="nowrap"><span class={c.outcome === "active" ? "pill tried" : "pill not-tried"}>{c.outcome}</span></td>
                    <td>
                      <Show when={c.relative_activity !== null} fallback={<span class="muted">—</span>}>
                        {numberText(c.relative_activity)}<Show when={c.units}> <span class="muted fs-85">{c.units}</span></Show>
                      </Show>
                      <Show when={c.temperature_c !== null}> <span class="muted fs-85">at {numberText(c.temperature_c)} °C</span></Show>
                    </td>
                    <td class="fs-85"><ReferenceLink reference={c.reference} /></td>
                    <td class="nowrap">
                      <Show when={c.measurements.length > 0 || c.metric || c.source}>
                        <button type="button" class="secondary" aria-expanded={open().has(c.id) ? "true" : "false"} onClick={() => toggle(c.id)}>{open().has(c.id) ? "Hide" : "Details"}</button>
                      </Show>
                    </td>
                  </tr>
                  <Show when={open().has(c.id)}>
                    <tr class="detail-row">
                      <td colspan="5">
                        <div class="fs-85">
                          <Show when={c.metric}><div><span class="muted">Metric</span> {c.metric}</div></Show>
                          <Show when={c.source}><div><span class="muted">Taken from</span> {c.source}</div></Show>
                          <For each={c.measurements}>
                            {(m) => (
                              <div class="measurement">
                                <strong>{m.metric_name ?? "measurement"}</strong> {numberText(m.value)}{range(m)}<Show when={m.units}> <span class="muted">{m.units}</span></Show>
                                <Show when={m.is_approximate}> <span class="badge-role">approximate</span></Show>
                                <div class="muted">
                                  <Show when={m.assay_type}>{unscore(m.assay_type)}</Show>
                                  <Show when={m.assay_readout}> · {m.assay_readout}</Show>
                                  <Show when={m.normalization_type}> · normalized: {unscore(m.normalization_type)}<Show when={m.normalization_reference}> to {m.normalization_reference}</Show></Show>
                                  <Show when={m.figure_label}> · {m.figure_label}</Show>
                                </div>
                                <Show when={m.notes}><div class="muted">{m.notes}</div></Show>
                              </div>
                            )}
                          </For>
                        </div>
                      </td>
                    </tr>
                  </Show>
                </>
              )}
            </For>
          </tbody>
        </table>
        <Show when={shown().length === 0}><p class="muted">No {filter()} calls.</p></Show>
      </div>
    </Show>
  );
}
