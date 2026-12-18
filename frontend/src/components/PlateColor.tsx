import { For, Show } from "solid-js";

/** White or dark text, whichever reads better on the colour `#rrggbb`. */
export function textOn(color: string): string {
  const channel = (start: number) => {
    const c = parseInt(color.slice(start, start + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(1) + 0.7152 * channel(3) + 0.0722 * channel(5) > 0.45 ? "#1f2328" : "#ffffff";
}

/** The plate's colour as a small dot (in front of its name). */
export function PlateDot(props: { color: string; title?: string }) {
  return <span class="plate-dot" style={{ background: props.color }} title={props.title} aria-hidden={props.title ? undefined : "true"} />;
}

/** The plate's colour as a small badge with its label (the number on the substrate list, the abbreviation on the synthetase list). */
export function PlateBadge(props: { color: string; label: string; title?: string }) {
  return <span class="plate-badge" style={{ background: props.color, color: textOn(props.color) }} title={props.title}>{props.label}</span>;
}

/** Choose a plate's colour: the palette as swatches and a colour picker for any other. */
export function PlateColorField(props: { id: string; value: string; palette: string[]; onChange: (color: string) => void }) {
  return (
    <div class="field">
      <label for={props.id}>Colour</label>
      <div class="color-field">
        <input type="color" id={props.id} value={props.value} onInput={(e) => props.onChange(e.currentTarget.value)} aria-label="Plate colour" />
        <For each={props.palette}>
          {(c) => (
            <button type="button" class={props.value === c ? "plate-swatch selected" : "plate-swatch"} style={{ background: c }} title={c} aria-label={`Use ${c}`} aria-pressed={props.value === c ? "true" : "false"} onClick={() => props.onChange(c)} />
          )}
        </For>
        <span class="mono-plain fs-85 muted">{props.value}</span>
      </div>
      <Show when={props.value}><span class="muted-xs">Shown wherever the plate appears: the plate list, the run table, the substrate and synthetase lists, the upload form.</span></Show>
    </div>
  );
}
