import { createEffect, createMemo, createSignal, For, isPending, Loading, onCleanup, onSettled, Show } from "solid-js";
import { href } from "../router";
import { getJson } from "../lib/api";
import { stable } from "../lib/stable";
import type { AtlasColours, AtlasDetail, AtlasPage, AtlasPoint } from "../lib/types";
import { Page } from "../components/Page";
import { Organism } from "../components/Organism";
import { PlateDot } from "../components/PlateColor";

type ColorBy = "organism" | "scaffold" | "mutations" | "tested" | "activity" | "literature";
type View = { k: number; tx: number; ty: number };

const COLOR_BY: { key: ColorBy; text: string }[] = [
  { key: "organism", text: "Origin organism" },
  { key: "scaffold", text: "Parent scaffold" },
  { key: "mutations", text: "Number of mutations" },
  { key: "tested", text: "Tested in the lab" },
  { key: "activity", text: "Measured activity" },
  { key: "literature", text: "Literature calls" },
];
const RAMP = ["#440154", "#3b528b", "#21908d", "#5dc863", "#fde725"]; // the colour scale of the activity (low to high)
const LITERATURE_ORDER = ["active", "conflicting", "inactive", "none"];
const LITERATURE_COLORS: Record<string, string> = { active: "#2f9e44", conflicting: "#edc948", inactive: "#e15759", none: "#c9ccd0" };

const hex = (c: string) => [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16));
/** The colour at t (0 .. 1) of the scale. */
function ramp(t: number): string {
  const x = Math.min(1, Math.max(0, t)) * (RAMP.length - 1);
  const i = Math.min(RAMP.length - 2, Math.floor(x));
  const a = hex(RAMP[i]!);
  const b = hex(RAMP[i + 1]!);
  return `rgb(${a.map((v, k) => Math.round(v + (b[k]! - v) * (x - i))).join(",")})`;
}
const number = (v: number) => (Math.abs(v) >= 100 ? v.toFixed(0) : Math.abs(v) >= 10 ? v.toFixed(1) : v.toFixed(2));
const SCAFFOLD_COLORS = ["#4e79a7", "#f28e2b", "#e15759", "#76b7b2", "#59a14f", "#edc948", "#b07aa1", "#ff9da7", "#9c755f", "#86bc86", "#c49c94", "#8c8c8c"];
const MUTATION_CAP = 6; // 6 or more mutations share the last colour
const mutationBin = (n: number) => Math.min(n, MUTATION_CAP);
const mutationText = (bin: number) => (bin === 0 ? "no mutation (wild type)" : bin >= MUTATION_CAP ? `${MUTATION_CAP} or more mutations` : `${bin} mutation${bin === 1 ? "" : "s"}`);
const TESTED = "#1a6b5c";
const UNTESTED = "#c9ccd0";
const DOT = 4.5; // radius of a dot in pixels, whatever the zoom
const MIN_ZOOM = 0.6;
const MAX_ZOOM = 60;

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

/** The atlas: every synthetase with an ESMC embedding as a dot, placed so that similar sequences are close. The page asks for one projection at a time. */
export default function AtlasPage() {
  const [method, setMethod] = createSignal("tsne");
  const [model, setModel] = createSignal(""); // empty: the server chooses (ESMC-6B if it has a file)
  const [scaffold, setScaffold] = createSignal(""); // empty: every scaffold; else the id of the one that is drawn alone (the scaffold view)
  const [centred, setCentred] = createSignal(false); // every scaffold moved to the same origin (its parent's vector taken off), so the picture shows how the variants differ from their parent
  const [reference, setReference] = createSignal("wildtype");
  const data = createMemo(() => getJson<AtlasPage>("/api/ui/atlas", { method: method(), model: model(), scaffold: scaffold() || undefined, centred: centred() ? "true" : undefined, reference: centred() ? reference() : undefined }));
  return (
    <Page>
      <AtlasView data={data()} method={method()} onMethod={setMethod} onModel={setModel} scaffold={scaffold()} onScaffold={setScaffold} centred={centred()} onCentred={setCentred} reference={reference()} onReference={setReference} updating={isPending(() => data())} />
    </Page>
  );
}

function AtlasView(props: { data: AtlasPage; method: string; onMethod: (method: string) => void; onModel: (model: string) => void; scaffold: string; onScaffold: (scaffold: string) => void; centred: boolean; onCentred: (centred: boolean) => void; reference: string; onReference: (reference: string) => void; updating: boolean }) {
  return (
    <div class="mm-page atlas-page">
      <div class="mm-head">
        <p><a href={href("/synthetases")}>← All synthetases</a></p>
        <h1>Synthetase atlas</h1>
        <p class="subtitle">Each dot is a synthetase; the closer two dots, the more alike the protein language model ESMC sees their sequences. Click a dot for details.</p>
      </div>
      <Show when={props.data.available} fallback={<NotCalculated data={props.data} />}>
        <Atlas data={props.data} method={props.method} onMethod={props.onMethod} onModel={props.onModel} scaffold={props.scaffold} onScaffold={props.onScaffold} centred={props.centred} onCentred={props.onCentred} reference={props.reference} onReference={props.onReference} updating={props.updating} />
      </Show>
    </div>
  );
}

function NotCalculated(props: { data: AtlasPage }) {
  return (
    <div class="card atlas-empty">
      <h2>The embeddings have not been calculated yet</h2>
      <p>
        The atlas is drawn from the ESMC embeddings of the synthetases, a file that is made once by a script: the mean over the residues of the last layer of{" "}
        <span class="mono-plain">{props.data.model}</span> for every synthetase with a stored sequence.
      </p>
      <p>
        The model is large (25 GB of weights, about 12 GB of GPU memory), so run the script on a computer with a big GPU. It downloads the model into the user folder of that computer
        when it is not there yet, and writes the embeddings (a CSV of about 17 MB) to the data folder:
      </p>
      <pre class="atlas-cmd">{props.data.command}</pre>
      <p class="muted fs-85">
        Expected file: <span class="mono-plain">{props.data.file}</span>. Add <span class="mono-plain">--dry-run</span> to see what it would do first. Reload this page when the script is done.
      </p>
      <Show when={props.data.n_embedded > 0}>
        <p class="muted fs-85">The file has {plural(props.data.n_embedded, "embedding")}: an atlas needs at least 3.</p>
      </Show>
    </div>
  );
}

function Atlas(props: { data: AtlasPage; method: string; onMethod: (method: string) => void; onModel: (model: string) => void; scaffold: string; onScaffold: (scaffold: string) => void; centred: boolean; onCentred: (centred: boolean) => void; reference: string; onReference: (reference: string) => void; updating: boolean }) {
  const [colorBy, setColorBy] = createSignal<ColorBy>("organism");
  const [query, setQuery] = createSignal("");
  const [hidden, setHidden] = createSignal<string[]>([]);
  const [substrate, setSubstrate] = createSignal(""); // for the activity and the literature colouring: "" = all substrates
  const [scaleKind, setScaleKind] = createSignal<"log" | "linear">("log");
  const [colours, setColours] = createSignal<AtlasColours | null>(null);
  const [options, setOptions] = createSignal<AtlasColours["options"]>([]);
  const [colourState, setColourState] = createSignal("");
  const [selected, setSelected] = createSignal<number | null>(/^#s?\d+$/.test(location.hash) ? Number(location.hash.replace(/\D/g, "")) : null);
  const [neighbours, setNeighbours] = createSignal<number[]>([]);
  const [hover, setHover] = createSignal<{ point: AtlasPoint; x: number; y: number } | null>(null);
  const [size, setSize] = createSignal({ w: 800, h: 560 });
  const [view, setView] = createSignal<View>({ k: 1, tx: 0, ty: 0 });
  const models = stable(() => props.data.models);
  const optionList = stable(() => options());
  const references = stable(() => props.data.references ?? []);
  const scaffoldOptions = stable(() => props.data.scaffold_options ?? []);
  const methods = stable(() => props.data.methods); // the options are not made again after every fetch, or the select would lose its value
  let canvas!: HTMLDivElement;
  let moved = false;
  let ticket = 0; // the answer of the latest request is the one that counts

  createEffect(
    () => [colorBy(), substrate()] as const,
    ([mode, chosen]) => {
      if (mode !== "activity" && mode !== "literature") {
        setColours(null);
        setColourState("");
        return;
      }
      const mine = ++ticket;
      if (colours()?.mode !== mode) setColours(null);
      setColourState("loading");
      getJson<AtlasColours>("/api/ui/atlas/colours", { mode, substrate: chosen })
        .then((found) => {
          if (mine !== ticket) return;
          setColours(found);
          setOptions(found.options);
          setColourState("");
        })
        .catch((error) => {
          if (mine === ticket) setColourState(String(error?.message ?? error));
        });
    },
  );
  /** One scaffold alone (or all again): the plane is calculated again, so the view starts over; a colouring that is one colour for the whole scaffold is changed to one that is not. */
  const chooseScaffold = (value: string) => {
    props.onScaffold(value);
    setView({ k: 1, tx: 0, ty: 0 });
    setHidden([]);
    pick(null);
    if (value !== "" && (colorBy() === "organism" || colorBy() === "scaffold")) choose("mutations");
  };
  const choose = (mode: ColorBy) => {
    setColorBy(mode);
    setSubstrate("");
    setOptions([]);
    setHidden([]);
  };
  const values = () => colours()?.values ?? {};
  const activityOf = (p: AtlasPoint) => {
    const v = values()[String(p.id)];
    return typeof v === "number" ? v : undefined;
  };
  const outcomeOf = (p: AtlasPoint) => {
    const v = values()[String(p.id)];
    return typeof v === "string" ? v : "none";
  };
  /** The scale of the activity: [lowest, highest] of the values shown (log: the lowest above 0), and where a value falls on it (0 .. 1). */
  const span = createMemo(() => {
    const numbers = Object.values(values()).filter((v): v is number => typeof v === "number" && Number.isFinite(v));
    if (numbers.length === 0) return null;
    const positive = numbers.filter((v) => v > 0);
    const log = scaleKind() === "log" && positive.length > 0;
    return { low: log ? Math.min(...positive) : Math.min(...numbers), high: Math.max(...numbers), log };
  });
  const position = (v: number) => {
    const s = span();
    if (!s || s.high === s.low) return 0.5;
    return s.log ? (Math.log10(Math.max(v, s.low)) - Math.log10(s.low)) / (Math.log10(s.high) - Math.log10(s.low)) : (v - s.low) / (s.high - s.low);
  };

  const scale = () => Math.min(size().w, size().h) / 2.2; // pixels of the unit square 1 .. -1 at zoom 1
  const scaffoldColors = createMemo(() => new Map((props.data.scaffolds ?? []).map((s, i) => [s.id, SCAFFOLD_COLORS[i % SCAFFOLD_COLORS.length]])));
  const keyOf = (p: AtlasPoint) =>
    colorBy() === "organism" ? (p.organism?.name ?? "unknown")
    : colorBy() === "scaffold" ? String(p.scaffold_id)
    : colorBy() === "mutations" ? String(mutationBin(p.n_mutations))
    : colorBy() === "activity" ? (activityOf(p) === undefined ? "unmeasured" : "measured")
    : colorBy() === "literature" ? outcomeOf(p)
    : p.tried > 0 ? "tested" : "untested";
  const colorOf = (p: AtlasPoint) => {
    switch (colorBy()) {
      case "organism": return p.organism?.color ?? "#D9D5D2";
      case "scaffold": return scaffoldColors().get(p.scaffold_id) ?? "#8c8c8c";
      case "mutations": return ramp(mutationBin(p.n_mutations) / MUTATION_CAP);
      case "activity": { const v = activityOf(p); return v === undefined ? UNTESTED : ramp(position(v)); }
      case "literature": return LITERATURE_COLORS[outcomeOf(p)] ?? UNTESTED;
      default: return p.tried > 0 ? TESTED : UNTESTED;
    }
  };
  const anySubstrate = () => substrate() === "";
  const literatureText: () => Record<string, string> = () => ({
    active: anySubstrate() ? "active on at least one substrate" : "active",
    conflicting: "papers disagree",
    inactive: anySubstrate() ? "only inactive calls" : "inactive",
    none: "no call",
  });
  /** The value of a dot in words, for the tooltip. */
  const valueText = (p: AtlasPoint) => {
    if (colorBy() === "activity") {
      const v = activityOf(p);
      return v === undefined ? "not measured" : `${number(v)} × WT (${anySubstrate() ? "best substrate" : (colours()?.substrate_label ?? "substrate")})`;
    }
    if (colorBy() === "literature") return `literature: ${literatureText()[outcomeOf(p)] ?? ""}`;
    if (colorBy() === "mutations") return `${p.n_mutations} mutation${p.n_mutations === 1 ? "" : "s"}`;
    return "";
  };

  const legend = createMemo(() => {
    const entries = new Map<string, { key: string; label: string; color: string; n: number }>();
    for (const p of props.data.points) {
      const key = keyOf(p);
      const label =
        colorBy() === "scaffold" ? p.scaffold
        : colorBy() === "mutations" ? mutationText(Number(key))
        : colorBy() === "tested" ? (p.tried > 0 ? "tested on at least one substrate" : "not tested in the lab")
        : colorBy() === "activity" ? (key === "measured" ? "measured" : "not measured")
        : colorBy() === "literature" ? (literatureText()[key] ?? key)
        : (p.organism?.name ?? "unknown");
      const entry = entries.get(key) ?? { key, label, color: colorBy() === "activity" && key === "measured" ? RAMP[2]! : colorOf(p), n: 0 };
      entry.n += 1;
      entries.set(key, entry);
    }
    const order = (key: string) => LITERATURE_ORDER.indexOf(key);
    return [...entries.values()].sort((a, b) => (colorBy() === "literature" ? order(a.key) - order(b.key) : colorBy() === "mutations" ? Number(a.key) - Number(b.key) : b.n - a.n));
  });
  const matches = createMemo(() => {
    const text = query().trim().toLowerCase();
    if (!text) return null;
    return new Set(props.data.points.filter((p) => p.name.toLowerCase().includes(text) || p.mutation_string.toLowerCase().includes(text)).map((p) => p.id));
  });
  const visible = createMemo(() => props.data.points.filter((p) => !hidden().includes(keyOf(p))));
  const ordered = createMemo(() => {
    const near = new Set(neighbours());
    const rank = (p: AtlasPoint) =>
      p.id === selected() ? 10
      : near.has(p.id) ? 9
      : colorBy() === "mutations" ? mutationBin(p.n_mutations) / MUTATION_CAP // the ones with the most mutations on top
      : colorBy() === "activity" ? (activityOf(p) === undefined ? 0 : 1 + position(activityOf(p)!)) // the highest on top
      : colorBy() === "literature" ? (outcomeOf(p) === "none" ? 0 : 1)
      : colorBy() === "tested" && p.tried > 0 ? 1 : 0;
    return [...visible()].sort((a, b) => rank(a) - rank(b));
  });
  const nearSet = createMemo(() => new Set(neighbours()));
  const byId = createMemo(() => new Map(props.data.points.map((p) => [p.id, p])));

  const pick = (id: number | null, centre = false) => {
    setSelected(id);
    setNeighbours([]);
    history.replaceState(null, "", id === null ? location.pathname + location.search : `#s${id}`);
    const p = id === null ? undefined : byId().get(id);
    if (p && centre) setView({ k: view().k, tx: -p.x * scale() * view().k, ty: p.y * scale() * view().k });
  };

  onSettled(() => {
    const measure = () => setSize({ w: canvas.clientWidth, h: canvas.clientHeight });
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(canvas);
    const wheel = (e: WheelEvent) => {
      e.preventDefault();
      const rect = canvas.getBoundingClientRect();
      const mx = e.clientX - rect.left - rect.width / 2;
      const my = e.clientY - rect.top - rect.height / 2;
      const v = view();
      const k = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, v.k * Math.exp(-e.deltaY * 0.0015)));
      const wx = (mx - v.tx) / v.k;
      const wy = (my - v.ty) / v.k;
      setView({ k, tx: mx - wx * k, ty: my - wy * k });
    };
    canvas.addEventListener("wheel", wheel, { passive: false });
    return () => {
      observer.disconnect();
      canvas.removeEventListener("wheel", wheel);
    };
  });

  const startDrag = (e: PointerEvent) => {
    if (e.button !== 0) return;
    const start = { x: e.clientX, y: e.clientY, view: view() };
    moved = false;
    const move = (m: PointerEvent) => {
      const dx = m.clientX - start.x;
      const dy = m.clientY - start.y;
      if (Math.abs(dx) + Math.abs(dy) > 3) moved = true;
      if (moved) {
        setHover(null);
        setView({ k: start.view.k, tx: start.view.tx + dx, ty: start.view.ty + dy });
      }
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  };
  const zoomBy = (factor: number) => {
    const v = view();
    const k = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, v.k * factor));
    setView({ k, tx: (v.tx / v.k) * k, ty: (v.ty / v.k) * k });
  };
  const toggle = (key: string) => setHidden(hidden().includes(key) ? hidden().filter((k) => k !== key) : [...hidden(), key]);
  const firstMatch = () => {
    const found = matches();
    const first = found ? ordered().find((p) => found.has(p.id)) : undefined;
    if (first) pick(first.id, true);
  };

  return (
    <>
      <Show when={props.data.n_missing > 0 || props.data.n_changed > 0}>
        <p class="atlas-note">
          {props.data.n_missing > 0 ? `${plural(props.data.n_missing, "synthetase")} with a sequence ${props.data.n_missing === 1 ? "has" : "have"} no embedding yet` : ""}
          {props.data.n_missing > 0 && props.data.n_changed > 0 ? " and " : ""}
          {props.data.n_changed > 0 ? `${plural(props.data.n_changed, "synthetase")} ${props.data.n_changed === 1 ? "has" : "have"} a sequence that changed after it was embedded` : ""}
          {" "}(not drawn). Run <span class="mono-plain">{props.data.command}</span> on the computer with the GPU.
        </p>
      </Show>
      <div class="atlas-toolbar">
        <label>Projection{" "}
          <select value={props.method} onChange={(e) => props.onMethod(e.currentTarget.value)}>
            <For each={methods()}>{(m) => <option value={m.key}>{m.text}</option>}</For>
          </select>
        </label>
        <Show when={models().length > 1}>
          <label>Model{" "}
            <select value={props.data.model} onChange={(e) => props.onModel(e.currentTarget.value)}>
              <For each={models()}>{(m) => <option value={m.key}>{m.text}</option>}</For>
            </select>
          </label>
        </Show>
        <Show when={scaffoldOptions().length > 1}>
          <label title="One parent scaffold alone: its synthetases are projected again, so the differences between its variants show, and the picture is centred on its wild type">Scaffold{" "}
            <select value={props.scaffold} onChange={(e) => chooseScaffold(e.currentTarget.value)}>
              <option value="">all scaffolds</option>
              <For each={scaffoldOptions()}>{(o) => <option value={String(o.id)} disabled={o.n < 3}>{o.name} ({o.n}){o.n < 3 ? " — too few" : ""}</option>}</For>
            </select>
          </label>
        </Show>
        <label title="Standard: the synthetases as they are. Centred on the scaffold: the vector of each scaffold's parent is taken off its synthetases, so every scaffold sits at the same origin and the picture shows how the variants differ from their parent.">View{" "}
          <select value={props.centred ? "centred" : "standard"} onChange={(e) => { props.onCentred(e.currentTarget.value === "centred"); setView({ k: 1, tx: 0, ty: 0 }); }}>
            <option value="standard">standard</option>
            <option value="centred">each scaffold centred on itself</option>
          </select>
        </label>
        <Show when={props.centred}>
          <label>Centre on{" "}
            <select value={props.reference} onChange={(e) => props.onReference(e.currentTarget.value)}>
              <For each={references()}>{(r) => <option value={r.key}>{r.text}</option>}</For>
            </select>
          </label>
        </Show>
        <label>Colour by{" "}
          <select value={colorBy()} onChange={(e) => choose(e.currentTarget.value as ColorBy)}>
            <For each={COLOR_BY}>{(c) => <option value={c.key}>{c.text}</option>}</For>
          </select>
        </label>
        <Show when={colorBy() === "activity" || colorBy() === "literature"}>
          <label>Substrate{" "}
            <select value={substrate()} onChange={(e) => setSubstrate(e.currentTarget.value)}>
              <option value="">{colorBy() === "activity" ? "all (the best one of each synthetase)" : "any substrate"}</option>
              <For each={optionList()}>{(o) => <option value={String(o.id)}>{o.label} ({o.n})</option>}</For>
            </select>
          </label>
        </Show>
        <Show when={colorBy() === "activity"}>
          <label>Scale{" "}
            <select value={scaleKind()} onChange={(e) => setScaleKind(e.currentTarget.value as "log" | "linear")}>
              <option value="log">log</option>
              <option value="linear">linear</option>
            </select>
          </label>
        </Show>
        <input
          type="search"
          class="atlas-search"
          placeholder="Find a name or a mutation, e.g. L274"
          value={query()}
          onInput={(e) => setQuery(e.currentTarget.value)}
          onKeyDown={(e) => { if (e.key === "Enter") firstMatch(); }}
        />
        <Show when={matches()}>{(found) => <span class="muted fs-85">{found().size} {found().size === 1 ? "match" : "matches"}</span>}</Show>
        <span class="atlas-spacer" />
        <Show when={props.updating || colourState() === "loading"}><span class="muted fs-85">calculating…</span></Show>
        <Show when={colourState() !== "" && colourState() !== "loading"}><span class="mm-warn fs-85">{colourState()}</span></Show>
        <Show when={props.data.scaffold_view}>
          {(v) => (
            <span class="muted fs-85" title="The synthetases of this scaffold are projected again on their own. The cross is the centre; the rings mark the wild types.">
              {v().name} alone{props.data.centred ? "" : `, centred on ${v().centre === "wildtype" ? "its wild type" : "the middle of the group (it has no wild type)"}`}
            </span>
          )}
        </Show>
        <Show when={props.data.centred}>
          {(c) => (
            <span class="muted fs-85" title="Every scaffold has the vector of its parent taken off, so the parents are at the centre and the dots show how the variants differ from them. With t-SNE and UMAP only the neighbourhoods mean something.">
              centred on each scaffold's {c().reference === "wildtype" ? "wild type" : "average"}
              <Show when={c().without_wildtype.length > 0}> (no wild type for {c().without_wildtype.join(", ")}: its average)</Show>
            </span>
          )}
        </Show>
        <span class="muted fs-85" title={props.data.note}>
          {plural(props.data.points.length, "synthetase")} · {props.data.embedding_model} ({props.data.dimension} numbers each)
        </span>
      </div>
      <div class="atlas-layout">
        <div class="atlas-main">
          <div class="atlas-legend">
            <For each={legend()}>
              {(entry) => (
                <button type="button" class={hidden().includes(entry.key) ? "atlas-key off" : "atlas-key"} onClick={() => toggle(entry.key)} title="Show or hide these dots">
                  <i style={{ background: entry.color }} />
                  {entry.label} <span class="muted">{entry.n}</span>
                </button>
              )}
            </For>
            <Show when={colorBy() === "activity" && span()}>
              {(s) => (
                <span class="atlas-bar" title="Activity relative to the sfGFP WT: the mean of the measurements of a pair (analysis set)">
                  <span class="muted-xs">{number(s().low)}</span>
                  <span class="atlas-bar-scale" style={{ background: `linear-gradient(to right, ${RAMP.join(",")})` }}>
                    <Show when={1 > s().low && 1 < s().high}><i style={{ left: `${position(1) * 100}%` }} title="the WT" /></Show>
                  </span>
                  <span class="muted-xs">{number(s().high)} × WT, {s().log ? "log" : "linear"} scale</span>
                </span>
              )}
            </Show>
          </div>
          <div class="atlas-canvas" ref={canvas} onPointerDown={startDrag}>
            <svg width={size().w} height={size().h} role="img" aria-label="Atlas of the synthetases">
              <g transform={`translate(${size().w / 2 + view().tx} ${size().h / 2 + view().ty}) scale(${view().k})`}>
                <Show when={props.data.scaffold_view || (props.data.centred && props.method === "pca")}>
                  <line class="atlas-axis" x1={-50 * scale()} x2={50 * scale()} y1="0" y2="0" vector-effect="non-scaling-stroke" />
                  <line class="atlas-axis" y1={-50 * scale()} y2={50 * scale()} x1="0" x2="0" vector-effect="non-scaling-stroke" />
                </Show>
                <Show when={props.data.scaffold_view}>
                  {(v) => (
                    <For each={props.data.points.filter((p) => v().centre_ids.includes(p.id))}>
                      {(p) => <circle class="atlas-wt-ring" cx={p.x * scale()} cy={-p.y * scale()} r={DOT * 2.6 / view().k} stroke-width={1.6 / view().k} />}
                    </For>
                  )}
                </Show>
                <For each={ordered()}>
                  {(p) => {
                    const isSelected = () => p.id === selected();
                    const isNear = () => nearSet().has(p.id);
                    const dim = () => (matches() ? !matches()!.has(p.id) : false);
                    return (
                      <circle
                        class={isSelected() ? "atlas-dot selected" : isNear() ? "atlas-dot near" : "atlas-dot"}
                        cx={p.x * scale()}
                        cy={-p.y * scale()}
                        r={(isSelected() ? DOT * 1.7 : isNear() ? DOT * 1.3 : DOT) / view().k}
                        fill={colorOf(p)}
                        stroke-width={(isSelected() ? 2.5 : isNear() ? 1.8 : 0.8) / view().k}
                        opacity={dim() && !isSelected() ? 0.12 : 1}
                        onPointerEnter={(e) => { if (!moved) setHover({ point: p, x: e.clientX, y: e.clientY }); }}
                        onPointerMove={(e) => { if (!moved) setHover({ point: p, x: e.clientX, y: e.clientY }); }}
                        onPointerLeave={() => setHover(null)}
                        onClick={() => { if (!moved) pick(isSelected() ? null : p.id); }}
                      />
                    );
                  }}
                </For>
              </g>
            </svg>
            <div class="atlas-zoom">
              <button type="button" onClick={() => zoomBy(1.5)} title="Zoom in">+</button>
              <button type="button" onClick={() => zoomBy(1 / 1.5)} title="Zoom out">−</button>
              <button type="button" onClick={() => setView({ k: 1, tx: 0, ty: 0 })} title="Show everything">⤢</button>
            </div>
            <Show when={props.data.note}><div class="atlas-axis-note">{props.data.note}. Scroll to zoom, drag to move.</div></Show>
            <Show when={hover()}>
              {(h) => {
                const rect = () => canvas.getBoundingClientRect();
                return (
                  <div class="atlas-tip" style={{ left: `${h().x - rect().left + 14}px`, top: `${h().y - rect().top + 14}px` }}>
                    <strong>{h().point.name}</strong>
                    <div class="muted-xs">{h().point.scaffold}</div>
                    <div class="mono-plain fs-85">{h().point.mutation_string}</div>
                    <Show when={valueText(h().point)}><div class="fs-85">{valueText(h().point)}</div></Show>
                  </div>
                );
              }}
            </Show>
          </div>
        </div>
        <aside class="atlas-side">
          <Show when={selected() !== null} fallback={<p class="muted">Click a dot to see the synthetase here: its mutations, what has been tested and the synthetases whose embedding is most alike.</p>}>
            <Loading fallback={<p class="loading-note">Loading…</p>}>
              <Details id={selected()!} model={props.data.model} onNeighbours={setNeighbours} onPick={(id) => pick(id, true)} onClose={() => pick(null)} />
            </Loading>
          </Show>
        </aside>
      </div>
    </>
  );
}

function Details(props: { id: number; model: string; onNeighbours: (ids: number[]) => void; onPick: (id: number) => void; onClose: () => void }) {
  const detail = createMemo(() => getJson<AtlasDetail>(`/api/ui/atlas/${props.id}`, { model: props.model }));
  const updating = () => isPending(() => detail());
  createEffect(
    () => detail().neighbours.map((n) => n.id),
    (ids) => {
      props.onNeighbours(ids);
    },
  );
  onCleanup(() => props.onNeighbours([]));
  const d = () => detail();
  return (
    <div class={updating() ? "atlas-detail updating" : "atlas-detail"}>
      <div class="atlas-detail-head">
        <h2><a href={href(`/synthetases/${d().id}`)}>{d().name}</a></h2>
        <button type="button" class="atlas-close" onClick={props.onClose} title="Close">×</button>
      </div>
      <Show when={d().alias_names}><p class="muted fs-85 m0">{d().alias_names}</p></Show>
      <dl class="atlas-facts">
        <dt>Scaffold</dt>
        <dd>
          {d().scaffold}
          <Show when={d().organism}><div class="fs-85"><Organism organism={d().organism} /></div></Show>
        </dd>
        <dt>Mutations</dt>
        <dd>
          <span class="mono-plain">{d().mutation_string}</span>
          <Show when={d().is_wildtype}> <span class="badge-role">wt</span></Show>
        </dd>
        <dt>Sequence</dt>
        <dd>{d().length ? `${d().length} aa` : "unknown"} · {d().oligomeric_state}</dd>
        <dt>Screening</dt>
        <dd>
          {d().tried > 0 ? plural(d().tried, "substrate") + " measured" : "not measured yet"}
          <Show when={d().plates.length > 0}>
            <div class="fs-85">on <For each={d().plates}>{(p, i) => <>{i() > 0 ? ", " : ""}<a href={href(`/plates/${p.id}`)}><PlateDot color={p.color} />{p.label}</a></>}</For></div>
          </Show>
        </dd>
        <Show when={d().literature.active + d().literature.inactive > 0}>
          <dt>Literature</dt>
          <dd>{d().literature.active} active, {d().literature.inactive} inactive calls</dd>
        </Show>
        <Show when={d().intended.length > 0}>
          <dt>Designed for</dt>
          <dd>{d().intended.slice(0, 6).join(", ")}{d().intended.length > 6 ? ` and ${d().intended.length - 6} more` : ""}</dd>
        </Show>
        <Show when={d().groups.length > 0}>
          <dt>Groups</dt>
          <dd><For each={d().groups}>{(g) => <div>{g.kind_text}: {g.label} <span class="muted">({g.n_members})</span></div>}</For></dd>
        </Show>
        <Show when={d().lab_comments}>
          <dt>Lab notes</dt>
          <dd>{d().lab_comments}</dd>
        </Show>
      </dl>
      <p class="m0"><a href={href(`/synthetases/${d().id}`)}>Open the synthetase page →</a></p>
      <h3 class="atlas-h">Most alike in the embedding</h3>
      <Show when={d().neighbours.length > 0} fallback={<p class="muted fs-85">No other synthetase has an embedding.</p>}>
        <ul class="atlas-neighbours">
          <For each={d().neighbours}>
            {(n) => (
              <li>
                <button type="button" onClick={() => props.onPick(n.id)} title={`${n.scaffold}: ${n.mutation_string}`}>
                  <span class="atlas-n-name">{n.name}</span>
                  <span class="muted-xs">{n.similarity.toFixed(3)}</span>
                  <span class="mono-plain muted-xs atlas-n-mut">{n.mutation_string}</span>
                </button>
              </li>
            )}
          </For>
        </ul>
        <p class="muted-xs m0">Similarity: cosine of the embeddings after the mean of all synthetases is subtracted (1 = the same direction). The neighbours are ringed on the map.</p>
      </Show>
    </div>
  );
}
