"""Anonymizes a copy of the master data so that it can be published as the test database (``tests/fixtures/fixture.db``).

    uv run python tests/fixtures/anonymize.py --source SOME.db [--target tests/fixtures/fixture.db] [--seed N] [--key PATH]

``build_fixture.py`` calls ``anonymize`` as its last step, so a rebuilt test database is never the lab's real data. What it does (the ids and the
structure of the data stay, so the tests keep their shape; only the content changes):

  * **Pseudonyms** for every name that points at a person, a plasmid collection or a computer: synthetases and their aliases (``S0007``), reporter
    plasmids, plasmid map paths / properties / primer names, operators, vendors and catalogue numbers, stock locations, file paths and cluster
    hosts of the Boltz runs, the job names (they carry the synthetase name), free-text provenance (lab comments, notes, evidence).
  * **Scrambling** of what the lab found: the mutations (position and residue) of every synthetase are replaced through a secret, per-scaffold
    random mapping, and the stored sequences are rewritten to agree (identical synthetases stay identical, so duplicate groups, "most common
    mutation" and the like keep working); a loop swap gets a random motif of the same length; the intended substrates are shuffled; the prices
    of the supplier offers are multiplied by a random factor. The synthetases that carry the Boltz predictions (their structures are real
    models of the real sequences) and the wild types keep their sequences and mutations, under a pseudonym.
  * **Removed**: every plasmid map except those of the reporter plasmids and of the synthetases that keep their sequence.

The mapping from the pseudonyms back to the real names (``--key``, default ``outputs/anonymization_key.json``, git-ignored) is the one thing that
undoes it: keep it out of the repository.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import shutil
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
AMINO_ACIDS = "ACDEFGHIKLMNPQRSTVWY"
OPERATOR = "XY"
STRUCTURE_ROOT = HERE / "boltz_structures"
JOBS_ROOT = HERE / "euler_jobs"


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _rng(seed: int, *parts: object) -> random.Random:
    digest = hashlib.sha256(("|".join(str(p) for p in (seed, *parts))).encode()).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


class Renamer:
    """Rewrites the synthetase names inside job names, paths and JSON text (``d4__ack-amp__dimer`` -> ``s0002__ack-amp__dimer``)."""

    def __init__(self, names: dict[str, str]) -> None:
        self.names = names
        self.slugs = {old.lower(): new.lower() for old, new in names.items()}
        ordered = sorted(self.slugs, key=len, reverse=True)
        self._slug = re.compile(r"(?<![A-Za-z0-9-])(" + "|".join(re.escape(s) for s in ordered) + r")(?=__)") if ordered else None

    def slug(self, text: str) -> str:
        if text is None or self._slug is None:
            return text
        return self._slug.sub(lambda m: self.slugs[m.group(1)], text)

    def json_value(self, value):
        """Walks parsed JSON: names, slugs and absolute Windows paths."""
        if isinstance(value, str):
            if value in self.names:
                return self.names[value]
            return scrub_path(self.slug(value))
        if isinstance(value, list):
            return [self.json_value(v) for v in value]
        if isinstance(value, dict):
            return {k: self.json_value(v) for k, v in value.items()}
        return value


_WINDOWS_PATH = re.compile(r"^[A-Za-z]:[\\/]")
_PATH_IN_TEXT = re.compile(r"[A-Za-z]:[\\/][^\"\s,\]]*")


def _one_path(text: str) -> str:
    last = re.split(r"[\\/]", text.rstrip("\\/"))[-1]
    if last.lower().startswith("boltz.exe") or last.lower() == "boltz":
        return "boltz"
    if "/msa/" in text.replace("\\", "/").lower():
        return f"msa/{last}"
    return f"outputs/boltz/{last}"


def scrub_path(text: str) -> str:
    """An absolute path of this computer (or a cluster) becomes a relative one made of its last part; also inside longer text."""
    if not isinstance(text, str):
        return text
    if _WINDOWS_PATH.match(text) or text.startswith(("/cluster/", "/home/", "/scratch/", "//")):
        return _one_path(text)
    return _PATH_IN_TEXT.sub(lambda m: _one_path(m.group(0)), text)


def _rewrite_json_column(con: sqlite3.Connection, table: str, column: str, renamer: Renamer) -> None:
    for row_id, text in con.execute(f"select rowid, {column} from {table} where {column} is not null").fetchall():
        try:
            value = json.loads(text)
        except (TypeError, ValueError):
            continue
        con.execute(f"update {table} set {column}=? where rowid=?", (json.dumps(renamer.json_value(value)), row_id))


# ---------------------------------------------------------------------------
# the steps
# ---------------------------------------------------------------------------


def keep_synthetase_ids(con: sqlite3.Connection) -> set[int]:
    """The synthetases that keep their sequence and mutations: the wild types, those of the Boltz jobs, and those of the job folders."""
    ids = {r[0] for r in con.execute("select distinct synthetase_id from boltz_job")}
    ids |= {
        r[0]
        for r in con.execute(
            "select s.id from synthetase s where not exists (select 1 from synthetase_mutation m where m.synthetase_id=s.id) "
            "and not exists (select 1 from synthetase_loop_replacement l where l.synthetase_id=s.id) "
            "and exists (select 1 from synthetase_sequence q where q.synthetase_id=s.id)"
        )
    }
    for manifest in JOBS_ROOT.glob("*/run.json"):
        try:
            ids.add(json.loads(manifest.read_text(encoding="utf-8"))["synthetase_id"])
        except (OSError, ValueError, KeyError):
            pass
    return ids


def pseudonymize_synthetases(con: sqlite3.Connection, key: dict) -> dict[str, str]:
    names = {}
    for sid, name in con.execute("select id, name from synthetase order by id").fetchall():
        names[name] = f"S{sid:04d}"
    con.execute("update synthetase set name=name||'~old'")  # out of the way of the unique index
    for old, new in names.items():
        con.execute("update synthetase set name=? where name=?", (new, old + "~old"))
    key["synthetase_names"] = names
    # aliases: one per row, named after the synthetase
    rows = con.execute("select synthetase_id, alias from synthetase_alias order by synthetase_id, alias").fetchall()
    con.execute("delete from synthetase_alias")
    count: dict[int, int] = {}
    aliases = {}
    for sid, alias in rows:
        count[sid] = count.get(sid, 0) + 1
        new = f"S{sid:04d}-alt{count[sid]}"
        aliases[alias] = aliases.get(alias, new)
        con.execute("insert into synthetase_alias(synthetase_id, alias) values (?, ?)", (sid, new))
    key["synthetase_aliases"] = aliases
    con.execute("update synthetase set lab_comments=null")
    variants = [r[0] for r in con.execute("select distinct scaffold_variant from synthetase where scaffold_variant is not null order by 1")]
    for i, old in enumerate(variants, 1):
        con.execute("update synthetase set scaffold_variant=? where scaffold_variant=?", (f"variant-{i}", old))
    return names


def scramble_variants(con: sqlite3.Connection, seed: int, keep: set[int]) -> None:
    """Replaces the mutations (and the sequences that carry them) of the synthetases that are not kept, through one random mapping per scaffold."""
    scaffolds = [r[0] for r in con.execute("select id from parent_scaffold order by id")]
    for scaffold in scaffolds:
        background = con.execute(
            "select q.sequence from synthetase s join synthetase_sequence q on q.synthetase_id=s.id where s.parent_scaffold_id=? "
            "and not exists (select 1 from synthetase_mutation m where m.synthetase_id=s.id) "
            "and not exists (select 1 from synthetase_loop_replacement l where l.synthetase_id=s.id) order by s.id limit 1",
            (scaffold,),
        ).fetchone()
        if not background:
            continue
        wt = background[0]
        members = [r[0] for r in con.execute("select id from synthetase where parent_scaffold_id=? order by id", (scaffold,)) if r[0] not in keep]
        if not members:
            continue
        marks = ",".join(str(m) for m in members)
        positions = sorted({r[0] for r in con.execute(f"select position from synthetase_mutation where synthetase_id in ({marks})")})
        valid = [p for p in positions if 1 <= p <= len(wt)]
        rng = _rng(seed, "positions", scaffold)
        shuffled = valid[:]
        rng.shuffle(shuffled)
        position_map = dict(zip(valid, shuffled))
        for p in positions:
            if p not in position_map:
                position_map[p] = rng.choice(valid)
        residue_maps: dict[int, dict[str, str]] = {}

        def residue_map(position: int) -> dict[str, str]:
            if position not in residue_maps:
                old_wt = wt[position - 1] if 1 <= position <= len(wt) else "A"
                new_wt = wt[position_map[position] - 1]
                source = [a for a in AMINO_ACIDS if a != old_wt]
                target = [a for a in AMINO_ACIDS if a != new_wt]
                _rng(seed, "residues", scaffold, position).shuffle(target)
                residue_maps[position] = dict(zip(source, target))
            return residue_maps[position]

        sequences = {r[0]: r[1] for r in con.execute(f"select synthetase_id, sequence from synthetase_sequence where synthetase_id in ({marks})")}
        loops = {}
        for sid, start, end, motif in con.execute(f"select synthetase_id, start, end, motif from synthetase_loop_replacement where synthetase_id in ({marks})"):
            loops.setdefault(sid, []).append((start, end, motif))
        for sid in members:
            old_mutations = con.execute("select position, wildtype_residue, mutant_residue, is_designed from synthetase_mutation where synthetase_id=?", (sid,)).fetchall()
            new_mutations: dict[int, tuple[str, str, int]] = {}
            for position, _wt_res, mutant, designed in old_mutations:
                new_position = position_map[position]
                new_residue = residue_map(position).get(mutant) or _rng(seed, "other", scaffold, position, mutant).choice(AMINO_ACIDS)
                new_mutations.setdefault(new_position, (wt[new_position - 1], new_residue, designed))
            seq = sequences.get(sid)
            if seq is not None and sid not in loops:
                chars = list(seq)
                for position, _w, mutant, _d in old_mutations:
                    if 1 <= position <= len(chars) and chars[position - 1] == mutant and 1 <= position <= len(wt):
                        chars[position - 1] = wt[position - 1]
                for new_position, (_w, residue, _d) in new_mutations.items():
                    if new_position <= len(chars):
                        chars[new_position - 1] = residue
                con.execute("update synthetase_sequence set sequence=? where synthetase_id=?", ("".join(chars), sid))
            con.execute("delete from synthetase_mutation where synthetase_id=?", (sid,))
            for new_position, (new_wt, residue, designed) in sorted(new_mutations.items()):
                con.execute(
                    "insert into synthetase_mutation(synthetase_id, position, wildtype_residue, mutant_residue, is_designed) values (?,?,?,?,?)",
                    (sid, new_position, new_wt, residue, designed),
                )
            for start, end, motif in loops.get(sid, []):
                fake = "".join(_rng(seed, "loop", motif).choice(AMINO_ACIDS) for _ in motif)
                con.execute("update synthetase_loop_replacement set motif=? where synthetase_id=? and start=?", (fake, sid, start))
                if seq is not None and motif in seq:
                    con.execute("update synthetase_sequence set sequence=? where synthetase_id=?", (seq.replace(motif, fake, 1), sid))


def scrub_intended_substrates(con: sqlite3.Connection, seed: int) -> None:
    rows = con.execute("select id, synthetase_id, substrate_id from synthetase_intended_substrate order by id").fetchall()
    rng = _rng(seed, "intended")
    substrates = [r[2] for r in rows]
    for _ in range(200):  # a shuffle in which no synthetase gets the same substrate twice
        rng.shuffle(substrates)
        pairs = [(r[1], s) for r, s in zip(rows, substrates)]
        if len(set(pairs)) == len(pairs):
            break
    for (row_id, _sid, _old), substrate in zip(rows, substrates):
        con.execute("update synthetase_intended_substrate set substrate_id=?, evidence='anonymized' where id=?", (substrate, row_id))
    con.execute("update synthetase_intended_substrate set mutation_check=null")


def scrub_plasmids(con: sqlite3.Connection, keep: set[int], names: dict[str, str]) -> None:
    reporter_maps = {r[0] for r in con.execute("select plasmid_map_id from reporter_plasmid where plasmid_map_id is not null")}
    marks = ",".join(str(k) for k in sorted(keep))
    kept_maps = set(reporter_maps)
    kept_maps |= {r[0] for r in con.execute(f"select plasmid_map_id from synthetase_plasmid_map where synthetase_id in ({marks}) and is_primary=1")}
    kept_maps |= {r[0] for r in con.execute(f"select plasmid_map_id from synthetase_sequence where synthetase_id in ({marks}) and plasmid_map_id is not null")}
    placeholders = ",".join(str(m) for m in sorted(kept_maps))
    con.execute(f"update synthetase_sequence set plasmid_map_id=null where plasmid_map_id is not null and plasmid_map_id not in ({placeholders})")
    con.execute(f"delete from synthetase_plasmid_map where plasmid_map_id not in ({placeholders})")
    con.execute(f"delete from plasmid_map where id not in ({placeholders})")  # features, primers, properties go with it (ON DELETE CASCADE)
    con.execute("delete from plasmid_map_property")
    con.execute("delete from plasmid_map_feature_qualifier where key='note'")
    con.execute("update plasmid_map set path='maps/map_'||printf('%04d', id)||'.dna', mtime='2020-01-01'")
    for n, (primer_id,) in enumerate(con.execute("select id from plasmid_map_primer order by id").fetchall(), 1):
        con.execute("update plasmid_map_primer set name=?, description=null where id=?", (f"primer_{n}", primer_id))
    for sid, name in con.execute("select id, name from synthetase").fetchall():
        con.execute("update plasmid set description=? where synthetase_id=?", (f"pBK {name}", sid))
    # the reporters
    con.execute("update reporter_plasmid set name='reporter_'||printf('%02d', id), plasmid_list_id=null, notes=null")
    con.execute("delete from reporter_plasmid_alias")
    for row_id, description in con.execute("select id, description from reporter_plasmid where description like '%Liste%'").fetchall():
        con.execute("update reporter_plasmid set description=? where id=?", (re.sub(r"\s*\([^)]*Liste[^)]*\)", "", description), row_id))


def scrub_substrates(con: sqlite3.Connection, seed: int) -> None:
    vendors: dict[str, str] = {}
    for row_id, vendor, price in con.execute("select id, vendor, price_chf_per_g from substrate_supplier_offer order by id").fetchall():
        rng = _rng(seed, "offer", row_id)
        new_vendor = None
        if vendor:
            new_vendor = vendors.setdefault(vendor, f"Vendor {chr(65 + len(vendors) % 26)}{len(vendors) // 26 or ''}")
        con.execute(
            "update substrate_supplier_offer set vendor=?, vendor_catalogue_number=case when vendor_catalogue_number is null then null else ? end, "
            "price_chf_per_g=?, vendor_url='https://vendor.example/' where id=?",
            (new_vendor, f"CAT-{rng.randrange(10000, 99999)}", None if price is None else round(price * rng.uniform(0.5, 1.6), 3), row_id),
        )
    con.execute("update substrate_inventory set stock_location_text='location (anonymized)', inventory_match_basis='match basis (anonymized)', inventory_source='inventory (anonymized)'")
    tiers = {"1": "1 - Ordered", "2": "2 - Lab inventory", "3": "3 - Building stock room", "4": "4 - Remaining"}
    for number, label in tiers.items():
        con.execute("update substrate_inventory set ordering_tier=? where substr(ordering_tier, 1, 1)=?", (label, number))
    con.execute("update reference set citation_text='Master data spreadsheet (anonymized)', url_or_doi='master-data.xlsx' where citation_type='inventory'")


def scrub_runs_and_plates(con: sqlite3.Connection) -> None:
    con.execute("update run set operator=?", (OPERATOR,))
    con.execute("update plate set owner=? where owner not in ('LAB')", (OPERATOR,))
    con.execute("update parent_scaffold set sequence_source='lab design' where sequence_source like '%.dna'")


def scrub_boltz(con: sqlite3.Connection, renamer: Renamer) -> None:
    for job_id, name in con.execute("select id, job_name from boltz_job").fetchall():
        con.execute("update boltz_job set job_name=? where id=?", (renamer.slug(name), job_id))
    for column in ("conditions", "ligand_smiles_by_chain", "boltz_args"):
        _rewrite_json_column(con, "boltz_job", column, renamer)
    for job_id, text in con.execute("select id, input_yaml from boltz_job where input_yaml is not null").fetchall():
        con.execute("update boltz_job set input_yaml=? where id=?", (scrub_path(renamer.slug(text)), job_id))
    _rewrite_json_column(con, "boltz_prediction", "command", renamer)
    for pid, source_dir in con.execute("select id, source_dir from boltz_prediction where source_dir is not null").fetchall():
        con.execute("update boltz_prediction set source_dir=? where id=?", (renamer.slug(scrub_path(source_dir)), pid))
    con.execute("update boltz_prediction set host=null, slurm_node=null, slurm_partition=null, slurm_job_id=null")
    _rewrite_json_column(con, "boltz_campaign", "settings", renamer)
    for sid, path in con.execute("select id, structure_path from boltz_structure").fetchall():
        con.execute("update boltz_structure set structure_path=? where id=?", (renamer.slug(path.replace("\\", "/")), sid))
    for mid, path in con.execute("select id, file_path from boltz_msa where file_path is not null").fetchall():
        con.execute("update boltz_msa set file_path=? where id=?", (scrub_path(path), mid))


def rename_files(renamer: Renamer, structure_root: Path, jobs_root: Path) -> None:
    """Renames the structure folders and the job folders of the fixture the same way, and rewrites the text of the job files."""
    for campaign in structure_root.iterdir() if structure_root.exists() else []:
        for folder in sorted(campaign.iterdir()):
            new = renamer.slug(folder.name)
            if new != folder.name:
                folder.rename(folder.with_name(new))
    for folder in sorted(jobs_root.iterdir()) if jobs_root.exists() else []:
        if not folder.is_dir():
            continue
        for file in folder.iterdir():
            text = file.read_text(encoding="utf-8")
            if file.suffix == ".json":
                text = json.dumps(renamer.json_value(json.loads(text)), indent=2) + "\n"
            else:
                text = renamer.slug(text)
            file.write_text(text, encoding="utf-8", newline="\n")
            if renamer.slug(file.name) != file.name:
                file.rename(file.with_name(renamer.slug(file.name)))
        if renamer.slug(folder.name) != folder.name:
            folder.rename(folder.with_name(renamer.slug(folder.name)))
    manifest = jobs_root / "manifest.json"
    if manifest.exists():
        manifest.write_text(json.dumps(renamer.json_value(json.loads(manifest.read_text(encoding="utf-8"))), indent=2) + "\n", encoding="utf-8", newline="\n")


def anonymize(con: sqlite3.Connection, seed: int = 1, key: dict | None = None, *, rename_fixture_files: bool = True) -> dict:
    key = {} if key is None else key
    con.execute("pragma foreign_keys=on")
    keep = keep_synthetase_ids(con)
    names = pseudonymize_synthetases(con, key)
    renamer = Renamer(names)
    scramble_variants(con, seed, keep)
    scrub_intended_substrates(con, seed)
    scrub_plasmids(con, keep, names)
    scrub_substrates(con, seed)
    scrub_runs_and_plates(con)
    scrub_boltz(con, renamer)
    con.commit()
    if rename_fixture_files:
        rename_files(renamer, STRUCTURE_ROOT, JOBS_ROOT)
    key["kept_synthetase_ids"] = sorted(keep)
    return key


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--target", type=Path, default=HERE / "fixture.db")
    parser.add_argument("--seed", type=int, default=20261218)
    parser.add_argument("--key", type=Path, default=ROOT / "outputs" / "anonymization_key.json")
    parser.add_argument("--no-files", action="store_true", help="do not rename the structure / job folders of the fixture")
    args = parser.parse_args()
    if args.target.exists():
        sys.exit(f"{args.target} exists: remove it first")
    shutil.copyfile(args.source, args.target)
    con = sqlite3.connect(args.target)
    key = anonymize(con, args.seed, rename_fixture_files=not args.no_files)
    con.execute("vacuum")
    con.close()
    args.key.parent.mkdir(parents=True, exist_ok=True)
    args.key.write_text(json.dumps(key, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"anonymized {args.target}; the key to the pseudonyms is {args.key} (keep it out of the repository)")


if __name__ == "__main__":
    main()
