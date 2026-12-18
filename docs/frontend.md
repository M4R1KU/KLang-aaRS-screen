# The frontend (SolidJS 2.0)

The UI is a single-page app in `frontend/` (SolidJS 2.0, TypeScript, Vite; the router is `@solidjs/router` 2.x). FastAPI serves the built
files, and answers every address that is not an API route, a download or a built file with `index.html`, so the router in the browser
picks the page (`app/frontend.py`). There is no server-side HTML.

## Make and run it

```bash
cd frontend
npm install
npm run build      # tsc --noEmit, then vite build -> frontend/dist (git-ignored; FastAPI reads it on every request)
npm run dev        # Vite dev server on :5173 with hot reload; proxies /api, /structures, /boltz and the PDF reports to the FastAPI server on :8000
npm run typecheck  # tsc --noEmit only
```

Without a build the server answers with a short message (503) instead of the app. `vite-plugin-solid` has to be the `next` line (3.x) for
Solid 2; the 2.x line is for Solid 1.

## Layout

- `src/index.tsx` mounts the router inside `Gate`, which shows `pages/Setup.tsx` (name, initials, data folder; `GET`/`POST /api/ui/setup`) instead of the app until the settings are complete; `pages/Settings.tsx` (`/settings`) is the same form (`components/SettingsForm.tsx`, with the folder browser `components/FolderPicker.tsx`) for changing them later; `src/router.ts` lists the pages (one lazy chunk each; a static path before a dynamic one that would match it, e.g.
  `/synthetases/mutation-map` before `/synthetases/:id`) and exports `href(path)`, which every link goes through.
- `src/pages/*.tsx` one file per page. `src/components/` shared pieces (`Page` = the loading / error boundaries, `JobFilterForm` = the filter rows of the dashboard
  and the analysis page, `BoltzPredictions`, `Organism` ...); `src/components/plasmid/` the plasmid map and sequence viewer.
- `src/lib/` `api.ts` (fetch + errors), `types.ts` (the JSON the page endpoints return, written by hand: change both sides together), `sort.ts` (click-to-sort tables),
  `query.ts` (write the address bar's query string), `stable.ts` (keep an option list the same object while its content is the same), `format.ts`.
- `src/styles/style.css` the one stylesheet (plain CSS, class names unchanged from the old pages), `src/styles/fonts/` the IBM Plex Sans files (served by the app, so it works offline);
  `src/app.css` the few rules only the SPA needs.

## The server side

Each page has one JSON endpoint under `/api/ui/` (`app/routers/ui_*.py`: synthetases, substrates, plates, runs, references, mutation-map, admin, dashboard + analysis,
reporters + plasmid maps) that returns what the page needs in one request, as plain dicts (`app/routers/ui_common.py` has the shared serializers; `json_safe` turns NaN into null).
Actions are `POST`s to the same prefix and answer JSON (an error is a 4xx with `{"detail": ...}`). The resource API (`/api/synthetases`, `/api/runs` ...) is separate and unchanged.
The figures (plate maps, dashboard and analysis charts, the mutation track) are still built once in `core/reports` / `core/dashboard` as SVG and sent as strings; the pages insert them
with `innerHTML`, so a figure looks the same in the page and in the PDF. Downloads that are plain files (`/runs/{id}/report*.pdf`, `/boltz/structures/{id}/download`,
`/api/ui/analysis/data.csv`) are ordinary links.

## The synthetase and substrate pages and the Mol* viewer

`components/Checkbox.tsx` is the checkbox of the app (a rounded box in the accent colour with a check that draws itself, a label and an optional hint line; the real input stays in the page, hidden, for the keyboard and screen readers); `.cb-group` stacks several in a form. Both detail pages are built from shared parts: `components/Tabs.tsx` (`createTabs` keeps the chosen tab in the address, `TabBar` draws the tabs with their counts and the sliding line), `components/ActivityBars.tsx` (the best activity per partner as bars; `bestRows` makes the rows from the runs) and `components/ActivityCalls.tsx` (the literature table, `by="substrate"` on a synthetase page, `by="synthetase"` on a substrate page).

`pages/SynthetaseDetail.tsx` has six tabs (Overview, Screening, Literature, Predictions and structure, Sequence and plasmids, Provenance; the tab is kept in the address as `#structure` etc.). The
Literature tab lists the literature calls of the synthetase (`synthetase_substrate_activity` with its measurements, `synthetase_activity_calls` in `core/master_queries.py`, the `literature_activity` field of the page data): one row per substrate and paper, active / inactive, the number the paper gives, and a Details row with the metric, source and structured measurements; a filter chip narrows it to active or inactive. The
Predictions and structure tab shows the best current Boltz prediction of the synthetase (highest ligand ipTM; the select lists the other pairs, the table has a "view" button per row) in
`components/MolstarViewer.tsx`, with a chip per designed mutation that draws that residue (every chain) as sticks and zooms the camera to it, and chips for the ligand (`components/LigandChips.tsx`, also on the substrate page): "ligand in chain A" / "in chain B" zoom to the ligand that sits within 5 Å of that protein chain, draw it in orange and the residues within 5 Å of it (its pocket) in grey; "all ligands" draws every one. The ligands of a Boltz structure are the residues `LIG1`, `LIG2`, ... (ATP and Mg2+ keep their names), so a prediction without a substrate has no such chips. `MolstarViewer`'s `show` is a list of residue numbers or `{ ligand: chain | null }`. The viewer is Mol*'s prebuilt script
(`molstar/build/viewer/molstar.js`, 5 MB, an npm dependency): Vite only copies it and its stylesheet (`?url` imports) and the component adds them to the page when the first viewer is made, so
no other page pays for it. The structure is the stored `.cif` from `/boltz/structures/<id>/download`. The mutation numbers are those of the parent scaffold, which for the Boltz inputs is the
numbering of the predicted sequence (checked on the fixture's structures: the mutant residue is at that position in chain A).

`pages/SubstrateDetail.tsx` has the same layout with six tabs: Overview (the structure image with the SMILES and the ncAA-AMP SMILES, each with a copy button; names, molecular formula (`core.structures.molecular_formula`, from the SMILES) and weight; the best activity per synthetase; the lab status; the intended synthetases as chips), Screening (the bars and every run), Literature (the calls of the papers per synthetase, `substrate_activity_calls`, the `literature_activity` field; below it the papers on the substrate with their published PylRS system), Predictions and structure (the pair with the highest ligand ipTM in the viewer, the others in the select and the table), Sourcing (offers and inventory) and Provenance (the intended synthetases with their evidence).

## Solid 2 habits used here

- Data: `createMemo(() => getJson(...))` inside a page; the page sits in `<Loading>` (first load) and `<Errored>` (`components/Page.tsx`); `isPending(() => data())` shows "updating" while a
  filter change is on the way and the old content stays.
- The address bar is the state of a list or a filter form (`useSearchParams`, `useSetQuery`); a form that must not lose what was typed starts from the address once (`untrack`) and
  writes back on change (`JobFilterForm`).
- Setters do not change what a read returns until the batch is applied (the next microtask): code that sets a signal and then reads it back passes the new value on instead (see
  `showHit` in `SequenceViewer.tsx`).
- Components never destructure props; `For` receives raw items; list options that are re-fetched go through `stable()` so form fields are not rebuilt.
