import { createEffect, createMemo, createSignal, createStore, For, Show } from "solid-js";
import { getJson, postForm } from "../lib/api";
import type { AdminJob, AdminPage, AdminTask } from "../lib/types";
import { Page } from "../components/Page";
import { PairFilterBuilder } from "../components/PairFilterBuilder";
import { href } from "../router";

const pillClass = (status: string) => `pill ${status === "finished" ? "tried" : status}`;
const when = (iso: string, from: number, to: number) => iso.replace("T", " ").slice(from, to);

export default function Admin() {
  const [tick, setTick] = createSignal(0);
  const data = createMemo(() => (tick(), getJson<AdminPage>("/api/ui/admin")));
  return (
    <Page>
      <h1>Administration</h1>
      <p class="subtitle">Maintenance scripts. They run in the background on this computer, against the database this app uses; output is kept in <code>outputs/admin/</code>.</p>
      <Panel page={data()} refresh={() => setTick(tick() + 1)} />
    </Page>
  );
}

function Panel(props: { page: AdminPage; refresh: () => void }) {
  const [pane, setPane] = createSignal(location.hash.slice(1));
  const [error, setError] = createSignal<string | null>(null);
  // what was typed in the task forms; a refresh while a task runs must not take it away
  const [typed, setTyped] = createStore<Record<string, Record<string, string>>>({});

  const current = () => {
    const ids = props.page.tasks.map((t) => t.id);
    const id = pane();
    return id === "history" || ids.includes(id) ? id : props.page.default_pane;
  };
  const choose = (id: string, event: Event) => {
    event.preventDefault();
    setPane(id);
    history.replaceState(null, "", `#${id}`);
  };

  // the page is read again every few seconds while a task runs
  createEffect(
    () => props.page.any_running,
    (running) => {
      if (!running) return;
      const timer = setInterval(props.refresh, 3000);
      return () => clearInterval(timer);
    },
  );

  const value = (task: AdminTask, name: string) => typed[task.id]?.[name] ?? task.form_values[name] ?? "";
  const run = async (task: AdminTask, dryRun: boolean) => {
    if (!dryRun && task.confirm && !confirm(task.confirm)) return;
    setError(null);
    const form = Object.fromEntries(task.params.map((p) => [p.name, value(task, p.name)]));
    try {
      await postForm(`/api/ui/admin/tasks/${task.id}/run${dryRun ? "?dry_run=true" : ""}`, form);
    } catch (e) {
      setError((e as Error).message);
    }
    props.refresh();
  };
  const byId = (id: string) => props.page.tasks.find((t) => t.id === id)!;

  return (
    <div id="admin-panel">
      <Show when={error()}><div class="error-banner">{error()}</div></Show>
      <div class="admin-layout">
        <nav class="admin-list" aria-label="Tasks">
          <For each={props.page.groups}>
            {([group, ids]) => (
              <>
                <div class="admin-group">{group}</div>
                <For each={ids}>
                  {(id) => {
                    const task = byId(id);
                    const status = () => (byId(id).running ? "running" : (byId(id).last?.status ?? "none"));
                    return (
                      <a href={`#${id}`} class={current() === id ? "admin-item active" : "admin-item"} onClick={(e) => choose(id, e)}>
                        <span class={`status-dot ${status()}`} title={status() === "none" ? "never run" : status()} />
                        <span class="admin-item-title">{task.title}</span>
                        <Show when={task.needs_gpu}><span class="gpu-tag" title="Needs a GPU">GPU</span></Show>
                        <span class="admin-item-when">{byId(id).last ? when(byId(id).last!.started_at, 5, 16) : ""}</span>
                      </a>
                    );
                  }}
                </For>
              </>
            )}
          </For>
          <div class="admin-group">History</div>
          <a href="#history" class={current() === "history" ? "admin-item active" : "admin-item"} onClick={(e) => choose("history", e)}>
            <span class="status-dot none" /><span class="admin-item-title">Recent runs</span>
            <span class="admin-item-when">{props.page.jobs.length}</span>
          </a>
        </nav>

        <div class="admin-detail">
          <For each={props.page.tasks}>
            {(t) => (
              <Show when={current() === t.id}>
                <TaskPane task={byId(t.id)} value={(name) => value(byId(t.id), name)} onType={(name, v) => setTyped((s) => { (s[t.id] ??= {})[name] = v; })} run={(dry) => run(byId(t.id), dry)} />
              </Show>
            )}
          </For>
          <Show when={current() === "history"}><History jobs={props.page.jobs} /></Show>
        </div>
      </div>
    </div>
  );
}

function TaskPane(props: { task: AdminTask; value: (name: string) => string; onType: (name: string, value: string) => void; run: (dryRun: boolean) => void }) {
  const t = () => props.task;
  const filters = () => t().params.filter((p) => !p.advanced && p.kind === "pair_filter");  // the pair filter is wide: above the grid of the other options
  const main = () => t().params.filter((p) => !p.advanced && p.kind !== "pair_filter");
  const extra = () => t().params.filter((p) => p.advanced);
  const Field = (p: { param: AdminTask["params"][number] }) => (
    <label class="admin-param">
      <span>{p.param.label}</span>
      <Show
        when={p.param.kind === "choice"}
        fallback={
          <input type={p.param.kind === "int" ? "number" : "text"} name={p.param.name} value={props.value(p.param.name)} min={p.param.minimum ?? undefined}
                 onInput={(e) => props.onType(p.param.name, e.currentTarget.value)} />
        }
      >
        <select name={p.param.name} value={props.value(p.param.name)} onChange={(e) => props.onType(p.param.name, e.currentTarget.value)}>
          <For each={p.param.choices}>{(c) => <option value={c}>{c || p.param.empty_label}</option>}</For>
        </select>
      </Show>
      <Show when={p.param.help}><small>{p.param.help}</small></Show>
    </label>
  );
  return (
    <form class="card admin-pane" onSubmit={(e) => e.preventDefault()}>
      <div class="card-header">
        <h2>{t().title}</h2>
        <div class="header-actions">
          <Show when={t().has_dry_run}>
            <button type="button" class="secondary" disabled={t().running || !t().available} onClick={() => props.run(true)}>Dry run</button>
          </Show>
          <button type="button" disabled={t().running || !t().available} onClick={() => props.run(false)}>{t().running ? "Running…" : "Run"}</button>
        </div>
      </div>
      <p class="mt0">{t().description}</p>
      <Show when={!t().available}><p><span class="pill not-tried">not available</span> <span class="muted">{t().unavailable_reason}</span></p></Show>
      <Show when={t().needs_gpu}>
        <p class={t().gpus.length > 0 ? "admin-gpu" : "admin-gpu missing"}>
          <span class="gpu-tag">needs a GPU</span>{" "}
          {t().gpu_hint ? `${t().gpu_hint}. ` : ""}
          {t().gpus.length > 0 ? `This computer has: ${t().gpus.join(", ")}.` : "No NVIDIA GPU was found on this computer: run the task on the computer with the GPU."}
        </p>
      </Show>

      <Show when={t().params.length > 0}>
        <div id={`params-${t().id}`}>
          <For each={filters()}>
            {(p) => (
              <div class="admin-filter">
                <span class="admin-filter-label">{p.label}</span>
                <PairFilterBuilder value={props.value(p.name)} onChange={(v) => props.onType(p.name, v)} campaign={props.value("campaign")} />
                <Show when={p.help}><small class="muted-xs">{p.help}</small></Show>
              </div>
            )}
          </For>
          <Show when={main().length > 0}><div class="admin-params"><For each={main()}>{(p) => <Field param={p} />}</For></div></Show>
          <Show when={extra().length > 0}>
            <details class="admin-advanced">
              <summary>Advanced options ({extra().length})</summary>
              <div class="admin-params"><For each={extra()}>{(p) => <Field param={p} />}</For></div>
            </details>
          </Show>
        </div>
      </Show>

      <div class="admin-last">
        <Show when={t().last} fallback={<span class="muted">Never run.</span>}>
          {(last) => (
            <>
              <span class="admin-last-label">Last run</span>{" "}
              <a href={href(`/admin/jobs/${last().id}`)}>{when(last().started_at, 0, 16)}</a>
              <Show when={last().dry_run}> <span class="muted">(dry run)</span></Show>{" "}
              <span class={pillClass(last().status)}>{last().status}</span>
              <Show when={last().duration}> <span class="muted">{last().duration}</span></Show>
              <Show when={last().error}><div class="boltz-error">{last().error}</div></Show>
            </>
          )}
        </Show>
      </div>
      <Show when={t().output}><pre class="job-log">{t().output}</pre></Show>
      <p class="admin-meta"><code>{t().script}</code></p>
    </form>
  );
}

function History(props: { jobs: AdminJob[] }) {
  return (
    <div class="card admin-pane">
      <h2>Recent runs</h2>
      <Show when={props.jobs.length > 0} fallback={<p class="muted">Nothing has been run yet.</p>}>
        <table>
          <thead><tr><th>Task</th><th>Started</th><th>Status</th><th>Duration</th></tr></thead>
          <tbody>
            <For each={props.jobs}>
              {(j) => (
                <tr>
                  <td><a href={href(`/admin/jobs/${j.id}`)}>{j.title}</a></td>
                  <td>{when(j.started_at, 0, 19)}</td>
                  <td>
                    <span class={pillClass(j.status)}>{j.status}</span>
                    <Show when={j.error}><div class="boltz-error">{j.error}</div></Show>
                  </td>
                  <td>{j.duration ?? "—"}</td>
                </tr>
              )}
            </For>
          </tbody>
        </table>
      </Show>
    </div>
  );
}
