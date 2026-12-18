import { createSignal, Show } from "solid-js";
import { postForm } from "../lib/api";
import type { SetupStatus } from "../lib/types";
import { FolderPicker } from "./FolderPicker";

/** The settings of config.json as fields: name, initials, the data folder (chosen in a folder browser, not typed) and the optional user folder (job folders, models, backups;
 *  empty = next to config.json). The values are held by the caller (the first-run setup and the settings page), which saves them with `POST /api/ui/setup`. */
export function IdentityFields(props: {
  status: SetupStatus;
  name: string;
  initials: string;
  dataDir: string;
  userDir: string;
  onName: (value: string) => void;
  onInitials: (value: string) => void;
  onDataDir: (value: string) => void;
  onUserDir: (value: string) => void;
}) {
  const [browsing, setBrowsing] = createSignal<"data" | "user" | null>(null);
  return (
    <>
      <div class="field">
        <label for="setting-name">Name</label>
        <input type="text" id="setting-name" autocomplete="name" required value={props.name} onInput={(e) => props.onName(e.currentTarget.value)} />
      </div>
      <div class="field">
        <label for="setting-initials">Initials</label>
        <input type="text" id="setting-initials" maxlength="10" required value={props.initials} onInput={(e) => props.onInitials(e.currentTarget.value)} />
      </div>
      <div class="field">
        <label for="setting-data-dir">Data folder</label>
        <div class="folder-bar">
          <input type="text" id="setting-data-dir" class="mono" readonly placeholder="No folder chosen" value={props.dataDir} onClick={() => setBrowsing("data")} />
          <button type="button" class="secondary" onClick={() => setBrowsing(browsing() === "data" ? null : "data")}>{browsing() === "data" ? "Close" : "Browse…"}</button>
        </div>
        <span class="muted-xs">
          The folder that holds <span class="mono">klang_aaRS_screen.db</span>, the Boltz structures and the MSA cache; later a folder on the shared drive.
        </span>
        <Show when={props.status.data_dir_override}>
          <span class="muted-xs">
            <span class="mono">AARS_DATA_DIR</span> is set to <span class="mono">{props.status.data_dir_override}</span> and wins over this setting.
          </span>
        </Show>
      </div>
      <Show when={browsing() === "data"}>
        <FolderPicker
          start={props.dataDir}
          needsDatabase={props.status.needs_database}
          onPick={(path) => {
            props.onDataDir(path);
            setBrowsing(null);
          }}
          onCancel={() => setBrowsing(null)}
        />
      </Show>
      <div class="field">
        <label for="setting-user-dir">User folder</label>
        <div class="folder-bar">
          <input type="text" id="setting-user-dir" class="mono" readonly placeholder={`${props.status.default_user_dir} (next to config.json)`} value={props.userDir} onClick={() => setBrowsing("user")} />
          <button type="button" class="secondary" onClick={() => setBrowsing(browsing() === "user" ? null : "user")}>{browsing() === "user" ? "Close" : "Browse…"}</button>
          <Show when={props.userDir}>
            <button type="button" class="secondary" onClick={() => props.onUserDir("")}>Use the default</button>
          </Show>
        </div>
        <span class="muted-xs">
          Optional. Where your job folders for the cluster, downloaded model weights and database backups go. <span class="mono">config.json</span> itself always stays in{" "}
          <span class="mono">{props.status.default_user_dir}</span>.
        </span>
        <Show when={props.status.user_dir_override}>
          <span class="muted-xs">
            <span class="mono">AARS_USER_DIR</span> is set to <span class="mono">{props.status.user_dir_override}</span> and wins over this setting.
          </span>
        </Show>
      </div>
      <Show when={browsing() === "user"}>
        <FolderPicker
          start={props.userDir || props.status.default_user_dir}
          needsDatabase={false}
          onPick={(path) => {
            props.onUserDir(path);
            setBrowsing(null);
          }}
          onCancel={() => setBrowsing(null)}
        />
      </Show>
    </>
  );
}

/** The first-run setup form: the settings and a button. Saving goes to `POST /api/ui/setup`; `onSaved` gets the new status and whether the data folder was changed in the form. */
export function SettingsForm(props: { status: SetupStatus; initialFolder: string; submitLabel: string; onSaved: (saved: SetupStatus, folderChanged: boolean) => void }) {
  // (seeded from the props: a function, not the value, so a status that is still loading is not read here)
  const [name, setName] = createSignal(() => props.status.name);
  const [initials, setInitials] = createSignal(() => props.status.initials);
  const [dataDir, setDataDir] = createSignal(() => props.initialFolder);
  const [userDir, setUserDir] = createSignal(() => props.status.user_dir);
  const [busy, setBusy] = createSignal(false);
  const [error, setError] = createSignal<string | null>(null);

  const submit = async (event: SubmitEvent) => {
    event.preventDefault();
    if (!dataDir()) {
      setError("Data folder: choose the folder that holds the database.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const changed = dataDir() !== props.initialFolder;
      props.onSaved(await postForm<SetupStatus>("/api/ui/setup", { name: name(), initials: initials(), data_dir: dataDir(), user_dir: userDir() }), changed);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit}>
      <section class="card">
        <IdentityFields
          status={props.status}
          name={name()}
          initials={initials()}
          dataDir={dataDir()}
          userDir={userDir()}
          onName={(value) => setName(value)}
          onInitials={(value) => setInitials(value)}
          onDataDir={(value) => {
            setDataDir(value);
            setError(null);
          }}
          onUserDir={(value) => setUserDir(value)}
        />
      </section>
      <Show when={error()}>
        <div class="error-banner">{error()}</div>
      </Show>
      <button type="submit" disabled={busy() || !dataDir()}>{busy() ? "Saving…" : props.submitLabel}</button>
    </form>
  );
}
