/** Number formats of the tables: a missing value is an em dash. */
export const fixed = (value: number | null | undefined, digits: number): string => (value === null || value === undefined ? "—" : value.toFixed(digits));

export const capitalize = (text: string): string => text.charAt(0).toUpperCase() + text.slice(1);

export const unscore = (text: string | null | undefined): string => (text ?? "—").replaceAll("_", " ");

/** A no-ncAA run as the text of a select option: date, medium, incubation time, file and id. */
export const controlLabel = (r: { id: number; run_date: string; media: string; incubation_time: string; source_filename: string | null }): string =>
  `${r.run_date} · ${r.media} · ${r.incubation_time} · ${r.source_filename ?? "no file name"} (run ${r.id})`;
