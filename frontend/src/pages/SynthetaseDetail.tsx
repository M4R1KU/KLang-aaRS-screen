import { createMemo, createSignal, For, Show } from "solid-js";
import { useParams } from "@solidjs/router";
import { href } from "../router";
import { getJson } from "../lib/api";
import { capitalize, fixed, unscore } from "../lib/format";
import type { BoltzPair, SynthetaseDetail } from "../lib/types";
import { Page } from "../components/Page";
import { Organism } from "../components/Organism";
import { AnalysisState, Commas, ReferenceLink } from "../components/Bits";
import { ActivityBars, bestRows } from "../components/ActivityBars";
import { ActivityCalls } from "../components/ActivityCalls";
import { createTabs, TabBar } from "../components/Tabs";
import { BoltzPredictions } from "../components/BoltzPredictions";
import { MolstarViewer, type ViewerShow } from "../components/MolstarViewer";
import { LigandChips, ligandCopies } from "../components/LigandChips";
import { PlateDot } from "../components/PlateColor";

export default function SynthetaseDetailPage() {
  const params = useParams();
  const data = createMemo(() => getJson<SynthetaseDetail>(`/api/ui/synthetases/${params.id}`));
  return (
    <Page>
      <Detail s={data()} />
    </Page>
  );
}

type Tab = "overview" | "screening" | "literature" | "structure" | "sequence" | "provenance";
const TABS: Tab[] = ["overview", "screening", "literature", "structure", "sequence", "provenance"];
const TAB_LABELS: Record<Tab, string> = { overview: "Overview", screening: "Screening", literature: "Literature", structure: "Predictions and structure", sequence: "Sequence and plasmids", provenance: "Provenance" };

/** The best result of every substrate (best of its runs), strongest first, with how many runs it has. */
const bySubstrate = (results: SynthetaseDetail["results"]) => bestRows(results, (r) => ({ id: r.substrate_id, label: r.substrate_abbreviation ?? r.substrate_full_name }), "/substrates");

function Detail(props: { s: SynthetaseDetail }) {
  const s = () => props.s;
  const [tab, setTab] = createTabs(TABS, "overview");
  const substrates = () => bySubstrate(s().results);
  const countOf = (t: Tab) => (t === "screening" ? substrates().length : t === "literature" ? s().literature_activity.length : t === "structure" ? s().boltz_pairs.length : null);
  const linked = (items: { id: number; name: string }[]) => <Commas items={items}>{(m) => <a href={href(`/synthetases/${m.id}`)}>{m.name}</a>}</Commas>;
  const goto = (next: Tab) => (event: Event) => {
    event.preventDefault();
    setTab(next);
  };

  return (
    <>
      <p><a href={href("/synthetases")}>← All synthetases</a></p>
      <div class="page-header">
        <h1>{s().name}<Show when={s().is_wildtype}> <span class="badge-role">wt</span></Show></h1>
      </div>
      <p class="subtitle">
        {s().scaffold_name}
        <Show when={s().organism}> · <Organism organism={s().organism} /></Show>
        {" "}· {capitalize(s().oligomeric_state)}
        <Show when={s().sequence}> · {s().sequence!.length} aa</Show>
        <Show when={s().alias_names}> · also called {s().alias_names}</Show>
      </p>

      <TabBar tabs={TABS} labels={TAB_LABELS} tab={tab()} onSelect={setTab} count={countOf} label="Synthetase sections" />

      <Show when={tab() === "overview"}>
        <div class="grid-2">
          <div class="card">
            <h2>Identity</h2>
            <table>
              <tbody>
                <tr><td>Parent scaffold</td><td>{s().scaffold_name}<Show when={s().scaffold_variant}> <span class="muted">({s().scaffold_variant})</span></Show></td></tr>
                <Show when={s().sequence_source}><tr><td>Parent sequence</td><td>{s().sequence_source}</td></tr></Show>
                <tr><td>Oligomeric state</td><td>{capitalize(s().oligomeric_state)} <span class="muted">(of the scaffold)</span></td></tr>
                <Show when={s().made_from.length > 0}><tr><td>Made from</td><td>{linked(s().made_from)}</td></tr></Show>
                <Show when={s().makes.length > 0}><tr><td>Starting point of</td><td>{linked(s().makes)}</td></tr></Show>
                <Show when={s().groups.length > 0}>
                  <tr>
                    <td>Groups</td>
                    <td>{s().groups.map((g) => g.label).join(", ")} <a href="#provenance" onClick={goto("provenance")} class="muted fs-85">details</a></td>
                  </tr>
                </Show>
                <Show when={s().lab_comments}><tr><td>Lab comments</td><td>{s().lab_comments}</td></tr></Show>
              </tbody>
            </table>
          </div>

          <div class="card">
            <h2>Mutations <span class="muted-xs">{s().mutations.length}{s().loop_replacements.length > 0 ? ` + ${s().loop_replacements.length} loop swap` : ""}</span></h2>
            <Show
              when={s().mutations.length > 0 || s().loop_replacements.length > 0}
              fallback={<p class="muted mt0">{s().sequence ? "No mutations: the sequence is the parent scaffold's." : "No sequence on record, so its mutations are unknown."}</p>}
            >
              <div class="chips">
                <For each={s().mutations}>
                  {(m) => <span class={m.is_designed ? "chip designed" : "chip"} title={`${m.is_designed ? "designed" : "background"} mutation at position ${m.position}`}>{m.wildtype_residue ?? "?"}{m.position}{m.mutant_residue}</span>}
                </For>
                <For each={s().loop_replacements}>
                  {(l) => <span class="chip loop" title={`loop swap ${l.start}–${l.end}`}>{l.start}–{l.end} → {l.motif}</span>}
                </For>
              </div>
              <p class="muted fs-85 mt8-only">Numbering of the parent scaffold. Filled chips are designed mutations, outlined ones are background mutations.</p>
            </Show>
          </div>

          <div class="card">
            <h2>Screening at a glance</h2>
            <Show when={substrates().length > 0} fallback={<p class="muted mt0">Not tried against any substrate yet.</p>}>
              <ActivityBars rows={substrates().slice(0, 6)} />
              <p class="muted fs-85 mt8-only">
                Best activity relative to WT, {substrates().length} substrate{substrates().length === 1 ? "" : "s"} in {s().results.length} run{s().results.length === 1 ? "" : "s"}.{" "}
                <a href="#screening" onClick={goto("screening")}>All substrates</a>
              </p>
            </Show>
          </div>

          <div class="card">
            <h2>Where it is</h2>
            <table>
              <tbody>
                <For each={s().placements}>
                  {(p) => <tr><td class="nowrap"><PlateDot color={p.plate_color} /><a href={href(`/plates/${p.plate_id}`)}>{p.plate_name}</a></td><td>{p.well} <span class="muted">{p.role.replaceAll("_", " ")}</span></td></tr>}
                </For>
                <For each={s().reporters}>
                  {(r) => (
                    <tr>
                      <td>{r.is_primary ? "Primary reporter" : "Secondary reporter"}</td>
                      <td>
                        <a href={href(`/reporters?reporter=${r.reporter_id}`)}>{r.reporter_name}</a>
                        <Show when={r.trna}>{(t) => <> <span class="muted">tRNA {t().lab_class ?? "?"}</span></>}</Show>
                      </td>
                    </tr>
                  )}
                </For>
              </tbody>
            </table>
            <Show when={s().placements.length === 0 && s().reporters.length === 0}><p class="muted mt0">Not placed on any plate.</p></Show>
            <p class="muted fs-85 mt8-only"><a href="#sequence" onClick={goto("sequence")}>Plasmid maps and the sequence</a></p>
          </div>
        </div>

        <Show when={s().intended.length > 0}>
          <div class="card">
            <h2>Intended for <span class="muted-xs">{s().intended.length}</span></h2>
            <div class="chips">
              <For each={s().intended}>
                {(i) => <a class="chip link" href={href(`/substrates/${i.substrate_id}`)} title={`${unscore(i.basis)}${i.confidence ? `, ${i.confidence} confidence` : ""}`}>{i.substrate_label}<Show when={i.confidence}> <span class="muted">{i.confidence}</span></Show></a>}
              </For>
            </div>
            <p class="muted fs-85 mt8-only">The evidence is under <a href="#provenance" onClick={goto("provenance")}>Provenance</a>.</p>
          </div>
        </Show>
      </Show>

      <Show when={tab() === "screening"}>
        <div class="card">
          <h2>Activity by substrate <span class="muted-xs">{substrates().length}</span></h2>
          <Show when={substrates().length > 0} fallback={<p class="muted mt0">Not tried against any substrate yet.</p>}>
            <p class="muted mt0">Best result of each substrate's runs, relative to the wild type (one scale: the strongest substrate fills the bar). Hover a value for its number of runs.</p>
            <ActivityBars rows={substrates()} />
          </Show>
        </div>
        <Show when={s().results.length > 0}>
          <div class="card">
            <h2>Every run <span class="muted-xs">{s().results.length}</span></h2>
            <table>
              <thead><tr><th>Substrate</th><th>Relative to WT</th><th>Run date</th><th>Plate</th><th>Media</th><th>In analysis</th></tr></thead>
              <tbody>
                <For each={s().results}>
                  {(r) => (
                    <tr>
                      <td><a href={href(`/substrates/${r.substrate_id}`)}>{r.substrate_abbreviation ?? r.substrate_full_name}</a></td>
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
        <ActivityCalls calls={s().literature_activity} by="substrate" />
      </Show>

      <Show when={tab() === "structure"}>
        <StructureTab s={s()} />
      </Show>

      <Show when={tab() === "sequence"}>
        <SequenceTab s={s()} />
      </Show>

      <Show when={tab() === "provenance"}>
        <ProvenanceTab s={s()} linked={linked} />
      </Show>
    </>
  );
}

/** The best prediction of the synthetase in a Mol* viewer, with the other pairs a click away and the mutations to zoom to, then the Boltz table. */
function StructureTab(props: { s: SynthetaseDetail }) {
  const s = () => props.s;
  const withStructure = () => s().boltz_pairs.filter((p) => p.best_structure_id !== null);
  // the best current prediction (highest ligand ipTM) to start with
  const first = () => [...withStructure()].sort((a, b) => Number(!!a.outdated_reason) - Number(!!b.outdated_reason) || (b.scores.ligand_iptm.mean ?? -1) - (a.scores.ligand_iptm.mean ?? -1))[0];
  const [chosen, setChosen] = createSignal<number | null>(null);
  const shownId = () => chosen() ?? first()?.best_structure_id ?? null;
  const shown = () => withStructure().find((p) => p.best_structure_id === shownId());
  const [show, setShow] = createSignal<ViewerShow | null>(null);
  const [nonce, setNonce] = createSignal(0);
  const [active, setActive] = createSignal<string | null>(null);
  const designed = () => s().mutations.filter((m) => m.is_designed);
  const focus = (key: string | null, target: ViewerShow) => {
    setActive(key);
    setShow(target);
    setNonce(nonce() + 1);
  };
  const pairText = (p: BoltzPair) => `${p.substrate_label} · ${p.substrate_form === "amp" ? "ncAA-AMP" : p.substrate_form === "none" ? "protein + tRNA only" : "ncAA + ATP"} · ${p.oligomeric_state}`;

  return (
    <>
      <Show when={s().boltz_pairs.length === 0}>
        <div class="card"><p class="muted mt0">No Boltz-2 predictions have been imported for this synthetase yet.</p></div>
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
              <Show when={shownId() !== null}><a href={`/boltz/structures/${shownId()}/download`}><button type="button" class="secondary">Download .cif</button></a></Show>
            </div>
          </div>
          <Show when={shown()}>
            {(p) => (
              <p class="muted fs-85 mt0">
                The prediction with the highest confidence score for <Show when={p().substrate_id !== null} fallback={<span>{p().substrate_label}</span>}><a href={href(`/substrates/${p().substrate_id}`)}>{p().substrate_label}</a></Show> ({p().n_predictions} prediction{p().n_predictions === 1 ? "" : "s"} in its seeds; confidence {fixed(p().scores.confidence_score.mean, 3)}, pLDDT {fixed(p().scores.complex_plddt.mean, 3)}).
              </p>
            )}
          </Show>
          <Show when={designed().length > 0 || ligandCopies(shown()) > 0}>
            <div class="chips chips-tight">
              <span class="muted fs-85">Zoom to</span>
              <For each={designed()}>
                {(m) => (
                  <button type="button" class={active() === `m${m.position}` ? "chip designed active" : "chip designed"} onClick={() => focus(`m${m.position}`, [m.position])} title="Select this residue in every protein chain and zoom to it">
                    {m.wildtype_residue ?? "?"}{m.position}{m.mutant_residue}
                  </button>
                )}
              </For>
              <Show when={designed().length > 1}>
                <button type="button" class={active() === "all" ? "chip designed active" : "chip designed"} onClick={() => focus("all", designed().map((m) => m.position))}>all designed</button>
              </Show>
              <LigandChips copies={ligandCopies(shown())} active={active()} onPick={focus} />
              <Show when={active() !== null}><button type="button" class="chip" onClick={() => focus(null, [])}>clear</button></Show>
            </div>
          </Show>
          <MolstarViewer url={shownId() === null ? null : `/boltz/structures/${shownId()}/download`} label={shown() ? pairText(shown()!) : undefined} show={show()} nonce={nonce()} height={440} />
          <p class="muted fs-80 mt8-only">The residue numbers are those of the parent scaffold, as in the mutation list, which is the numbering of the predicted sequence.</p>
        </div>
      </Show>
      <BoltzPredictions pairs={s().boltz_pairs} mode="synthetase" measured={s().boltz_measured} onShow={(p) => { setChosen(p.best_structure_id); focus(null, []); }} shown={shownId()} />
    </>
  );
}

function SequenceTab(props: { s: SynthetaseDetail }) {
  const s = () => props.s;
  const otherMaps = () => s().maps.filter((m) => !m.is_primary);
  const [showOther, setShowOther] = createSignal(false);
  return (
    <>
      <div class="card">
        <h2>Sequence</h2>
        <Show when={s().sequence} fallback={<p class="muted">This synthetase has no protein sequence (it cannot be predicted with Boltz).</p>}>
          {(seq) => (
            <>
              <p class="mt0">
                {seq().length} aa · {seq().origin === "plasmid_map" ? "from the plasmid map" : "built from the parent scaffold and the mutations"}
                <Show when={seq().plasmid_map_id}> · <a href={href(`/plasmid-maps/${seq().plasmid_map_id}`)}>map</a></Show>
              </p>
              <p class="mono fs-80 mt8 sequence-text">{seq().sequence}</p>
            </>
          )}
        </Show>
      </div>
      <Show when={s().maps.length > 0 || s().reporters.length > 0}>
        <div class="card">
          <h2>Plasmids and reporters</h2>
          <table>
            <tbody>
              <For each={s().maps}>
                {(m) => (
                  <Show when={m.is_primary || showOther()}>
                    <tr>
                      <td>Map{m.is_primary ? " (primary)" : ""}</td>
                      <td>
                        <a class="mono fs-80" href={href(`/plasmid-maps/${m.id}`)}>{m.path}</a>{" "}
                        <span class="muted">({m.bp} bp{m.topology ? `, ${m.topology}` : ""})</span>
                      </td>
                    </tr>
                  </Show>
                )}
              </For>
              <For each={s().reporters}>
                {(r) => (
                  <tr>
                    <td>{r.is_primary ? "Primary reporter" : "Secondary reporter"}</td>
                    <td>
                      <a href={href(`/reporters?reporter=${r.reporter_id}`)}>{r.reporter_name}</a>
                      <Show when={r.trna}>{(t) => <> <span class="muted">tRNA {t().lab_class ?? "?"}, {t().length} nt</span></>}</Show>
                    </td>
                  </tr>
                )}
              </For>
            </tbody>
          </table>
          <Show when={otherMaps().length > 0}>
            <p class="muted mt8-only">
              {otherMaps().length} other plasmid map{otherMaps().length === 1 ? "" : "s"} besides the primary one.{" "}
              <button type="button" class="secondary" aria-expanded={showOther() ? "true" : "false"} onClick={() => setShowOther(!showOther())}>
                {showOther() ? "Show less" : "Show more"}
              </button>
            </p>
          </Show>
        </div>
      </Show>
    </>
  );
}

function ProvenanceTab(props: { s: SynthetaseDetail; linked: (items: { id: number; name: string }[]) => any }) {
  const s = () => props.s;
  return (
    <>
      <div class="card">
        <h2>Intended substrates <span class="muted-xs">{s().intended.length}</span></h2>
        <Show when={s().intended.length > 0} fallback={<p class="muted mt0">No intended substrate on record.</p>}>
          <table>
            <thead><tr><th>Substrate</th><th>Basis</th><th>Confidence</th><th>Mutation check</th><th>Evidence</th></tr></thead>
            <tbody>
              <For each={s().intended}>
                {(i) => (
                  <tr>
                    <td><a href={href(`/substrates/${i.substrate_id}`)}>{i.substrate_label}</a></td>
                    <td>{unscore(i.basis)}</td>
                    <td>{i.confidence ?? "—"}</td>
                    <td>{unscore(i.mutation_check)}</td>
                    <td>
                      {i.evidence ?? "—"}
                      <For each={i.references}>{(r) => <><br /><span class="fs-85"><ReferenceLink reference={r} /></span></>}</For>
                    </td>
                  </tr>
                )}
              </For>
            </tbody>
          </table>
        </Show>
      </div>

      <Show when={s().groups.length > 0}>
        <div class="card">
          <h2>Groups <span class="muted-xs">{s().groups.length}</span></h2>
          <table>
            <tbody>
              <For each={s().groups}>
                {(g) => {
                  const others = g.members.filter((m) => m.id !== s().id);
                  return (
                    <tr>
                      <td>{g.kind_text} <span class="muted">({g.label}{g.basis ? `, ${g.basis}` : ""}{g.is_first_in_group ? ", first of its group" : ""})</span></td>
                      <td><Show when={others.length > 0} fallback="—">{props.linked(others)}</Show></td>
                    </tr>
                  );
                }}
              </For>
            </tbody>
          </table>
        </div>
      </Show>

      <Show when={s().mutations.length > 0 || s().loop_replacements.length > 0}>
        <div class="card">
          <h2>Mutation list</h2>
          <table>
            <thead><tr><th>Position</th><th>Change</th><th>Kind</th></tr></thead>
            <tbody>
              <For each={s().mutations}>
                {(m) => <tr><td>{m.position}</td><td>{m.wildtype_residue ?? "?"} → {m.mutant_residue}</td><td>{m.is_designed ? "designed" : "background"}</td></tr>}
              </For>
              <For each={s().loop_replacements}>
                {(l) => <tr><td>{l.start}–{l.end}</td><td class="mono-plain">→ {l.motif}</td><td>loop swap</td></tr>}
              </For>
            </tbody>
          </table>
        </div>
      </Show>

      <Show when={s().references.length > 0 || s().scaffold_references.length > 0}>
        <div class="card">
          <h2>References <span class="muted-xs">{s().references.length}</span></h2>
          <Show when={s().references.length > 0}>
            <table>
              <thead><tr><th>Role</th><th>Type</th><th>Citation</th></tr></thead>
              <tbody>
                <For each={s().references}>{(r) => <tr><td>{r.role ?? "—"}</td><td>{r.citation_type}</td><td><ReferenceLink reference={r} /></td></tr>}</For>
              </tbody>
            </table>
          </Show>
          <Show when={s().scaffold_references.length > 0}>
            <p class="muted fs-85 mt8-only">
              Scaffold:{" "}
              <For each={s().scaffold_references}>{(r, i) => <>{i() > 0 ? "; " : ""}<ReferenceLink reference={r} /></>}</For>
            </p>
          </Show>
        </div>
      </Show>
    </>
  );
}
