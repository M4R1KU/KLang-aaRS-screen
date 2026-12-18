import { For, Show } from "solid-js";
import type { UploadForm } from "../lib/types";
import { PlateMini } from "./PlateMini";
import { PlateDot } from "./PlateColor";

type Plate = UploadForm["plates"][number];

/** The plates as cards, each with its layout in miniature (coloured by the organism of the synthetases); a click picks one, the wells ripple. */
export function PlatePicker(props: { plates: Plate[]; value: string; onChange: (id: string) => void }) {
  return (
    <div class="pp-grid" role="radiogroup" aria-label="Plate">
      <For each={props.plates}>
        {(p) => (
          <label class={["pp-card", { selected: props.value === String(p.id) }]} style={{ "--plate-color": p.color }}>
            <input type="radio" name="plate_id" value={String(p.id)} checked={props.value === String(p.id)} required onChange={() => props.onChange(String(p.id))} />
            <PlateMini cells={p.cells} />
            <span class="pp-name"><PlateDot color={p.color} />{p.name}<Show when={p.abbreviation}> <span class="badge-role">{p.abbreviation}</span></Show></span>
            <span class="pp-meta">
              {p.n_runs === 0 ? "no runs yet" : `${p.n_runs} run${p.n_runs === 1 ? "" : "s"}`}
              <Show when={p.last_run}> · last {p.last_run}</Show>
            </span>
            <Show when={p.problems.length > 0}>
              <span class="pp-problem" title={`Not ready for an upload: ${p.problems.join("; ")}. Fix it in the plate editor.`}>⚠ not ready</span>
            </Show>
            <span class="pp-check" aria-hidden="true">✓</span>
          </label>
        )}
      </For>
    </div>
  );
}
