import { For, Show } from "solid-js";
import type { BoltzPair } from "../lib/types";
import type { ViewerShow } from "./MolstarViewer";

/** How many ligand copies a prediction has: one per protein chain (two in a dimer), none for a prediction without a substrate. */
export const ligandCopies = (pair: BoltzPair | undefined): number => (!pair || pair.substrate_form === "none" ? 0 : pair.oligomeric_state === "dimer" ? 2 : 1);

/** The chips that zoom the viewer to the ligand in the binding site of a protein chain (A, B), or to every ligand; they sit in a row of chips of the page, which also keeps what is chosen (`active`). */
export function LigandChips(props: { copies: number; active: string | null; onPick: (key: string, target: ViewerShow) => void }) {
  const chains = () => ["A", "B"].slice(0, props.copies);
  return (
    <>
      <For each={chains()}>
        {(chain) => (
          <button type="button" class={props.active === `ligand-${chain}` ? "chip designed active" : "chip designed"} onClick={() => props.onPick(`ligand-${chain}`, { ligand: chain })} title={`Draw the ligand and its pocket (residues within 5 Å) and zoom to the ligand in the binding site of chain ${chain}`}>
            ligand{props.copies > 1 ? ` in chain ${chain}` : ""}
          </button>
        )}
      </For>
      <Show when={props.copies > 1}>
        <button type="button" class={props.active === "ligand-all" ? "chip designed active" : "chip designed"} onClick={() => props.onPick("ligand-all", { ligand: null })} title="Draw every ligand and zoom to the first">all ligands</button>
      </Show>
    </>
  );
}
