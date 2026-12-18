import { render } from "@solidjs/web";
import { createMemo, Show, type Element } from "solid-js";
import { Router } from "./router";
import { Layout } from "./components/Layout";
import { Page } from "./components/Page";
import { getJson } from "./lib/api";
import type { SetupStatus } from "./lib/types";
import Setup from "./pages/Setup";
import "./styles/fonts/fonts.css";
import "./styles/style.css";
import "./app.css";

/** Until the settings are complete (name, initials, data folder) nothing but the setup page is shown; the server refuses every other data request too. */
function Gate(props: { children?: Element }) {
  const status = createMemo(() => getJson<SetupStatus>("/api/ui/setup"));
  return (
    <Page>
      <Show when={status().complete} fallback={<Setup status={status()} />}>
        {props.children}
      </Show>
    </Page>
  );
}

render(
  () => (
    <Gate>
      <Router>{(props) => <Layout>{props.children}</Layout>}</Router>
    </Gate>
  ),
  document.getElementById("app")!,
);
