# Structure metrics

Every number the tool calculates from the Boltz-2 structures: what it is technically (how it is calculated), what it measures physically, chemically and
biologically, and how it is stored and used in the app. This file describes the metrics; it does not report what they show for the data. (Part of the project
documentation. The framework that calculates and stores the metrics, the registry, the tables and the commands are in `docs/boltz.md`; the reasoning behind
the newer metrics is in `docs/plan_structure_metrics.md`; the pages that use them are in `docs/app.md`.)

The registered metrics are listed by `uv run python scripts/compute_boltz_metrics.py --list` (with what is stored). They are structure metrics (one number per
predicted structure) and pair metrics (one set of numbers per synthetase / substrate pair), calculated for the top-ranked model of each prediction (seed).

## 1. What is being measured

**The question.** The tool screens PylRS variants (synthetases) against ncAAs (substrates). A variant "works" with a substrate when it
charges the ncAA onto its tRNA, so that the reporter (sfGFP with an amber codon) is made; the measured activity is GFP/OD600 relative
to the sfGFP wild type on the same plate. The structure metrics describe the predicted complex: is the ncAA held in the pocket in a way
that is sterically and chemically sensible, and is the complex placed for the transfer to the tRNA? They are features that the analysis page
can set against the measured activity.

**The reaction.** An aminoacyl-tRNA synthetase works in two steps. First, amino acid + ATP give the aminoacyl-adenylate
(aa-AMP, the amino acid joined to AMP by an acyl-phosphate ester) and pyrophosphate, with Mg2+. Second, the aminoacyl group is
transferred from the aa-AMP to the 3' end of the tRNA: a hydroxyl oxygen of the terminal adenosine (A76) attacks the carbonyl carbon
(the *acyl carbon*) of the aa-AMP and AMP leaves. PylRS is a class II synthetase and works as a homodimer; the structures contain
both protomers, so there are **two active sites** per structure.

**What was predicted.** For the "amp" jobs Boltz-2 is given the protein (a dimer), the tRNA (one per
protomer), one Mg2+ per protomer and the **ncAA already joined to AMP** (the *ncAA-AMP*; no ATP). So the structure shows the
intermediate sitting in the pocket next to the tRNA. (Jobs of the "free" form have the free amino acid plus ATP; the site metrics do not apply to them.)
Boltz writes heavy atoms only: **no hydrogens, no water**.

**Parts of the ncAA-AMP.** The adenylate (phosphate, ribose, adenine) is the same in every pair; the ncAA side chain is what differs
between substrates. Where a metric needs it, the ligand is split into three parts that contain every atom once (`core/boltz/metrics/ligand.py`):

| Part | Atoms |
|---|---|
| **backbone** | the acyl carbon and its carbonyl oxygen, the alpha carbon, the alpha amine (if the ncAA has one) |
| **side chain** | the rest of the aminoacyl group: the ncAA's side chain |
| **adenylate** | everything past the acyl-phosphate ester: its bridging oxygen, the phosphate, the ribose, the adenine |

The split is found by a substructure match on the SMILES of the ligand chain. It is done **per ligand chain**, because the two chains
of a job spell the same molecule in a different atom order (the atom names in the .cif, such as `N23`, mean nothing; only the order of the atoms follows the SMILES).
The one exception is the **affinity ligand** (the first substrate chain): Boltz standardizes its SMILES (neutral charges, RDKit's canonical atom order) before it builds the molecule, so its atoms follow that order. For a SMILES that is written in canonical order (what `generate_ncaa_amp_smiles.py` writes) nothing changes; for any other spelling `ligand_atoms` (`core/boltz/metrics/ligand.py`) puts the structure's atoms back in the order of the job's SMILES, using `core/prediction/ligand_atoms.py`, and checks the result against the bond lengths of the SMILES. The job creator names the substrates for which this happens.

## 2. Conventions that apply to all metrics

- **Level.** A *structure* metric gives one number per predicted structure. A *pair* metric uses all predictions (seeds) of a
  synthetase/substrate pair together. A structure metric is stored per structure only (`boltz_structure_metric`); a pair metric is stored per pair with the mean, SD,
  minimum and maximum of its values (`boltz_pair_metric`, linked to the structures it was calculated from in `boltz_pair_metric_structure`). A per-pair mean of a structure metric over the seeds (replicates of the same prediction) is a query, not stored.
- **Two sites.** The site metrics return **the mean of the two active sites** as the value and the value of each site in `detail` (`{"sites": [site 0, site 1], ...}`).
  Exceptions: `mg_bound_sites` is a count of sites, and the older metrics (`ligand_plddt`, `ligand_pocket_contacts`, `posebusters_*`) look at the first site only.
  The two sites are the same molecule predicted twice.
- **Forms.** Metrics marked "amp" are calculated only for jobs of the ncAA-AMP form. The metrics of the ligand (`ligand_plddt`, `ligand_pocket_contacts`) need a substrate, so they skip the jobs without any substrate (form `none`); the pair metric `seed_ca_rmsd` (protein only) applies to them too.
- **Always a number.** A metric returns a finite number for every structure it applies to; a side chain without polar atoms gives 0 for the polar metrics (with `n_polar` 0 in the detail), not a failure.
- **Versions.** Each metric has a `version`; changing the method means raising it, and the stored values of that metric are recalculated. The parameters (cutoffs, radii) are stored with the metric (`boltz_metric.parameters`).
- **Distances** are in angstrom (A), areas in A^2, volumes in A^3, angles in degrees.

## 3. Overview

| Metric | Level | Unit | Scope | Forms | In one line |
|---|---|---|---|---|---|
| **A. Prediction confidence and pose validity** | | | | | |
| `ligand_plddt` | structure | pLDDT 0-100 | site 0 | all | how sure Boltz is about the ligand atoms |
| `posebusters_passed_fraction` | structure | fraction | site 0 | amp | share of 16 physical plausibility checks the ligand passes |
| `posebusters_all_passed` | structure | 0 / 1 | site 0 | amp | 1 if it passes all of them |
| `site_plddt_6a`, `_8a`, `_12a` | structure | pLDDT 0-100 | mean of sites | amp | mean pLDDT of the residues within 6 / 8 / 12 A of the ligand |
| **B. Contacts of the ligand with the pocket** | | | | | |
| `ligand_pocket_contacts` | structure | residues | site 0 | all | protein residues within 4 A of the whole ligand |
| `sidechain_pocket_contacts` | structure | residues | mean of sites | amp | the same for the side chain only |
| `adenylate_pocket_contacts` | structure | residues | mean of sites | amp | the same for the adenylate (the constant anchor) |
| `sidechain_pocket_clashes` | structure | residues | mean of sites | amp | protein residues with an atom within 2.9 A of a side-chain atom (steric overlaps and hydrogen-bond partners) |
| `sidechain_atom_contacts` | structure | atom pairs | mean of sites | amp | side-chain / protein heavy-atom pairs within 4 A |
| `sidechain_contacts_aromatic` | structure | residues | mean of sites | amp | contacting F, W, Y, H |
| `sidechain_contacts_aliphatic` | structure | residues | mean of sites | amp | contacting A, V, L, I, M, P, G, C |
| `sidechain_contacts_polar` | structure | residues | mean of sites | amp | contacting S, T, N, Q |
| `sidechain_contacts_charged` | structure | residues | mean of sites | amp | contacting D, E, K, R |
| **C. Burial and packing of the side chain** | | | | | |
| `sidechain_buried_area_apolar` | structure | A^2 | mean of sites | amp | apolar side-chain surface hidden by the pocket |
| `sidechain_buried_area_polar` | structure | A^2 | mean of sites | amp | polar side-chain surface hidden by the pocket |
| `sidechain_buried_fraction` | structure | fraction | mean of sites | amp | share of the side chain's surface that is hidden |
| `sidechain_free_volume` | structure | A^3 | mean of sites | amp | empty, enclosed space around the side chain |
| **D. Polar fit of the side chain** | | | | | |
| `sidechain_polar_contacts` | structure | atom pairs | mean of sites | amp | hydrogen-bond-capable side-chain atoms with a protein N/O partner within 3.5 A |
| `sidechain_unsatisfied_polar` | structure | atoms | mean of sites | amp | buried such atoms that have no partner |
| **E. Reproducibility across seeds** | | | | | |
| `seed_ca_rmsd` | pair | A | protein | all | how much the seeds agree on the protein fold |
| `sidechain_pose_rmsd` | pair | A | both sites | amp | how much the seeds agree on where the side chain sits |
| **F. Catalytic geometry** | | | | | |
| `acyl_a76_oxygen_distance` | structure | A | mean of sites | amp | acyl carbon to the tRNA's terminal hydroxyl oxygen |
| `acyl_attack_angle` | structure | degrees | mean of sites | amp | angle of that approach to the carbonyl |
| `mg_bound_sites` | structure | sites 0-2 | count | amp | sites with a Mg2+ at the phosphate |
| **G. PLIP interactions** (16 metrics, all `plip_*`; a group of their own in the UI) | | | | | |
| `plip_hbonds`, `plip_hydrophobic`, `plip_pi_stacking`, `plip_pi_cation`, `plip_salt_bridges`, `plip_halogen_bonds` | structure | interactions | mean of sites | amp | PLIP interactions of each type between the ncAA-AMP and the protein |
| `plip_sidechain_` + the same six | structure | interactions | mean of sites | amp | the same, only those that involve the ncAA side chain |
| `plip_interactions`, `plip_sidechain_interactions` | structure | interactions | mean of sites | amp | all six types together |
| `plip_interacting_residues`, `plip_sidechain_interacting_residues` | structure | residues | mean of sites | amp | protein residues in at least one interaction |

## 4. A. Prediction confidence and pose validity

These say whether the predicted structure can be relied on at all: a pose that Boltz is unsure about, or that is physically impossible, makes every geometric
metric calculated from it less reliable.

### `ligand_plddt`
- **Technical.** The mean of the B-factor column of the ligand atoms of the first ligand chain. Boltz writes its pLDDT (predicted local distance difference test, 0 to 100) into the B-factor.
- **Meaning.** pLDDT estimates how well the local environment of an atom is reproduced (the fraction of distances to nearby atoms predicted within 0.5 to 4 A, scaled to 100). High (above 90) means a confidently placed atom, below 70 a doubtful one. For a ligand it says how well-defined its placement is in the model's eyes.
- **Notes.** It is the model's own confidence, learned from crystal structures, not an error estimate.

### `posebusters_passed_fraction` and `posebusters_all_passed`
- **Technical.** PoseBusters (Buttenschoen et al., Chem. Sci. 2024; the `posebusters` package, "dock" configuration) is run once per structure on the ncAA-AMP of the first site, built from the job's SMILES with the structure's coordinates (the atom order is checked). The protein for the checks is the protein chains plus the Mg2+ ions. **16 checks count:** valid chemistry (sanitization, InChI conversion, all atoms connected, no radicals), bond lengths, bond angles, no internal steric clash, aromatic-ring flatness, non-aromatic-ring non-flatness, double-bond flatness, internal energy, protein-ligand maximum distance, minimum distance to protein, minimum distance to the inorganic cofactors, volume overlap with the protein and with the cofactors. (The loading flags and the checks against waters and organic cofactors are left out: they pass trivially because the structures have none.) `posebusters_passed_fraction` is the share passed; `posebusters_all_passed` is 1 only when all pass. The result of each check is in the detail; the mean of `posebusters_all_passed` over a pair is the fraction of its seeds with a valid pose.
- **Meaning.** A predicted pose can be wrong in ways a confidence score does not show: a bond stretched, a ring bent, an atom inside the protein, a ligand with more internal strain than any real conformer. These are physical impossibilities (steric overlap, covalent geometry outside the observed ranges), not statistics.

### `site_plddt_6a`, `site_plddt_8a`, `site_plddt_12a`
- **Technical.** Boltz's global confidence scores are averages over everything in the complex: `complex_plddt` is the mean of the per-residue pLDDT over all tokens, and a PylRS dimer has several hundred protein residues of which the pocket is a few dozen. These metrics take the same per-residue pLDDT (the B-factor Boltz writes on every atom of a residue; a test checks that it equals the C-alpha's) but only from the residues in a **shell around the active site**: every protein residue, of either protomer, with any heavy atom within the cutoff of any atom of that site's ncAA-AMP. The value is the mean pLDDT of the shell; the structure's value is the mean over its two sites (a site with no residue in its shell is left out; if both are empty the structure fails). The mean of each site and the **number of residues in each shell** are in the detail. One metric per cutoff, 6, 8 and 12 A; a cutoff is one number in `SHELL_CUTOFFS_A` (`core/boltz/metrics/metrics/site_plddt.py`), and a new one is calculated on the next run.
- **Meaning.** How well the model knows the pocket. The global score also contains parts that have nothing to do with the active site (for example a disordered domain), so it can differ from the local one; the local scores take only the surroundings of the ligand. A low pLDDT around the active site means the model is unsure about the side-chain and backbone positions that decide recognition; a high one means the environment is well defined. The cutoffs give different views: 6 A is the contact shell plus its neighbours, 8 A the second shell, 12 A the wider surroundings of the pocket.
- **Notes.** pLDDT is the model's own confidence, not an error: it says where the prediction is certain, not that it is right. Boltz's other global averages with per-residue or per-pair values (`complex_pde`, `complex_ipde`, the PAE matrix) cannot be made local, because only the global numbers are imported, not the matrices.

## 5. B. Contacts of the ligand with the pocket

A **contact** is a protein residue with any heavy atom within **4.0 A** of a ligand atom. That is the range of van der Waals contacts between carbon, nitrogen and oxygen (the sum of their van der Waals radii is 3.1 to 3.4 A; interactions are still significant out to about 4 A). Contacts are counted
as residues, not atoms, so a residue that touches with many atoms counts once. Only the protein chains count (not the tRNA).

### `ligand_pocket_contacts`
- **Technical.** Residues within 4 A of any atom of the whole ncAA-AMP of the first site; the residues are in the detail (`A:123 TYR`).
- **Meaning.** The size of the pocket's shell around the ligand. Dominated by the adenylate, which is large and the same for every substrate.
- **Notes.** It is exactly the union of the residues near the three parts of the ligand (a test checks it).

### `sidechain_pocket_contacts` and `adenylate_pocket_contacts`
- **Technical.** The same contact, calculated separately for the side chain and for the adenylate, mean over both sites; the side-chain residues of each site are in the detail.
- **Meaning.** The adenylate sits in the conserved ATP/AMP-binding region of the class II core and is the anchor; its contacts say whether the anchor sits as it should. The side-chain contacts are where the specificity is: the ncAA is recognised by the residues around its side chain, and PylRS variants differ at a handful of pocket positions. How many residues enclose the side chain is a coarse measure of how snugly the pocket is built around it.
- **Notes.** They depend on the size of the ligand part (a bigger side chain touches more residues).

### `sidechain_pocket_clashes`
- **Technical.** The same residue count as `sidechain_pocket_contacts` with the cutoff **2.9 A** (`CLASH_CUTOFF_A` in `sites.py`) instead of 4.0 A, for the ncAA side chain, mean over both sites; the residues of each site are in the detail.
- **Meaning.** The residues that come closer to the side chain than carbon and other apolar atoms normally do (the van der Waals contact distance of two carbons is about 3.4 to 3.7 A; sterically overlapping atoms are closer than about 3 A). A count above 0 flags a side chain that is pressed into the protein. **It is not a pure clash count:** a hydrogen bond between an N / O of the side chain and an N / O of the protein is 2.6 to 3.2 A long, so a well-made hydrogen bond is counted too; read it together with `sidechain_polar_contacts` and the PLIP hydrogen bonds. The cutoff is a choice, not a physical constant.
- **Notes.** The cutoff is stored in `boltz_metric.parameters` as `clash_cutoff_a` (the contact cutoff is `cutoff_a`).

### `sidechain_atom_contacts`
- **Technical.** The number of pairs (side-chain heavy atom, protein heavy atom) within 4 A, mean over both sites; the closest distance of each site is in the detail.
- **Meaning.** A measure of the **packing density** around the side chain: the sum of its van der Waals contacts. The dispersive (London) attraction that holds a hydrophobic side chain in a pocket grows with the number and quality of such contacts, so more pairs means more complementary surface. The closest distance shows steric clashes (values far below about 3 A are overlaps).
- **Notes.** It grows with the size of the side chain.

### `sidechain_contacts_aromatic`, `_aliphatic`, `_polar`, `_charged`
- **Technical.** The residues counted by `sidechain_pocket_contacts`, in four disjoint classes, mean over both sites: aromatic F, W, Y, H; aliphatic A, V, L, I, M, P, G, C; polar S, T, N, Q; charged D, E, K, R. They add up to `sidechain_pocket_contacts` exactly. A residue that is none of the 20 amino acids makes the structure fail.
- **Meaning.** What *kind* of environment holds the side chain. Aromatic residues pack against aromatic or alkyl groups (pi-stacking, CH-pi, cation-pi for amines); aliphatic residues give a hydrophobic cage (the hydrophobic effect and dispersion); polar residues can form hydrogen bonds with carbamate, amide or hydroxyl groups of the ncAA; charged residues give electrostatic interactions or salt bridges (and, buried, a cost if unpaired). A variant that mutates one of these positions changes the class composition.
- **Notes.** Histidine is counted as aromatic (not as charged), glycine and cysteine as aliphatic. All four are small integers; they are coarse.

## 6. C. Burial and packing of the side chain

### The surface calculation (`sidechain_buried_area_*`, `sidechain_buried_fraction`)
- **Technical.** Solvent-accessible surface area by the Shrake-Rupley method (`core/boltz/metrics/surface.py`): each atom is a sphere of its van der Waals radius (Bondi: C 1.70, N 1.55, O 1.52, P and S 1.80, Cl 1.75, Br 1.85, I 1.98, F 1.47, Mg 1.73 A; the same table and the same 200 evenly spread points per sphere as Biopython's `ShrakeRupley`, which a test compares with atom by atom) grown by a **1.4 A water probe**; the accessible area is the share of the points that no other atom hides. The area of each *side-chain* atom is calculated twice: **isolated** (only the rest of the ncAA-AMP around it, i.e. how exposed the side chain is by itself) and **in the pocket** (the protein, the tRNA and the Mg2+ ions around it as well). What the pocket hides is the difference. It is summed over the **apolar** atoms (C, S, halogens) and the **polar** atoms (N, O). The fraction is the total hidden area over the isolated area.
- **Meaning.** Burying a hydrophobic surface away from water is the main driving force for ligand binding (the hydrophobic effect; as a rule of thumb each A^2 of apolar surface buried is worth a few tens of cal/mol). Burying a *polar* surface is not free: the atoms lose their interactions with water and must be paid back by hydrogen bonds to the protein (see section 7). So the two areas are read separately: buried apolar area is the expected signature of a well-accommodated side chain; buried polar area is neutral to costly depending on its partners.
- **Notes.** Heavy atoms only, no hydrogens: the absolute areas are not comparable with numbers from programs that include hydrogens or use united-atom radii. The side chain is measured *as part of the ncAA-AMP*, so atoms close to the backbone are partly hidden by the ligand itself even before the pocket.

### `sidechain_buried_area_apolar` and `sidechain_buried_area_polar`
- **Technical.** The hidden area in A^2 of the apolar and of the polar side-chain atoms, as above, mean over both sites. A side chain without N or O has 0 polar area.

### `sidechain_buried_fraction`
- **Technical.** (apolar + polar hidden area) / isolated area of the side chain; 0 in the degenerate case that nothing of the side chain is accessible even alone. The isolated area of each site is in the detail.
- **Meaning.** Whether the side chain is inside the protein (close to 1) or sticks out into the solvent or the tRNA-binding region (lower).

### `sidechain_free_volume`
- **Technical.** The empty, enclosed space around the side chain (`core/boltz/metrics/cavity.py`). A grid with a 0.75 A spacing (a lattice at multiples of the spacing, so the same structure always gives the same number) covers the space within 5 A of the side-chain atoms. A grid point counts when (1) **it is empty**: a 1.4 A probe centred there overlaps no atom (protein, tRNA, Mg2+ or the ligand itself; every distance to an atom is at least its radius plus 1.4 A), and (2) **it is enclosed**: at least 10 of 14 rays from it (the 6 axis directions and the 8 cube diagonals) hit an atom within 10 A (sampled every 1 A, atoms count within 1.6 A of a sample). The volume is the number of points times the volume of a cell, mean over both sites.
- **Meaning.** A measure of how well the pocket fits the side chain. A side chain that fills the pocket has no room left (a small value); one in a pocket that is too big leaves a void: the ligand can rattle (an entropic cost on binding) and the interactions with the wall are weaker, because dispersion falls steeply with distance. Water molecules, which the model does not place, would sit in such a void. Without the enclosure condition the solvent outside the pocket would count.
- **Notes.** All parameters are choices made without calibration (a probe-based cavity is sensitive to them); they are stored in `boltz_metric.parameters`, and changing one means raising the `version`.

## 7. D. Polar fit of the side chain

Without hydrogens a hydrogen bond cannot be seen directly; the metrics use a **distance proxy**. A *polar atom* of the side chain is an N or O atom that RDKit's base feature definitions (`BaseFeatures.fdef`) call a hydrogen-bond donor or acceptor (e.g. a carbamate carbonyl oxygen, an amide N-H, a phenol OH). That rule leaves out the azide, the nitro group and the carbon-bound halogens, so a side chain that has no other N or O atom (Phe, the halophenylalanines, an azide or a nitro group alone, ...) has **no polar atom** and gets 0 for both metrics by construction. A *partner* is a nitrogen or oxygen atom of the protein within 3.5 A (the hydrogen-bond donor-acceptor distance is 2.6 to 3.3 A; 3.5 A leaves tolerance for a model without hydrogens).

### `sidechain_polar_contacts`
- **Technical.** The number of pairs (polar side-chain atom, protein N or O atom) within 3.5 A, mean over both sites. `n_polar` (the number of polar atoms of the side chain) is in the detail.
- **Meaning.** The potential hydrogen bonds the pocket offers to the ncAA. Hydrogen bonds to a carbamate, amide or hydroxyl of the side chain contribute to the specificity of the recognition and orient the side chain; a pocket that offers none for a polar side chain recognises it by shape alone.
- **Notes.** A pair is not a bond: it does not check the angle, nor whether both atoms are acceptors (two acceptors repel) or donors.

### `sidechain_unsatisfied_polar`
- **Technical.** The number of polar side-chain atoms that are **buried** (at most 20 % of their isolated accessible surface is left in the pocket, from the same surface calculation as section 6) and have **no partner** within 3.5 A, mean over both sites.
- **Meaning.** Moving a polar atom from water into the protein interior removes its hydrogen bonds with water; if the protein does not replace them, the atom pays the desolvation cost without a gain (a buried unsatisfied hydrogen-bond group typically costs a few kcal/mol, which is large next to the total binding free energy of a ligand). Unsatisfied buried polar atoms are a classic sign of a poor fit, in structure prediction as in design.
- **Notes.** A buried atom with no N/O partner may still be satisfied by the *backbone C-H*, by water (not modelled), by the tRNA, or by a hydrogen bond the 3.5 A rule misses. The result is a flag to look at, not a verdict.

## 8. E. Reproducibility across seeds

Boltz-2 is stochastic (a diffusion model): each of the seeds of a job gives a different structure. How much they differ is a measure of **model uncertainty**, not of the flexibility of the real molecule: a prediction on which all seeds agree is not necessarily right, but one on which they disagree is not well determined.

### `seed_ca_rmsd`
- **Technical.** Pair metric. The C-alpha RMSD (root mean square deviation after the best rigid superposition) of the protein chains between every two seeds; residues with a pLDDT below 50 in either structure are left out, because the low-confidence regions would dominate. Each pair of seeds is one value; the pair statistics are over them.
- **Meaning.** Whether the seeds agree on the **fold and the relative arrangement of the protomers**. A large value means an unstable prediction (for example a different dimer arrangement or domain position).

### `sidechain_pose_rmsd`
- **Technical.** Pair metric. For every two seeds and each of the two sites: the structures are superposed on the confident (pLDDT of at least 50) C-alpha atoms of **the protein chain of that site** (not of the whole dimer, so a different dimer arrangement is not mistaken for a moving ligand), and the heavy-atom RMSD of the side chain is taken. It is **symmetry-aware**: the atoms of the second structure may be renamed by any symmetry of the molecule (a flipped phenyl ring, the methyls of a tert-butyl group; found as the automorphisms of the aminoacyl-AMP that leave every atom outside the side chain in place and respect chirality), and the best naming counts. A flipped ring is therefore no move. With five seeds each pair gives 10 pairs x 2 sites = 20 values.
- **Meaning.** Whether the model puts the side chain in the same place every time. A pocket that holds the ncAA in one orientation gives a consistent answer; a pocket that does not hold it (an ncAA that does not fit, or fits in several ways) gives a different answer in each seed. It is the seed-to-seed variation of the single most informative part of the structure.
- **Notes.** A pair with only one prediction has no value.

## 9. F. Catalytic geometry

The second step needs three things from the structure: the nucleophile close to and on the right side of the acyl carbon, and the phosphate that is the leaving group held by Mg2+. The metrics ask whether the modelled complex looks like that. They use the three atoms of the ligand found by the split into parts (the acyl carbon, the carbonyl oxygen, the phosphorus) and the terminal tRNA residue (the last residue of each tRNA chain; A76).

### `acyl_a76_oxygen_distance`
- **Technical.** The distance from the acyl carbon of the ncAA-AMP to the nearer of the O2' and O3' oxygens of the last residue of a tRNA chain, the nearest over the tRNA chains (so both tRNAs of the dimer are tried, and an O3' of an inner residue never counts), mean over both sites; which oxygen is nearer is in the detail.
- **Meaning.** The distance of the attack. The nucleophilic oxygen has to approach the carbonyl carbon; the forming bond is roughly 2 A long in the transition state and the van der Waals contact distance is about 3.2 A. A distance of 3 to 4 A is a near-attack conformation; much more means the 3' end is not in the active site (the tRNA is not positioned for the transfer). Class II synthetases generally aminoacylate the 3'-OH of A76 (the aminoacyl group can move between the 2' and 3' hydroxyls afterwards), which is why both oxygens are considered.
- **Notes.** A distance shorter than 3.2 A means the model puts the oxygen inside the van der Waals contact; the model was not trained for the transition state, and the position is not a reaction coordinate.

### `acyl_attack_angle`
- **Technical.** The angle at the acyl carbon between that nearer oxygen and the carbonyl oxygen, in degrees (0 to 180), mean over both sites.
- **Meaning.** The direction of the attack on a carbonyl. A nucleophile attacks the carbonyl carbon from above the plane of the carbonyl, at about **107 degrees** to the C=O bond (the Burgi-Dunitz angle: the direction that maximises overlap with the antibonding pi orbital of the carbonyl while avoiding the lone pairs of its oxygen). An angle far from it (below 80, or above 130) means the oxygen is in contact but not oriented for the attack.

### `mg_bound_sites`
- **Technical.** The number of the two sites (0 to 2, a **count**) with a Mg2+ within **5 A** of the phosphorus of the ncAA-AMP. Each site looks at the nearest Mg2+ of the whole structure, whichever Mg chain it is in, because the ion in chain 0 can sit at the other site (the chain index does not say which site an ion belongs to). The distance of the nearest ion of each site is in the detail; a structure without Mg2+ gives 0. It is a count and not a mean because the distance has failure modes (a few A when bound, tens of A when the ion is elsewhere), and the mean of the two means nothing.
- **Meaning.** Synthetases bind Mg2+ through the phosphate oxygens of ATP (class II enzymes typically use several ions) and an ion stays near the phosphate of the aminoacyl-adenylate; the divalent ion neutralises the negative charge of the phosphate and positions it, which holds the leaving group in place for the attack. The Boltz input has one Mg2+ per protomer. An ion more than 5 A away has left the active site: the model did not place it where the chemistry needs it.
- **Notes.** The structures contain no water, so a water-mediated ion is seen at a larger distance than a direct contact.

## 10. G. PLIP interactions

Sixteen metrics from **PLIP** (Protein-Ligand Interaction Profiler, with Open Babel), a tool that finds the non-covalent interactions of a ligand with a protein from the geometry. They are a category of their own: every name starts with `plip_`, and they are a separate group ("PLIP interactions") in the feature chooser of the analysis page and a separate fold on the dashboard (`core/boltz/metric_groups.py`). What PLIP is given and how an interaction is attributed to the side chain is in `core/boltz/metrics/plip_runner.py`.

How it is run. For each of the two active sites PLIP gets the **protein chains and one ncAA-AMP** (the other site's ligand, the tRNA and the Mg2+ ions are left out; the tRNA would be handled as a 1,500-atom ligand and take minutes, and PLIP's metal analysis looks at metals that belong to the ligand, which the Mg2+ is not). Open Babel adds the hydrogens and perceives the bonds, aromatic rings and charges from the coordinates (there are none in the .cif), and PLIP applies its default distance and angle limits. An interaction counts for the **side chain** when at least one of its ligand atoms is a side-chain atom (the parts are those of section 1); the counts of the whole ligand include the adenylate and the backbone, which are the same in every pair. All 16 are the mean over the two sites, counts (0 is a value), forms `amp` only, calculated from one PLIP run per site that all 16 share. A PLIP count is per pair of atoms or groups, so one residue can give several (a Phe ring stacking with both rings of adenine counts twice).

| Metric | What is counted |
|---|---|
| `plip_hbonds`, `plip_sidechain_hbonds` | hydrogen bonds (distance and angle at the added hydrogen), the ligand as donor or as acceptor |
| `plip_hydrophobic`, `plip_sidechain_hydrophobic` | hydrophobic contacts: pairs of apolar carbon atoms within 4 A |
| `plip_pi_stacking`, `plip_sidechain_pi_stacking` | stacked aromatic rings (parallel or T-shaped, with limits on distance, angle and offset) |
| `plip_pi_cation`, `plip_sidechain_pi_cation` | an aromatic ring and a charged group (a ring of the ligand with Lys / Arg, or a charged ligand group with an aromatic residue) |
| `plip_salt_bridges`, `plip_sidechain_salt_bridges` | oppositely charged groups within 5.5 A |
| `plip_halogen_bonds`, `plip_sidechain_halogen_bonds` | a halogen of the ligand and an N / O acceptor, with the angles |
| `plip_interactions`, `plip_sidechain_interactions` | the six types together |
| `plip_interacting_residues`, `plip_sidechain_interacting_residues` | protein residues in at least one interaction |

- **Meaning.** The older contact metrics count what is *near* (distance cutoffs); PLIP asks whether the neighbours are *interacting* by the geometry that makes an interaction worth something: a hydrogen bond needs a donor, an acceptor and an angle, a stack needs two rings, a salt bridge needs two charges. So `plip_sidechain_hbonds` is a stricter version of `sidechain_polar_contacts`, and `plip_sidechain_hydrophobic` a chemically specific version of the apolar part of the contact counts.
- **Notes.** A type that does not occur for any structure of a selection (for example a halogen bond when no side chain has a halogen in reach, or a salt bridge of a neutral side chain) is constant there; the analysis page leaves out a constant feature.
- **Limits.** The hydrogens, bond orders and charges are Open Babel's guesses from a predicted geometry (no water, no protonation states from the protein environment); the tRNA and the Mg2+ ions are not part of the receptor, so a contact that is bridged by Mg2+ is not seen; PLIP's thresholds are its defaults, not tuned to this system. The count of a type grows with the size of the side chain, like the contact counts (section 11).
- **Software.** `plip` (PLIP 3.0.1, brings Open Babel 3.2.1) is a dependency; its Open Babel build has no InChI support, which PLIP asks for, so `plip_runner.py` makes Open Babel return an empty InChIKey (nothing else uses it). Do not add `openbabel-wheel`: it overwrites the same package. PLIP and Open Babel are GPL licensed.

## 11. How the metrics relate

- **Exact identities.** The four residue classes add up to `sidechain_pocket_contacts`. `sidechain_buried_fraction` = (apolar + polar area) / the isolated area (in its detail). The residues near the backbone, the side chain and the adenylate together are those of `ligand_pocket_contacts` (site 0). `sidechain_unsatisfied_polar` uses the surface of `sidechain_buried_area_*`; `mg_bound_sites` does not depend on the tRNA, the other two catalytic metrics do. `plip_interactions` is the sum of the six types.
- **Size-dependent by construction** (they count or sum over atoms or residues of the side chain): `sidechain_pocket_contacts`, `sidechain_atom_contacts`, the class counts, `sidechain_buried_area_*`, the polar counts, the side-chain PLIP counts.
- **Overlapping.** `plip_sidechain_hbonds` and `sidechain_polar_contacts` both measure polar contacts (PLIP with angles and hydrogens, the other by distance); `sidechain_pocket_clashes` is a closer cutoff of `sidechain_pocket_contacts`; the PLIP counts of the whole ligand include the adenylate, which is the same in every pair.
- **Confidence and validity metrics:** `ligand_plddt`, `site_plddt_*`, `posebusters_*`, `seed_ca_rmsd`, `sidechain_pose_rmsd` and `mg_bound_sites` describe how reliable or how complete the predicted structure is rather than a property of the pocket.

## 12. Limits of the method

1. **A prediction, not a measurement.** Boltz-2 is a learned model; the metrics describe the model's structure, and a confident wrong pose gives confident wrong metrics.
2. **No hydrogens, no water, no protonation states, no charges beyond the formal charges of the SMILES.** Hydrogen bonds, electrostatics, desolvation and entropy are approximated by distance and surface counts or not at all (the PLIP metrics add hydrogens with Open Babel, which guesses them).
3. **The seeds are replicates, not independent evidence;** the predictions of a pair belong together.
4. **The activity assay measures more than the pocket:** expression, tRNA charging in vivo, competition with canonical amino acids and toxicity.

## 13. Calculating the metrics and how the app uses them

- **Calculate.** `uv run python scripts/compute_boltz_metrics.py [--dry-run] [--metric NAME[,NAME]] [--campaign NAME] [--workers N]`, or the Admin task "Calculate Boltz structure metrics" (fields: metric, campaign, limit, workers; with a dry run and a confirmation). Only what is missing or out of date is calculated (a metric that is not stored, structures without a value, pairs whose predictions changed, everything of a metric whose `version` was raised); values are committed in batches, so an interrupted run continues. The calculation runs in worker processes; the database is read and written in the main process only. About 0.15 to 0.3 s per structure for the site metrics (PoseBusters and PLIP are slower), a pair metric about 1.3 s per pair of five seeds.
- **Stored** (`core/models/boltz.py`): `boltz_metric` (one row per metric: name, description, unit, level, version, parameters), `boltz_structure_metric` (the value and the `detail` JSON of each structure metric per structure) and `boltz_pair_metric` (only for pair metrics, one row per pair of predictions - synthetase / substrate pair, campaign, substrate form and oligomeric state, which are not columns of the row but those of the jobs of its linked structures (`boltz_pair_metric_structure`; `core/boltz/pair_keys.py`): the mean, SD, minimum and maximum of the values the metric calculated for the pair; a structure metric has no pair rows). A new metric is a new row, not a new column; no migration.
- **Dashboard.** The home page reads the metric tables directly (nothing is copied): a metric appears on the dashboard and in the analysis dataset as soon as it is calculated. The dashboard draws one histogram per metric, in a folded section that is read only when it is opened (the whole screen has over a million metric values); the `plip_*` metrics are drawn in their own fold ("PLIP interactions"). The histograms can be stacked by an attribute of the pair (the colouring in the sidebar). The score of the pair graphs is chosen among the Boltz scores, not among the metrics.
- **Analysis page.** The feature chooser lists the Boltz scores and the registered structure metrics (from `boltz_metric`) and the pair metrics, in groups: scores, structure metrics, PLIP interactions, pair metrics (`GROUPS` in `core/analysis/dataset.py`; a metric's group and readable label come from its name, `core/boltz/metric_groups.py`). The values of a pair are the structure metrics (`boltz_structure_metric`) averaged over the pair's predictions and the pair metrics from `boltz_pair_metric`. A feature that fewer than half of the pairs have is left out, then the pairs that lack one of the remaining features are left out, and a feature that is constant is dropped; the page says how many. The features are then standardised for the PCA and set against the measured activity (`docs/app.md`).
- **Add a metric.** A module in `core/boltz/metrics/metrics/` with a function decorated by `@structure_metric` or `@pair_metric`, imported in `metrics/__init__.py`. Follow the conventions of section 2, define counts and areas rather than ratios that can be undefined, and describe it in this file. A metric whose name starts with `plip_` joins the PLIP group.
- **Change the method of a metric.** Raise its `version` (the old values are dropped and recalculated on the next run) and update its entry here.
