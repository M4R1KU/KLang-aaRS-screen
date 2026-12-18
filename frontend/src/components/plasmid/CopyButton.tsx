import { createSignal } from "solid-js";

/** A button that copies `text` and says "copied" for a moment. */
export function CopyButton(props: { label: string; text: string }) {
  const [label, setLabel] = createSignal(() => props.label);
  const copy = async () => {
    await navigator.clipboard.writeText(props.text);
    setLabel("copied");
    setTimeout(() => setLabel(props.label), 1200);
  };
  return <button type="button" class="secondary pm-copy" onClick={copy}>{label()}</button>;
}
