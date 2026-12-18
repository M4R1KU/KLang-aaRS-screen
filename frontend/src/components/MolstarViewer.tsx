import { createEffect, createSignal, onSettled, Show } from "solid-js";
// Mol*'s prebuilt viewer is a plain script (it defines `molstar` on the page), so Vite only copies the two files and gives their addresses; they are loaded when the first structure is shown
import molstarScript from "molstar/build/viewer/molstar.js?url";
import molstarStyles from "molstar/build/viewer/molstar.css?url";

type ViewerApi = {
  plugin: { clear(): Promise<void> };
  loadStructureFromUrl(url: string, format: string, isBinary: boolean, options?: { label?: string }): Promise<void>;
  structureInteractivity(options: { expression?: (builder: any) => any; action: string | string[]; focusOptions?: Record<string, unknown> }): void;
  handleResize(): void;
  dispose(): void;
};
type MolstarApi = { Viewer: { create(element: HTMLElement, options: Record<string, unknown>): Promise<ViewerApi> } };

let loading: Promise<MolstarApi> | null = null;
/** Mol* (about 5 MB) is fetched once, when the first viewer needs it. */
function loadMolstar(): Promise<MolstarApi> {
  loading ??= new Promise<MolstarApi>((resolve, reject) => {
    const css = document.createElement("link");
    css.rel = "stylesheet";
    css.href = molstarStyles;
    document.head.append(css);
    const script = document.createElement("script");
    script.src = molstarScript;
    script.onload = () => ((window as any).molstar ? resolve((window as any).molstar as MolstarApi) : reject(new Error("The Mol* viewer did not start.")));
    script.onerror = () => {
      loading = null;
      reject(new Error("The Mol* viewer could not be loaded."));
    };
    document.head.append(script);
  });
  return loading;
}

/** A residue set (by the residue numbers of the structure, in every protein chain) as a Mol* expression. */
const residues = (positions: number[], chain?: string) => (MS: any) =>
  MS.struct.generator.atomGroups({
    "residue-test": MS.core.set.has([MS.core.type.set(positions), MS.struct.atomProperty.macromolecular.auth_seq_id()]),
    ...(chain ? { "chain-test": MS.core.rel.eq([MS.struct.atomProperty.macromolecular.auth_asym_id(), chain]) } : {}),
    "group-by": MS.struct.atomProperty.macromolecular.residueKey(),
  });

/** What the viewer draws as sticks and zooms to: residue numbers (of the protein chains), or the ligand: `chain` = the protein chain whose binding site to go to, null = every ligand. */
export type ViewerShow = number[] | { ligand: string | null };

// Boltz names the ligands of a prediction LIG1, LIG2, ... (ATP and Mg2+ keep their own names)
const LIGAND_NAMES = Array.from({ length: 9 }, (_, i) => `LIG${i + 1}`);
const ligands = (MS: any) =>
  MS.struct.generator.atomGroups({
    "residue-test": MS.core.set.has([MS.core.type.set(LIGAND_NAMES), MS.struct.atomProperty.macromolecular.label_comp_id()]),
    "group-by": MS.struct.atomProperty.macromolecular.residueKey(),
  });
/** The ligand that sits in (within 5 Å of) a protein chain; with no chain, all ligands. */
const ligandAt = (chain: string | null) => (MS: any) =>
  chain === null
    ? ligands(MS)
    : MS.struct.filter.within({
        0: ligands(MS),
        target: MS.struct.generator.atomGroups({ "chain-test": MS.core.rel.eq([MS.struct.atomProperty.macromolecular.auth_asym_id(), chain]) }),
        "max-radius": 5,
      });
/** The whole residues within 5 Å of that ligand (its pocket), without the ligands themselves (they are drawn in their own colour). */
const pocketOf = (chain: string | null) => (MS: any) =>
  MS.struct.modifier.exceptBy({ 0: MS.struct.modifier.includeSurroundings({ 0: ligandAt(chain)(MS), radius: 5, "as-whole-residues": true }), by: ligands(MS) });

/**
 * The structure at `url` (an mmCIF) in a Mol* viewer. `show` = residues (by number) or the ligand to draw as sticks and zoom to (changes of `nonce` do it again, so the same thing can be asked twice);
 * `show` = [] removes them and resets the camera. The structure is replaced when `url` changes; the viewer is made once and removed with the component.
 */
export function MolstarViewer(props: { url: string | null; label?: string; show: ViewerShow | null; nonce: number; height?: number }) {
  let host!: HTMLDivElement;
  let viewer: ViewerApi | null = null;
  let loaded: string | null = null;
  let builder: any = null; // Mol*'s MolScript builder, which it only hands to an expression
  let markedRefs: string[] = []; // the ball-and-stick representations of what is shown
  const [status, setStatus] = createSignal<string | null>(null);
  const [ready, setReady] = createSignal(false);

  const load = async (url: string | null, label: string | undefined) => {
    if (!viewer || !url || url === loaded) return;
    loaded = url;
    setStatus("Loading the structure…");
    try {
      await viewer.plugin.clear();
      markedRefs = [];
      await viewer.loadStructureFromUrl(url, "mmcif", false, { label });
      setStatus(null);
    } catch (e) {
      loaded = null;
      setStatus(`The structure could not be shown: ${(e as Error).message}`);
    }
  };

  onSettled(() => {
    let disposed = false;
    setStatus("Loading the viewer…");
    loadMolstar()
      .then((molstar) =>
        molstar.Viewer.create(host, {
          layoutIsExpanded: false, layoutShowControls: false, layoutShowRemoteState: false, layoutShowSequence: false, layoutShowLog: false, layoutShowLeftPanel: false,
          collapseLeftPanel: true, collapseRightPanel: true, viewportShowExpand: true, viewportShowSelectionMode: false, viewportShowAnimation: false, viewportShowSettings: false,
          pdbProvider: "pdbe", emdbProvider: "pdbe",
        }),
      )
      .then(async (created) => {
        if (disposed) return created.dispose();
        viewer = created;
        setReady(true);
        await load(props.url, props.label);
      })
      .catch((e) => setStatus((e as Error).message));
    return () => {
      disposed = true;
      viewer?.dispose();
      viewer = null;
    };
  });

  // a different structure
  createEffect(
    () => [props.url, ready()] as const,
    ([url]) => {
      void load(url, props.label);
    },
  );
  // residues or the ligand to draw as sticks and zoom to
  const mark = async (target: ViewerShow) => {
    const plugin = viewer!.plugin as any;
    try {
      if (markedRefs.length > 0) {
        const remove = plugin.build();
        for (const ref of markedRefs) remove.delete(ref);
        await remove.commit();
        markedRefs = [];
      }
      if (Array.isArray(target) && target.length === 0) {
        plugin.managers.camera.reset();
        return;
      }
      // the camera goes to the residues of the first chain only (the same residues of the other chain are far away and would pull the view back), and the sticks are the residues in every chain;
      // for the ligand it goes to the one chosen, the sticks are every ligand and (grey) the pocket of the chosen one
      const focus = Array.isArray(target) ? residues(target, "A") : ligandAt(target.ligand);
      viewer!.structureInteractivity({ expression: (MS) => ((builder = MS), focus(MS)), action: "focus", focusOptions: { minRadius: 8, extraRadiusForFocus: 4 } });
      const structure = plugin.managers.structure.hierarchy.current.structures[0]?.cell;
      if (!structure || !builder) return;
      const parts = Array.isArray(target)
        ? [{ key: "marked-residues", label: "Mutations", expression: residues(target), color: 0xd85a30 }]
        : [
            { key: "marked-pocket", label: "Pocket", expression: pocketOf(target.ligand), color: 0x7a8da6 },
            { key: "marked-ligand", label: "Ligand", expression: ligandAt(null), color: 0xd85a30, thickness: 0.32 },
          ];
      for (const part of parts) {
        const component = await plugin.builders.structure.tryCreateComponentFromExpression(structure, part.expression(builder), part.key, { label: part.label });
        if (!component) continue;
        await plugin.builders.structure.representation.addRepresentation(component, { type: "ball-and-stick", typeParams: { sizeFactor: part.thickness ?? 0.15 }, color: "uniform", colorParams: { value: part.color }, size: "uniform" });
        markedRefs.push(component.ref);
      }
    } catch (e) {
      console.warn("The selection could not be marked in the viewer", e);
    }
  };
  createEffect(
    () => [props.show, props.nonce, ready()] as const,
    ([show]) => {
      if (!viewer || show === null) return;
      void mark(show);
    },
  );

  return (
    <div class="molstar-box" style={{ height: `${props.height ?? 400}px` }}>
      <div ref={host} class="molstar-host" />
      <Show when={status()}><div class="molstar-status">{status()}</div></Show>
    </div>
  );
}
