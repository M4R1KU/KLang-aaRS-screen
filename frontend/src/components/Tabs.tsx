import { createEffect, createSignal, For, onSettled, Show } from "solid-js";

/** The chosen tab of a page with tabs: the one named in the address (#name) if there is one, else `first`; choosing another one changes the address without a new history entry. */
export function createTabs<T extends string>(tabs: readonly T[], first: T) {
  const [tab, setTabState] = createSignal<string>((tabs as readonly string[]).includes(location.hash.slice(1)) ? location.hash.slice(1) : first);
  const setTab = (next: T) => {
    setTabState(next as string);
    history.replaceState(null, "", `#${next}`);
  };
  return [tab as unknown as () => T, setTab] as const;
}

/** The tab bar of a detail page: a button per tab (with the number of its entries where `count` gives one) and a line under the chosen tab that slides to the next one. */
export function TabBar<T extends string>(props: { tabs: readonly T[]; labels: Record<T, string>; tab: T; onSelect: (tab: T) => void; count?: (tab: T) => number | null; label: string }) {
  // the line is one element that is measured, so it also follows the tabs when the window or the counts change
  const tabEls: Partial<Record<T, HTMLElement>> = {};
  const [line, setLine] = createSignal<{ left: number; top: number; width: number } | null>(null);
  const [slides, setSlides] = createSignal(false); // not for the first placement: the line starts under its tab
  const measure = () => {
    const el = tabEls[props.tab];
    if (el) setLine({ left: el.offsetLeft, top: el.offsetTop + el.offsetHeight - 2, width: el.offsetWidth });
  };
  let nav!: HTMLElement;
  onSettled(() => {
    measure();
    requestAnimationFrame(() => setSlides(true));
    const observer = new ResizeObserver(measure);
    observer.observe(nav);
    return () => observer.disconnect();
  });
  createEffect(
    () => props.tab,
    () => {
      measure();
    },
  );
  const count = (t: T) => (props.count ? props.count(t) : null);

  return (
    <nav class="tabs" aria-label={props.label} ref={nav}>
      <For each={props.tabs}>
        {(t) => (
          <button type="button" ref={(el) => (tabEls[t] = el)} class={props.tab === t ? "tab active" : "tab"} aria-current={props.tab === t ? "page" : undefined} onClick={() => props.onSelect(t)}>
            {props.labels[t]}<Show when={count(t) !== null}> <span class="tab-count">{count(t)}</span></Show>
          </button>
        )}
      </For>
      <Show when={line()}>
        {(l) => <span class={slides() ? "tab-line slides" : "tab-line"} style={{ left: `${l().left}px`, top: `${l().top}px`, width: `${l().width}px` }} aria-hidden="true" />}
      </Show>
    </nav>
  );
}
