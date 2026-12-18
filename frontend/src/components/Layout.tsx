import type { Element } from "solid-js";
import { useLocation } from "@solidjs/router";
import { href } from "../router";

/** The top bar. Every link goes through `href`: a ported page opens inside the app, the others are still served by the server. */
const NAV: [label: string, path: string, /** pages below `path` that belong to another link */ except?: string][] = [
  ["Dashboard", "/"],
  ["Analysis", "/analysis"],
  ["Substrates", "/substrates"],
  ["Synthetases", "/synthetases"],
  ["Plates", "/plates"],
  ["Reporters", "/reporters"],
  ["References", "/references"],
  ["Runs", "/runs", "/runs/upload"],
  ["Upload run", "/runs/upload"],
  ["Admin", "/admin"],
  ["Settings", "/settings"],
];

/** A link is lit on its own page and on the pages below it (the synthetase page lights Synthetases), but not on the pages that belong to another link (Upload run is below Runs and lights only itself). */
const isActive = (pathname: string, path: string, except?: string): boolean => {
  const inside = (base: string) => pathname === base || pathname.startsWith(base + "/");
  return path === "/" ? pathname === "/" : inside(path) && !(except && inside(except));
};

export function Layout(props: { children?: Element }) {
  const location = useLocation();
  return (
    <>
      <header class="topbar">
        <span class="brand">KLang aaRS Screen</span>
        <nav>
          {NAV.map(([label, path, except]) => (
            <a href={href(path)} data-label={label} class={isActive(location.pathname, path, except) ? "active" : undefined}>{label}</a>
          ))}
        </nav>
      </header>
      <main>{props.children}</main>
    </>
  );
}
