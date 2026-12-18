import { Errored, Loading, type Element } from "solid-js";

/** The boundaries every page sits in: a first-load message and an error banner with a retry. */
export function Page(props: { children?: Element }) {
  return (
    <Errored
      fallback={(error, reset) => (
        <div class="error-banner">
          <p>{String((error() as Error)?.message ?? error())}</p>
          <button type="button" onClick={reset}>Retry</button>
        </div>
      )}
    >
      <Loading fallback={<p class="loading-note">Loading…</p>}>{props.children}</Loading>
    </Errored>
  );
}
