import { Show } from "solid-js";
import type { Reference } from "../lib/types";

/** A citation, linked when it has a URL / DOI. */
export function ReferenceLink(props: { reference: Pick<Reference, "citation_text" | "url_or_doi"> }) {
  return (
    <Show when={props.reference.url_or_doi} fallback={props.reference.citation_text}>
      <a href={props.reference.url_or_doi!} target="_blank">{props.reference.citation_text}</a>
    </Show>
  );
}

/** Whether the assigned-construct wells of a run are in the analysis set: all / partial / none. */
export function AnalysisState(props: { state: "all" | "partial" | "none" | null | undefined }) {
  return (
    <Show
      when={props.state === "all"}
      fallback={
        <Show
          when={props.state === "partial"}
          fallback={<span class="muted" title="No assigned-construct well is in the analysis set">—</span>}
        >
          <span class="badge-role" title="Only some assigned-construct wells are in the analysis set">partial</span>
        </Show>
      }
    >
      <span title="All assigned-construct wells are in the analysis set">✓</span>
    </Show>
  );
}

/** A list of links separated by commas. */
export function Commas<T>(props: { items: T[]; children: (item: T) => any }) {
  return <>{props.items.map((item, i) => <>{i > 0 ? ", " : ""}{props.children(item)}</>)}</>;
}
