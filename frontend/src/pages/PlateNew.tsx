import { createMemo, createSignal, For, Show } from "solid-js";
import { useNavigate } from "@solidjs/router";
import { href } from "../router";
import { getJson, postJson } from "../lib/api";
import type { PlateListItem } from "../lib/types";
import { Page } from "../components/Page";
import { PlateColorField } from "../components/PlateColor";
import { Checkbox } from "../components/Checkbox";

/** Make a plate: its name and the token of the run folder names, and either an empty layout or a copy of another plate's. It opens in the plate editor. */
export default function PlateNew() {
  const plates = createMemo(() => getJson<PlateListItem[]>("/api/ui/plates"));
  const colors = createMemo(() => getJson<{ palette: string[]; next: string; owner: string }>("/api/ui/plate-editor/palette"));
  return (
    <Page>
      <div class="setup-page">
        <p><a href={href("/plates")}>← All plates</a></p>
        <h1>New plate</h1>
        <p class="subtitle">A plate of 96 wells. Its layout (which synthetase and role each well has) is set in the plate editor, which opens next; a plate with a layout can then be chosen when a run is uploaded.</p>
        <Form plates={plates()} palette={colors().palette} start={colors().next} owner={colors().owner} />
      </div>
    </Page>
  );
}

function Form(props: { plates: PlateListItem[]; palette: string[]; start: string; owner: string }) {
  const navigate = useNavigate();
  const [name, setName] = createSignal("");
  const [abbreviation, setAbbreviation] = createSignal("");
  const [notes, setNotes] = createSignal("");
  const [cryostock, setCryostock] = createSignal(false);
  const [showInUpload, setShowInUpload] = createSignal(true);
  const [owner, setOwner] = createSignal(() => props.owner);
  const [copyFrom, setCopyFrom] = createSignal("");
  const [color, setColor] = createSignal(() => props.start);
  const [busy, setBusy] = createSignal(false);
  const [error, setError] = createSignal<string | null>(null);

  const submit = async (event: SubmitEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const made = await postJson<{ id: number }>("/api/ui/plate-editor", {
        name: name(), abbreviation: abbreviation() || null, notes: notes() || null, is_cryostock: cryostock(), show_in_upload: showInUpload(), owner: owner(), color: color(), copy_from: copyFrom() ? Number(copyFrom()) : null,
      });
      navigate(href(`/plates/${made.id}/edit`));
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit}>
      <section class="card">
        <div class="field">
          <label for="plate-name">Name</label>
          <input type="text" id="plate-name" required placeholder="e.g. Kan plate 4" value={name()} onInput={(e) => setName(e.currentTarget.value)} />
        </div>
        <div class="field">
          <label for="plate-abbreviation">Abbreviation (the plate's token in run folder names)</label>
          <input type="text" id="plate-abbreviation" maxlength="20" placeholder="e.g. Kan4 (letters and digits; optional)" value={abbreviation()} onInput={(e) => setAbbreviation(e.currentTarget.value)} />
        </div>
        <div class="field">
          <label for="plate-owner">Owner (who the plate belongs to)</label>
          <input type="text" id="plate-owner" maxlength="20" placeholder="your initials, or LAB" value={owner()} onInput={(e) => setOwner(e.currentTarget.value)} />
        </div>
        <PlateColorField id="plate-color" value={color()} palette={props.palette} onChange={setColor} />
        <div class="field">
          <label for="plate-copy">Presets</label>
          <select id="plate-copy" value={copyFrom()} onChange={(e) => setCopyFrom(e.currentTarget.value)}>
            <option value="">an empty layout</option>
            <For each={props.plates}>{(p) => <option value={String(p.id)}>a copy of {p.name}</option>}</For>
          </select>
          <span class="muted-xs">A copy has the same synthetases, roles, control rows and reporters (not the storage boxes); change what differs in the editor.</span>
        </div>
        <div class="field">
          <label for="plate-notes">Notes</label>
          <textarea id="plate-notes" rows="2" value={notes()} onInput={(e) => setNotes(e.currentTarget.value)} />
        </div>
        <div class="cb-group">
          <Checkbox checked={cryostock()} onChange={setCryostock} label="A cryostock plate" hint="Its layout is the lab's cryostock sheet." />
          <Checkbox checked={showInUpload()} onChange={setShowInUpload} label="Show in the upload form" hint="Untick for a plate that should not be offered when a run is uploaded." />
        </div>
      </section>
      <Show when={error()}><div class="error-banner">{error()}</div></Show>
      <button type="submit" disabled={busy() || !name().trim()}>{busy() ? "Creating…" : "Create and edit the layout"}</button>
    </form>
  );
}
