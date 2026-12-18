# Logistic regression

Pseudocode for training, evaluation (ROC) and feature importance. Features, labels, split and folds: see `00_feature_extraction.md`.
Reference implementation: `outputs/baselines/run_baselines.py` (`make_model`, `fit_predict`, `evaluate`, `strata_auc`),
`outputs/baselines/final_test_models.py`, `outputs/baselines/plot_roc.py`.

## Third-party libraries

| Library | Used for |
|---|---|
| scikit-learn | `sklearn.pipeline.make_pipeline`, `sklearn.preprocessing.StandardScaler`, `sklearn.linear_model.LogisticRegression`, `sklearn.metrics.roc_curve`, `sklearn.metrics.roc_auc_score` |
| numpy | arrays, `np.interp`, random generators, percentiles |
| pandas | reading / writing result tables |
| matplotlib | the ROC figure |
| joblib (optional) | running folds in parallel |

## Inputs

- the pair table of `00_feature_extraction.md`: feature matrix `X` (feature set "everything + ESM" in the final comparison), label `hit`,
  `substrate`, `synthetase group`, `is_test`, fold numbers
- hyper-parameter choices (fixed in advance, not tuned on held-out data): regularisation strength, class weighting, maximum iterations
  (the values are in `make_model` of `run_baselines.py`)

## Outputs

- cross-validation: out-of-fold probability of a hit for every development pair, scores per scheme and repeat (AUC, AUC inside substrate,
  precision in the top 5%)
- final model trained on all development pairs; probabilities for the test pairs
- ROC curves (all test pairs; inside substrates; per substrate), AUC with 95% interval
- feature importance table (coefficients and/or permutation importance)

---

## 1. Training

### 1.1 Model

```
model = Pipeline( StandardScaler(),                                  # z-score every column
                  LogisticRegression( L2 penalty, strength fixed in advance, class_weight = "balanced" ) )
```

Important transformations:
- **standardise** every column with the mean and spread of the TRAINING pairs of the fold, then apply the same numbers to the held-out pairs
  (fitting the scaler on held-out data would leak)
- drop columns that are constant in the training pairs before fitting (the scaler cannot scale them)
- **class weights balanced**: hits are about 6-8% of the pairs; each hit counts as much as the non-hits together, so the model is not pulled to
  "never a hit". The predicted probabilities are therefore not calibrated to the true hit rate - they are only meant for ranking
- no feature selection; the penalty does the shrinking (many columns are correlated)

### 1.2 Cross-validation (model and feature-set selection, development pairs only)

```
for scheme in ["new synthetase" (repeated with several seeds), "new substrate"]:
    for each repeat:
        p = empty array over development pairs ; fold = empty array
        for (train, test), k in folds(scheme, repeat):
            drop constant columns of X[train]
            model.fit(X[train][:, kept], hit[train])
            p[test]  = model.predict_proba(X[test][:, kept])[:, 1]
            fold[test] = k
        scores(p, hit, substrate, fold)            # section 2.3
average the scores over the repeats and report the standard deviation
```

Choose the feature set (and the model family) from these scores only.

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
is one model, so all test pairs may be compared). A model that only knows the hit rate would otherwise get an AUC far from 0.5.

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
    tpr_on_grid = np.interp(grid, fpr, tpr)
    curve_inside += w * tpr_on_grid
curve_inside /= sum of w                                       # the area under it equals stratified_auc
```

A model that only knows the substrate gives the same score to all pairs of a substrate, so its AUC inside substrate is 0.5 by construction.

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
panel 3: ROC of the best model per substrate
```

---

## 3. Feature importance

Two views. Only the permutation importance was implemented for the models of this analysis (for gradient boosting, `outputs/baselines/run_importance.py`);
the coefficient view is the standard one for a linear model and was not run here.

### 3.1 Coefficients (linear model only)

```
fit the final pipeline on the development pairs
coef = model["logisticregression"].coef_[0]         # one weight per kept column, on the STANDARDISED scale
importance[feature] = |coef|    (sign: positive = a higher value goes with a hit)
```

Coefficients are comparable between columns only because the columns were standardised. With many correlated columns (e.g. the PLIP counts) the
weight is split between them and can have either sign: read groups of columns, not single ones. The ESM columns and one-hot mutation columns are not
interpretable one by one.

### 3.2 Permutation importance (works for any model)

```
for each cross-validation fold:  fit the model on the training pairs
base = AUC inside substrate on the held-out pairs (all folds together, strata = fold x substrate)
for each feature (or family of features that are shuffled together):
    repeat a few times:
        Xp = X with that column(s) shuffled among all development pairs OF THE SAME SUBSTRATE (one shuffle for all columns of a family)
        drop = base - AUC inside substrate of the model's predictions on Xp          # the model is NOT refitted
    importance = mean drop
```

Shuffling within the substrate keeps the substrate known and only destroys the information about which synthetase is which. A feature that is the
same for all pairs of a substrate (the chemistry columns) therefore always has zero importance by construction.

### 3.3 Family ablation (refits the model)

Correlated features share importance, so also refit without a whole family and compare the cross-validated score:

```
families = structure sub-groups (confidence scores, affinity head, catalytic geometry, pocket contacts, PLIP, seed agreement),
           synthetase mutations, substrate chemistry, ESM columns
for family in families:
    score_without = cross-validated AUC inside substrate with the family's columns removed
    score_only    = cross-validated AUC inside substrate with only the family's columns
```
