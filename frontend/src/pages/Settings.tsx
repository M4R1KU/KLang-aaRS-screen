import { createMemo, createSignal, For, Show } from "solid-js";
import { getJson, postForm, postJson } from "../lib/api";
import type { AppSetting, AppSettingsListing, SetupStatus } from "../lib/types";
import { Page } from "../components/Page";
import { flatten, GroupPane, sameValue, slug } from "../components/AppSettings";
import { IdentityFields } from "../components/SettingsForm";

/** The settings, laid out like the admin page: the blocks on the left, the settings of the chosen block on the right, one Save button for all of them. The first block is
 *  config.json's name, initials, data folder and user folder (a new data folder takes effect at once: the page reloads so everything is read from it); the others are the settings of the
 *  app (core.appsettings), in groups by theme: the shared ones are saved in the database, the ones of the interface in config.json. */
export default function Settings() {
  const status = createMemo(() => getJson<SetupStatus>("/api/ui/setup"));
  const app = createMemo(() => getJson<AppSettingsListing>("/api/ui/settings"));
  return (
    <Page>
      <h1>Settings</h1>
      <p class="subtitle">
        Your own settings are saved in <span class="mono">{status().config_path}</span>. Settings marked <span class="pill setting-badge shared">shared</span> are saved in the database
        and are the same for everybody who uses it (scripts read them too); those marked <span class="pill setting-badge local">this computer</span> are saved in that file. <span class="muted">KLang aaRS Screen {status().version}.</span>
      </p>
      <SettingsPanel status={status()} listing={app()} />
    </Page>
  );
}

const YOU = "you";

function SettingsPanel(props: { status: SetupStatus; listing: AppSettingsListing }) {
  // everything starts from what the server says and is replaced by its answer after saving (seeded from the props: a function, not the value)
  const [status, setStatus] = createSignal(() => props.status);
  const [listing, setListing] = createSignal(() => props.listing);
  const [values, setValues] = createSignal(() => flatten(props.listing));
  const [name, setName] = createSignal(() => props.status.name);
  const [initials, setInitials] = createSignal(() => props.status.initials);
  const [dataDir, setDataDir] = createSignal(() => props.status.data_dir);
  const [userDir, setUserDir] = createSignal(() => props.status.user_dir);
  const [pane, setPane] = createSignal(location.hash.slice(1));
  const [busy, setBusy] = createSignal(false);
  const [error, setError] = createSignal<string | null>(null);
  const [saved, setSaved] = createSignal(false);

  const groups = () => listing().groups;
  const all = () => groups().flatMap((group) => group.settings);
  const current = () => (pane() === YOU || groups().some((g) => slug(g.name) === pane()) ? pane() : YOU);
  const choose = (id: string, event: Event) => {
    event.preventDefault();
    setPane(id);
    history.replaceState(null, "", `#${id}`);
  };

  const changed = (setting: AppSetting) => !sameValue(setting, values()[setting.key] ?? "", setting.value);
  const changedIn = (group: { settings: AppSetting[] }) => group.settings.filter(changed).length;
  const folderChanged = () => dataDir() !== status().data_dir;
  const youChanged = () => (name() !== status().name ? 1 : 0) + (initials() !== status().initials ? 1 : 0) + (folderChanged() ? 1 : 0) + (userDir() !== status().user_dir ? 1 : 0);
  const total = () => youChanged() + all().filter(changed).length;
  const edit = (key: string, value: string) => {
    setValues({ ...values(), [key]: value });
    setSaved(false);
  };

  const save = async () => {
    setError(null);
    setSaved(false);
    const appChanged = all().some(changed);
    if (youChanged() > 0) {
      if (!name().trim() || !initials().trim()) return setError("Name and initials: enter both.");
      if (!dataDir()) return setError("Data folder: choose the folder that holds the database.");
      if (folderChanged() && appChanged) return setError("The data folder is changed: save that on its own first (the application settings are saved in the database of the data folder), then change the application settings.");
    }
    setBusy(true);
    try {
      if (youChanged() > 0) {
        const folder = folderChanged();
        const answer = await postForm<SetupStatus>("/api/ui/setup", { name: name(), initials: initials(), data_dir: dataDir(), user_dir: userDir() });
        if (folder) {
          window.location.reload(); // another data folder: read everything from it
          return;
        }
        setStatus(answer);
        setName(answer.name);
        setInitials(answer.initials);
        setUserDir(answer.user_dir);
      }
      if (appChanged) {
        // only what was changed is sent: a value that is now the default puts the setting back to its default (its row in the database / entry in config.json is removed),
        // any other is saved
        const changes: Record<string, string | Record<string, string> | null> = {};
        for (const setting of all()) {
          if (!changed(setting)) continue;
          const entered = values()[setting.key] ?? "";
          changes[setting.key] = sameValue(setting, entered, setting.default) ? null : setting.kind === "colormap" ? JSON.parse(entered) : entered;
        }
        const answer = await postJson<AppSettingsListing>("/api/ui/settings", { changes });
        setListing(answer);
        setValues(flatten(answer));
      }
      setSaved(true);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div id="settings-panel">
      <div class="admin-layout">
        <nav class="admin-list" aria-label="Settings">
          <div class="admin-group">You</div>
          <a href={`#${YOU}`} class={current() === YOU ? "admin-item active" : "admin-item"} onClick={(e) => choose(YOU, e)}>
            <span class="admin-item-title">Name and folders</span>
            <span class="admin-item-when">{youChanged() > 0 ? `${youChanged()} edited` : ""}</span>
          </a>
          <div class="admin-group">Application settings</div>
          <For each={groups()}>
            {(group) => (
              <a href={`#${slug(group.name)}`} class={current() === slug(group.name) ? "admin-item active" : "admin-item"} onClick={(e) => choose(slug(group.name), e)}>
                <span class="admin-item-title">{group.name}</span>
                <span class="admin-item-when">{changedIn(group) > 0 ? `${changedIn(group)} edited` : ""}</span>
              </a>
            )}
          </For>
        </nav>

        <div class="admin-detail">
          <Show when={current() === YOU}>
            <section class="card admin-pane">
              <div class="card-header">
                <h2>Name and folders</h2>
              </div>
              <p class="mt0">Who you are, and the shared folder that holds the database, the Boltz structures and the MSA cache. Your own files (job folders, model weights, backups) go in the user folder, next to the settings file unless you choose another.</p>
              <IdentityFields
                status={status()}
                name={name()}
                initials={initials()}
                dataDir={dataDir()}
                userDir={userDir()}
                onName={(value) => { setName(value); setSaved(false); }}
                onInitials={(value) => { setInitials(value); setSaved(false); }}
                onDataDir={(value) => { setDataDir(value); setSaved(false); setError(null); }}
                onUserDir={(value) => { setUserDir(value); setSaved(false); setError(null); }}
              />
            </section>
          </Show>
          <For each={groups()}>
            {(group) => (
              <Show when={current() === slug(group.name)}>
                <GroupPane group={group} values={values()} changed={changed} onValue={edit} />
              </Show>
            )}
          </For>

          <div class="settings-savebar">
            <button type="button" disabled={busy() || total() === 0} onClick={save}>{busy() ? "Saving…" : "Save"}</button>
            <span class="muted">{total() > 0 ? `${total()} unsaved ${total() === 1 ? "change" : "changes"}, in all blocks` : saved() ? "Saved." : "No changes."}</span>
          </div>
          <Show when={error()}>
            <div class="error-banner">{error()}</div>
          </Show>
        </div>
      </div>
    </div>
  );
}
