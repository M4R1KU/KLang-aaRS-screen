import { createEffect, createSignal, For, onSettled, Show } from "solid-js";
import { createSort } from "../../lib/sort";
import { CopyButton } from "./CopyButton";
import { SequenceViewer } from "./SequenceViewer";
import { remember, stored } from "./storage";
import type { Detail } from "./seq";
import { layoutKey, type Viewer } from "./viewer";

/** The middle and the right column of a plasmid page: the map (circular / linear), the sequence viewer and the feature list with the details of the clicked one. */
export function PlasmidViewer(props: { viewer: Viewer; name: string }) {
  const viewer = props.viewer;
  const [view, setViewState] = createSignal<"circular" | "linear">(stored("reporters.mapView", (t) => (t === "linear" ? "linear" : "circular")));
  const [collapsed, setCollapsedState] = createSignal(stored("reporters.mapCollapsed", (t) => t === "1"));
  const [primers, setPrimers] = createSignal(true);
  const [labels, setLabels] = createSignal(true);
  const [share, setShare] = createSignal<number | null>(
    stored("reporters.mapShare", (t) => {
      const v = parseFloat(t ?? "");
      return v > 0 && v < 1 ? v : null;
    }),
  );
  const setView = (v: "circular" | "linear") => {
    setViewState(v);
    remember("reporters.mapView", v);
  };
  const setCollapsed = (c: boolean) => {
    setCollapsedState(c);
    remember("reporters.mapCollapsed", c ? "1" : "0");
  };
  const saveShare = (s: number | null) => {
    setShare(s);
    remember("reporters.mapShare", s === null ? null : String(s));
  };

  // a click on anything with a target selects it, a click on the empty map clears the selection
  const onClick = (e: MouseEvent) => {
    const el = e.target as HTMLElement;
    if (el.closest(".pm-detail")) return;
    const sel = window.getSelection();
    if (el.closest(".sv-trans") && sel && !sel.isCollapsed) return; // a drag over amino acids, not a click
    const hit = el.closest<HTMLElement>("[data-target]");
    if (hit) viewer.select(hit.dataset.target ?? null);
    else if (el.closest(".pm-svg")) viewer.select(null);
  };
  const onOver = (e: MouseEvent) => viewer.setHover((e.target as HTMLElement).closest<HTMLElement>("[data-target]")?.dataset.target ?? null);

  onSettled(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && viewer.selected() && viewer.select(null);
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  });

  // the height of the map against the sequence: a splitter between them (remembered in this browser)
  let middle!: HTMLElement;
  const MIN_PANEL = 90;
  const shareFor = (splitter: HTMLElement, mapHeight: number) => {
    const room = middle.getBoundingClientRect().height - splitter.getBoundingClientRect().height;
    if (room <= 2 * MIN_PANEL) return 0.5;
    return Math.min(Math.max(mapHeight, MIN_PANEL), room - MIN_PANEL) / room;
  };
  const dragSplitter = (e: PointerEvent) => {
    if (e.button !== 0) return;
    e.preventDefault();
    const splitter = e.currentTarget as HTMLElement;
    const top = middle.getBoundingClientRect().top;
    const half = splitter.getBoundingClientRect().height / 2;
    let current = share();
    splitter.setPointerCapture(e.pointerId);
    splitter.classList.add("dragging");
    document.body.classList.add("rp-resizing");
    const move = (ev: PointerEvent) => {
      current = shareFor(splitter, ev.clientY - top - half);
      setShare(current);
    };
    const up = () => {
      splitter.removeEventListener("pointermove", move);
      splitter.removeEventListener("pointerup", up);
      splitter.removeEventListener("pointercancel", up);
      splitter.classList.remove("dragging");
      document.body.classList.remove("rp-resizing");
      saveShare(current);
    };
    splitter.addEventListener("pointermove", move);
    splitter.addEventListener("pointerup", up);
    splitter.addEventListener("pointercancel", up);
  };
  const splitterKey = (e: KeyboardEvent) => {
    if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
    e.preventDefault();
    const map = middle.querySelector(".rp-map") as HTMLElement;
    saveShare(shareFor(e.currentTarget as HTMLElement, map.getBoundingClientRect().height + (e.key === "ArrowUp" ? -24 : 24)));
  };

  const c = viewer.data.circular;
  const lin = viewer.data.linear;
  // what is drawn depends on what is shown: the labels, and the visible part of the drawing (cropped to it, so the map is as large as it can be)
  const cl = () => c.layouts[layoutKey(primers(), labels())]!;
  const ll = () => lin.layouts[layoutKey(primers(), labels())]!;
  const state = (target: string) => ({ selected: viewer.selected() === target, hover: viewer.hover() === target });

  return (
    <>
      <section
        ref={middle}
        class={collapsed() ? "rp-middle map-collapsed" : "rp-middle"}
        aria-label="Plasmid map and sequence"
        onClick={onClick}
        onMouseOver={onOver}
        style={share() === null ? undefined : { "--map-grow": share()!.toFixed(4), "--seq-grow": (1 - share()!).toFixed(4) }}
      >
        <div class={["rp-cell", "rp-map", { "view-linear": view() === "linear", "pm-hide-primers": !primers(), "pm-hide-labels": !labels() }]}>
          <div class="rp-cell-head pm-toolbar fs-85">
            <h2>Map</h2>
            <span class="seg-switch map-only" role="group" aria-label="map view">
              <button type="button" class="pm-view" aria-pressed={view() === "circular" ? "true" : "false"} onClick={() => setView("circular")}>circular</button>
              <button type="button" class="pm-view" aria-pressed={view() === "linear" ? "true" : "false"} onClick={() => setView("linear")}>linear</button>
            </span>
            <label class="check-row map-only"><input type="checkbox" checked={primers()} onChange={(e) => setPrimers(e.currentTarget.checked)} /> primers</label>
            <label class="check-row map-only"><input type="checkbox" checked={labels()} onChange={(e) => setLabels(e.currentTarget.checked)} /> labels</label>
            <span class="muted-xs map-only">click a feature; click the background to clear</span>
            <button type="button" class="secondary pm-collapse" aria-expanded={collapsed() ? "false" : "true"} title="collapse or expand the map" onClick={() => setCollapsed(!collapsed())}>
              {collapsed() ? "show map" : "hide map"}
            </button>
          </div>
          <div class="rp-map-body">
            <svg class="pm-svg" viewBox={`${cl().vb_x.toFixed(1)} ${cl().vb_y.toFixed(1)} ${cl().vb_w.toFixed(1)} ${cl().vb_h.toFixed(1)}`} role="img" aria-label={`Plasmid map of ${props.name}`}>
              <circle class="pm-backbone" cx={c.cx} cy={c.cy} r={c.r_backbone} />
              <circle class="pm-backbone pm-backbone-inner" cx={c.cx} cy={c.cy} r={c.r_inner} />
              <For each={c.ticks}>
                {(t) => (
                  <>
                    <line class="pm-tick" x1={t.x1.toFixed(2)} y1={t.y1.toFixed(2)} x2={t.x2.toFixed(2)} y2={t.y2.toFixed(2)} />
                    <text class="pm-tick-label" x={t.lx.toFixed(2)} y={t.ly.toFixed(2)}>{t.pos}</text>
                  </>
                )}
              </For>
              <text class="pm-center-name" x={c.cx} y={c.cy - 4}>{props.name}</text>
              <text class="pm-center-bp" x={c.cx} y={c.cy + 14}>{c.bp.toLocaleString("en-US")} bp</text>
              <g class="pm-labels">
                <For each={cl().labels}>
                  {(lab) => (
                    <g class={["pm-label", `pm-${lab.kind}`, state(lab.target)]} data-target={lab.target}>
                      <path class="pm-leader" d={lab.leader} />
                      <text x={lab.x.toFixed(2)} y={lab.y.toFixed(2)} text-anchor={lab.text_anchor} dominant-baseline="central">{lab.text}<title>{lab.full_text}</title></text>
                    </g>
                  )}
                </For>
              </g>
              <g class="pm-shapes">
                <For each={c.shapes}>
                  {(s) => (
                    <g class={["pm-shape", `pm-${s.kind}`, state(s.target)]} data-target={s.target}>
                      <title>{s.title}</title>
                      <For each={s.gap_paths}>{(p) => <path class="pm-gap" d={p} />}</For>
                      <For each={s.paths}>{(p) => <path d={p} fill={s.color} fill-rule="evenodd" />}</For>
                    </g>
                  )}
                </For>
              </g>
              <g class="pm-labels pm-arc-labels">
                <For each={c.arc_labels}>
                  {(a) => (
                    <>
                      <path id={a.path_id} d={a.path} fill="none" stroke="none" />
                      <text class={["pm-arc-label", state(a.target)]} data-target={a.target} fill={a.color} dominant-baseline="central">
                        <textPath href={`#${a.path_id}`} startOffset="50%" text-anchor="middle">{a.text}</textPath>
                      </text>
                    </>
                  )}
                </For>
              </g>
            </svg>
            <svg class="pm-svg pm-linear" viewBox={`${ll().vb_x.toFixed(1)} ${ll().vb_y.toFixed(1)} ${ll().vb_w.toFixed(1)} ${ll().vb_h.toFixed(1)}`} role="img" aria-label={`Linear map of ${props.name}`}>
              <line class="pm-backbone" x1={lin.x0} y1="0" x2={lin.x1} y2="0" />
              <line class="pm-backbone pm-backbone-inner" x1={lin.x0} y1="3" x2={lin.x1} y2="3" />
              <For each={lin.ticks}>
                {(t) => (
                  <>
                    <line class="pm-tick" x1={t.x.toFixed(2)} y1="3" x2={t.x.toFixed(2)} y2="9" />
                    <text class="pm-tick-label" x={t.x.toFixed(2)} y="21">{t.pos}</text>
                  </>
                )}
              </For>
              <g class="pm-labels">
                <For each={ll().labels}>
                  {(lab) => (
                    <g class={["pm-label", `pm-${lab.kind}`, state(lab.target)]} data-target={lab.target}>
                      <path class="pm-leader" d={lab.leader} />
                      <text x={lab.x.toFixed(2)} y={lab.y.toFixed(2)} text-anchor={lab.placed_anchor} dominant-baseline="central">{lab.text}<title>{lab.full_text}</title></text>
                    </g>
                  )}
                </For>
              </g>
              <g class="pm-shapes">
                <For each={lin.shapes}>
                  {(s) => (
                    <g class={["pm-shape", `pm-${s.kind}`, state(s.target)]} data-target={s.target}>
                      <title>{s.title}</title>
                      <For each={s.paths}>{(p) => <path d={p} fill={s.color} />}</For>
                    </g>
                  )}
                </For>
              </g>
              <g class="pm-labels pm-arc-labels">
                <For each={lin.inline_labels}>
                  {(a) => <text class={["pm-arc-label", state(a.target)]} data-target={a.target} x={a.x.toFixed(2)} y={a.y.toFixed(2)} fill={a.color} text-anchor="middle" dominant-baseline="central">{a.text}</text>}
                </For>
              </g>
            </svg>
          </div>
        </div>
        <div
          class="rp-splitter"
          role="separator"
          aria-orientation="horizontal"
          aria-label="resize the map and the sequence"
          tabindex="0"
          title="drag to resize the map and the sequence (double-click: back to the default)"
          onPointerDown={dragSplitter}
          onKeyDown={splitterKey}
          onDblClick={() => saveShare(null)}
        />
        <SequenceViewer viewer={viewer} />
      </section>

      <section class="rp-right" aria-label="Features" onClick={onClick} onMouseOver={onOver}>
        <FeatureList viewer={viewer} />
        <div class="rp-cell rp-fdetail">
          <div class="rp-cell-head"><h2>Feature</h2></div>
          <div class="rp-cell-body pm-detail" aria-live="polite"><FeatureDetail detail={viewer.detail()} /></div>
        </div>
      </section>
    </>
  );
}

// ─────────────────────────────────────────────────────────────────
// the feature list and the details of the clicked feature
// ─────────────────────────────────────────────────────────────────

function FeatureList(props: { viewer: Viewer }) {
  const rows = Object.entries(props.viewer.features);
  const sort = createSort(() => rows, {
    name: ([, d]) => d.name,
    type: ([, d]) => d.type,
    pos: ([, d]) => d.segs[0]?.[0] ?? 0,
  });
  const Th = (p: { key: string; children: any }) => <th data-sort={p.key} class={sort.headerClass(p.key)} onClick={() => sort.toggle(p.key)}>{p.children}</th>;
  // keep the selected row in view
  createEffect(
    () => props.viewer.selected(),
    (key) => {
      if (key) document.querySelector(`.pm-row[data-target="${key}"]`)?.scrollIntoView({ block: "nearest" });
    },
  );
  return (
    <div class="rp-cell rp-feats">
      <div class="rp-cell-head"><h2>Features and primers <span class="muted-xs">{rows.length}</span></h2></div>
      <div class="rp-cell-body">
        <table class="sortable fs-85 rp-table">
          <thead><tr><Th key="name">Name</Th><Th key="type">Type</Th><Th key="pos">Location</Th></tr></thead>
          <tbody>
            <For each={sort.sorted()}>
              {([key, d]) => (
                <tr class={["clickable", "pm-row", { selected: props.viewer.selected() === key, hover: props.viewer.hover() === key }]} data-target={key}>
                  <td><span class="pm-swatch" style={{ background: d.color }} />{d.name}</td>
                  <td>{d.type ?? ""}</td>
                  <td title={d.location}>{d.span}</td>
                </tr>
              )}
            </For>
          </tbody>
        </table>
      </div>
    </div>
  );
}

function SequenceBox(props: { title: string; seq: string }) {
  return (
    <div class="pm-seq-box">
      <div class="pm-seq-head"><span class="muted-xs">{props.title} ({props.seq.length})</span><CopyButton label="copy" text={props.seq} /></div>
      <div class="mono fs-75 pm-seq">{props.seq}</div>
    </div>
  );
}

function Fact(props: { label: string; value: string | null | undefined }) {
  return <Show when={props.value}><tr><td class="muted">{props.label}</td><td>{props.value}</td></tr></Show>;
}

function FeatureDetail(props: { detail: Detail | undefined }) {
  return (
    <Show when={props.detail} fallback={<p class="muted fs-85 m0">Click a feature or primer on the map, in the list or in the sequence.</p>}>
      {(d) => (
        <>
          <div class="pm-detail-head">
            <span class="pm-swatch" style={{ background: d().color }} />
            <strong>{d().name}</strong>
            <span class="badge-role">{d().type || d().kind}</span>
            <Show when={d().is_trna}><span class="pill tried">tRNA of the reporter</span></Show>
          </div>
          <table class="pm-facts fs-85">
            <tbody>
              <Fact label="Location" value={d().location + (d().wraps ? " (across the origin)" : "")} />
              <Fact label="Length" value={`${d().length}${d().kind === "primer" ? " nt" : " bp"}${d().translation ? ` · ${d().translation!.length} aa` : ""}`} />
              <Show when={d().kind === "feature"}><Fact label="Strand" value={d().strand} /></Show>
              <Fact label="Description" value={d().description} />
              <For each={d().qualifiers}>{(q) => <Fact label={q[0]} value={q[1]} />}</For>
            </tbody>
          </table>
          <SequenceBox title={d().kind === "primer" ? "Primer 5'→3'" : "DNA 5'→3' on its strand"} seq={d().sequence || ""} />
          <Show when={d().translation}><SequenceBox title="Translation" seq={d().translation!} /></Show>
        </>
      )}
    </Show>
  );
}
