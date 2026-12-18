import { createEffect, createMemo, createSignal, Show } from "solid-js";
import { useParams } from "@solidjs/router";
import { href } from "../router";
import { getJson } from "../lib/api";
import type { AdminJobPage } from "../lib/types";
import { Page } from "../components/Page";

export default function AdminJob() {
  const params = useParams();
  const [tick, setTick] = createSignal(0);
  const data = createMemo(() => (tick(), getJson<AdminJobPage>(`/api/ui/admin/jobs/${params.id}`)));
  return (
    <Page>
      <Job page={data()} refresh={() => setTick(tick() + 1)} />
    </Page>
  );
}

function Job(props: { page: AdminJobPage; refresh: () => void }) {
  const job = () => props.page.job;
  // the output is read again every two seconds while the job runs
  createEffect(
    () => job().status === "running",
    (running) => {
      if (!running) return;
      const timer = setInterval(props.refresh, 2000);
      return () => clearInterval(timer);
    },
  );
  return (
    <>
      <p><a href={href("/admin")}>← Administration</a></p>
      <h1>{job().title}</h1>
      <p class="subtitle">
        {job().started_at.replace("T", " ")} · <span class={`pill ${job().status === "finished" ? "tried" : job().status}`}>{job().status}</span>
        <Show when={job().duration}> · {job().duration}</Show>
      </p>
      <div class="card" id="job-log">
        <h2>Output</h2>
        <Show when={props.page.log} fallback={<p class="muted">No output yet.</p>}><pre class="job-log">{props.page.log}</pre></Show>
      </div>
    </>
  );
}
