import { For, Show } from "solid-js";
import type { AppSetting, AppSettingsListing, SettingValue } from "../lib/types";

export type Group = AppSettingsListing["groups"][number];

/** A value as the text an input holds (the colour of each organism as JSON). */
export const text = (value: SettingValue) => (typeof value === "object" ? JSON.stringify(value) : String(value));

const asMap = (value: SettingValue | undefined): Record<string, string> => {
  if (typeof value === "object") return value;
  try {
    return JSON.parse(String(value ?? "{}"));
  } catch {
    return {};
  }
};
const colorList = (value: string) => value.split(/[,;\s]+/).filter(Boolean).map((color) => color.toLowerCase());

/** What an input holds for each setting's value (by key). */
export const flatten = (listing: AppSettingsListing): Record<string, string> =>
  Object.fromEntries(listing.groups.flatMap((group) => group.settings.map((setting) => [setting.key, text(setting.value)])));

/** Whether what was entered is the same value as `other` (numbers compare as numbers: "1.0" is 1; colours ignore the case). */
export const sameValue = (setting: AppSetting, entered: string, other: SettingValue) => {
  if (setting.kind === "int" || setting.kind === "float") return entered.trim() !== "" && Number(entered.replace(",", ".")) === Number(other);
  if (setting.kind === "color") return entered.trim().toLowerCase() === String(other).toLowerCase();
  if (setting.kind === "colors") return colorList(entered).join(",") === colorList(String(other)).join(",");
  if (setting.kind === "colormap") {
    const a = asMap(entered);
    const b = asMap(other);
    return [...new Set([...Object.keys(a), ...Object.keys(b)])].every((name) => (a[name] ?? "").toLowerCase() === (b[name] ?? "").toLowerCase());
  }
  return entered.trim() === text(other);
};

export const slug = (name: string) => name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");

/** One group of the application settings: the settings in a grid like the options of an admin task. The values are held by the settings page, which has the one Save button.
 *  A setting is kept in the database (shared by everybody who uses it, and read by scripts) or in config.json (this computer's interface only): the badge says which. */
export function GroupPane(props: { group: Group; values: Record<string, string>; changed: (setting: AppSetting) => boolean; onValue: (key: string, value: string) => void }) {
  const atDefault = (setting: AppSetting) => sameValue(setting, props.values[setting.key] ?? "", setting.default);
  const shownDefault = (setting: AppSetting) => (setting.kind === "colormap" ? "the built-in colours" : `${text(setting.default)}${setting.unit ? ` ${setting.unit}` : ""}`);
  return (
    <section class="card admin-pane">
      <div class="card-header">
        <h2>{props.group.name}</h2>
      </div>
      <p class="mt0">{props.group.description}</p>
      <div class="admin-params settings-params">
        <For each={props.group.settings}>
          {(setting) => (
            <div class={`admin-param setting-param${props.changed(setting) ? " edited" : ""}${setting.kind === "colormap" ? " wide" : ""}`}>
              <label for={`setting-${setting.key}`} class="setting-label">
                <span>{setting.label}<Show when={setting.unit}> ({setting.unit})</Show></span>
                <span
                  class={`pill setting-badge ${setting.store === "db" ? "shared" : "local"}`}
                  title={setting.store === "db" ? "Saved in the database: the same for everybody who uses it, and used by scripts" : "Saved in config.json on this computer: only what the interface shows"}
                >
                  {setting.store === "db" ? "shared" : "this computer"}
                </span>
              </label>
              <Show when={setting.kind === "colormap"} fallback={<Field setting={setting} values={props.values} onValue={props.onValue} reset={atDefault(setting)} />}>
                <ColorMap setting={setting} values={props.values} onValue={props.onValue} />
              </Show>
              <small>{setting.help} Default: {shownDefault(setting)}.</small>
            </div>
          )}
        </For>
      </div>
    </section>
  );
}

/** The input of one setting and its Reset button. */
function Field(props: { setting: AppSetting; values: Record<string, string>; onValue: (key: string, value: string) => void; reset: boolean }) {
  const setting = () => props.setting;
  const value = () => props.values[setting().key] ?? "";
  return (
    <div class="setting-input">
      <Show
        when={setting().kind === "choice"}
        fallback={
          <Show
            when={setting().kind === "color"}
            fallback={
              <input
                type={setting().kind === "text" || setting().kind === "colors" ? "text" : "number"}
                id={`setting-${setting().key}`}
                step={setting().kind === "int" ? "1" : "any"}
                min={setting().minimum ?? undefined}
                max={setting().maximum ?? undefined}
                value={value()}
                onInput={(e) => props.onValue(setting().key, e.currentTarget.value)}
              />
            }
          >
            <input type="color" class="color-input" id={`setting-${setting().key}`} value={value().toLowerCase()} onInput={(e) => props.onValue(setting().key, e.currentTarget.value)} />
            <span class="mono">{value().toUpperCase()}</span>
          </Show>
        }
      >
        <select id={`setting-${setting().key}`} value={value()} onChange={(e) => props.onValue(setting().key, e.currentTarget.value)}>
          <For each={setting().choices ?? []}>{(choice) => <option value={choice}>{choice}</option>}</For>
        </select>
      </Show>
      <Show when={setting().kind === "colors"}>
        <span class="swatches"><For each={colorList(value())}>{(color) => <span class="swatch" style={{ background: color }} title={color} />}</For></span>
      </Show>
      <button type="button" class="secondary reset-button" disabled={props.reset} onClick={() => props.onValue(setting().key, text(setting().default))} title={`Back to the default (${text(setting().default)}${setting().unit ? ` ${setting().unit}` : ""})`}>
        ↺ Reset
      </button>
    </div>
  );
}

/** The colour of every origin organism: a colour picker per organism, each with its own Reset. The setting is the whole map; only the colours that differ from the built-in ones are stored. */
function ColorMap(props: { setting: AppSetting; values: Record<string, string>; onValue: (key: string, value: string) => void }) {
  const colors = () => asMap(props.values[props.setting.key]);
  const defaults = () => asMap(props.setting.default);
  const set = (name: string, color: string) => props.onValue(props.setting.key, JSON.stringify({ ...colors(), [name]: color }));
  return (
    <div class="color-map" id={`setting-${props.setting.key}`}>
      <For each={Object.keys(colors())}>
        {(name) => (
          <div class="color-row">
            <input type="color" class="color-input" value={(colors()[name] ?? "").toLowerCase()} onInput={(e) => set(name, e.currentTarget.value)} aria-label={`Colour of ${name}`} />
            <span class="mono color-hex">{(colors()[name] ?? "").toUpperCase()}</span>
            <span class="color-name">{name}</span>
            <button type="button" class="secondary reset-button" disabled={(colors()[name] ?? "").toLowerCase() === (defaults()[name] ?? "").toLowerCase()} onClick={() => set(name, defaults()[name] ?? "")} title={`Back to ${defaults()[name]}`}>
              ↺ Reset
            </button>
          </div>
        )}
      </For>
    </div>
  );
}
