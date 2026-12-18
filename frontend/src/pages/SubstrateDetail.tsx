import { createMemo, createSignal, For, Show } from "solid-js";
import { useParams } from "@solidjs/router";
import { href } from "../router";
import { getJson } from "../lib/api";
import { fixed, unscore } from "../lib/format";
import type { BoltzPair, SubstrateDetail } from "../lib/types";
import { Page } from "../components/Page";
import { AnalysisState, ReferenceLink } from "../components/Bits";
import { ActivityBars, bestRows } from "../components/ActivityBars";
import { ActivityCalls } from "../components/ActivityCalls";
import { BoltzPredictions } from "../components/BoltzPredictions";
import { MolstarViewer, type ViewerShow } from "../components/MolstarViewer";
import { LigandChips, ligandCopies } from "../components/LigandChips";
import { createTabs, TabBar } from "../components/Tabs";

export default function SubstrateDetailPage() {
  const params = useParams();
  const data = createMemo(() => getJson<SubstrateDetail>(`/api/ui/substrates/${params.id}`));
  return (
    <Page>
      <Detail s={data()} />
    </Page>
  );
}

type Tab = "overview" | "screening" | "literature" | "structure" | "sourcing" | "provenance";
const TABS: Tab[] = ["overview", "screening", "literature", "structure", "sourcing", "provenance"];
const TAB_LABELS: Record<Tab, string> = { overview: "Overview", screening: "Screening", literature: "Literature", structure: "Predictions and structure", sourcing: "Sourcing", provenance: "Provenance" };

const dash = (value: string | number | null | undefined) => (value === null || value === undefined || value === "" ? "—" : value);

/** The best result of every synthetase (best of its runs), strongest first, with how many runs it has. */
const bySynthetase = (results: SubstrateDetail["results"]) => bestRows(results, (r) => ({ id: r.synthetase_id, label: r.synthetase_name }), "/synthetases");

/** A value in a monospace box with a button that copies it (a SMILES string). */
function CopyField(props: { label: string; value: string | null }) {
  const [copied, setCopied] = createSignal(false);
  const copy = async () => {
    await navigator.clipboard.writeText(props.value ?? "");
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };
  return (
    <div class="copy-field">
      <div class="copy-head">
        <span class="muted fs-85">{props.label}</span>
        <Show when={props.value}>
          <button type="button" class="secondary" onClick={copy}>{copied() ? "Copied" : "Copy"}</button>
        </Show>
      </div>
      <div class="mono fs-80 break-all">{dash(props.value)}</div>
    </div>
  );
}

function Detail(props: { s: SubstrateDetail }) {
  const s = () => props.s;
  const [tab, setTab] = createTabs(TABS, "overview");
  const synthetases = () => bySynthetase(s().results);
  const offers = () => s().supplier_offers;
  const cheapest = () => [...offers()].filter((o) => o.price_chf_per_g !== null).sort((a, b) => a.price_chf_per_g! - b.price_chf_per_g!)[0];
  const countOf = (t: Tab) =>
    t === "screening" ? synthetases().length : t === "literature" ? s().literature_activity.length : t === "structure" ? s().boltz_pairs.length : t === "sourcing" ? offers().length : t === "provenance" ? s().intended.length : null;
  const goto = (next: Tab) => (event: Event) => {
    event.preventDefault();
    setTab(next);
  };
  const inventory = () => s().inventory;

  return (
    <>
      <p><a href={href("/substrates")}>← All substrates</a></p>
      <div class="page-header">
        <h1>{s().abbreviation ?? s().full_name}<Show when={s().derived_from}> <span class="badge-role">{unscore(s().derived_from)}</span></Show></h1>
      </div>
      <p class="subtitle">
        {s().full_name}
        <Show when={s().molecular_formula}> · <span class="mono-plain">{s().molecular_formula}</span></Show>
        <Show when={s().molecular_weight}> · {fixed(s().molecular_weight, 2)} g/mol</Show>
        <Show when={s().cas_number}> · CAS {s().cas_number}</Show>
        <Show when={s().aliases.length > 0}> · also called {s().aliases.join(", ")}</Show>
      </p>

      <TabBar tabs={TABS} labels={TAB_LABELS} tab={tab()} onSelect={setTab} count={countOf} label="Substrate sections" />

      <Show when={tab() === "overview"}>
        <div class="grid-2">
          <div class="card">
            <h2>Structure</h2>
            <Show when={s().structure_image_path} fallback={<p class="muted mt0">No structure image (no SMILES on record).</p>}>
              <div class="structure-hero"><img src={`/structures/${s().structure_image_path}`} alt={`Structure of ${s().full_name}`} /></div>
            </Show>
            <CopyField label="SMILES" value={s().smiles} />
            <Show when={s().smiles_ncaa_amp}><CopyField label="ncAA-AMP SMILES (the adenylate the synthetase makes)" value={s().smiles_ncaa_amp} /></Show>
          </div>

          <div class="card">
            <h2>Identity</h2>
            <table>
              <tbody>
                <tr><td>Full name</td><td>{s().full_name}</td></tr>
                <tr><td>Abbreviation</td><td>{dash(s().abbreviation)}</td></tr>
                <Show when={s().aliases.length > 0}><tr><td>Aliases</td><td>{s().aliases.join(", ")}</td></tr></Show>
                <tr><td>Molecular formula</td><td>{dash(s().molecular_formula)}</td></tr>
                <tr><td>Molecular weight</td><td>{s().molecular_weight ? `${fixed(s().molecular_weight, 2)} g/mol` : "—"}</td></tr>
                <tr><td>Cα configuration</td><td>{dash(s().alpha_configuration)}</td></tr>
                <tr><td>Derived from</td><td>{dash(s().derived_from?.replaceAll("_", " "))}</td></tr>
                <tr><td>CAS</td><td>{dash(s().cas_number)}<Show when={s().cas_alternatives.length > 0}> <span class="muted fs-85">other numbers found: {s().cas_alternatives.join(", ")}</span></Show></td></tr>
                <tr><td>PubChem</td><td><Show when={s().pubchem_url} fallback="—"><a href={s().pubchem_url!} target="_blank">open</a></Show></td></tr>
              </tbody>
            </table>
          </div>

          <div class="card">
            <h2>Screening at a glance</h2>
            <Show when={synthetases().length > 0} fallback={<p class="muted mt0">Not tried yet.</p>}>
              <ActivityBars rows={synthetases().slice(0, 6)} />
              <p class="muted fs-85 mt8-only">
                Best activity relative to WT, {synthetases().length} synthetase{synthetases().length === 1 ? "" : "s"} in {s().results.length} run{s().results.length === 1 ? "" : "s"}.{" "}
                <a href="#screening" onClick={goto("screening")}>All synthetases</a>
              </p>
            </Show>
          </div>

          <div class="card">
            <h2>In the lab</h2>
            <table>
              <tbody>
                <tr>
                  <td>Culture inoculated &amp; measured</td>
                  <td><Show when={s().results.length > 0} fallback={<span class="pill not-tried">no</span>}><span class="pill tried">yes</span></Show></td>
                </tr>
                <tr><td>Ordering tier</td><td>{dash(inventory()?.ordering_tier)}</td></tr>
                <tr><td>Stock location</td><td>{dash(inventory()?.stock_location_text)}</td></tr>
                <tr>
                  <td>Cheapest offer</td>
                  <td>
                    <Show when={cheapest()} fallback={<span class="muted">none on record</span>}>
                      {(o) => <>{o().vendor ? `${o().vendor} · ` : ""}{fixed(o().price_chf_per_g, 2)} CHF/g</>}
                    </Show>
                  </td>
                </tr>
              </tbody>
            </table>
            <p class="muted fs-85 mt8-only"><a href="#sourcing" onClick={goto("sourcing")}>Offers and inventory</a></p>
          </div>
        </div>

        <Show when={s().intended.length > 0}>
          <div class="card">
            <h2>Intended for <span class="muted-xs">{s().intended.length}</span></h2>
            <div class="chips">
              <For each={s().intended}>
                {(i) => (
                  <a class="chip link" href={href(`/synthetases/${i.synthetase.id}`)} title={`${unscore(i.basis)}${i.confidence ? `, ${i.confidence} confidence` : ""}`}>
                    {i.synthetase.name}<Show when={i.confidence}> <span class="muted">{i.confidence}</span></Show>
                  </a>
                )}
              </For>
            </div>
            <p class="muted fs-85 mt8-only">The evidence is under <a href="#provenance" onClick={goto("provenance")}>Provenance</a>.</p>
          </div>
        </Show>
      </Show>

      <Show when={tab() === "screening"}>
        <div class="card">
          <h2>Activity by synthetase <span class="muted-xs">{synthetases().length}</span></h2>
          <Show when={synthetases().length > 0} fallback={<p class="muted mt0">Not tried yet.</p>}>
            <p class="muted mt0">Best result of each synthetase's runs, relative to the wild type (one scale: the strongest synthetase fills the bar). Hover a value for its number of runs.</p>
            <ActivityBars rows={synthetases()} />
          </Show>
        </div>
        <Show when={s().results.length > 0}>
          <div class="card">
            <h2>Every run <span class="muted-xs">{s().results.length}</span></h2>
            <table>
              <thead><tr><th>Synthetase</th><th>Relative to WT</th><th>Run date</th><th>Plate</th><th>Media</th><th>In analysis</th></tr></thead>
              <tbody>
                <For each={s().results}>
                  {(r) => (
                    <tr>
                      <td><a href={href(`/synthetases/${r.synthetase_id}`)}>{r.synthetase_name}</a></td>
                      <td>{fixed(r.relative_to_wt, 3)}</td>
                      <td><a href={href(`/runs/${r.run_id}`)}>{r.run_date}</a></td>
                      <td>{r.plate_name}</td>
                      <td>{r.media}</td>
                      <td><AnalysisState state={r.analysis} /></td>
                    </tr>
                  )}
                </For>
              </tbody>
            </table>
          </div>
        </Show>
      </Show>

      <Show when={tab() === "literature"}>
        <ActivityCalls calls={s().literature_activity} by="synthetase" />
        <Show when={s().literature.length > 0}>
          <div class="card">
            <h2>Papers on this substrate <span class="muted-xs">{s().literature.length}</span></h2>
            <table>
              <thead><tr><th>Citation</th><th>Published PylRS system</th><th>Concentration</th><th>Side effects</th></tr></thead>
              <tbody>
                <For each={s().literature}>
                  {(r) => (
                    <tr>
                      <td><ReferenceLink reference={r.reference} /></td>
                      <td>{dash(r.system)}</td><td>{dash(r.used_concentration)}</td><td>{dash(r.side_effects)}</td>
                    </tr>
                  )}
                </For>
              </tbody>
            </table>
          </div>
        </Show>
      </Show>

      <Show when={tab() === "structure"}>
        <StructureTab s={s()} />
      </Show>

      <Show when={tab() === "sourcing"}>
        <div class="card">
          <h2>Procurement <span class="muted-xs">{offers().length}</span></h2>
          <Show when={offers().length > 0} fallback={<p class="muted mt0">No supplier offer on record.</p>}>
            <table>
              <thead><tr><th>Vendor</th><th>Catalogue #</th><th>Pack</th><th>Price</th></tr></thead>
              <tbody>
                <For each={offers()}>
                  {(o) => (
                    <tr>
                      <td><Show when={o.vendor_url} fallback={dash(o.vendor)}><a href={o.vendor_url!} target="_blank">{o.vendor ?? "link"}</a></Show></td>
                      <td>{dash(o.vendor_catalogue_number)}</td>
                      <td>{o.pack_size_mg ? `${o.pack_size_mg} mg` : "—"}</td>
                      <td>
                        <Show when={o.price_chf_per_g} fallback="—">
                          {fixed(o.price_chf_per_g, 2)} CHF/g<Show when={o.price_chf_for_pack}> <span class="muted">(CHF {fixed(o.price_chf_for_pack, 2)} per pack)</span></Show>
                        </Show>
                      </td>
                    </tr>
                  )}
                </For>
              </tbody>
            </table>
          </Show>
        </div>
        <div class="card">
          <h2>Inventory</h2>
          <table>
            <tbody>
              <tr><td>Ordering tier</td><td>{dash(inventory()?.ordering_tier)}</td></tr>
              <tr><td>Stock location</td><td>{dash(inventory()?.stock_location_text)}</td></tr>
              <tr><td>Inventory match</td><td>{dash(inventory()?.inventory_match_result)}</td></tr>
              <tr><td>Match basis</td><td>{dash(inventory()?.inventory_match_basis)}</td></tr>
              <Show when={inventory()?.inventory_source}><tr><td>Inventory source</td><td>{inventory()?.inventory_source}</td></tr></Show>
            </tbody>
          </table>
        </div>
      </Show>

      <Show when={tab() === "provenance"}>
        <div class="card">
          <h2>Intended for synthetases <span class="muted-xs">{s().intended.length}</span></h2>
          <Show when={s().intended.length > 0} fallback={<p class="muted mt0">Not intended for any synthetase on record.</p>}>
            <table>
              <thead><tr><th>Synthetase</th><th>Basis</th><th>Confidence</th><th>Mutation check</th><th>Evidence</th></tr></thead>
              <tbody>
                <For each={s().intended}>
                  {(i) => (
                    <tr>
                      <td><a href={href(`/synthetases/${i.synthetase.id}`)}>{i.synthetase.name}</a></td>
                      <td>{unscore(i.basis)}</td>
                      <td>{dash(i.confidence)}</td>
                      <td>{unscore(i.mutation_check)}</td>
                      <td>
                        {dash(i.evidence)}
                        <For each={i.references}>{(r) => <><br /><span class="fs-85"><ReferenceLink reference={r} /></span></>}</For>
                      </td>
                    </tr>
                  )}
                </For>
              </tbody>
            </table>
          </Show>
        </div>
      </Show>
    </>
  );
}

/** The best prediction of the substrate in a Mol* viewer (the pair with the highest ligand ipTM first, the others a click away), then the Boltz table. */
function StructureTab(props: { s: SubstrateDetail }) {
  const s = () => props.s;
  const withStructure = () => s().boltz_pairs.filter((p) => p.best_structure_id !== null);
  const first = () => [...withStructure()].sort((a, b) => Number(!!a.outdated_reason) - Number(!!b.outdated_reason) || (b.scores.ligand_iptm.mean ?? -1) - (a.scores.ligand_iptm.mean ?? -1))[0];
  const [chosen, setChosen] = createSignal<number | null>(null);
  const shownId = () => chosen() ?? first()?.best_structure_id ?? null;
  const shown = () => withStructure().find((p) => p.best_structure_id === shownId());
  const [show, setShow] = createSignal<ViewerShow | null>(null);
  const [nonce, setNonce] = createSignal(0);
  const [active, setActive] = createSignal<string | null>(null);
  const focus = (key: string | null, target: ViewerShow) => {
    setActive(key);
    setShow(target);
    setNonce(nonce() + 1);
  };
  const pairText = (p: BoltzPair) => `${p.synthetase_name} · ${p.substrate_form === "amp" ? "ncAA-AMP" : "ncAA + ATP"} · ${p.oligomeric_state}`;

  return (
    <>
      <Show when={s().boltz_pairs.length === 0}>
        <div class="card"><p class="muted mt0">No Boltz-2 predictions have been imported for this substrate yet.</p></div>
      </Show>
      <Show when={shownId() !== null}>
        <div class="card">
          <div class="card-header">
            <h2>Structure</h2>
            <div class="header-actions">
              <select aria-label="Prediction to show" value={String(shownId())} onChange={(e) => { setChosen(Number(e.currentTarget.value)); focus(null, []); }}>
                <For each={withStructure()}>
                  {(p) => <option value={String(p.best_structure_id)}>{pairText(p)}{p.outdated_reason ? " (outdated)" : ""}{p.scores.ligand_iptm.mean !== null ? ` · ligand ipTM ${fixed(p.scores.ligand_iptm.mean, 2)}` : ""}</option>}
                </For>
              </select>
              <a href={`/boltz/structures/${shownId()}/download`}><button type="button" class="secondary">Download .cif</button></a>
            </div>
          </div>
          <Show when={shown()}>
            {(p) => (
              <p class="muted fs-85 mt0">
                The prediction with the highest confidence score for <a href={href(`/synthetases/${p().synthetase_id}`)}>{p().synthetase_name}</a> ({p().n_predictions} prediction{p().n_predictions === 1 ? "" : "s"} in its seeds; confidence {fixed(p().scores.confidence_score.mean, 3)}, pLDDT {fixed(p().scores.complex_plddt.mean, 3)}).
              </p>
            )}
          </Show>
          <Show when={ligandCopies(shown()) > 0}>
            <div class="chips chips-tight">
              <span class="muted fs-85">Zoom to</span>
              <LigandChips copies={ligandCopies(shown())} active={active()} onPick={focus} />
              <Show when={active() !== null}><button type="button" class="chip" onClick={() => focus(null, [])}>clear</button></Show>
            </div>
          </Show>
          <MolstarViewer url={shownId() === null ? null : `/boltz/structures/${shownId()}/download`} label={shown() ? pairText(shown()!) : undefined} show={show()} nonce={nonce()} height={440} />
        </div>
      </Show>
      <BoltzPredictions pairs={s().boltz_pairs} mode="substrate" measured={s().boltz_measured} onShow={(p) => { setChosen(p.best_structure_id); focus(null, []); }} shown={shownId()} />
    </>
  );
}
