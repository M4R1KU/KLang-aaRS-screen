import { createEffect, createMemo, createSignal, For, Loading, Show } from "solid-js";
import { useNavigate, useParams, useSearchParams } from "@solidjs/router";
import { href } from "../router";
import { getJson, postJson } from "../lib/api";
import type { EditorSynthetase, EditorWell, PlateEditorPage } from "../lib/types";
import { Page } from "../components/Page";
import { PlateColorField, PlateDot } from "../components/PlateColor";
import { Checkbox } from "../components/Checkbox";

const ROWS = "ABCDEFGH".split("");
const COLUMNS = Array.from({ length: 12 }, (_, i) => i + 1);
const WELLS = ROWS.flatMap((row) => COLUMNS.map((column) => `${row}${column}`));
const KIND_LABEL: Record<string, string> = { wt_control: "WT", path_control: "path", blank: "blank", other: "other", unmeasured: "" };
const roleText = (role: string) => role.replaceAll("_", " ");
const WT_LABEL = "sfGFP ctrl"; // the label the wild-type controls of the cryostock plates have
/** A well that holds a reporter strain (a synthetase, or a wild-type control) should have a primary reporter (slot 2): the tRNA of a prediction comes from it. */
const missingPrimary = (w: EditorWell | null | undefined) => !!w && (!!w.synthetase || w.role === "wt_control") && !w.reporters["2"];
const isWt = (text: string) => text.trim().toLowerCase() === "wt";
const WT_KEY = 0; // the wild-type controls (no synthetase) in "fill in from other plates": the key where a synthetase would have its id
/** What a well's reporters are filled in by: its synthetase's id, or WT_KEY for a wild-type control; none for any other well. */
const fillKey = (w: EditorWell | null | undefined) => (w?.synthetase ? w.synthetase.id : w?.role === "wt_control" ? WT_KEY : null);
const CONTROL_ROLES = ["wt_control", "path_control"];
/** Whether a well with this role (and synthetase) holds a reporter strain: only a synthetase well or a wild-type control does, so only they have reporters. */
const holdsReporter = (role: string, hasSynthetase: boolean) => hasSynthetase || role === "wt_control";
/** The reporters a synthetase was screened with on another plate, as the server finds them. */
type Combo = { primary: number | null; secondary: number | null; plates: { id: number; name: string; abbreviation: string | null }[] };

type Wells = Record<string, EditorWell | null>; // a well that is not in the layout is null (or missing)

const copyWells = (wells: Record<string, EditorWell>): Wells => structuredClone(wells);
/** The layout as text, in plate order: what is compared to know whether anything changed. */
const canon = (wells: Wells) => JSON.stringify(WELLS.filter((name) => wells[name]).map((name) => { const w = wells[name]!; return [name, w.role, w.synthetase?.id ?? null, w.control_label ?? "", w.control_rows ?? "", Object.entries(w.reporters).sort()]; }));

export default function PlateEditor() {
  const params = useParams();
  const page = createMemo(() => getJson<PlateEditorPage>(`/api/ui/plate-editor/${params.id}`));
  return (
    <Page>
      <Editor page={page()} />
    </Page>
  );
}

function Editor(props: { page: PlateEditorPage }) {
  const navigate = useNavigate();
  const [search] = useSearchParams();
  // what the server has (replaced by its answer after saving), and what is being edited (seeded from it: a function, not the value)
  const [saved, setSaved] = createSignal(() => props.page);
  const [wells, setWells] = createSignal<Wells>(() => copyWells(props.page.wells));
  const [name, setName] = createSignal(() => props.page.plate.name);
  const [abbreviation, setAbbreviation] = createSignal(() => props.page.plate.abbreviation ?? "");
  const [notes, setNotes] = createSignal(() => props.page.plate.notes ?? "");
  const [cryostock, setCryostock] = createSignal(() => props.page.plate.is_cryostock);
  const [showInUpload, setShowInUpload] = createSignal(() => props.page.plate.show_in_upload);
  const [owner, setOwner] = createSignal(() => props.page.plate.owner ?? "");
  const [color, setColor] = createSignal(() => props.page.plate.color);
  const [selected, setSelected] = createSignal<string[]>(typeof search.well === "string" && WELLS.includes(search.well.toUpperCase()) ? [search.well.toUpperCase()] : []);
  const [anchor, setAnchor] = createSignal<string | null>(null);
  const [busy, setBusy] = createSignal(false);
  const [error, setError] = createSignal<string | null>(null);
  const [note, setNote] = createSignal<string | null>(null);
  // Wells with measurements keep their synthetase and stay in the layout (the server refuses anything else). Every operation below that would change one leaves it as it is and says so
  // here, in the same words: apply, remove, the list, and fill-in.
  const [lockedNote, setLockedNote] = createSignal<string | null>(null);
  const isLocked = (current: EditorWell | null | undefined, newSynthetaseId: number | null) => !!current?.measured && newSynthetaseId !== (current.synthetase?.id ?? null);
  const reportLocked = (names: string[], outcome: string) =>
    setLockedNote(names.length === 0 ? null : `${names.join(", ")} ${names.length === 1 ? "has" : "have"} measurements: ${names.length === 1 ? "its" : "their"} synthetase cannot be changed and ${names.length === 1 ? "it" : "they"} must stay in the layout. ${outcome}`);

  const plate = () => saved().plate;
  const layoutChanged = () => canon(wells()) !== canon(copyWells(saved().wells));
  const propsChanged = () => name() !== plate().name || abbreviation() !== (plate().abbreviation ?? "") || notes() !== (plate().notes ?? "") || cryostock() !== plate().is_cryostock || owner() !== (plate().owner ?? "") || showInUpload() !== plate().show_in_upload || color() !== plate().color;
  const dirty = () => layoutChanged() || propsChanged();
  const inLayout = () => WELLS.filter((w) => wells()[w]).length;

  // ---- selecting wells: click = this one, ctrl / cmd = add or remove it, shift = the rectangle from the last one; a row letter or column number = the whole row / column
  const position = (well: string) => ({ row: ROWS.indexOf(well[0]!), column: Number(well.slice(1)) });
  const rectangle = (a: string, b: string) => {
    const p = position(a), q = position(b);
    return WELLS.filter((w) => {
      const x = position(w);
      return x.row >= Math.min(p.row, q.row) && x.row <= Math.max(p.row, q.row) && x.column >= Math.min(p.column, q.column) && x.column <= Math.max(p.column, q.column);
    });
  };
  const pick = (well: string, event: MouseEvent) => {
    setNote(null);
    setLockedNote(null);
    setFill(null);
    if (event.shiftKey && anchor()) setSelected(rectangle(anchor()!, well));
    else if (event.ctrlKey || event.metaKey) setSelected(selected().includes(well) ? selected().filter((w) => w !== well) : [...selected(), well]);
    else setSelected([well]);
    if (!event.shiftKey) setAnchor(well);
  };
  const pickGroup = (group: string[], event: MouseEvent) => {
    setNote(null);
    setLockedNote(null);
    setFill(null);
    setSelected(event.ctrlKey || event.metaKey ? [...new Set([...selected(), ...group])] : group);
  };
  const ordered = () => WELLS.filter((w) => selected().includes(w)); // in reading order
  // The selected wells that have measurements: their synthetase cannot change and they stay in the layout. This is said as soon as they are selected, and the panel only offers
  // what is still possible (no synthetase field and no removal when every selected well is one of them; only the roles that fit them).
  const lockedSelected = () => ordered().filter((w) => wells()[w]?.measured);
  const allLocked = () => selected().length > 0 && lockedSelected().length === ordered().length;
  const lockedSelectionNote = () => {
    const names = lockedSelected();
    if (names.length === 0) return null;
    const shown = names.length > 6 ? `${names.slice(0, 6).join(", ")} and ${names.length - 6} more` : names.join(", ");
    const one = names.length === 1;
    const first = `${shown} ${one ? "has" : "have"} measurements: ${one ? "its" : "their"} synthetase cannot be changed and ${one ? "it" : "they"} must stay in the layout.`;
    return allLocked() ? `${first} The role, rows, label and reporters can still be changed.` : `${first} The other selected wells can be changed as usual; ${one ? "this one is" : "these are"} left as ${one ? "it is" : "they are"} where a change is not possible.`;
  };
  /** The role that all the selected wells have already (none when they differ or a well is not in the layout): it is shown greyed out in the role list, as it would change nothing. */
  const currentRole = (): string | null => {
    const roles = new Set(ordered().map((w) => wells()[w]?.role ?? ""));
    const only = roles.size === 1 ? [...roles][0]! : "";
    return only === "" ? null : only;
  };
  const roleOption = (r: string) => (
    <option value={r} disabled={currentRole() === r}>{roleText(r)}{currentRole() === r ? " (current)" : ""}</option>
  );
  /** Whether a role can be chosen for the selected wells: when all of them have measurements, only a role that fits each (a synthetase well stays a synthetase well). */
  const roleOffered = (role: string) => !allLocked() || ordered().every((w) => (wells()[w]?.synthetase ? saved().roles_with_synthetase : saved().roles_without_synthetase).includes(role));

  // ---- the look of a well
  const kind = (w: EditorWell | null | undefined) => (!w ? "missing" : w.synthetase ? "construct" : w.role);
  const label = (w: EditorWell | null | undefined) => (!w ? "" : w.synthetase ? w.synthetase.name : (KIND_LABEL[w.role] ?? ""));
  const title = (well: string, w: EditorWell | null | undefined) =>
    (!w ? `${well}: not part of the layout` : w.synthetase ? `${well}: ${w.synthetase.name} (${roleText(w.role)})` : `${well}: ${roleText(w.role)}`) + (missingPrimary(w) ? " — no primary reporter" : "");
  const withoutPrimary = () => WELLS.filter((w) => missingPrimary(wells()[w]));

  // ---- the panel: what is applied to the selected wells ("keep" leaves a field as it is in each of them)
  const [roleChoice, setRoleChoice] = createSignal("");
  const [synthChoice, setSynthChoice] = createSignal<"keep" | "none" | "wt" | EditorSynthetase>("keep");
  const [rowsText, setRowsText] = createSignal<string | null>(null);
  const [labelText, setLabelText] = createSignal<string | null>(null);
  const [reporter1, setReporter1] = createSignal("keep");
  const [reporter2, setReporter2] = createSignal("keep");
  const resetPanel = () => {
    setRoleChoice("");
    setSynthChoice("keep");
    setRowsText(null);
    setLabelText(null);
    setReporter1("keep");
    setReporter2("keep");
  };

  // a choice made before the wells with measurements were selected that no longer fits them is dropped (the panel does not offer it any more)
  createEffect(
    () => roleChoice() !== "" && (!roleOffered(roleChoice()) || roleChoice() === currentRole()),
    (unfit) => {
      if (unfit) setRoleChoice("");
    },
  );
  createEffect(
    () => allLocked() && synthChoice() !== "keep",
    (unfit) => {
      if (unfit) setSynthChoice("keep");
    },
  );

  // ---- what the panel shows depends on the role the selected wells will have (the role chosen here, else the one they have): the fields that do not apply to it are hidden
  const allowedWithSynthetase = () => saved().roles_with_synthetase;
  const synthetaseApplies = () => roleChoice() === "" || allowedWithSynthetase().includes(roleChoice()); // a synthetase can be chosen for the role that is being set
  const effective = createMemo(() =>
    ordered().map((name) => {
      const current = wells()[name];
      const choice = synthChoice();
      const hasSynthetase = !synthetaseApplies() ? false : choice === "keep" ? !!current?.synthetase : choice !== "none" && choice !== "wt";
      let role = roleChoice() || (choice === "wt" ? "wt_control" : "") || current?.role || "";
      if (hasSynthetase && role && !allowedWithSynthetase().includes(role)) role = "assigned_construct";
      return { role, hasSynthetase, baseRole: roleChoice() || current?.role || "" };
    }),
  );
  // the synthetase field: for a role that can have one (a well without a role yet can too); it does not disappear when WT is picked in it, only the role that is being set matters
  const showSynthetase = () => !allLocked() && effective().some((e) => e.baseRole === "" || allowedWithSynthetase().includes(e.baseRole));
  const showControlFields = () => effective().some((e) => CONTROL_ROLES.includes(e.role));
  const showReporters = () => effective().some((e) => holdsReporter(e.role, e.hasSynthetase));

  const withSynthetase = (s: EditorSynthetase | null, w: EditorWell | null | undefined, roleWanted: string): { well: EditorWell } | { problem: string } => {
    const base: EditorWell = w ? { ...w, reporters: { ...w.reporters } } : { role: "", synthetase: null, control_label: null, control_rows: null, reporters: {}, measured: false };
    const allowedWith = saved().roles_with_synthetase;
    const allowedWithout = saved().roles_without_synthetase;
    base.synthetase = s;
    let role = roleWanted || base.role;
    if (s) {
      if (!allowedWith.includes(role)) role = "assigned_construct"; // a synthetase well is a construct (or unmeasured) well
    } else if (!allowedWithout.includes(role)) {
      if (!roleWanted) return { problem: "choose a role for a well without a synthetase" };
    }
    base.role = role;
    if (role !== "wt_control" && role !== "path_control") {
      base.control_rows = null;
      base.control_label = null;
    }
    return { well: base };
  };

  /** Apply what the panel says (role, synthetase, controls' rows and label, reporters) to the selected wells; returns the new layout, which is already set (a read of `wells()`
   *  in this same step still gives the old one, so the caller works with the returned one). The panel starts from "keep" again afterwards. */
  const applyPending = () => {
    const next: Wells = { ...wells() };
    const skipped: string[] = [];
    const problems: string[] = [];
    let changed = 0;
    for (const name of ordered()) {
      const current = next[name];
      // a role that cannot have a synthetase takes it away; otherwise the synthetase field decides
      const choice = synthetaseApplies() ? synthChoice() : "none";
      const newSynth = choice === "keep" ? (current?.synthetase ?? null) : choice === "none" || choice === "wt" ? null : choice;
      if (isLocked(current, newSynth?.id ?? null)) {
        skipped.push(name);
        continue;
      }
      if (!current && !roleChoice() && !newSynth && choice !== "wt") {
        problems.push(`${name} is not in the layout: choose a role or a synthetase for it`);
        continue;
      }
      const result = withSynthetase(newSynth, current, roleChoice() || (choice === "wt" ? "wt_control" : ""));
      if ("problem" in result) {
        problems.push(`${name}: ${result.problem}`);
        continue;
      }
      const well = result.well;
      if (choice === "wt" && !well.control_label) well.control_label = WT_LABEL;
      if (well.role === "wt_control" || well.role === "path_control") {
        if (rowsText() !== null) well.control_rows = rowsText()!.trim() || null;
        if (labelText() !== null) well.control_label = labelText()!.trim() || null;
      }
      if (!holdsReporter(well.role, !!well.synthetase)) {
        well.reporters = {}; // a well that holds no reporter strain has no reporters
      } else {
        for (const [slot, choice2] of [["1", reporter1()], ["2", reporter2()]] as const) {
          if (choice2 === "keep") continue;
          if (choice2 === "none") delete well.reporters[slot];
          else well.reporters[slot] = Number(choice2);
        }
      }
      next[name] = well;
      changed += 1;
    }
    setWells(next);
    resetPanel(); // the next wells start from "keep" again
    setFill(null);
    return { next, changed, skipped, problems };
  };
  const apply = () => {
    setError(null);
    setLockedNote(null);
    const { changed, skipped, problems } = applyPending();
    reportLocked(skipped, `${skipped.length === 1 ? "It was" : "They were"} left as ${skipped.length === 1 ? "it is" : "they are"}.`);
    if (problems.length) setError(problems.join("; "));
    setNote(`Applied to ${changed} well${changed === 1 ? "" : "s"}.`);
  };

  const removeSelected = () => {
    setError(null);
    setLockedNote(null);
    const next: Wells = { ...wells() };
    const skipped: string[] = [];
    let removed = 0;
    for (const name of ordered()) {
      if (next[name]?.measured) skipped.push(name);
      else if (next[name]) {
        delete next[name];
        removed += 1;
      }
    }
    setWells(next);
    reportLocked(skipped, `${skipped.length === 1 ? "It was" : "They were"} not removed.`);
    setNote(`Removed ${removed} well${removed === 1 ? "" : "s"} from the layout.`);
  };

  // ---- reporters from other plates: a synthetase has been screened with reporters before; take them from there. Where plates disagree, the user chooses.
  type FillGroup = { synthetases: string[]; options: Combo[] };
  const [fill, setFill] = createSignal<{ targets: string[]; auto: Record<number, Combo>; groups: FillGroup[]; keys: number[][]; none: string[] } | null>(null);
  const [fillChoice, setFillChoice] = createSignal<Record<number, number>>({});
  /** The plates that have a combination: their abbreviations (the name where there is none), at most three. */
  const plateList = (plates: Combo["plates"]) => `${plates.slice(0, 3).map((p) => p.abbreviation ?? p.name).join(", ")}${plates.length > 3 ? ` +${plates.length - 3} more` : ""}`;
  const comboText = (c: Combo) => `${c.primary ? `primary ${reporterName(c.primary) ?? c.primary}` : "no primary"}${c.secondary ? ` · secondary ${reporterName(c.secondary) ?? c.secondary}` : ""}`;
  const withReporters = (base: Wells, targets: string[], pickFor: (key: number) => Combo | undefined) => {
    const next: Wells = { ...base };
    let filled = 0;
    for (const name of targets) {
      const current = next[name];
      const key = fillKey(current);
      const combo = key !== null ? pickFor(key) : undefined;
      if (!current || !combo) continue;
      const reporters = { ...current.reporters };
      delete reporters["1"];
      delete reporters["2"];
      if (combo.primary !== null) reporters["2"] = combo.primary;
      if (combo.secondary !== null) reporters["1"] = combo.secondary;
      next[name] = { ...current, reporters };
      filled += 1;
    }
    return { next, filled };
  };
  const startFill = async () => {
    setError(null);
    // the wells as the panel says they will be (a role and a synthetase chosen there, not yet applied, count): what is chosen in the form is what the reporters are looked up for
    const pending = applyPending();
    const base = pending.next;
    // a well the panel's change could not be applied to (it has measurements, so its synthetase stays) is left out: its reporters would be those of what it still is, not of what was chosen
    const left = [...pending.skipped, ...pending.problems.map((p) => p.split(/[ :]/)[0]!)];
    setLockedNote(null);
    reportLocked(pending.skipped, `Nothing was filled in for ${pending.skipped.length === 1 ? "it" : "them"}.`);
    const messages = [...pending.problems];
    if (messages.length) setError(messages.join("; "));
    const targets = ordered().filter((name) => !left.includes(name) && fillKey(base[name]) !== null);
    if (targets.length === 0) return messages.length || pending.skipped.length ? undefined : setError("Select wells that have a synthetase or are wild-type controls: the reporters are taken from where they were screened before.");
    const ids = [...new Set(targets.map((name) => fillKey(base[name])!))];
    const nameOf = (id: number) => (id === WT_KEY ? "wild-type controls" : targets.map((t) => base[t]!.synthetase).find((x) => x?.id === id)!.name);
    try {
      const answer = await postJson<{ synthetases: Record<string, Combo[]>; wild_type: Combo[] }>("/api/ui/plate-editor/lookup/reporters", {
        synthetase_ids: ids.filter((id) => id !== WT_KEY), exclude_plate_id: plate().id, wild_type: ids.includes(WT_KEY),
      });
      const auto: Record<number, Combo> = {};
      const none: string[] = [];
      const bySignature = new Map<string, { group: FillGroup; ids: number[] }>();
      for (const id of ids) {
        const options = (id === WT_KEY ? answer.wild_type : answer.synthetases[String(id)]) ?? [];
        const name = nameOf(id);
        if (options.length === 0) none.push(name);
        else if (options.length === 1) auto[id] = options[0]!;
        else {
          const signature = JSON.stringify(options);
          const entry = bySignature.get(signature) ?? { group: { synthetases: [], options }, ids: [] };
          entry.group.synthetases.push(name);
          entry.ids.push(id);
          bySignature.set(signature, entry);
        }
      }
      const groups = [...bySignature.values()];
      if (groups.length === 0) {
        const done = withReporters(base, targets, (id) => auto[id]);
        setWells(done.next);
        const filled = done.filled;
        return setNote(`Reporters filled in for ${filled} well${filled === 1 ? "" : "s"} from other plates.${none.length ? ` Nothing on other plates for ${none.slice(0, 5).join(", ")}${none.length > 5 ? ` and ${none.length - 5} more` : ""}.` : ""}`);
      }
      setFillChoice({});
      setFill({ targets, auto, groups: groups.map((g) => g.group), keys: groups.map((g) => g.ids), none });
      setNote(null);
    } catch (e) {
      setError((e as Error).message);
    }
  };
  const confirmFill = () => {
    const f = fill();
    if (!f) return;
    const chosen = new Map<number, Combo>();
    f.groups.forEach((group, g) => f.keys[g]!.forEach((id) => chosen.set(id, group.options[fillChoice()[g]!]!)));
    const done = withReporters(wells(), f.targets, (id) => f.auto[id] ?? chosen.get(id));
    setWells(done.next);
    const filled = done.filled;
    setFill(null);
    setNote(`Reporters filled in for ${filled} well${filled === 1 ? "" : "s"} from other plates.${f.none.length ? ` Nothing on other plates for ${f.none.slice(0, 5).join(", ")}${f.none.length > 5 ? ` and ${f.none.length - 5} more` : ""}.` : ""}`);
  };

  // ---- synthetases typed in a list: one name per line, in reading order into the selected wells
  const [listText, setListText] = createSignal("");
  const assignList = async () => {
    setError(null);
    const names = listText().split(/[\r\n]+/).map((line) => line.trim()).filter(Boolean);
    const targets = selected().length > 0 ? ordered() : WELLS; // no wells selected: from A1 on, in reading order
    if (names.length === 0) return setError("Type the names of the synthetases, one per line (WT = a wild-type control).");
    if (names.length > targets.length) return setError(`${names.length} names for ${targets.length} well${targets.length === 1 ? "" : "s"}: select more wells.`);
    try {
      const lookups = names.filter((n) => !isWt(n));
      const found = lookups.length ? await postJson<Record<string, EditorSynthetase | null>>("/api/ui/plate-editor/lookup/resolve", { names: lookups }) : {};
      const missing = lookups.filter((n) => !found[n]);
      if (missing.length) return setError(`No synthetase called ${missing.slice(0, 6).map((n) => `'${n}'`).join(", ")}${missing.length > 6 ? ` and ${missing.length - 6} more` : ""} (a synthetase is found by its exact name). Nothing was assigned.`);
      const next: Wells = { ...wells() };
      const skipped: string[] = [];
      setLockedNote(null);
      names.forEach((n, i) => {
        const target = targets[i]!;
        const current = next[target];
        if (isWt(n)) {
          if (isLocked(current, null)) return skipped.push(target);
          const result = withSynthetase(null, current, "wt_control");
          if ("well" in result) next[target] = { ...result.well, control_label: result.well.control_label ?? WT_LABEL };
          return;
        }
        if (isLocked(current, found[n]!.id)) return skipped.push(target);
        const result = withSynthetase(found[n]!, current, roleChoice());
        if ("well" in result) next[target] = result.well;
      });
      setWells(next);
      reportLocked(skipped, `${skipped.length === 1 ? "It was" : "They were"} left as ${skipped.length === 1 ? "it is" : "they are"}.`);
      setNote(`${names.length - skipped.length} well${names.length - skipped.length === 1 ? "" : "s"} assigned.`);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  // ---- the synthetase field: type to search
  const [synthText, setSynthText] = createSignal("");
  const [synthQuery, setSynthQuery] = createSignal("");
  const [synthOpen, setSynthOpen] = createSignal(false);
  let timer: ReturnType<typeof setTimeout> | undefined;
  const synthOptions = createMemo(() => (synthOpen() ? getJson<EditorSynthetase[]>("/api/ui/plate-editor/lookup/synthetases", { q: synthQuery() }) : []));
  const typeSynth = (value: string) => {
    setSynthText(value);
    setSynthOpen(true);
    clearTimeout(timer);
    timer = setTimeout(() => setSynthQuery(value), 150);
  };

  // ---- saving
  const discard = () => {
    setWells(copyWells(saved().wells));
    setName(plate().name);
    setAbbreviation(plate().abbreviation ?? "");
    setNotes(plate().notes ?? "");
    setCryostock(plate().is_cryostock);
    setShowInUpload(plate().show_in_upload);
    setOwner(plate().owner ?? "");
    setColor(plate().color);
    setError(null);
    setNote(null);
    setLockedNote(null);
  };
  const save = async () => {
    setBusy(true);
    setError(null);
    setNote(null);
    setLockedNote(null);
    try {
      const body = {
        name: name(), abbreviation: abbreviation() || null, notes: notes() || null, is_cryostock: cryostock(), show_in_upload: showInUpload(), owner: owner(), color: color(),
        wells: WELLS.filter((w) => wells()[w]).map((w) => {
          const x = wells()[w]!;
          return { well: w, role: x.role, synthetase_id: x.synthetase?.id ?? null, control_label: x.control_label, control_rows: x.control_rows, reporters: x.reporters };
        }),
      };
      const answer = await postJson<PlateEditorPage>(`/api/ui/plate-editor/${plate().id}`, body);
      setSaved(answer);
      setWells(copyWells(answer.wells));
      setName(answer.plate.name);
      setAbbreviation(answer.plate.abbreviation ?? "");
      setNotes(answer.plate.notes ?? "");
      setCryostock(answer.plate.is_cryostock);
      setShowInUpload(answer.plate.show_in_upload);
      setOwner(answer.plate.owner ?? "");
      setColor(answer.plate.color);
      setNote("Saved.");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const remove = async () => {
    if (!confirm(`Delete the plate '${plate().name}' with its layout? This cannot be undone.`)) return;
    try {
      await postJson(`/api/ui/plate-editor/${plate().id}/delete`, {});
      navigate(href("/plates"));
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const single = () => (selected().length === 1 ? wells()[selected()[0]!] : undefined);
  const reporterName = (id: number | undefined) => saved().reporters.find((r) => r.id === id)?.name;

  return (
    <>
      <p><a href={href(`/plates/${plate().id}`)}>← {plate().name}</a></p>
      <div class="page-header">
        <h1>Edit plate <span class="muted"><PlateDot color={color()} />{plate().name}</span></h1>
        <div class="header-actions">
          <button type="button" class="secondary" disabled={!dirty() || busy()} onClick={discard}>Discard changes</button>
          <button type="button" disabled={!dirty() || busy()} onClick={save}>{busy() ? "Saving…" : "Save"}</button>
        </div>
      </div>
      <p class="subtitle">
        {inLayout()} of 96 wells in the layout{dirty() ? " · unsaved changes" : ""}.
        <Show when={saved().problems.length === 0} fallback={<span class="pp-problem"> ⚠ Not ready for an upload: {saved().problems.join("; ")}.</span>}>
          <span class="pill tried"> ready for an upload</span>
        </Show>
        <Show when={plate().n_runs > 0}> <span class="muted">· {plate().n_runs} run{plate().n_runs === 1 ? "" : "s"} on this plate: wells with measurements keep their synthetase and stay in the layout.</span></Show>
      </p>
      <Show when={withoutPrimary().length > 0}>
        <p class="pp-problem">
          ⚠ {withoutPrimary().length} well{withoutPrimary().length === 1 ? " has" : "s have"} no primary reporter (marked ! in the layout): the tRNA of a synthetase's prediction comes from it.{" "}
          <button type="button" class="link-button" onClick={() => { setSelected(withoutPrimary()); setNote(null); }}>select {withoutPrimary().length === 1 ? "it" : "them"}</button>
        </p>
      </Show>
      <Show when={error()}><div class="error-banner">{error()}</div></Show>

      <div class="pe-layout">
        <div class="pe-main">
          <section class="card">
            <h2>Layout</h2>
            <div class="plate-grid">
              <button type="button" class="pe-corner secondary" title="select every well" onClick={(e) => pickGroup(WELLS, e)}>all</button>
              <For each={COLUMNS}>{(column) => <button type="button" class="pe-head" title={`select column ${column}`} onClick={(e) => pickGroup(ROWS.map((r) => `${r}${column}`), e)}>{column}</button>}</For>
              <For each={ROWS}>
                {(row) => (
                  <>
                    <button type="button" class="pe-head" title={`select row ${row}`} onClick={(e) => pickGroup(COLUMNS.map((c) => `${row}${c}`), e)}>{row}</button>
                    <For each={COLUMNS}>
                      {(column) => {
                        const well = `${row}${column}`;
                        return (
                          <button
                            type="button"
                            class={`well kind-${kind(wells()[well])}${selected().includes(well) ? " selected" : ""}${wells()[well]?.role === "unmeasured" && wells()[well]?.synthetase ? " faded" : ""}${wells()[well]?.measured ? " measured" : ""}${missingPrimary(wells()[well]) ? " no-primary" : ""}`}
                            title={title(well, wells()[well])}
                            aria-label={title(well, wells()[well])}
                            aria-pressed={selected().includes(well) ? "true" : "false"}
                            style={wells()[well]?.synthetase?.color ? { "--organism-color": wells()[well]!.synthetase!.color! } : undefined}
                            onClick={(e) => pick(well, e)}
                          >
                            <span class="well-id">{well}</span>
                            <Show when={missingPrimary(wells()[well])}><span class="pe-warn" aria-hidden="true">!</span></Show>
                            <Show when={label(wells()[well])}><span class="well-name">{label(wells()[well])}</span></Show>
                          </button>
                        );
                      }}
                    </For>
                  </>
                )}
              </For>
            </div>
            <p class="muted fs-85">
              Click a well; ctrl-click adds wells, shift-click selects a rectangle, a row letter or column number selects that row or column. A dashed well is not in the layout. A dot in the corner marks a well with measurements.
            </p>
          </section>

          <section class="card">
            <h2>Plate</h2>
            <div class="grid-2">
              <div class="field"><label for="pe-name">Name</label><input type="text" id="pe-name" value={name()} onInput={(e) => setName(e.currentTarget.value)} /></div>
              <div class="field">
                <label for="pe-abbreviation">Abbreviation (token in run folder names)</label>
                <input type="text" id="pe-abbreviation" maxlength="20" value={abbreviation()} onInput={(e) => setAbbreviation(e.currentTarget.value)} />
              </div>
            </div>
            <div class="field">
              <label for="pe-owner">Owner (who the plate belongs to)</label>
              <input type="text" id="pe-owner" maxlength="20" placeholder="initials or LAB" value={owner()} onInput={(e) => setOwner(e.currentTarget.value)} />
            </div>
            <PlateColorField id="pe-color" value={color()} palette={saved().palette} onChange={setColor} />
            <div class="field"><label for="pe-notes">Notes</label><textarea id="pe-notes" rows="2" value={notes()} onInput={(e) => setNotes(e.currentTarget.value)} /></div>
            <div class="cb-group">
              <Checkbox checked={cryostock()} onChange={setCryostock} label="A cryostock plate" hint="Its layout is the lab's cryostock sheet." />
              <Checkbox checked={showInUpload()} onChange={setShowInUpload} label="Show in the upload form" hint="Untick for a plate that should not be offered when a run is uploaded. Its stored runs are not affected." />
            </div>
            <div class="panel-actions">
              <button type="button" class="danger" disabled={plate().n_runs > 0} title={plate().n_runs > 0 ? "a plate with runs cannot be deleted" : "delete the plate"} onClick={remove}>Delete plate</button>
            </div>
          </section>
        </div>

        <aside class="card pe-panel" aria-label="Assign to the selected wells">
          <h2>{selected().length === 0 ? "Selected wells" : `${selected().length} well${selected().length === 1 ? "" : "s"} selected`}</h2>
          <Show when={lockedSelectionNote()} fallback={<Show when={lockedNote()}><p class="pe-locked" role="alert">⚠ {lockedNote()}</p></Show>}><p class="pe-locked" role="status">⚠ {lockedSelectionNote()}</p></Show>
          <Show when={note()}><p class="fs-85 m0 pe-note">{note()}</p></Show>
          <Show when={selected().length > 0} fallback={<p class="muted">Select wells in the layout, then say here what they should be. Or fill the plate from a list below.</p>}>
            <p class="muted-xs m0">{ordered().slice(0, 12).join(", ")}{selected().length > 12 ? ` … and ${selected().length - 12} more` : ""}</p>
            <Show when={single()}>
              {(w) => (
                <p class="fs-85">
                  <strong>{w().synthetase?.name ?? roleText(w().role)}</strong> · {roleText(w().role)}
                  <Show when={w().control_rows}> · rows {w().control_rows}</Show>
                  <Show when={w().control_label}> · {w().control_label}</Show>
                  <Show when={Object.keys(w().reporters).length > 0}><br /><span class="muted">{w().reporters["2"] ? `primary reporter: ${reporterName(w().reporters["2"]) ?? w().reporters["2"]}` : ""}{w().reporters["2"] && w().reporters["1"] ? " · " : ""}{w().reporters["1"] ? `secondary reporter: ${reporterName(w().reporters["1"]) ?? w().reporters["1"]}` : ""}</span></Show>
                </p>
              )}
            </Show>

            <div class="field">
              <label for="pe-role">Role</label>
              <select id="pe-role" value={roleChoice()} onChange={(e) => setRoleChoice(e.currentTarget.value)}>
                <option value="">(keep)</option>
                <Show
                  when={!allLocked()}
                  fallback={<For each={[...new Set([...saved().roles_without_synthetase, ...saved().roles_with_synthetase])].filter(roleOffered)}>{roleOption}</For>}
                >
                  <optgroup label="without a synthetase"><For each={saved().roles_without_synthetase}>{roleOption}</For></optgroup>
                  <optgroup label="with a synthetase"><For each={saved().roles_with_synthetase}>{roleOption}</For></optgroup>
                </Show>
              </select>
            </div>

            <Show when={showSynthetase()}>
            <div class="field combobox" onFocusOut={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setSynthOpen(false); }}>
              <label for="pe-synth">Synthetase</label>
              <div class="setting-input">
                <input
                  type="text" id="pe-synth" autocomplete="off" placeholder={synthChoice() === "keep" ? "(keep) — search by name…" : ""}
                  value={synthChoice() === "keep" ? synthText() : synthChoice() === "none" ? "none (no synthetase)" : synthChoice() === "wt" ? "WT (wild-type control)" : (synthChoice() as EditorSynthetase).name}
                  onInput={(e) => { setSynthChoice("keep"); typeSynth(e.currentTarget.value); }} onFocus={() => setSynthOpen(true)}
                />
                <button type="button" class="secondary reset-button" title="no synthetase in these wells" onClick={() => { setSynthChoice("none"); setSynthOpen(false); }}>none</button>
              </div>
              <div class="combobox-options">
                <Show when={synthOpen()}>
                  <div class="combobox-option" tabindex="0" onClick={() => { setSynthChoice("wt"); setSynthOpen(false); }}>
                    <span class="pe-dot" style={{ background: "#fff", "border-color": "var(--accent)" }} />
                    <span class="combobox-option-fullname"><strong>WT</strong> <span class="muted">sfGFP wild-type control (no synthetase)</span></span>
                  </div>
                  <Loading fallback={null}>
                    <For each={synthOptions()} fallback={<div class="combobox-option combobox-empty">No matching synthetases</div>}>
                      {(s) => (
                        <div class="combobox-option" tabindex="0" onClick={() => { setSynthChoice(s); setSynthOpen(false); }}>
                          <span class="pe-dot" style={{ background: s.color ?? "var(--bg-alt)" }} />
                          <span class="combobox-option-fullname">{s.name}</span>
                        </div>
                      )}
                    </For>
                  </Loading>
                </Show>
              </div>
            </div>
            </Show>

            <Show when={showControlFields()}>
            <div class="grid-2">
              <div class="field">
                <label for="pe-rows">Rows served <span class="muted">(controls)</span></label>
                <input type="text" id="pe-rows" placeholder="(keep) · A,B,C,D · empty = every row" value={rowsText() ?? ""} onInput={(e) => setRowsText(e.currentTarget.value)} />
              </div>
              <div class="field">
                <label for="pe-label">Label <span class="muted">(controls)</span></label>
                <input type="text" id="pe-label" placeholder="(keep) · e.g. sfGFP ctrl" value={labelText() ?? ""} onInput={(e) => setLabelText(e.currentTarget.value)} />
              </div>
            </div>
            </Show>
            <Show when={showReporters()}>
            <div class="grid-2">
              <div class="field">
                <label for="pe-rep2">Primary reporter</label>
                <select id="pe-rep2" value={reporter2()} onChange={(e) => setReporter2(e.currentTarget.value)}>
                  <option value="keep">(keep)</option><option value="none">none</option>
                  <For each={saved().reporters}>{(r) => <option value={String(r.id)}>{r.name}</option>}</For>
                </select>
              </div>
              <div class="field">
                <label for="pe-rep1">Secondary reporter</label>
                <select id="pe-rep1" value={reporter1()} onChange={(e) => setReporter1(e.currentTarget.value)}>
                  <option value="keep">(keep)</option><option value="none">none</option>
                  <For each={saved().reporters}>{(r) => <option value={String(r.id)}>{r.name}</option>}</For>
                </select>
              </div>
            </div>
            <p class="m0 pe-fill-button"><button type="button" class="secondary" onClick={startFill} title="apply what is set here to the selected wells, then take their reporters from where their synthetases (and wild-type controls) were screened before">Fill in from other plates</button></p>
            <Show when={fill()}>
              {(f) => (
                <div class="pe-fill">
                  <p class="fs-85 m0"><strong>The plates disagree.</strong> These were screened with different reporters on different plates: choose which to use.</p>
                  <For each={f().groups}>
                    {(group, g) => (
                      <fieldset class="pe-fill-group">
                        <legend class="muted-xs">{group.synthetases.length === 1 ? group.synthetases[0] : `${group.synthetases.length} synthetases: ${group.synthetases.slice(0, 4).join(", ")}${group.synthetases.length > 4 ? ", …" : ""}`}</legend>
                        <For each={group.options}>
                          {(option, o) => (
                            <label class="check-row">
                              <input type="radio" name={`pe-fill-${g()}`} checked={fillChoice()[g()] === o()} onChange={() => setFillChoice({ ...fillChoice(), [g()]: o() })} />
                              <span>{comboText(option)} <span class="muted-xs" title={option.plates.map((p) => p.name).join(", ")}>on {plateList(option.plates)}</span></span>
                            </label>
                          )}
                        </For>
                      </fieldset>
                    )}
                  </For>
                  <div class="panel-actions">
                    <button type="button" disabled={f().groups.some((_g, g) => fillChoice()[g] === undefined)} onClick={confirmFill}>Fill in</button>
                    <button type="button" class="secondary" onClick={() => setFill(null)}>Cancel</button>
                  </div>
                </div>
              )}
            </Show>
            </Show>
            <div class="panel-actions">
              <button type="button" onClick={apply}>Apply to {selected().length} well{selected().length === 1 ? "" : "s"}</button>
              <button type="button" class="secondary" onClick={resetPanel}>Reset fields</button>
              <button type="button" class="danger" disabled={allLocked()} title={allLocked() ? "a well with measurements stays in the layout" : lockedSelected().length > 0 ? "the selected wells with measurements stay" : undefined} onClick={removeSelected}>Remove from layout</button>
            </div>
            <p class="muted fs-80">Nothing is saved until you press Save. A well with a synthetase is a construct well (or unmeasured); one without is a control, blank, unmeasured or other. The primary reporter decides which tRNA a synthetase is predicted with.</p>

          </Show>
          <Show when={selected().length !== 1}>
            <div class="pe-list">
              <h3 class="panel-h">Assign synthetases from a list</h3>
              <p class="muted fs-85 m0">One exact name per line, or WT for a wild-type control: the first goes into the first selected well in reading order (A1, A2 … B1 …), and so on. With no wells selected the list starts at A1.</p>
              <textarea rows="5" class="mono" placeholder={"S0001\nS0002\n…"} disabled={allLocked()} value={listText()} onInput={(e) => setListText(e.currentTarget.value)} />
              <div class="panel-actions"><button type="button" class="secondary" disabled={allLocked()} title={allLocked() ? "the synthetase of a well with measurements cannot be changed" : undefined} onClick={assignList}>Assign the list</button></div>
            </div>
          </Show>
        </aside>
      </div>
    </>
  );
}
