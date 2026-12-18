# Gradient boosting

Pseudocode for training, evaluation (ROC) and feature importance. Features, labels, split and folds: see `00_feature_extraction.md`.
Reference implementation: `outputs/baselines/run_baselines.py` (`make_model`, `fit_predict`, `evaluate`, `strata_auc`),
`outputs/baselines/run_importance.py` (permutation importance and family ablation), `outputs/baselines/final_test_models.py`,
`outputs/baselines/plot_roc.py`.

## Third-party libraries

| Library | Used for |
|---|---|
| scikit-learn | `sklearn.ensemble.HistGradientBoostingClassifier`, `sklearn.metrics.roc_curve`, `sklearn.metrics.roc_auc_score` |
| numpy | arrays, `np.interp`, random generators, percentiles |
| pandas | reading / writing result tables |
| matplotlib | the ROC and importance figures |
| joblib (optional) | running folds / repeats in parallel |

## Inputs

- the pair table of `00_feature_extraction.md`: feature matrix `X` (feature set "everything" in the final comparison: structure + mutations + chemistry),
  label `hit`, `substrate`, `synthetase group`, `is_test`, fold numbers
- hyper-parameter choices (fixed in advance, not tuned on held-out data): tree depth, number of boosting rounds, learning rate, minimum pairs per
  leaf, L2 penalty, class weighting, random seed (the values are in `make_model` of `run_baselines.py`)

## Outputs

- cross-validation: out-of-fold probability of a hit for every development pair, scores per scheme and repeat (AUC, AUC inside substrate,
  precision in the top 5%)
- final model trained on all development pairs; probabilities for the test pairs
- ROC curves (all test pairs; inside substrates; per substrate), AUC with 95% interval
- importance tables: permutation importance per feature and per family, family ablation scores

---

## 1. Training

### 1.1 Model

```
model = HistGradientBoostingClassifier( shallow trees, a modest number of rounds with a small learning rate,
                                        minimum pairs per leaf, L2 penalty, class_weight = "balanced", fixed random seed )
```

Important transformations:
- **no scaling needed**: trees are invariant to monotone transformations of a column; the raw feature values are used
- columns that are constant in the training pairs are dropped (they carry nothing)
- **class weights balanced** (hits are about 6-8% of the pairs): the output is a ranking score, not a calibrated probability
- the binary mutation columns, the one-hot scaffold columns and the substrate descriptors let trees build interactions (for example
  "substrate is large AND mutation at 313 present") which a linear model cannot
- the model sees NO substrate or synthetase id; "everything" has the synthetase and substrate described by features only
- missing values: none are expected (incomplete pairs are removed when the table is made)

### 1.2 Cross-validation (model and feature-set selection, development pairs only)

```
for scheme in ["new synthetase" (repeated with several seeds), "new substrate"]:
    for each repeat:
        p = empty array over development pairs ; fold = empty array
        for (train, test), k in folds(scheme, repeat):
            drop constant columns of X[train]
            model = HistGradientBoostingClassifier(...)
            model.fit(X[train][:, kept], hit[train])
            p[test]  = model.predict_proba(X[test][:, kept])[:, 1]
            fold[test] = k
        scores(p, hit, substrate, fold)            # section 2
average the scores over the repeats and report the standard deviation
```

Choose the feature set (and the model family) from these scores only. Shuffling the labels once and re-running must give AUC 0.5.

### 1.3 Final model

```
train = all development pairs (is_test == 0)
model.fit(X[train], hit[train])
p_test = model.predict_proba(X[test])[:, 1]       # once, at the very end
```

---

## 2. Evaluation (ROC)

### 2.1 Which pairs may be compared

Predictions of different folds come from different models and their scales differ. Compare pairs only within the same fold (for the final test there
is one model, so all test pairs may be compared).

### 2.2 ROC of all pairs

```
fpr, tpr, thresholds = roc_curve(hit[pairs], p[pairs])        # sklearn
auc = roc_auc_score(hit[pairs], p[pairs])
```

For cross-validation do this per fold and average the AUCs with the weight (number of hits x number of non-hits) of the fold.

### 2.3 AUC and ROC inside substrate

The question "which synthetase works for THIS ncAA" compares only pairs of the same substrate (and the same fold).

```
def stratified_auc(hit, p, strata):                           # strata = (fold, substrate)
    num = den = 0
    for each stratum with at least one hit and one non-hit:
        w = n_hits * n_non_hits
        num += roc_auc_score(hit[stratum], p[stratum]) * w
        den += w
    return num / den

grid = 201 equally spaced false-positive rates between 0 and 1
curve_inside = 0
for each substrate (with both classes):
    fpr, tpr = roc_curve(hit[substrate], p[substrate])
    curve_inside += w * np.interp(grid, fpr, tpr)
curve_inside /= sum of w                                       # the area under it equals stratified_auc
```

Also computed: precision in the top 5% = share of real hits among the 5% highest-scored pairs of each fold (ties broken at random), with the hit rate of the
fold as the chance level.

### 2.4 Confidence interval for the test set

The pairs of one synthetase are not independent, so resample whole independent groups.

```
repeat 1000 times:
    sample = groups drawn with replacement from the test groups
    rows = all pairs of the sampled groups
    store AUC, AUC inside substrate, precision in top 5%   computed on rows
interval = 2.5th and 97.5th percentile of each stored value
```

### 2.5 Plot

```
panel 1: ROC of all test pairs, one line per model, diagonal for chance, band = percentile band of the resampled curves of the model that is shown
panel 2: curve_inside per model (section 2.3)
panel 3: ROC of the model per substrate (the substrates with the most hits)
```

---

## 3. Feature importance

Boosted trees have built-in importances in some libraries, but they favour columns with many distinct values. The analysis used permutation importance
on held-out pairs and a family ablation.

### 3.1 Permutation importance (implemented, `run_importance.py`)

```
for scheme in ["new synthetase" (a few repeats), "new substrate"]:
    for each fold:   fit the model on the training pairs, keep it
    base = AUC inside substrate over all held-out pairs, strata = fold x substrate
    units = every single column  +  every family of columns (shuffled together as one block)
    for unit in units:
        for r in 1..R (a few shuffles):
            Xp = copy of X
            for each substrate s: shuffle the rows of the unit's column(s) among all development pairs of s      # same permutation for all columns of a family
            (only the held-out pairs of each fold are then predicted, so each fold model sees the shuffled values of its held-out pairs)
            p = predictions of the already fitted fold models on Xp                                    # NOT refitted
            drop[r] = base - strata_auc(hit, p, fold x substrate)
        importance[unit] = mean(drop), spread = sd(drop)
```

Interpretation limits:
- a drop of about 0 means the model does not rely on the unit, or another unit stands in for it (correlated features share importance)
- columns that do not vary within a substrate (chemistry) always give 0 because of the within-substrate shuffling
- mutation columns are binary and rare; their importance is small per column and large as a family

### 3.2 Family ablation (implemented, refits the model)

```
families = structure sub-groups (Boltz confidence, affinity head, catalytic geometry, pocket contacts and burial, PoseBusters, PLIP,
           seed agreement), synthetase mutations (mutation tokens, scaffold, count), substrate chemistry
for family in families:
    score_without = cross-validated AUC inside substrate of a model trained without the family's columns
    score_only    = cross-validated AUC inside substrate of a model trained with only the family's columns
compare with the score of all columns
```

If the other families can replace one, removing it costs little even when its permutation importance is large.

### 3.3 Direction of an effect (not done by the importance numbers)

Importance does not say whether a higher value goes with a hit. Look at it separately: for each important feature, AUC inside substrate of the raw
value (above 0.5 = higher value goes with hits) or the hit rate with and without a binary mutation.
