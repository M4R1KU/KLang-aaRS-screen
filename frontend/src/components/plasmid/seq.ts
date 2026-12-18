/** The sequence logic of the plasmid viewer: strands, pieces of features, translations, masks and the motif search. No DOM here. */

export type Segment = [start: number, end: number, strand: number];

export type Detail = {
  name: string;
  type: string | null;
  kind: "feature" | "primer";
  color: string;
  segs: Segment[];
  location: string;
  length: number;
  strand: string;
  description: string | null;
  qualifiers: [string, string][];
  sequence: string;
  translation: string | null;
  is_trna?: boolean;
  span: string;
  wraps: boolean;
};

export type Piece = { key: string; d: Detail; s: number; e: number; fwd: boolean; rev: boolean };

export type Cds = {
  key: string;
  d: Detail;
  /** the amino acid on the middle base of each codon, by 0-based position */
  at: Record<number, string>;
  /** the number of the codon a base belongs to, by 0-based position */
  codon: Record<number, number>;
  firsts: number[];
  strand: number;
  protein: string;
};

export type Hit = [start: number, end: number, strand: number];

const COMP: Record<string, string> = { A: "T", C: "G", G: "C", T: "A", U: "A", N: "N", a: "t", c: "g", g: "c", t: "a", u: "a", n: "n" };
const IUPAC: Record<string, string> = {
  A: "A", C: "C", G: "G", T: "T", U: "T", R: "[AG]", Y: "[CT]", K: "[GT]", M: "[AC]", S: "[CG]", W: "[AT]", B: "[CGT]", D: "[AGT]", H: "[ACT]", V: "[ACG]", N: "[ACGT]",
};
const IUPAC_COMP: Record<string, string> = { A: "T", C: "G", G: "C", T: "A", U: "A", R: "Y", Y: "R", K: "M", M: "K", S: "S", W: "W", B: "V", V: "B", D: "H", H: "D", N: "N" };

export const complement = (s: string) => s.replace(/./g, (c) => COMP[c] ?? c);
export const revcomp = (s: string) => [...complement(s)].reverse().join("");
export const comp1 = (c: string) => COMP[c] ?? c;

/** The sequence of [a, b) (0-based; b may pass the origin). */
export function stretch(seq: string, bp: number, a: number, b: number): string {
  const n = b - a;
  a = ((a % bp) + bp) % bp;
  return a + n <= bp ? seq.slice(a, a + n) : seq.slice(a) + seq.slice(0, a + n - bp);
}

/** Every feature / primer piece, [s, e) within 0..bp, with its arrow ends. */
export function pieces(features: Record<string, Detail>, bp: number): Piece[] {
  const out: Piece[] = [];
  for (const [key, d] of Object.entries(features)) {
    for (const seg of d.segs ?? []) {
      for (const shift of [-bp, 0, bp]) {
        const a = seg[0] + shift, b = seg[1] + shift;
        const s = Math.max(a, 0), e = Math.min(b, bp);
        if (e <= s) continue;
        out.push({ key, d, s, e, fwd: seg[2] === 1 && e === b, rev: seg[2] === -1 && s === a }); // the arrowhead only where the piece really ends
      }
    }
  }
  return out.sort((x, y) => x.s - y.s || y.e - y.s - (x.e - x.s));
}

/** The amino acids of every CDS that has a translation (a single segment), by base position. */
export function translations(features: Record<string, Detail>, bp: number): Cds[] {
  const out: Cds[] = [];
  for (const [key, d] of Object.entries(features)) {
    if (d.kind !== "feature" || !d.translation || !d.segs || d.segs.length !== 1) continue;
    const [a, b, strand] = d.segs[0]!;
    const cs = parseInt(d.qualifiers.reduce((v, q) => (q[0] === "codon_start" ? q[1] : v), "1"), 10) || 1;
    let aas = d.translation.replace(/\*$/, "");
    if (b - a - (cs - 1) >= 3 * (aas.length + 1)) aas += "*"; // the stop codon, when it is part of the feature
    const at: Record<number, string> = {}, codon: Record<number, number> = {}, firsts: number[] = [];
    for (let i = 0; i < aas.length; i++) {
      const first = strand === -1 ? b - (cs - 1) - 3 * i - 3 : a + (cs - 1) + 3 * i;
      if (first < a || first + 3 > b) break;
      at[(first + 1) % bp] = aas[i]!;
      for (let k = 0; k < 3; k++) codon[(first + k) % bp] = i;
      firsts.push(first);
    }
    out.push({ key, d, at, codon, firsts, strand, protein: aas.slice(0, firsts.length) });
  }
  return out;
}

/** A mask over the plasmid: `value` on every base of the intervals (the larger value wins where they overlap). */
export function mask(intervals: [number, number][], value: number, bp: number, into?: Uint8Array): Uint8Array {
  const m = into ?? new Uint8Array(bp);
  for (const [a, b] of intervals) {
    for (let p = a; p < b; p++) {
      const i = ((p % bp) + bp) % bp;
      m[i] = Math.max(m[i]!, value);
    }
  }
  return m;
}

/** A line of text as runs of equal classes: `classes(i)` gives the class of position i ("" = plain). */
export function runs(text: string, classes: (i: number) => string): { cls: string; text: string }[] {
  const out: { cls: string; text: string }[] = [];
  let at = 0;
  while (at < text.length) {
    const cls = classes(at);
    let end = at + 1;
    while (end < text.length && classes(end) === cls) end++;
    out.push({ cls, text: text.slice(at, end) });
    at = end;
  }
  return out;
}

/** Black or white text for a background colour. */
export function textColor(hex: string): string {
  const m = /^#?([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(hex || "");
  if (!m) return "#1a1d21";
  const y = 0.299 * parseInt(m[1]!, 16) + 0.587 * parseInt(m[2]!, 16) + 0.114 * parseInt(m[3]!, 16);
  return y > 140 ? "#1a1d21" : "#ffffff";
}

/** The outline of a feature bar of the sequence viewer (an arrow where the feature ends). */
export function barPath(w: number, h: number, fwd: boolean, rev: boolean): string {
  const i = 1, l = i, r = w - i, t = i, b = h - i, mid = h / 2;
  const head = Math.max(0, Math.min(5, (r - l) * 0.6));
  let d = rev ? `M ${l} ${mid} L ${l + head} ${t}` : `M ${l} ${t}`;
  d += fwd ? ` L ${r - head} ${t} L ${r} ${mid} L ${r - head} ${b}` : ` L ${r} ${t} L ${r} ${b}`;
  d += rev ? ` L ${l + head} ${b} Z` : ` L ${l} ${b} Z`;
  return d;
}

export type FindResult = { hits: Hit[]; message: string; bad: boolean };

/** Look for a motif on both strands (IUPAC letters, at least 3) or a position (a number). */
export function find(sequence: string, bp: number, raw: string): FindResult {
  const q = raw.replace(/[\s,]/g, "");
  if (!q) return { hits: [], message: "", bad: false };
  if (/^\d+$/.test(q)) {
    const pos = parseInt(q, 10);
    if (pos < 1 || pos > bp) return { hits: [], message: `1–${bp.toLocaleString()}`, bad: true };
    return { hits: [[pos - 1, pos, 0]], message: "", bad: false };
  }
  if (!/^[ACGTURYKMSWBDHVN]+$/i.test(q)) return { hits: [], message: "bases (IUPAC) or a position", bad: true };
  if (q.length < 3) return { hits: [], message: "≥ 3 bases", bad: false };
  const motif = q.toUpperCase(), seq = sequence.toUpperCase();
  const circular = seq + seq.slice(0, motif.length - 1);
  const rc = [...motif].reverse().map((c) => IUPAC_COMP[c]).join("");
  const hits: Hit[] = [];
  [[motif, 1], [rc, -1]].forEach(([pattern, strand], idx) => {
    if (idx === 1 && rc === motif) return; // a palindrome: its hits are the same on both strands
    const re = new RegExp("(?=(" + [...(pattern as string)].map((c) => IUPAC[c]).join("") + "))", "g");
    let m: RegExpExecArray | null;
    while ((m = re.exec(circular)) && hits.length < 2000) {
      if (m.index < bp) hits.push([m.index, m.index + motif.length, strand as number]);
      re.lastIndex = m.index + 1;
    }
  });
  hits.sort((x, y) => x[0] - y[0]);
  return { hits, message: hits.length ? "" : "no hit", bad: false };
}
