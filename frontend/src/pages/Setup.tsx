import { Show } from "solid-js";
import type { SetupStatus } from "../lib/types";
import { SettingsForm } from "../components/SettingsForm";

/** The first-run setup: name, initials and the data folder are needed before anything else. The folder is chosen in a folder browser, never prefilled.
 *  Saved to the settings file; the page is reloaded so every request uses the new folder. */
export default function Setup(props: { status: SetupStatus }) {
  return (
    <>
      <header class="topbar">
        <span class="brand">KLang aaRS Screen</span>
      </header>
      <main>
        <div class="setup-page">
          <h1>Welcome</h1>
          <p class="subtitle">
            Before you start, the app needs to know who you are and where the shared data lives. This is asked once and saved in <span class="mono">{props.status.config_path}</span>.
            You can change it later under Settings.
          </p>
          <Show when={props.status.problem}>
            <div class="error-banner">{props.status.problem}</div>
          </Show>
          <SettingsForm status={props.status} initialFolder="" submitLabel="Save and continue" onSaved={() => window.location.reload()} />
        </div>
      </main>
    </>
  );
}
