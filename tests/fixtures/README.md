# Test database

The tests start from this frozen data, never from the live database (`data/klang_aaRS_screen.db`): what is in the tool at the moment does not decide
whether a test passes. `tests/run_all.py` copies `fixture.db` for every test and points `AARS_BOLTZ_STRUCTURE_DIR` at
`boltz_structures/` (read only).

| What | Content |
|---|---|
| `fixture.db` | The master data as it was when the database was built, **anonymized** (see below) (synthetases, substrates, reporters, references, plates, runs, measurements), at the baseline Alembic revision `d4a1e7b3c952` (Git LFS). When the migrations were squashed into that baseline, the fixture was upgraded once through the old ones, so it holds the data they added (the ML database import, the later substrates, the literature calls ...); the tests start from it as they did before. Boltz data for a few jobs only: seven synthetases x four substrates (AcK, Phe, 4-BrF, CbzK) of the `euler` campaign (amp dimer jobs with all five predictions), two outdated `euler` jobs, two `euler-rec10` jobs and the four `local` jobs, with their chains, MSA rows, structures, affinities and the values of all metrics (the pair rows are recalculated from them so that they agree). |
| `boltz_structures/` | The gzipped structure files of those predictions, under the same paths as in `data/boltz_structures/`. |
| `euler_jobs/` | Six job configurations (`run.json`, input yaml) and `manifest.json` as the job creator writes them (one synthetase, six substrates, so one MSA file), for the importer tests. |

`build_fixture.py` makes all of it from a read-only copy of the live database (`--force` replaces an existing fixture). Rebuild it only when
a test needs data the fixture does not have, and commit the result. A test that needs another starting state makes it in its own copy.

## Anonymization

The database is public, so it never holds the lab's real data. `build_fixture.py` ends with `anonymize.py` (`anonymize(con, seed)`), which keeps the ids and the shape of the data and changes its content:

- **Pseudonyms**: synthetases and their aliases (`S0007`), reporter plasmids (`reporter_03`), plasmid map paths and primer names, the operator of the runs and the owner of a plate (`XY`), vendors, catalogue numbers and stock locations, the paths, hosts and job names of the Boltz runs. Free-text provenance (lab comments, notes, evidence, map properties) is removed. Job names carry the synthetase name, so the structure folders and `euler_jobs/` are renamed the same way (`s0007__ack-amp__dimer`).
- **Scrambling**: the mutations of every synthetase go through a secret random mapping per scaffold (position and residue) and the stored sequences are rewritten to agree, so identical synthetases stay identical, duplicate groups and counts still work, but the variants are not the lab's. Loop swaps get random motifs, the intended substrates are shuffled, prices are multiplied by a random factor.
- **Kept real**: the wild types and the synthetases of the Boltz jobs keep their sequence and mutations (the structure files are real models of those sequences), under a pseudonym; the substrates (public compounds), the literature references and the plate layouts are unchanged.
- **Removed**: every plasmid map except those of the reporters and of the kept synthetases.

The mapping from the pseudonyms back to the real names is written to `outputs/anonymization_key.json` (git-ignored): never commit it. The same `--seed` gives the same pseudonyms and mapping. A test that needs a synthetase by name uses the pseudonym (`S0007` has three designed mutations); the facts the tests rely on are the shape of the data, not the lab's content.
