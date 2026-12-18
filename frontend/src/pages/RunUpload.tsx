import { createMemo, createSignal, For, Loading, Show } from "solid-js";
import { href } from "../router";
import { getJson } from "../lib/api";
import { controlLabel, fixed } from "../lib/format";
import type { ControlRun, SubstrateOption, UploadForm, UploadResult } from "../lib/types";
import { Page } from "../components/Page";
import { PlatePicker } from "../components/PlatePicker";

export default function RunUpload() {
  const form = createMemo(() => getJson<UploadForm>("/api/ui/runs/upload-form"));
  return (
    <Page>
      <div class="dash-page">
      <h1>Upload a plate-reader run</h1>
      <p class="subtitle">
        Upload the raw xlsx export of the plate reader (Spark: the Tecan "Result sheet"; VarioSkan: absorbance sheet first, fluorescence sheet second, or the fluorescence sheet alone).
        WT normalization (and, for the Spark, the path length) is computed from the plate's existing well layout.
      </p>
      <Upload form={form()} />
      </div>
    </Page>
  );
}

function Upload(props: { form: UploadForm }) {
  const [plateId, setPlateId] = createSignal(() => String(props.form.plates[0]?.id ?? ""));
  const [busy, setBusy] = createSignal(false);
  const [error, setError] = createSignal<string | null>(null);
  const [result, setResult] = createSignal<UploadResult | null>(null);
  const [substrateId, setSubstrateId] = createSignal("");
  const [substrateText, setSubstrateText] = createSignal("");
  const [reader, setReader] = createSignal(() => props.form.default_plate_reader);
  const [choice, setChoice] = createSignal<"auto" | "existing" | "upload">("auto");
  // the no-ncAA runs this run can be normalized against: those of the chosen plate that the chosen plate reader measured
  const [media, setMedia] = createSignal(() => props.form.default_media);
  const [incubation, setIncubation] = createSignal(() => props.form.default_incubation);
  // (those of the form's medium and incubation time first: the run is normally compared with a no-ncAA run grown the same way)
  const fit = (r: ControlRun) => Number(r.media === media()) + Number(r.incubation_time === incubation());
  const controls = () =>
    props.form.control_runs
      .filter((r) => String(r.plate_id) === plateId() && r.plate_reader === reader())
      .sort((a, b) => fit(b) - fit(a));

  const submit = async (event: SubmitEvent) => {
    event.preventDefault();
    const formElement = event.currentTarget as HTMLFormElement;
    const data = new FormData(formElement);
    data.delete("q");
    data.set("substrate_id", substrateId());
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const response = await fetch("/api/ui/runs/upload", { method: "POST", body: data, headers: { Accept: "application/json" } });
      const body = await response.json();
      if (!response.ok) throw new Error(typeof body?.detail === "string" ? body.detail : response.statusText);
      setResult(body as UploadResult);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <form onSubmit={submit}>
        <div class="upload-grid">
          <div class="upload-col">
            <section class="card">
              <h2>Run</h2>
              <div class="field">
                <label>Plate</label>
                <PlatePicker plates={props.form.plates} value={plateId()} onChange={setPlateId} />
              </div>
              <div class="field">
                <label for="condition_label">Condition label</label>
                <input type="text" name="condition_label" id="condition_label" placeholder="+BocK" required />
              </div>
              <div class="grid-2">
                <div class="field">
                  <label for="run_date">Run date</label>
                  <input type="date" name="run_date" id="run_date" required />
                </div>
                <div class="field">
                  <label for="operator">Operator (optional)</label>
                  <input type="text" name="operator" id="operator" />
                </div>
              </div>
            </section>

            <section class="card">
              <h2>Substrate</h2>
              <SubstrateCombobox text={substrateText()} onText={(text) => { setSubstrateText(text); if (text.trim() === "") setSubstrateId(""); }}
                                 onPick={(option) => { setSubstrateId(String(option.id)); setSubstrateText(option.label); }} />
              <div class="field">
                <label for="ncaa_concentration_mm">ncAA concentration (mM)</label>
                <input type="number" step="any" min="0" name="ncaa_concentration_mm" id="ncaa_concentration_mm" value={props.form.default_ncaa_concentration_mm} />
              </div>
              <p class="muted-xs m0">The concentration is stored on the run as entered (the form starts with the setting of the upload form, 2 mM by default); nothing is calculated from it.</p>
            </section>

            <section class="card">
              <h2>Culture</h2>
              <div class="field">
                <label for="media">Media</label>
                <select name="media" id="media" value={props.form.default_media} onChange={(e) => setMedia(e.currentTarget.value)}>
                  <For each={props.form.media_options}>{(m) => <option value={m}>{m}</option>}</For>
                </select>
              </div>
              <div class="field">
                <label for="incubation_time">Incubation time with the ncAA</label>
                <select name="incubation_time" id="incubation_time" value={props.form.default_incubation} onChange={(e) => setIncubation(e.currentTarget.value)}>
                  <For each={props.form.incubation_options}>{(t) => <option value={t}>{t}</option>}</For>
                </select>
                <span class="muted-xs">How long the cultures expressed in the presence of the ncAA. The plate's most recent no-ncAA run is taken from the same medium and incubation time.</span>
              </div>
              <div class="grid-2">
                <div class="field">
                  <label for="culture_volume_ul">Culture volume (µL)</label>
                  <input type="number" step="any" name="culture_volume_ul" id="culture_volume_ul" value="100" />
                </div>
                <div class="field">
                  <label for="diluent_volume_ul">Diluent volume (µL)</label>
                  <input type="number" step="any" name="diluent_volume_ul" id="diluent_volume_ul" value="100" />
                </div>
              </div>
            </section>
          </div>

          <div class="upload-col">
            <section class="card">
              <h2>Plate-reader file</h2>
              <div class="field">
                <label for="plate_reader">Plate reader</label>
                <select name="plate_reader" id="plate_reader" value={props.form.default_plate_reader} onChange={(e) => setReader(e.currentTarget.value)}>
                  <For each={props.form.plate_reader_options}>{(r) => <option value={r}>{r}</option>}</For>
                </select>
              </div>
              <div class="field">
                <label for="file">xlsx file</label>
                <input type="file" name="file" id="file" accept=".xlsx" required />
              </div>
              <p class="muted-xs m0">
                Which reader made the file. Spark: Tecan "Result sheet" export, path length from the plate's path-control wells. VarioSkan: first sheet = absorbance, second = fluorescence (an "analysis" sheet is ignored);
                one value per well and no path length, so GFP/OD600 uses the raw OD600 (the activity relative to the WT is not affected). Without an absorbance sheet (the fluorescence sheet first) the run is not OD normalized:
                the plain fluorescence is used and the run's notes say so.
              </p>
            </section>

            <section class="card">
              <h2>Normalize against</h2>
              <fieldset class="plain-fieldset" disabled={substrateId() === ""}>
                <label class="check-row">
                  <input class="w-auto" type="radio" name="baseline_choice" value="auto" checked={choice() === "auto"} onChange={() => setChoice("auto")} />
                  The plate's most recent no-ncAA run (stored with the run)
                </label>
                <label class="check-row">
                  <input class="w-auto" type="radio" name="baseline_choice" value="existing" checked={choice() === "existing"} onChange={() => setChoice("existing")} />
                  A no-ncAA run that is already stored
                </label>
                <Show when={choice() === "existing"}>
                  <div class="baseline-sub field">
                    <Show when={controls().length > 0} fallback={<span class="muted-xs">No {reader()} no-ncAA run is stored for this plate yet: upload one below.</span>}>
                      <select name="baseline_run_id" id="baseline_run_id" aria-label="No-ncAA run to normalize against">
                        <For each={controls()}>{(r) => <option value={r.id}>{controlLabel(r)}</option>}</For>
                      </select>
                    </Show>
                  </div>
                </Show>
                <label class="check-row">
                  <input class="w-auto" type="radio" name="baseline_choice" value="upload" checked={choice() === "upload"} onChange={() => setChoice("upload")} />
                  Upload a no-ncAA run now
                </label>
                <Show when={choice() === "upload"}>
                  <div class="baseline-sub">
                    <div class="field">
                      <label for="control_file">No-ncAA xlsx file</label>
                      <input type="file" name="control_file" id="control_file" accept=".xlsx" required />
                    </div>
                    <div class="field">
                      <label for="control_run_date">Date of the no-ncAA run</label>
                      <input type="date" name="control_run_date" id="control_run_date" required />
                    </div>
                    <div class="field">
                      <label class="check-row"><input class="w-auto" type="checkbox" name="control_layout_mirrored" /> This plate was pipetted mirrored</label>
                    </div>
                    <span class="muted-xs">
                      Stored first, as a run of the same plate with this form's plate reader, medium, incubation time, volumes and operator, and used as the baseline of the run above. If either file is refused, neither is stored.
                    </span>
                  </div>
                </Show>
              </fieldset>
              <p class="muted-xs m0">
                Each well's activity is divided by (and reduced by) the same well in this run, so the no-ncAA run has to be of the same plate and plate reader. The first choice picks the plate's latest no-ncAA run of the same medium,
                incubation time and plate reader that is not newer than the run and stores it on the run (no such run: the upload is refused). Not used for a run without a substrate; the choice can be changed on the run page.
              </p>
            </section>

            <section class="card">
              <h2>Options</h2>
              <div class="field">
                <label class="check-row"><input class="w-auto" type="checkbox" name="include_in_analysis" id="include_in_analysis" checked /> Include this run's measured constructs in the analysis</label>
                <span class="muted-xs">Sets the flag on every assigned-construct well with valid GFP reads. Uncheck for runs that are not part of the screen (e.g. the PCC plate); it can be changed later on the run page.</span>
              </div>
              <div class="field">
                <label class="check-row"><input class="w-auto" type="checkbox" name="layout_mirrored" id="layout_mirrored" /> Plate was pipetted mirrored (columns reversed: reader A12 = layout A1)</label>
                <span class="muted-xs">Leave unchecked for a correctly pipetted plate. When checked, the WT and path-control wells are read from their mirrored positions and every well is stored on its mirrored layout well.</span>
              </div>
              <div class="field">
                <label class="check-row"><input class="w-auto" type="checkbox" name="allow_unusual_path" id="allow_unusual_path" /> Store the run even if its path length is unusual</label>
                <span class="muted-xs">
                  A path length outside 0.25–1 cm (96-well plates; usually 0.4–0.6 cm) means the path-control wells held no water, and the upload is refused. Check the wells first; tick this only to keep the run as measured. Not used for a VarioSkan file (no path length).
                </span>
              </div>
            </section>

            <div class="upload-actions">
              <button type="submit" disabled={busy()}>Upload &amp; compute<Show when={busy()}> …</Show></button>
            </div>
          </div>
        </div>
      </form>

      <div id="upload-result">
        <Show when={error()}><div class="error-banner">{error()}</div></Show>
        <Show when={result()}>{(r) => <UploadDone result={r()} />}</Show>
      </div>
    </>
  );
}

function UploadDone(props: { result: UploadResult }) {
  const run = () => props.result.run;
  return (
    <div class="card border-accent">
      <h2>Run uploaded</h2>
      <p>
        {props.result.wells_measured} wells measured on {run().plate_name} ({run().plate_reader}) ·{" "}
        {run().path_length_cm_used !== null ? `path length ${fixed(run().path_length_cm_used, 4)} cm` : "no path length (OD600 as measured)"}
        <Show when={props.result.path_by_row}>{(rows) => ` (mean of the rows: ${rows().map(([row, length]) => `${row} ${fixed(length, 4)}`).join(", ")})`}</Show>
        {" · "}{run().od_normalized ? "WT GFP/OD" : "WT GFP (plain RFU, not OD normalized)"} {fixed(run().wt_gfp_per_od600_1cm, 1)}
        <Show when={props.result.wt_by_row}>{(rows) => ` (mean of the rows: ${rows().map(([row, value]) => `${row} ${fixed(value, 1)}`).join(", ")})`}</Show>
      </p>
      <Show when={run().notes}><p class="muted">{run().notes}</p></Show>
      <Show when={props.result.baseline}>
        {(b) => (
          <p>
            Normalized against the no-ncAA run of {b().run_date} (<a href={href(`/runs/${b().id}`)}>run {b().id}</a>
            {b().uploaded ? ", uploaded with this run" : b().chosen ? ", chosen" : ", the plate's most recent one"}).
          </p>
        )}
      </Show>
      <p><a href={href(`/runs/${run().id}`)}>View run detail →</a></p>
    </div>
  );
}

/** The substrate field: type to search by abbreviation or full name, click an option to pick it; blank = a -ncAA control run. */
function SubstrateCombobox(props: { text: string; onText: (text: string) => void; onPick: (option: SubstrateOption) => void }) {
  const [open, setOpen] = createSignal(false);
  const [query, setQuery] = createSignal("");
  let timer: ReturnType<typeof setTimeout> | undefined;
  const options = createMemo(() => (open() ? getJson<SubstrateOption[]>("/api/ui/substrates/options", { q: query() }) : []));
  const typed = (text: string) => {
    props.onText(text);
    setOpen(true);
    clearTimeout(timer);
    timer = setTimeout(() => setQuery(text), 150);
  };
  return (
    <div class="field combobox" id="substrate-combobox" onFocusOut={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOpen(false); }}>
      <label for="substrate_search">Substrate (leave blank for a -ncAA control run)</label>
      <input type="text" id="substrate_search" name="q" autocomplete="off" placeholder="Search abbreviation or full name..." value={props.text}
             onInput={(e) => typed(e.currentTarget.value)} onFocus={() => setOpen(true)} />
      <div id="substrate-options" class="combobox-options">
        <Show when={open()}>
          <Loading fallback={null}>
            <For each={options()} fallback={<div class="combobox-option combobox-empty">No matching substrates</div>}>
              {(s) => (
                <div class="combobox-option" tabindex="0" onClick={() => { props.onPick(s); setOpen(false); }}>
                  <span class="combobox-option-abbrev">{s.abbreviation ?? "—"}</span>
                  <span class="combobox-option-fullname">{s.full_name}</span>
                </div>
              )}
            </For>
          </Loading>
        </Show>
      </div>
    </div>
  );
}
