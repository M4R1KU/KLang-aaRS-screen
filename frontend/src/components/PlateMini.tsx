import { For } from "solid-js";
import type { PlateCells } from "../lib/types";

/** A plate's layout in miniature: a rounded square per well that fills the width, a synthetase well in the colour of its organism, the controls and empty positions in their own looks (styles: `.pp-*` in app.css). */
export function PlateMini(props: { cells: PlateCells; /** false: the wells stay still when the card is hovered or picked (default true) */ animate?: boolean }) {
  return (
    <svg class={props.animate === false ? "pp-mini pp-still" : "pp-mini"} viewBox="0 0 126 82" aria-hidden="true">
      <For each={props.cells}>
        {(row, r) => (
          <For each={row}>
            {(cell, c) => <rect class={`pp-well pp-${cell[0]}`} x={3 + c() * 10} y={3 + r() * 9.6} width="9" height="8.6" rx="1.8" style={{ "--c": c(), ...(cell[1] ? { "--organism-color": cell[1] } : {}) }} />}
          </For>
        )}
      </For>
    </svg>
  );
}
