import { createSignal } from "solid-js";
import type { Detail } from "./seq";

export type MapShape = { target: string; kind: string; paths: string[]; gap_paths: string[]; color: string; title: string };

/** The parts of a map that depend on whether the primers and the labels are shown (the server makes one for each of the four ways, keyed "<primers 1/0><labels 1/0>"):
 *  the labels that are drawn and the visible part of the drawing, so the map is cropped to what is shown and the ring is drawn as large as that allows. */
export type CircularLabel = { text: string; full_text: string; target: string; kind: string; leader: string; x: number; y: number; text_anchor: "start" | "end" | "middle" };
export type LinearLabel = { text: string; full_text: string; target: string; kind: string; leader: string; x: number; y: number; placed_anchor: "start" | "end" | "middle" };
type Box = { vb_x: number; vb_y: number; vb_w: number; vb_h: number };

export const layoutKey = (primers: boolean, labels: boolean) => `${primers ? 1 : 0}${labels ? 1 : 0}`;

export type ViewerData = {
  bp: number;
  sequence: string;
  circular: {
    cx: number; cy: number; r_backbone: number; r_inner: number; bp: number;
    ticks: { pos: number; x1: number; y1: number; x2: number; y2: number; lx: number; ly: number }[];
    layouts: Record<string, Box & { labels: CircularLabel[] }>;
    shapes: MapShape[];
    arc_labels: { target: string; path_id: string; path: string; text: string; color: string }[];
    details: Record<string, Detail>;
  };
  linear: {
    x0: number; x1: number;
    ticks: { pos: number; x: number }[];
    layouts: Record<string, Box & { labels: LinearLabel[] }>;
    shapes: MapShape[];
    inline_labels: { target: string; x: number; y: number; text: string; color: string }[];
  };
};

/** One selection shared by the map, the feature list and the sequence viewer: clicking a feature in any of them selects it everywhere. */
export type Viewer = ReturnType<typeof createViewer>;

export function createViewer(data: ViewerData) {
  const [selected, setSelected] = createSignal<string | null>(null);
  const [hover, setHover] = createSignal<string | null>(null);
  const features = data.circular.details;
  /** `onSelect` listeners (the sequence viewer clears its range / base when the feature changes) */
  const listeners: ((key: string | null) => void)[] = [];

  const select = (key: string | null) => {
    const next = key && features[key] ? key : null;
    setSelected(next);
    listeners.forEach((listener) => listener(next));
  };
  const selectByName = (name: string) => {
    const want = name.trim().toLowerCase();
    select(Object.keys(features).find((k) => features[k]!.kind === "feature" && features[k]!.name.trim().toLowerCase() === want) ?? null);
  };
  return {
    data,
    features,
    selected,
    hover,
    setHover,
    select,
    selectByName,
    detail: () => (selected() ? features[selected()!] : undefined),
    onSelect: (listener: (key: string | null) => void) => void listeners.push(listener),
  };
}
