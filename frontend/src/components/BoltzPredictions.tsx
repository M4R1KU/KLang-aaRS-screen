import { For, Show } from "solid-js";
import { href } from "../router";
import { createSort } from "../lib/sort";
import { fixed } from "../lib/format";
import type { BoltzPair, Score } from "../lib/types";

function ScoreCell(props: { score: Score }) {
  return (
    <Show when={props.score.mean !== null} fallback="—">
      {fixed(props.score.mean, 3)}
      <Show when={props.score.sd !== null}> <span class="muted">± {fixed(props.score.sd, 3)}</span></Show>
    </Show>
  );
}

/**
 * Imported Boltz-2 predictions next to the measured activity. `mode` "substrate": the page of a substrate, the rows are
 * synthetases; "synthetase": the page of a synthetase, the rows are substrates. `measured`: id of the row's other entity ->
 * best activity relative to WT. `onShow` (the synthetase page): a button per row shows its best structure in the viewer; `shown` = the structure that is shown now.
 */
export function BoltzPredictions(props: { pairs: BoltzPair[]; mode: "substrate" | "synthetase"; measured: Record<string, number>; onShow?: (pair: BoltzPair) => void; shown?: number | null }) {
  const other = (pair: BoltzPair) => (props.mode === "substrate" ? pair.synthetase_id : pair.substrate_id);
  const sort = createSort(() => props.pairs, {
    name: (r) => (props.mode === "substrate" ? r.synthetase_name : r.substrate_label),
    form: (r) => r.substrate_form,
    state: (r) => r.oligomeric_state,
    campaign: (r) => r.campaign,
    n: (r) => r.n_predictions,
    ligand_iptm: (r) => r.scores.ligand_iptm.mean,
    iptm: (r) => r.scores.iptm.mean,
    plddt: (r) => r.scores.complex_plddt.mean,
    confidence: (r) => r.scores.confidence_score.mean,
    affinity: (r) => r.scores.affinity_pred_value.mean,
    measured: (r) => props.measured[String(other(r))],
  });
  const campaigns = () => new Set(props.pairs.map((pair) => pair.campaign)).size;
  const Th = (p: { key: string; title?: string; children: any }) => (
    <th data-sort={p.key} title={p.title} class={sort.headerClass(p.key)} onClick={() => sort.toggle(p.key)}>{p.children}</th>
  );

  return (
    <Show when={props.pairs.length > 0}>
      <div class="card" id="boltz-predictions">
        <h2>Boltz-2 predictions and measured activity ({props.pairs.length})</h2>
        <p class="muted mt0">
          Imported predictions, summarised over their seeds (mean ± SD; every prediction counts once, with its best model).{" "}
          <b>Ligand ipTM</b> and <b>ipTM</b> are Boltz's confidence in the ligand / interface placement, <b>pLDDT</b> in the structure itself (all 0–1, higher is better).{" "}
          <b>Affinity</b> is the predicted log<sub>10</sub>(IC<sub>50</sub>) in µM (lower = stronger binding). <b>Measured</b> is the best activity relative to WT in the screen.
        </p>
        <table class="sortable">
          <thead>
            <tr>
              <Th key="name">{props.mode === "substrate" ? "Synthetase" : "Substrate"}</Th>
              <Th key="form">Form</Th>
              <Th key="state">State</Th>
              <Show when={campaigns() > 1}><Th key="campaign">Campaign</Th></Show>
              <Th key="n">Predictions</Th>
              <Th key="ligand_iptm" title="Boltz ligand ipTM">Ligand ipTM</Th>
              <Th key="iptm" title="Boltz ipTM">ipTM</Th>
              <Th key="plddt" title="Mean pLDDT of the complex">pLDDT</Th>
              <Th key="confidence" title="Boltz confidence score (ranking score)">Confidence</Th>
              <Th key="affinity" title="log10(IC50 in uM), mean over the predictions that have an affinity">Affinity</Th>
              <Th key="measured" title="Best activity relative to WT in the plate-reader screen">Measured</Th>
              <th>Structure</th>
            </tr>
          </thead>
          <tbody>
            <For each={sort.sorted()}>
              {(r) => (
                <tr>
                  <td>
                    <Show when={props.mode === "substrate"} fallback={r.substrate_id === null ? <span>{r.substrate_label}</span> : <a href={href(`/substrates/${r.substrate_id}`)}>{r.substrate_label}</a>}>
                      <a href={href(`/synthetases/${r.synthetase_id}`)}>{r.synthetase_name}</a>
                    </Show>
                    <Show when={r.outdated_reason}> <span class="badge-role" title={r.outdated_reason!}>outdated</span></Show>
                  </td>
                  <td>{r.substrate_form === "amp" ? "ncAA-AMP" : r.substrate_form === "none" ? "protein + tRNA only" : "ncAA + ATP"}</td>
                  <td>{r.oligomeric_state}</td>
                  <Show when={campaigns() > 1}><td>{r.campaign}</td></Show>
                  <td>{r.n_predictions}</td>
                  <td><ScoreCell score={r.scores.ligand_iptm} /></td>
                  <td><ScoreCell score={r.scores.iptm} /></td>
                  <td><ScoreCell score={r.scores.complex_plddt} /></td>
                  <td><ScoreCell score={r.scores.confidence_score} /></td>
                  <td title={r.affinity_probability_binary_mean !== null ? `probability of being a binder: ${fixed(r.affinity_probability_binary_mean, 2)} (${r.n_affinity} prediction(s))` : undefined}>
                    <ScoreCell score={r.scores.affinity_pred_value} />
                  </td>
                  <td>{fixed(props.measured[String(other(r))], 3)}</td>
                  <td>
                    <Show when={r.best_structure_id} fallback="—">
                      <Show when={props.onShow}>
                        <button type="button" class={r.best_structure_id === props.shown ? "" : "secondary"} onClick={() => props.onShow!(r)} title="Show the prediction with the highest confidence score in the viewer">{r.best_structure_id === props.shown ? "shown" : "view"}</button>{" "}
                      </Show>
                      <a href={`/boltz/structures/${r.best_structure_id}/download`} title="The prediction with the highest confidence score (.cif)">{props.onShow ? ".cif" : "best (.cif)"}</a>
                    </Show>
                  </td>
                </tr>
              )}
            </For>
          </tbody>
        </table>
      </div>
    </Show>
  );
}
