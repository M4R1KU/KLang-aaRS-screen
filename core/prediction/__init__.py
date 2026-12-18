"""What a Boltz-2 prediction of synthetase + tRNA + ATP + 3 Mg2+ + substrate (or the ncAA-AMP + 1 Mg2+, without ATP) consists of.

The synthetase is modelled in its recorded oligomeric state (Synthetase.oligomeric_state, normally a dimer). Each protomer
gets its own active-site set: 1 ATP, 3 Mg2+, 1 substrate (ncAA-AMP form: 1 ncAA-AMP, 1 Mg2+, no ATP); the synthetase's tRNA is
added once per complex. The affinity of the first substrate chain is requested.

The predictions run on the Euler cluster (``core.cluster`` writes the jobs, ``cluster/runner.py`` runs them); this package is
what both share. Modules:
    errors       BoltzError
    sequences    validation of protein / RNA sequences
    input_yaml   chain layout and writing the Boltz input YAML
    command      the ``boltz predict`` flags that define the conditions
    lookup       finding a synthetase / substrate by name
    msa          the MSA cache (named by a sequence hash) and the public MSA server
    trna         the tRNA of a synthetase (its primary reporter plasmid, else its parent scaffold)
    spec         what a run consists of, from the database (``build_spec``)
"""

from core.prediction.errors import BoltzError

__all__ = ["BoltzError"]
