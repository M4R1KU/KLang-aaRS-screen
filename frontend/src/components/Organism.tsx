import type { Organism as OrganismData } from "../lib/types";

/** An origin organism with its colour dot (the colour comes from the server, core/organisms.py). */
export function Organism(props: { organism: OrganismData | null | undefined; label?: string }) {
  return (
    <span class="organism">
      <span class="org-dot" style={{ "--organism-color": props.organism?.color ?? "#D9D5D2" }} />
      {props.label ?? props.organism?.name ?? "unknown"}
    </span>
  );
}
