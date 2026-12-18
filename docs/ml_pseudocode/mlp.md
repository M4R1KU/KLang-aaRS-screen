# MLP (multilayer perceptron) classifier

Pseudocode for training, evaluation (ROC) and feature importance. Features, labels, split and folds: see `00_feature_extraction.md`.
Reference implementation: `outputs/mlp/run_mlp.py` (`Net`, `train_member`, `fit_predict_mlp`), `outputs/baselines/final_test_models.py`,
`outputs/baselines/plot_roc.py`. The metrics (`strata_auc`, `scores`) are the ones of `outputs/baselines/run_baselines.py`.

## Third-party libraries

| Library | Used for |
|---|---|
| PyTorch | `torch.nn.Linear`, `ReLU`, `Dropout`, `Sequential`, `BCEWithLogitsLoss`, `torch.optim.AdamW`, `torch.randperm`, `torch.sigmoid`, `torch.manual_seed` |
| scikit-learn | `sklearn.metrics.roc_curve`, `sklearn.metrics.roc_auc_score` |
| numpy | arrays, standardisation, `np.interp`, random generators, percentiles |
| pandas | reading / writing result tables |
| matplotlib | the ROC figure |

## Inputs

- the pair table of `00_feature_extraction.md`: feature matrix `X` (feature set "everything" in the final comparison), label `hit`, `substrate`,
  `synthetase group`, `is_test`, fold numbers
- network settings (fixed in advance, two sizes were compared; the values are in `CONFIGS` of `run_mlp.py`): hidden layer sizes, dropout rate,
  weight decay, learning rate; plus batch size, maximum epochs, early-stopping patience, validation share, number of networks averaged

## Outputs

- cross-validation: out-of-fold probability of a hit for every development pair, scores per scheme and repeat (AUC, AUC inside substrate,
  precision in the top 5%), the epoch at which training stopped
- final model (an ensemble of networks) trained on all development pairs; probabilities for the test pairs
- ROC curves (all test pairs; inside substrates; per substrate), AUC with 95% interval
- feature importance table (permutation importance)

---

## 1. Training

### 1.1 Network

```
Net(n_inputs):
    for each hidden size h:   Linear(width, h) -> ReLU -> Dropout
    final layer:              Linear(width, 1)                      # one number per pair = the log-odds of a hit
```

Two sizes were compared: "small" (one hidden layer) and "medium" (two hidden layers).

### 1.2 Data transformations before the network

- drop columns that are constant in the training pairs
- **standardise** every remaining column with the mean and spread of the TRAINING pairs of the fold (the whole training part, before the validation
  split); apply the same numbers to the validation pairs and to the held-out pairs. Networks are sensitive to column scales
- convert to float32 tensors (and to the GPU if there is one)
- the binary mutation and one-hot columns are standardised as well (they become two-valued columns with zero mean)

### 1.3 Loss and optimiser

```
loss      = BCEWithLogitsLoss(pos_weight = n_non_hits_in_training / n_hits_in_training)     # a hit counts as much as the non-hits together
optimiser = AdamW(parameters, learning rate, weight decay)                                    # decoupled weight decay as regularisation
```

### 1.4 One network with early stopping

The number of epochs is not fixed. Part of the TRAINING pairs is kept as a validation set (never the held-out fold).

```
def train_member(X_train, y_train, groups_train, seed):
    validation groups = a random 15% of the independent groups of the training pairs (seeded)      # whole groups, not single pairs
    fit / validation pairs = training pairs of the other groups / of the validation groups
    (if one side has no hit: draw another split)
    set the torch seed; build the network
    best_loss = infinity
    for epoch in 1..max_epochs:
        network.train()
        shuffle the fit pairs; for each mini-batch:  zero gradients; loss(batch).backward(); optimiser.step()
        network.eval()
        validation_loss = loss on the validation pairs (same weighted loss)
        if validation_loss < best_loss - tiny:  best_loss = validation_loss; keep a copy of the weights; patience counter = 0
        else:                                   patience counter += 1; stop when it reaches the patience
    restore the best weights
```

### 1.5 Ensemble

```
def fit_predict_mlp(X, y, groups, train, test, n_networks):
    standardise as in 1.2 (statistics of X[train])
    probabilities = []
    for i in 1..n_networks:                    # different seed and different validation split each time
        net = train_member(...)
        probabilities.append( sigmoid(net(X[test])) )
    return mean of the probabilities
```

Averaging a few networks removes much of the variation caused by the random initialisation and the validation split.

### 1.6 Cross-validation (model and feature-set selection, development pairs only)

```
for scheme in ["new synthetase" (repeated with several seeds), "new substrate"]:
    for each repeat:
        p = empty array over development pairs ; fold = empty array
        for (train, test), k in folds(scheme, repeat):
            p[test]  = fit_predict_mlp(X, hit, groups, train, test, n_networks)
            fold[test] = k
        scores(p, hit, substrate, fold)            # section 2
average the scores over the repeats and report the standard deviation
```

A shuffled-label run must give AUC 0.5.

### 1.7 Final model

```
train = all development pairs (is_test == 0)
p_test = fit_predict_mlp(X, hit, groups, train, test, n_networks)       # once, at the very end
```

---

## 2. Evaluation (ROC)

### 2.1 Which pairs may be compared

Predictions of different folds come from different models and their scales differ. Compare pairs only within the same fold (for the final test there
is one ensemble, so all test pairs may be compared).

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

```
repeat 1000 times:
    sample = independent groups drawn with replacement from the test groups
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

A network has no built-in importance. Permutation importance on held-out pairs works for any model. It was implemented for gradient boosting
(`outputs/baselines/run_importance.py`) and was NOT run for the MLP in this analysis; the procedure is the same, with the network in place of the trees.

```
for scheme in ["new synthetase" (a few repeats), "new substrate"]:
    for each fold:   train the ensemble on the training pairs (section 1.5), keep it and the standardisation numbers
    base = AUC inside substrate over all held-out pairs, strata = fold x substrate
    units = every single column  +  every family of columns (shuffled together as one block)
    for unit in units:
        for r in 1..R:
            Xp = copy of X
            for each substrate s: shuffle the rows of the unit's column(s) among all development pairs of s   # same permutation for all columns of a family
            p = predictions of the already trained fold ensembles on Xp               # standardise with the stored numbers; NOT retrained
            drop[r] = base - strata_auc(hit, p, fold x substrate)
        importance[unit] = mean(drop), spread = sd(drop)
```

Notes:
- shuffle BEFORE standardising (shuffle the raw values, then apply the stored mean and spread)
- a network is random: compare the same unit across several ensembles (different seeds) before reading small differences
- correlated columns share importance; shuffle families together and, if you can afford it, retrain without a family (family ablation, as in
  `gradient_boosting.md` section 3.2)
- columns that do not vary within a substrate (chemistry) always give 0 because of the within-substrate shuffling
