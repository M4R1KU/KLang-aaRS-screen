import { lazy, type Component } from "solid-js";
import { createRouter } from "@solidjs/router";

/** The pages of the app, loaded on first visit (one chunk per page). A static path comes before a dynamic one that would match it too. */
const pages: { path: string; load: () => Promise<{ default: Component<any> }> }[] = [
  { path: "/", load: () => import("./pages/Dashboard") },
  { path: "/analysis", load: () => import("./pages/Analysis") },
  { path: "/synthetases", load: () => import("./pages/Synthetases") },
  { path: "/synthetases/atlas", load: () => import("./pages/Atlas") },
  { path: "/synthetases/mutation-map", load: () => import("./pages/MutationMap") },
  { path: "/synthetases/:id", load: () => import("./pages/SynthetaseDetail") },
  { path: "/substrates", load: () => import("./pages/Substrates") },
  { path: "/substrates/:id", load: () => import("./pages/SubstrateDetail") },
  { path: "/plates", load: () => import("./pages/Plates") },
  { path: "/plates/new", load: () => import("./pages/PlateNew") },
  { path: "/plates/:id", load: () => import("./pages/PlateDetail") },
  { path: "/plates/:id/edit", load: () => import("./pages/PlateEditor") },
  { path: "/settings", load: () => import("./pages/Settings") },
  { path: "/admin", load: () => import("./pages/Admin") },
  { path: "/admin/jobs/:id", load: () => import("./pages/AdminJob") },
  { path: "/references", load: () => import("./pages/References") },
  { path: "/references/:id", load: () => import("./pages/ReferenceDetail") },
  { path: "/reporters", load: () => import("./pages/Reporters") },
  { path: "/plasmid-maps/:id", load: () => import("./pages/PlasmidMap") },
  { path: "/runs", load: () => import("./pages/Runs") },
  { path: "/runs/upload", load: () => import("./pages/RunUpload") },
  { path: "/runs/:id", load: () => import("./pages/RunDetail") },
];

/** Where the app lives: "" at the root of the server (Vite's `base`, without the trailing slash). */
const BASE = import.meta.env.BASE_URL.replace(/\/$/, "");

export const Router = createRouter({
  base: BASE,
  routes: [...pages.map((page) => ({ path: page.path, component: lazy(page.load) })), { path: "*404", component: lazy(() => import("./pages/NotFound")) }],
});

/** The address of a page of the app (`/synthetases/5?q=x`): the links of the pages are made with it, so the app can live under another base. */
export const href = (path: string): string => BASE + path;
