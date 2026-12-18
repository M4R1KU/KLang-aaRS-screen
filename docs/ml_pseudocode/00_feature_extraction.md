# Feature extraction (shared by logistic regression, gradient boosting and the MLP)

Pseudocode of how the table of pairs, the label, the train/test split, the cross-validation folds and the feature columns are made.
Reference implementation: `outputs/baselines/run_baselines.py` (class `Data`, `load_data`, `folds_for`), `core/analysis/dataset.py`
(`build_dataset`), `outputs/baselines/make_split.py`, `outputs/baselines/compute_pockets.py`, `compute_esm.py`, `compute_esm_scores.py`.
This file says what is done, not what comes out.

## Third-party libraries

| Library | Used for |
|---|---|
| SQLAlchemy (or the standard `sqlite3`) | reading the database |
| numpy | arrays, one-hot encoding, random generators, interpolation |
| pandas | tables for results and exports |
| RDKit | substrate descriptors from SMILES: `Chem.MolFromSmiles`, `Descriptors.MolWt`, `Crippen.MolLogP`, `rdMolDescriptors.CalcTPSA` / `CalcNumRotatableBonds` / `CalcNumAromaticRings` / `CalcNumRings` / `CalcNumHBD` / `CalcNumHBA`, `Chem.GetFormalCharge` |
| scikit-learn | `sklearn.decomposition.PCA` |
| PyTorch + Hugging Face `transformers` | ESM-2 embeddings and mutation scores: `AutoTokenizer`, `EsmModel`, `EsmForMaskedLM` (weights `facebook/esm2_t33_650M_UR50D`), `torch.log_softmax` |
| gemmi | reading the Boltz structures for the pocket residues: `gemmi.read_structure`, `gemmi.NeighborSearch` |

## Inputs

- SQLite database (read only):
  - measurements: `well_measurement` (`relative_to_wt`, `in_analysis_set`), `plate_well` (`role`, `synthetase_id`), `run` (`substrate_id`)
  - Boltz predictions: the `boltz_job` / `boltz_prediction` / `boltz_structure` tables (the top-ranked structure of every prediction, with its scores), the structure metrics (`boltz_structure_metric`) and the
    pair-level metrics (`boltz_pair_metric`)
  - synthetases: `synthetase`, `parent_scaffold`, `synthetase_mutation` (position, mutant residue), `synthetase_loop_replacement`,
    `synthetase_group_member`, `synthetase_sequence`
  - substrates: `substrate` (SMILES of the free ncAA, parent amino acid)
- Boltz structure files (`.cif.gz`) of the ncAA-AMP dimer predictions, only for the pocket residues
- ESM-2 model weights (downloaded once)

## Outputs

One **pair table**: one row per (synthetase, substrate) pair, with
- identifiers: synthetase, substrate, scaffold, independent group
- `activity` (best measured, relative to the same-plate sfGFP WT) and `hit` (0/1)
- `is_test` (the locked 20%) and, for the development pairs, the fold number of every cross-validation scheme and repeat
- feature blocks (below), which are combined into **feature sets**

Everything is computed once, without any label, except `hit` itself.

---

## 1. The pairs and the label

```
pairs = every (synthetase, substrate) with
          - a job in the Boltz screen: campaign euler, substrate form "ncAA-AMP", oligomeric state "dimer", not outdated
          - at least one measurement with in_analysis_set = 1 on an assigned-construct well   # the flag decides what counts as a measurement

activity[pair] = MAX over its measurements (in_analysis_set = 1) of relative_to_wt           # "best" aggregation, not the mean
hit[pair]      = 1 if activity[pair] >= 0.1 else 0                                           # 0.1 x the same-plate sfGFP WT
```

Drop a pair that lacks any kept Boltz feature (none were lost in practice). Drop a feature that fewer than half of the pairs have, or that is the same in every pair.

## 2. Structure features (about 50 columns, "structure")

These come from the Boltz predictions, one value per prediction, so they must be **averaged over the predictions (seeds) of the pair**:

```
for each pair:
    predictions = all Boltz predictions of the pair (5 seeds)
    for each score   in [ligand ipTM, ipTM, confidence, complex pLDDT, PDE, iPDE, affinity value, binder probability]:
        feature[score] = mean over predictions
    for each metric  in the structure metrics (catalytic geometry, ligand pLDDT, pocket contacts, burial, free volume, PoseBusters,
                         PLIP interactions, ...):
        feature[metric] = mean over predictions
    feature[seed_ca_rmsd], feature[sidechain_pose_rmsd] = pair-level agreement of the seeds (already one value per pair, mean over jobs)
```

No scaling here. Scaling is done inside each model (see the model files) with statistics of the training pairs only.

## 3. Independent synthetase groups (needed by the split and the folds)

Synthetases that are the same, equivalent in the lab, or share an active site must never be on both sides of a split.

```
groups = union-find over synthetases
for each row of synthetase_group_member:   union all members of one group
for each set of synthetases with an identical stored sequence:   union them
group_id[synthetase] = root of its set
```

## 4. The locked 80/20 split (done once, then read-only)

```
rng = random generator with a fixed seed
for each parent scaffold:
    groups_of_scaffold = groups whose first synthetase belongs to the scaffold      # a group is assigned to one scaffold
    n_test = round(0.2 * number of groups);  at least 1 if the scaffold has >= 4 groups
    test_groups += rng.choice(groups_of_scaffold, n_test)       # without replacement
is_test[pair] = group_id[synthetase of pair] in test_groups
save the list of test synthetase ids to a file and make it read-only
```

All model selection, tuning, feature-set comparison and importance analysis uses `is_test == 0` pairs only. The test pairs are scored once at the very end.

## 5. Cross-validation folds (development pairs only)

Two schemes answer two questions. Both keep related rows together.

```
scheme "new synthetase":   (repeat R times with different seeds)
    shuffle the independent groups with seed(repeat)
    deal them round-robin into 5 folds                    # all pairs of a group (all substrates) land in the same fold
    fold k: test = pairs of the groups in fold k, train = all other development pairs
scheme "new substrate":    leave one substrate out
    fold s: test = all pairs of substrate s, train = pairs of the other substrates
```

A random split of pairs is NOT used for model selection: the same synthetase and substrate would be in training and test.

## 6. Feature blocks

### 6a. Synthetase mutations (about 90 + 8 columns, "mutations")

```
for each synthetase: tokens = { f"{position}{mutant_residue}" for every mutation }          # e.g. "313A"; the wild-type residue is not part of the token
                     tokens += { f"loop{start}-{end}:{motif}" for every loop replacement }
support[token] = number of synthetases (with a measured pair) that have the token
columns = tokens with support >= 4                                                           # rarer tokens get no column
row of a synthetase = [ 1 if token in tokens else 0  for each column ]
                      + one-hot of the parent scaffold                                       # positions are numbered per scaffold
                      + number of mutations of the synthetase (integer, counts all mutations, also the rare ones)
```

The row of a pair is the row of its synthetase (the same for all substrates).

### 6b. Substrate chemistry (about 14 columns, "chemistry")

```
for each substrate: mol = parse the SMILES of the free ncAA (RDKit)
    numbers = [molecular weight, heavy atoms, logP, polar surface area, rotatable bonds, aromatic rings, rings,
               number of halogens, formal charge, H-bond donors, H-bond acceptors]
    + one-hot of the parent amino acid (phenylalanine / lysine / cysteine / ...)
```

The row of a pair is the row of its substrate.

### 6c. Substrate-centred structure ("structure, substrate-centred", 50 columns)

```
for each substrate s:
    centred[pairs of s] = structure[pairs of s] - column means of structure over all pairs of s
```

Removes what is the same for every synthetase with the same ncAA; only differences between synthetases are left. No label is used, so it is computed once for all pairs.

### 6d. ESM-2 embeddings of the synthetase

```
for each synthetase (stored full sequence):
    tokens = tokenizer(sequence)                       # <cls> residues <eos>
    hidden = EsmModel(tokens).last_hidden_state
    embedding = mean of hidden over the residue tokens only (leave out <cls> and <eos>)      # 1280 numbers
ESM (16 columns)               = first 16 principal components of the embeddings of all synthetases        # PCA, fitted on sequences, no label
ESM within scaffold (16)       = the same after subtracting the mean embedding of the synthetase's scaffold from each embedding
```

The first components are almost only the scaffold; the scaffold-centred version keeps what the mutations change.
The row of a pair is the row of its synthetase. The "all dimensions" variant uses the 1280 numbers directly.

### 6e. Pocket and mutated-site embeddings (optional)

```
pocket residues of a synthetase:
    take up to 6 Boltz structures of the synthetase (different substrates)
    in each, residues of either protein chain with any atom within 5 A of an atom of the ncAA-AMP chains     # gemmi NeighborSearch
    keep residues that qualify in at least half of the structures
pocket embedding        = mean of the ESM residue vectors at the pocket residues
mutated-site embedding  = mean of the ESM residue vectors at the positions the synthetase mutates (pocket vector if it has none)
(the position of a mutation is a position of the scaffold numbering: check that the mutant residue is found at that position of the stored
 sequence; for the E7 chimera the numbering is shifted by a constant that is found from the mutations)
```

### 6f. ESM mutation scores (optional, 9 columns)

```
for each mutation (position, wild-type residue, mutant residue) of a synthetase:
    sequence = the synthetase's own sequence with the residue at the position replaced by the mask token
    log_p = log-softmax of the masked-language-model logits at that position            # EsmForMaskedLM
    score = log_p[mutant residue] - log_p[wild-type residue]
per synthetase: sum, mean, minimum, maximum of its scores, number of scores below -2,
                sum and minimum over mutations in the pocket, sum and minimum over the others          (0 if no mutations)
```

### 6g. Identity columns (references only)

```
one-hot of the substrate id (columns = substrates), one-hot of the synthetase id
```

Used for the baselines "substrate hit rate" and "synthetase hit rate". For a held-out substrate or synthetase the row is all zeros.

## 7. Feature sets

| Name | Columns |
|---|---|
| structure | section 2 (50 columns) |
| structure, substrate-centred | 6c (50) |
| everything | structure + mutations (6a) + chemistry (6b) = about 160 |
| everything + ESM | everything + ESM (6d, 16 PCs) |
| ESM within scaffold, pocket ESM, mutated-site ESM, ESM scores | 6d / 6e / 6f, alone or added to mutations / everything |

The final comparison used "everything" for gradient boosting and the MLP and "everything + ESM" for logistic regression
(each family's best feature set in the development cross-validation).

## 8. Checks worth building in

- no synthetase and no independent group on both sides of a split (assert on the sets of ids)
- shuffle the labels and repeat everything: every score must be at chance (0.5 AUC) - catches leakage
- count pairs, hits and substrates after every filter and compare with the database
- a substrate without any hit (or without any non-hit) contributes nothing to the AUC inside substrate; skip it there
