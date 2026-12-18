import { Show, type Element } from "solid-js";

/**
 * A checkbox in the style of the app: a rounded box with the accent colour and a check that draws itself, the label next to it and an optional line of explanation under the label.
 * The real input stays in the page (hidden, so the keyboard, focus and screen readers work as for any checkbox); `onChange` gets the new state.
 */
export function Checkbox(props: { checked: boolean; onChange: (checked: boolean) => void; label: Element; hint?: Element; disabled?: boolean }) {
  return (
    <label class={props.disabled ? "cb disabled" : "cb"}>
      <input type="checkbox" class="cb-input" checked={props.checked} disabled={props.disabled} onChange={(e) => props.onChange(e.currentTarget.checked)} />
      <span class="cb-box" aria-hidden="true">
        <svg viewBox="0 0 14 14"><path d="M3 7.4l2.8 2.8L11 4.4" /></svg>
      </span>
      <span class="cb-text">
        <span class="cb-label">{props.label}</span>
        <Show when={props.hint}><span class="cb-hint">{props.hint}</span></Show>
      </span>
    </label>
  );
}
