# Plan: structure metrics of the ncAA-AMP active sites

Metrics calculated from the Boltz structures with the existing framework (`@structure_metric` / `@pair_metric`, `core/boltz/metrics/`;
see `docs/boltz.md`). They are features for the question "does this PylRS variant accept this ncAA?" and are meant to be tried
against the measured activity (`relative_to_wt`) with a baseline in hand. This file records the plan, the facts it rests on and
what is done; what each metric means is in `docs/metrics.md`. Nothing here changes the schema: every metric is a row in `boltz_metric` and values in `boltz_structure_metric` (structure level) or
`boltz_pair_metric` (pair level only).

Status: **adjustments and Plans 1 to 5 are done** (see the end). Nothing is calculated on the live database yet.

## Facts the plans rest on (probed on the data, November 2026)

- **Only 21 substrates have jobs and runs** (4,412 jobs = 289 synthetases x 21 substrates; 3,179 jobs have predictions so far, 3,175 of
  them 5 seeds). A substrate-level effect is estimated from 21 points, so only features that also vary *within* a substrate across
  synthetases carry information. Evaluate with leave-substrate-out and leave-synthetase-out splits, never with the seeds of one pair on both sides.
- **Two active sites per structure**: the ligand of protomer 0 sits in protein chain A, that of protomer 1 in chain B (40 of 40 sampled structures; the other chain has 0 contacts).
- **The Mg chains do not belong to a site by index** (the nearest Mg to the phosphate is 3 to 5 A, or 17 to 47 A when it is not bound). Use the nearest Mg.
- **No hydrogens; ligand atom names are meaningless** (`N23`, `C43`); only the atom order follows the SMILES. The two ligand chains of a
  job have different SMILES spellings in 4,408 of 4,412 jobs, so the chemistry of a ligand atom is looked up with the chain's own SMILES.
- **The aminoacyl-AMP splits into backbone / side chain / adenylate for all 42 distinct SMILES** (side chains of 5 to 18 heavy atoms).
  One substrate (BocAhx) has no alpha amine, so the amine is optional.
- **All 21 side chains have net charge 0**, so a charge-complementarity metric would be constant: **not planned** (revisit if charged ncAAs are added).
- **Eight substrates have no polar side-chain atom** once RDKit decides what is a donor or acceptor (Phe, Sac, 3-FF, 4-BrF, 4-ClF, 4-IF, and 4-AzF and pNO2F, whose azide and nitro group RDKit does not count; 2,034 of the 4,408 jobs): polar-fit metrics are 0 for them by construction (6 substrates if every side-chain N and O were counted).
- **The tRNA is 2.4 to 3.3 A from the ligand in every sampled structure**, so a ligand-to-tRNA distance may vary little (Plan 5).
- Stored PoseBusters `detail` has only pass/fail booleans, not distances or energies; ipTM and ligand confidence are already in `boltz_structure` / `boltz_pair_summary`.

## Conventions (all plans)

- Metrics are `forms=("amp",)`, `version=1`, calculated from the top model (`model_index` 0).
- **A structure value is the mean over the two sites**; the value of each site is in `detail["sites"]`. Exception: a quantity with
  discrete failure modes (a distance that is 4 A or 40 A) is a **count of sites**, not a mean. The older metrics stay first-site-only (`docs/boltz.md`).
- The value is a finite number, defined for every structure: counts and areas, not ratios that can be undefined (`None` is a failure
  that is retried on every run; a non-finite value is an error).
- `detail` stays small (a few hundred bytes); the database is tracked in Git LFS and about 16 metrics add about 250,000 rows.
- Shared work goes into `ctx.cached(...)` (`structure_sites(ctx)`), so all metrics of one pass over a structure share it.
- Every plan ends with a test module (synthetic geometry with a brute-force answer + a few real structures), the `docs/boltz.md` entry,
  a scratch-copy run, and `compute_boltz_metrics.py` on the live database as the user's step after a backup.
- The dashboard folds the metric histograms (done), so adding metrics does not make the home page longer.

## Plan 1: sites, parts of the ligand, split pocket contacts (DONE)

`ligand.py` (`moieties_of`), `sites.py` (`structure_sites`, `site_result`), `kabsch_transform`, the non-finite guard, `scipy` as a main
dependency and the folded dashboard (see "What was done"). Metrics:

| Metric | Unit | Definition |
|---|---|---|
| `sidechain_pocket_contacts` | residues | protein residues with an atom within 4 A of a side-chain atom; residues of each site in `detail` |
| `adenylate_pocket_contacts` | residues | the same for the adenylate (the constant anchor; a QC covariate) |

## Plan 2: burial, side-chain contacts, residue classes, free space (DONE, all nine metrics)

All from the cached ligand arrays plus a KD-tree of the environment. New helper: a ligand-only Shrake-Rupley SASA in `geometry.py`/`surface.py`
(Bondi radii, probe 1.4 A, 200 golden-spiral points; the ligand's points against the atoms around it, which is much cheaper than SASA of the whole complex): `core/boltz/metrics/surface.py`. The free-volume grid is `cavity.py`.

| Metric | Unit | Definition |
|---|---|---|
| `sidechain_buried_area_apolar` | A^2 | SASA of the isolated aminoacyl-AMP minus SASA in the pocket, for side-chain C, S, halogen atoms (environment: protein, Mg, tRNA) |
| `sidechain_buried_area_polar` | A^2 | the same for side-chain N, O atoms |
| `sidechain_buried_fraction` | fraction | buried area / isolated area of the side chain (always defined: at least 5 atoms) |
| `sidechain_atom_contacts` | pairs | side-chain heavy atom / protein heavy atom pairs within 4 A (the minimum distance goes in `detail`) |
| `sidechain_contacts_aromatic`, `_aliphatic`, `_polar`, `_charged` | residues | the contacting residues in four disjoint classes (FWYH / AVLIMPGC / STNQ / DEKR); they add up to `sidechain_pocket_contacts` (a built-in test) |
| `sidechain_free_volume` | A^3 | empty, enclosed grid points within 5 A of the side chain (grid 0.75 A; a 1.4 A probe overlaps no atom; at least 10 of 14 rays blocked within 10 A). Implemented without a probe beforehand; its parameters are guesses, so look at its distribution and bump the `version` if the method changes |

Tests (done): SASA equal to Biopython `ShrakeRupley` atom by atom, also on a real structure with tRNA and Mg2+ around; a lone sphere; the class identity; brute-force contacts and free volume.

## Plan 3: polar fit (DONE)

Donor / acceptor flags of the side-chain atoms come from RDKit (feature definitions on the SMILES); without hydrogens everything is a distance proxy.

| Metric | Unit | Definition |
|---|---|---|
| `sidechain_polar_contacts` | pairs | side-chain donor or acceptor N/O atoms with a protein N/O within 3.5 A |
| `sidechain_unsatisfied_polar` | atoms | side-chain polar atoms that are buried (under 20 % of their isolated SASA) and have no such partner |

Both are 0 by construction for the eight substrates without polar side-chain atoms (the description says so, and `n_polar` is in the detail). Counting every side-chain N and O instead (nitro and azide included) is a change of `polar_atoms_of` and a `version` bump.

## Plan 4: pose spread across seeds (DONE)

`sidechain_pose_rmsd` (`@pair_metric`, A): superpose the seeds on the confident C-alpha (pLDDT of at least 50, as `seed_ca_rmsd`) of the
site's own protein chain with `kabsch_transform`, then the side-chain heavy-atom RMSD for each site and each pair of seeds (the list of values). It must be
**symmetry-aware** (phenyl flips, nitro, azide): take the minimum over the automorphisms of the side-chain graph (RDKit substructure matches
of the side-chain fragment onto itself). Tests: a ring flip gives 0, a known shift gives the exact value. A pair metric is not drawn on the dashboard.

## Plan 5: catalytic geometry (DONE, implemented as planned, no gate)

Needs the atom indices of the acyl carbon, the carbonyl oxygen and the phosphorus from `Moieties`, and the terminal tRNA residues and the Mg atoms.
Because the tRNA is always close (see the facts), check the distributions once the values exist and read the results with that in mind.

| Metric | Unit | Definition |
|---|---|---|
| `acyl_a76_oxygen_distance` | A | acyl carbon to the nearest of O2' / O3' of the terminal tRNA residue (minimum over the tRNA chains), mean over the sites |
| `mg_bound_sites` | sites (0 to 2) | sites with an Mg within 5 A of the ligand phosphate (a count, because the distance is bimodal) |
| `acyl_attack_angle` | degrees | the angle at the acyl carbon between that same (nearer) hydroxyl oxygen and the carbonyl oxygen; about 107 degrees is the textbook value |

## Order and rollout

1. Adjustments and Plan 1 (done) -> Plans 2 (without free volume), 3 and 4 -> Plan 5 -> free volume.
2. One pass over a structure serves all missing metrics: about 0.15 s per structure for Plan 1 including parsing, so the whole set over
   16,000 structures takes minutes on several workers.
3. Run on a scratch copy first (`AARS_DB_PATH`), then on the live database (the user's step, after a backup; no Alembic revision is needed).

## What was done (adjustments and Plan 1)

- `core/boltz/metrics/ligand.py` (new): `moieties_of`, `ligand_template`, `check_same_atoms` (moved out of `metrics/posebusters.py`, values unchanged).
- `core/boltz/metrics/sites.py` (new): `structure_sites`, `Site`, `ProteinAtoms`, `site_mean`, `site_result`.
- `core/boltz/metrics/metrics/pocket_contacts.py` (new): the two metrics.
- `core/boltz/metrics/geometry.py`: `kabsch_transform` (`kabsch_rmsd` is unchanged).
- `core/boltz/metrics/workers.py`: non-finite values are errors (structure and pair metrics).
- `pyproject.toml`: `scipy` moved from the dev group to the dependencies.
- Dashboard: the metric histograms are in a folded `<details id="dash-metrics">` (summary shows the count); a small script in `dashboard.html`
  remembers the open state, because filtering swaps the whole content.
- Tests: `tests/test_site_metrics.py` (new, 44 checks), a fold check in `tests/test_dashboard.py`.
- Existing metrics: unchanged code, versions and values.
- Plan 2: `surface.py` (`sasa`, `radii_of`, `sphere_points`), `cavity.py` (`free_volume`, `grid_around`), `Environment` in `sites.py` (protein + tRNA + Mg2+ atoms with radii and KD-trees), `metrics/sidechain_burial.py` (burial x3 and free volume), the atom-contact and residue-class metrics in `metrics/pocket_contacts.py`; 32 more checks in `tests/test_site_metrics.py` (76 in all). About 0.2 s per structure for all eleven site metrics.
- Plan 3: `metrics/polar_fit.py` (the two metrics), `polar_atoms_of` in `ligand.py`, `ProteinAtoms.polar_tree` and `Site.smiles` in `sites.py`, `burial_by_site` / `Burial` with per-atom areas made public in `metrics/sidechain_burial.py` (the burial metrics are unchanged); 19 more checks in `tests/test_site_metrics.py` (95 in all). About 0.14 s per structure for the two metrics including parsing and burial.
- Plan 4: `metrics/sidechain_pose_rmsd.py` (the pair metric), `side_chain_symmetries` in `ligand.py`, `StructureContext.ca_data(chain_id)` (the C-alpha atoms of one chain; the call without an argument is unchanged); 29 more checks in `tests/test_site_metrics.py` (124 in all), including an independent check of a real pair against Biopython's superimposer. On 24 real pairs the per-pair mean was 0.2 to 0.95 A (SD of the pair means 0.24 A) and one pair (5 seeds, 20 values) takes about 1.3 s including parsing.
- Plan 5: `metrics/catalytic_geometry.py` (the three metrics), `TrnaEnd` and the tRNA ends and Mg2+ ions in `Sites` (`sites.py`); 18 more checks in `tests/test_site_metrics.py` (142 in all), including a made-up dimer with tRNA ends and ions at known places (an inner residue's nearer O3' is ignored; the Mg2+ chains are swapped between the protomers) and a real structure checked straight from the atoms. About 0.15 s per structure for the three. On 24 real structures: the nearer oxygen was O2' in 22 of them and O3' in 2, the distance was mostly 2.6 to 3.8 A (one structure 7.4 A), the angle 58 to 85 degrees in 19 of them (not near 107; the two O3' structures had 107 to 132, one O2' structure 143) and the number of Mg2+-bound sites was 2 in 10, 1 in 13 and 0 in 1 (when one site has no ion, the nearest is typically 30 to 38 A away).
- Later addition, local confidence: `metrics/site_plddt.py` (`site_plddt_6a`, `_8a`, `_12a`; pLDDT of the residues within a cutoff of the active site, the local version of Boltz's global `complex_plddt`), `ProteinAtoms.residue_plddt`, and `site_result` / `site_mean` leave a site without a value (None) out. Not possible without new data: local versions of `complex_pde`, `complex_ipde` and the PAE matrix (only the global numbers are imported; the arrays would have to be imported from the Euler outputs).
