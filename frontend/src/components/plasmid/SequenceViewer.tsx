import { createMemo, createSignal, For, onSettled, Show } from "solid-js";
import { CopyButton } from "./CopyButton";
import { remember, stored } from "./storage";
import { barPath, comp1, find, mask, pieces, revcomp, runs, stretch, textColor, translations, type Cds, type Hit } from "./seq";
import type { Viewer } from "./viewer";

// px of the feature bars under the bases (style.css .sv-bar heights and their label font)
const SV_SIZES = { bar: 16, primer: 10, row: 19, labelChar: 6.8 };

/**
 * The sequence viewer: the whole plasmid wrapped to the panel width. Per line a ruler (every 10 bases), the top strand, optionally the bottom strand
 * and the translations of the CDS features (amino acids under their codons, in their frame and on their strand), and the bars of the features.
 * On the bases: the selected feature (yellow), the hits of the find box (orange, the current one darker) and the range dragged over (blue);
 * the footer says what is selected.
 */
export function SequenceViewer(props: { viewer: Viewer }) {
  const viewer = props.viewer;
  const bp = viewer.data.bp;
  const sequence = viewer.data.sequence;
  const features = viewer.features;
  const all = pieces(features, bp);
  const cds: Cds[] = translations(features, bp);

  const [opts, setOptsState] = createSignal(
    stored("reporters.seqOptions", (t) => {
      try {
        const o = JSON.parse(t ?? "{}");
        return { comp: !!o.comp, trans: o.trans !== false };
      } catch {
        return { comp: false, trans: true };
      }
    }),
  );
  const setOpt = (name: "comp" | "trans", value: boolean) => {
    const next = { ...opts(), [name]: value };
    setOptsState(next);
    remember("reporters.seqOptions", JSON.stringify(next));
  };
  const [perLine, setPerLine] = createSignal(60);
  const [cw, setCw] = createSignal(7.2);
  const [findText, setFindText] = createSignal("");
  const [hits, setHits] = createSignal<Hit[]>([]);
  const [hitIndex, setHitIndex] = createSignal(-1);
  const [message, setMessage] = createSignal("");
  const [bad, setBad] = createSignal(false);
  const [range, setRange] = createSignal<[number, number] | null>(null);
  const [protein, setProtein] = createSignal<{ key: string; from: number; to: number; c: Cds } | null>(null);
  const [cursor, setCursor] = createSignal<number | null>(null);
  let body!: HTMLDivElement;
  let sv!: HTMLDivElement;

  const scrollToBase = (pos: number) => {
    const line = sv?.children[Math.floor(pos / perLine())] as HTMLElement | undefined;
    if (line && body) body.scrollTop += line.getBoundingClientRect().top - body.getBoundingClientRect().top - 24;
  };
  // another feature selected: the footer shows the feature, not an older range or base, and the sequence scrolls to it
  viewer.onSelect((key) => {
    setRange(null);
    setProtein(null);
    setCursor(null);
    const d = key ? features[key] : undefined;
    if (d?.segs.length) requestAnimationFrame(() => scrollToBase(d.segs[0]![0] % bp));
  });

  // the width of a base and the bases per line (a multiple of 10 that fits the panel)
  const measure = () => {
    if (!sv || !body) return;
    const probe = document.createElement("span");
    probe.className = "sv-measure";
    probe.textContent = "ACGTACGTACGTACGTACGT";
    sv.appendChild(probe);
    const width = probe.getBoundingClientRect().width / 20 || 7.2;
    probe.remove();
    setCw(width);
    const avail = body.clientWidth - 24 - 8 * width - 4;
    setPerLine(Math.max(10, Math.floor(avail / width / 10) * 10));
  };
  onSettled(() => {
    measure();
    let last = body.clientWidth;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const observer = new ResizeObserver(() => {
      if (Math.abs(body.clientWidth - last) < 8) return;
      last = body.clientWidth;
      clearTimeout(timer);
      timer = setTimeout(measure, 120);
    });
    observer.observe(body);
    return () => observer.disconnect();
  });

  const featureMask = createMemo(() => {
    const key = viewer.selected();
    return key ? mask(all.filter((p) => p.key === key).map((p) => [p.s, p.e] as [number, number]), 1, bp) : null;
  });
  const hitMask = createMemo(() => {
    if (!hits().length) return null;
    const m = mask(hits().map((h) => [h[0], h[1]] as [number, number]), 1, bp);
    const h = hits()[hitIndex()];
    return h ? mask([[h[0], h[1]]], 2, bp, m) : m;
  });
  const rangeMask = createMemo(() => (range() ? mask([range()!], 1, bp) : null));
  const baseClass = (pos: number) => {
    let cls = "";
    if (featureMask()?.[pos]) cls += " sv-hl";
    const h = hitMask()?.[pos];
    if (h) cls += h === 2 ? " sv-hit-cur" : " sv-hit";
    if (rangeMask()?.[pos]) cls += " sv-sel";
    if (cursor() === pos) cls += " sv-cursor";
    return cls.trim();
  };

  const starts = createMemo(() => Array.from({ length: Math.ceil(bp / perLine()) }, (_, i) => i * perLine()));

  // ---- find: a motif on both strands (IUPAC letters) or a position ----
  let findTimer: ReturnType<typeof setTimeout> | undefined;
  // `list` is passed on right after a search: a setter's new value is only read back after the batch has been applied
  const showHit = (index: number | null, list: Hit[] = hits()) => {
    if (!list.length) return;
    const i = index === null ? -1 : ((index % list.length) + list.length) % list.length;
    setHitIndex(i);
    const h = i >= 0 ? list[i] : undefined;
    const isPos = list.length === 1 && list[0]![2] === 0;
    setMessage(
      isPos
        ? `base ${list[0]![1].toLocaleString("en-US")}`
        : (i >= 0 ? `${i + 1} / ` : "") +
            list.length +
            (list.length >= 2000 ? "+" : "") +
            ` hit${list.length === 1 ? "" : "s"}` +
            (h ? ` · ${h[2] === 1 ? "top" : "bottom"} strand at ${(h[0] + 1).toLocaleString("en-US")}` : ""),
    );
    if (h) requestAnimationFrame(() => scrollToBase(h[0]));
  };
  const runFind = (scrollToFirst: boolean) => {
    const result = find(sequence, bp, findText());
    setHits(result.hits);
    setHitIndex(-1);
    setMessage(result.message);
    setBad(result.bad);
    if (result.hits.length) showHit(scrollToFirst ? 0 : null, result.hits);
  };
  const onFindInput = (value: string) => {
    setFindText(value);
    clearTimeout(findTimer);
    findTimer = setTimeout(() => runFind(true), 200);
  };
  const onFindKey = (e: KeyboardEvent) => {
    if (e.key !== "Enter") return;
    e.preventDefault();
    clearTimeout(findTimer);
    if (!hits().length) runFind(true);
    else showHit(hitIndex() + (e.shiftKey ? -1 : 1));
  };

  // ---- the range dragged over, or the base clicked ----
  // where a point of a selection (a node and an offset) lies: the base position and the translation row it is on
  const selectionPoint = (node: Node, offset: number, isEnd: boolean): { pos: number; trans: string | null } | null => {
    const elNode = (node.nodeType === 3 ? node.parentNode : node) as HTMLElement;
    const rowEl = elNode.closest?.(".sv-seq, .sv-trans") as HTMLElement | null;
    if (!rowEl) {
      const seqEl = elNode.closest?.(".sv-line")?.querySelector(".sv-seq") as HTMLElement | null;
      return seqEl ? { pos: +seqEl.dataset.start! + (isEnd ? seqEl.textContent!.length : 0), trans: null } : null;
    }
    const r = document.createRange();
    r.setStart(rowEl, 0);
    r.setEnd(node, offset);
    const pos = +rowEl.dataset.start! + r.toString().length;
    let trans: string | null = null;
    if (rowEl.classList.contains("sv-trans")) {
      // the CDS whose codon holds this point (the base before an end point)
      const p = isEnd ? pos - 1 : pos;
      trans = cds.find((x) => rowEl.dataset.keys!.split(" ").includes(x.key) && x.codon[p] !== undefined)?.key ?? null;
    }
    return { pos, trans };
  };
  // the base under the last mouseup on a strand row (the caret of a click sits before or after the letter, so the mouse x is used instead)
  let lastMouse: { x: number; target: EventTarget | null } | null = null;
  const baseUnderMouse = (): number | null => {
    const row = (lastMouse?.target as HTMLElement | null)?.closest?.(".sv-seq, .sv-comp") as HTMLElement | null;
    if (!row || !lastMouse) return null;
    const seqEl = row.classList.contains("sv-seq") ? row : (row.parentNode as HTMLElement).querySelector<HTMLElement>(".sv-seq")!;
    const box = seqEl.getBoundingClientRect();
    const n = seqEl.textContent!.length;
    const i = Math.floor((lastMouse.x - box.left) / (box.width / n));
    return i < 0 || i >= n ? null : +seqEl.dataset.start! + i;
  };
  const clearRange = () => {
    setRange(null);
    setProtein(null);
  };
  const onSelectionEnd = () => {
    const selection = window.getSelection();
    if (!selection || !selection.rangeCount || !sv) return;
    const r = selection.getRangeAt(0);
    if (!sv.contains(r.startContainer) && !sv.contains(r.endContainer)) return;
    const a = selectionPoint(r.startContainer, r.startOffset, false);
    const b = selectionPoint(r.endContainer, r.endOffset, true);
    if (!a || !b) return;
    clearRange();
    if (b.pos > a.pos) setCursor(null);
    if (b.pos <= a.pos) {
      // a click on a base: highlight it
      const clicked = baseUnderMouse();
      if (clicked !== null) setCursor(clicked);
      return;
    }
    if (a.trans && a.trans === b.trans) {
      // over one translation: whole codons of that protein
      const c = cds.find((x) => x.key === a.trans)!;
      const ks: number[] = [];
      for (let p = a.pos; p < b.pos; p++) if (c.codon[p] !== undefined) ks.push(c.codon[p]!);
      if (ks.length) {
        const from = Math.min(...ks);
        const to = Math.max(...ks);
        const lo = c.strand === -1 ? c.firsts[to]! : c.firsts[from]!;
        const hi = (c.strand === -1 ? c.firsts[from]! : c.firsts[to]!) + 3;
        setProtein({ key: c.key, from, to, c });
        setRange([lo, hi]);
      }
    } else {
      setRange([a.pos, b.pos]);
    }
  };
  const onMouseUp = (e: MouseEvent) => {
    const target = e.target as HTMLElement;
    if (!target.closest(".sv")) return;
    lastMouse = { x: e.clientX, target: e.target };
    setTimeout(() => {
      const sel = window.getSelection();
      const isClick = !sel || !sel.rangeCount || sel.isCollapsed || target.closest(".sv-comp");
      if (!isClick) {
        onSelectionEnd();
        return;
      }
      const clicked = baseUnderMouse(); // a click on a base of either strand: highlight it
      if (clicked === null) return;
      clearRange();
      setCursor(clicked);
    }, 0);
  };

  const d = () => viewer.detail();
  return (
    <div class="rp-cell rp-seq">
      <div class="rp-cell-head">
        <h2 class="sv-title">Sequence ({bp.toLocaleString("en-US")} bp){d() ? ` · ${d()!.name} ${d()!.location}` : ""}</h2>
        <span class="sv-tools">
          <input
            type="search"
            class={bad() ? "sv-find sv-find-bad" : "sv-find"}
            name="sv-find"
            placeholder="find bases or go to position"
            autocomplete="off"
            spellcheck={false}
            title="bases (IUPAC letters such as N, R, Y allowed) are looked for on both strands; a number jumps to that position. Enter: next hit, Shift+Enter: previous"
            value={findText()}
            onInput={(e) => onFindInput(e.currentTarget.value)}
            onKeyDown={onFindKey}
          />
          <button type="button" class="secondary sv-step" title="previous hit (Shift+Enter)" onClick={() => showHit(hitIndex() - 1)}>‹</button>
          <button type="button" class="secondary sv-step" title="next hit (Enter)" onClick={() => showHit(hitIndex() + 1)}>›</button>
          <span class="sv-count muted-xs">{message()}</span>
        </span>
        <span class="sv-tools nowrap">
          <label class="check-row fs-85"><input type="checkbox" class="sv-opt" checked={opts().comp} onChange={(e) => setOpt("comp", e.currentTarget.checked)} /> bottom strand</label>
          <label class="check-row fs-85"><input type="checkbox" class="sv-opt" checked={opts().trans} onChange={(e) => setOpt("trans", e.currentTarget.checked)} /> translations</label>
        </span>
        <Show when={d()}><button type="button" class="secondary sv-full" title="clear the selection (Esc)" onClick={() => viewer.select(null)}>clear selection</button></Show>
      </div>
      <div class="rp-cell-body sv-body" ref={body} onMouseUp={onMouseUp}>
        <div class="sv" ref={sv}>
          <For each={starts()}>{(o) => <Line o={o} n={Math.min(perLine(), bp - o)} />}</For>
        </div>
      </div>
      <div class="sv-foot"><Foot /></div>
    </div>
  );

  // one line of the viewer
  function Line(p: { o: number; n: number }) {
    const text = () => sequence.slice(p.o, p.o + p.n);
    const rulerMarks = () => {
      const marks: number[] = [];
      for (let t = Math.ceil((p.o + 1) / 10) * 10; t <= p.o + p.n; t += 10) marks.push(t);
      return marks;
    };
    // the translations: CDSs share a row unless they share bases in this line
    const transRows = () => {
      if (!opts().trans) return [];
      const present: { c: Cds; lo: number; hi: number }[] = [];
      for (const c of cds) {
        let lo: number | null = null;
        let hi = 0;
        for (let i = 0; i < p.n; i++) {
          if (c.codon[p.o + i] !== undefined) {
            if (lo === null) lo = i;
            hi = i;
          }
        }
        if (lo !== null) present.push({ c, lo, hi });
      }
      present.sort((x, y) => x.lo - y.lo);
      const rows: { end: number; members: Cds[] }[] = [];
      for (const q of present) {
        let r = rows.find((row) => row.end < q.lo);
        if (!r) {
          r = { end: -1, members: [] };
          rows.push(r);
        }
        r.members.push(q.c);
        r.end = q.hi;
      }
      return rows;
    };
    // the bars of this line, packed into as few rows as fit
    const bars = () => {
      const rowsEnd: number[] = [];
      const out: { piece: (typeof all)[number]; s: number; e: number; row: number; fwd: boolean; rev: boolean }[] = [];
      for (const piece of all) {
        const s = Math.max(piece.s, p.o) - p.o;
        const e = Math.min(piece.e, p.o + p.n) - p.o;
        if (e <= s) continue;
        let r = 0;
        while (r < rowsEnd.length && rowsEnd[r]! > s) r++;
        rowsEnd[r] = e;
        out.push({ piece, s, e, row: r, fwd: piece.fwd && piece.e <= p.o + p.n, rev: piece.rev && piece.s >= p.o });
      }
      return { out, height: rowsEnd.length * SV_SIZES.row };
    };
    return (
      <div class="sv-line">
        <div class="sv-pos">{p.o + 1}</div>
        <div class="sv-main">
          <div class="sv-ruler"><For each={rulerMarks()}>{(t) => <span style={{ left: `${(t - p.o) * cw()}px` }}>{t}</span>}</For></div>
          <div class="sv-seq" data-start={p.o}>
            <For each={runs(text(), (i) => baseClass(p.o + i))}>{(r) => (r.cls ? <span class={r.cls}>{r.text}</span> : <>{r.text}</>)}</For>
          </div>
          <Show when={opts().comp}>
            <div class="sv-comp" data-start={p.o}>
              <For each={runs([...text()].map(comp1).join(""), (i) => (cursor() === p.o + i ? "sv-comp-mark sv-cursor-comp" : baseClass(p.o + i) ? "sv-comp-mark" : ""))}>
                {(r) => (r.cls ? <span class={r.cls}>{r.text}</span> : <>{r.text}</>)}
              </For>
            </div>
          </Show>
          <For each={transRows()}>{(row) => <TranslationRow members={row.members} o={p.o} n={p.n} />}</For>
          <div class="sv-tracks" style={{ height: `${bars().height}px` }}>
            <For each={bars().out}>
              {(b) => {
                const width = (b.e - b.s) * cw();
                const kind = b.piece.d.kind;
                const height = kind === "primer" ? SV_SIZES.primer : SV_SIZES.bar;
                return (
                  <div
                    class={["sv-bar", kind, { selected: viewer.selected() === b.piece.key }]}
                    data-target={b.piece.key}
                    title={`${b.piece.d.name} (${b.piece.d.location})`}
                    style={{ left: `${b.s}ch`, width: `${b.e - b.s}ch`, top: `${b.row * SV_SIZES.row}px` }}
                  >
                    <svg class="sv-shape" viewBox={`0 0 ${width.toFixed(2)} ${height}`} preserveAspectRatio="none">
                      <path d={barPath(width, height, b.fwd, b.rev)} fill={b.piece.d.color} />
                    </svg>
                    <Show when={width > b.piece.d.name.length * SV_SIZES.labelChar + 16 && kind === "feature"}>
                      <span style={{ color: textColor(b.piece.d.color) }}>{b.piece.d.name}</span>
                    </Show>
                  </div>
                );
              }}
            </For>
          </div>
        </div>
      </div>
    );
  }

  // the codons of the given CDSs as shaded spans (each carries its CDS as data-target, so a click selects that CDS), the amino acid on the middle base
  function TranslationRow(p: { members: Cds[]; o: number; n: number }) {
    const parts = () => {
      const owner = (i: number) => p.members.find((c) => c.codon[p.o + i] !== undefined) ?? null;
      const out: ({ gap: number } | { c: Cds; k: number; text: string })[] = [];
      let at = 0;
      while (at < p.n) {
        const c = owner(at);
        if (!c) {
          let end = at + 1;
          while (end < p.n && !owner(end)) end++;
          out.push({ gap: end - at });
          at = end;
          continue;
        }
        const k = c.codon[p.o + at]!;
        let stop = at + 1;
        while (stop < p.n && owner(stop) === c && c.codon[p.o + stop] === k) stop++;
        let t = "";
        for (let i = at; i < stop; i++) t += c.at[p.o + i] ?? " ";
        out.push({ c, k, text: t });
        at = stop;
      }
      return out;
    };
    return (
      <div class="sv-trans" data-start={p.o} data-keys={p.members.map((c) => c.key).join(" ")}>
        <For each={parts()}>
          {(part) =>
            "gap" in part ? (
              <>{" ".repeat(part.gap)}</>
            ) : (
              <span
                class={["sv-codon", { odd: part.k % 2 === 1, "sv-sel": protein()?.key === part.c.key && part.k >= protein()!.from && part.k <= protein()!.to }]}
                data-target={part.c.key}
                title={`${part.c.d.name} ${part.k + 1} ${part.c.protein[part.k] ?? ""}`}
                style={{ "--codon": part.c.d.color }}
              >
                {part.text}
              </span>
            )
          }
        </For>
      </div>
    );
  }

  // what is selected: a clicked base, the selected feature, or the range dragged over
  function Foot() {
    const clear = (title: string, action: () => void) => <button type="button" class="secondary pm-copy" title={title} onClick={action}>×</button>;
    const gc = (s: string) => (s.match(/[GCgc]/g) ?? []).length;
    const kind = () => (range() ? "range" : cursor() !== null ? "base" : d() ? "feature" : "none");
    return (
      <>
        <Show when={kind() === "none"}><span class="muted-xs">Drag over bases or amino acids to select a range; click a base for its position.</span></Show>
        <Show when={kind() === "base"}>
          {(() => {
            const cur = () => cursor() ?? 0;
            const base = () => sequence[cur()] ?? "";
            const here = () => {
              const found: string[] = [];
              for (const [key, f] of Object.entries(features)) {
                const inside = (f.segs ?? []).some((sg) => [0, bp].some((sh) => cur() + sh >= sg[0] && cur() + sh < sg[1]));
                if (!inside) continue;
                const c = cds.find((x) => x.key === key);
                const k = c?.codon[cur()];
                found.push(f.name + (k !== undefined ? ` (codon ${k + 1}, ${c!.protein[k]})` : ""));
              }
              return found;
            };
            return (
              <>
                <strong>Base {(cur() + 1).toLocaleString("en-US")}</strong>
                <span> · {base()} / {comp1(base())} (top / bottom){here().length ? ` · in ${here().join(", ")}` : ""}</span>
                {clear("clear the base", () => { window.getSelection()?.removeAllRanges(); setCursor(null); })}
              </>
            );
          })()}
        </Show>
        <Show when={kind() === "feature" && d()}>
          {(f) => {
            const fs = () => f().sequence || "";
            const strand = () => (f().kind === "primer" ? "" : f().strand && f().strand.charAt(0) !== "n" ? ` (${f().strand.charAt(0)})` : "");
            return (
              <>
                <strong>{f().name} {f().location}{strand()}</strong>
                <span>
                  {" "}· {f().length.toLocaleString("en-US")}{f().kind === "primer" ? " nt" : " bp"}
                  {fs().length ? ` · GC ${Math.round((100 * gc(fs())) / fs().length)} %` : ""}
                  {f().translation ? ` · ${f().translation!.replace(/\*$/, "").length} aa` : ""}
                </span>
                <CopyButton label={f().kind === "primer" ? "copy primer" : strand() ? "copy (5′→3′ on its strand)" : "copy"} text={fs()} />
                <CopyButton label="copy reverse complement" text={revcomp(fs())} />
                <Show when={f().translation}><CopyButton label="copy protein" text={f().translation!.replace(/\*$/, "")} /></Show>
                {clear("clear the selection (Esc)", () => viewer.select(null))}
              </>
            );
          }}
        </Show>
        <Show when={kind() === "range" && range()}>
          {(r) => {
            const s = () => stretch(sequence, bp, r()[0], r()[1]);
            const where = () => `${((r()[0] % bp) + 1).toLocaleString("en-US")}–${(((r()[1] - 1) % bp) + 1).toLocaleString("en-US")}`;
            return (
              <Show
                when={protein()}
                fallback={
                  <>
                    <strong>{where()}</strong>
                    <span> · {s().length.toLocaleString("en-US")} bp · GC {Math.round((100 * gc(s())) / s().length)} %</span>
                    <CopyButton label="copy" text={s()} />
                    <CopyButton label="copy reverse complement" text={revcomp(s())} />
                    {clear("clear the range", () => { clearRange(); window.getSelection()?.removeAllRanges(); })}
                  </>
                }
              >
                {(prot) => {
                  const aa = () => prot().c.protein.slice(prot().from, prot().to + 1);
                  const coding = () => (prot().c.strand === -1 ? revcomp(s()) : s());
                  return (
                    <>
                      <strong>{prot().c.d.name} {prot().from + 1}–{prot().to + 1}</strong>
                      <span> · {aa().length} aa · bases {where()} ({prot().c.strand === -1 ? "−" : "+"})</span>
                      <span class="mono-plain sv-foot-seq">{aa().length > 40 ? `${aa().slice(0, 18)}…${aa().slice(-18)}` : aa()}</span>
                      <CopyButton label="copy protein" text={aa()} />
                      <CopyButton label="copy coding DNA" text={coding()} />
                      {clear("clear the range", () => { clearRange(); window.getSelection()?.removeAllRanges(); })}
                    </>
                  );
                }}
              </Show>
            );
          }}
        </Show>
      </>
    );
  }
}
