import { createEffect, createMemo, createSignal, For, Show } from "solid-js";
import { getJson } from "../lib/api";
import type { FolderListing } from "../lib/types";
import { Page } from "./Page";

/** A browser for the folders of the computer the server runs on (the browser itself cannot tell a page where a folder is). Click a folder to open it, type a path
 *  into the bar (a network share too) and press Enter, and choose the folder that is open. `needsDatabase`: only a folder that holds klang_aaRS_screen.db can be chosen. */
export function FolderPicker(props: { start?: string; needsDatabase: boolean; onPick: (path: string) => void; onCancel: () => void }) {
  const [target, setTarget] = createSignal<{ path: string; computer: boolean }>(() => ({ path: props.start ?? "", computer: false })); // no start: the home folder
  const [draft, setDraft] = createSignal(() => props.start ?? "");
  const listing = createMemo(() => getJson<FolderListing>("/api/ui/setup/browse", { path: target().path, computer: target().computer ? "true" : undefined }));

  const open = (path: string) => {
    setTarget({ path, computer: false });
    setDraft(path);
  };
  const computer = () => {
    setTarget({ path: "", computer: true });
    setDraft("");
  };
  const up = (list: FolderListing) => (list.parent === "" ? computer() : list.parent ? open(list.parent) : undefined);

  return (
    <div class="folder-picker card">
      <div class="folder-bar">
        <input
          type="text"
          class="mono"
          placeholder="Type a folder, e.g. C:\data or \\server\share, and press Enter"
          value={draft()}
          onInput={(e) => setDraft(e.currentTarget.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              open(draft());
            }
          }}
        />
        <button type="button" class="secondary" onClick={computer}>Drives</button>
      </div>
      <Page>
        <FolderList list={listing()} needsDatabase={props.needsDatabase} onOpen={open} onUp={up} onPick={props.onPick} onShown={setDraft} />
      </Page>
      <div class="folder-actions">
        <button type="button" class="secondary" onClick={props.onCancel}>Cancel</button>
      </div>
    </div>
  );
}

function FolderList(props: {
  list: FolderListing;
  needsDatabase: boolean;
  onOpen: (path: string) => void;
  onUp: (list: FolderListing) => void;
  onPick: (path: string) => void;
  onShown: (path: string) => void;
}) {
  // the bar shows the folder that is open (a typed "~" or a relative path becomes the real one)
  // (the apply callback must return nothing or a cleanup function, and a setter returns the new value)
  createEffect(
    () => props.list.path,
    (path) => {
      props.onShown(path);
    },
  );
  const canPick = () => !props.list.is_computer && !props.list.error && (!props.needsDatabase || props.list.has_database);
  return (
    <>
      <Show when={props.list.path || props.list.is_computer}>
        <div class="folder-current">
          <Show when={props.list.parent !== null}>
            <button type="button" class="secondary" onClick={() => props.onUp(props.list)}>Up</button>
          </Show>
          <span class="mono">{props.list.is_computer ? "Drives" : props.list.path}</span>
        </div>
      </Show>
      <Show when={props.list.error}>
        <div class="error-banner">{props.list.error}</div>
      </Show>
      <ul class="folder-list">
        <For each={props.list.folders} fallback={<li class="muted-xs">{props.list.error ? "" : "No folders in here."}</li>}>
          {(folder) => (
            <li>
              <button type="button" class="btn-link" onClick={() => props.onOpen(folder.path)}>{folder.name}</button>
            </li>
          )}
        </For>
      </ul>
      <Show when={props.list.truncated}>
        <p class="muted-xs">Only the first folders are listed; type the path to go further.</p>
      </Show>
      <Show when={!props.list.is_computer && !props.list.error}>
        <div class="folder-choose">
          <button type="button" disabled={!canPick()} onClick={() => props.onPick(props.list.path)}>Choose this folder</button>
          <span class="muted-xs">
            {props.list.has_database ? "klang_aaRS_screen.db is in this folder." : props.needsDatabase ? "No klang_aaRS_screen.db in this folder: open the folder that holds it." : ""}
          </span>
        </div>
      </Show>
    </>
  );
}
