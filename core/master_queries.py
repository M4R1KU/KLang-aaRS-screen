"""Read-only queries over the synthetases, substrates, plates and plasmid maps that the pages and the API share (what a synthetase, substrate, plate or plasmid map
is linked to). Plain dicts and lists: the callers turn them into templates or response models."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from core.models import (
    PlasmidMap,
    PlateWell,
    PlateWellReporter,
    PlateWellReporterBox,
    Reference,
    ReporterPlasmid,
    Substrate,
    Synthetase,
    SynthetaseDerivedFrom,
    SynthetaseGroup,
    SynthetaseGroupMember,
    SynthetaseIntendedSubstrate,
    SynthetaseIntendedSubstrateReference,
    SynthetasePlasmidMap,
    Trna,
)

GROUP_KINDS = {
    "exact": "Identical protein sequence",
    "active_site": "Same designed mutations",
    "lab_equivalent": 'Called equal ("=") by the lab sheets',
}


def synthetase_options() -> list:
    """Eager loading for lists of synthetases (their derived columns need scaffold, mutations, loops, sequence, aliases)."""
    return [
        selectinload(Synthetase.parent_scaffold),
        selectinload(Synthetase.mutations),
        selectinload(Synthetase.loop_replacements),
        selectinload(Synthetase.sequence),
        selectinload(Synthetase.aliases),
    ]


def synthetase_groups(session: Session, synthetase_id: int) -> list[dict]:
    """The groups a synthetase is in (one per kind at most), each with all its members."""
    memberships = session.execute(
        select(SynthetaseGroupMember, SynthetaseGroup)
        .join(SynthetaseGroup, SynthetaseGroup.id == SynthetaseGroupMember.synthetase_group_id)
        .where(SynthetaseGroupMember.synthetase_id == synthetase_id)
        .order_by(SynthetaseGroup.kind)
    ).all()
    out = []
    for member, group in memberships:
        members = session.execute(
            select(Synthetase.id, Synthetase.name)
            .join(SynthetaseGroupMember, SynthetaseGroupMember.synthetase_id == Synthetase.id)
            .where(SynthetaseGroupMember.synthetase_group_id == group.id)
            .order_by(Synthetase.name)
        ).all()
        out.append(
            {
                "id": group.id,
                "kind": group.kind,
                "kind_text": GROUP_KINDS.get(group.kind, group.kind),
                "label": group.label,
                "is_first_in_group": None if member.is_first_in_group is None else bool(member.is_first_in_group),
                "basis": member.basis,
                "members": [{"id": i, "name": n} for i, n in members],
            }
        )
    return out


def derivations(session: Session, synthetase_id: int) -> tuple[list[dict], list[dict]]:
    """(synthetases this one was made from, synthetases made from this one)."""
    made_from = session.execute(
        select(Synthetase.id, Synthetase.name)
        .join(SynthetaseDerivedFrom, SynthetaseDerivedFrom.source_synthetase_id == Synthetase.id)
        .where(SynthetaseDerivedFrom.synthetase_id == synthetase_id)
        .order_by(Synthetase.name)
    ).all()
    makes = session.execute(
        select(Synthetase.id, Synthetase.name)
        .join(SynthetaseDerivedFrom, SynthetaseDerivedFrom.synthetase_id == Synthetase.id)
        .where(SynthetaseDerivedFrom.source_synthetase_id == synthetase_id)
        .order_by(Synthetase.name)
    ).all()
    return [{"id": i, "name": n} for i, n in made_from], [{"id": i, "name": n} for i, n in makes]


def _trna_dict(trna: Trna | None) -> dict | None:
    return None if trna is None else {"id": trna.id, "lab_class": trna.lab_class, "sequence": trna.sequence, "length": len(trna.sequence)}


def well_reporters(session: Session, well_ids: list[int]) -> dict[int, list[dict]]:
    """Plate well id -> its reporters (slot 1 / 2) with their tRNA and the storage boxes."""
    if not well_ids:
        return {}
    rows = session.execute(
        select(PlateWellReporter, ReporterPlasmid, Trna)
        .join(ReporterPlasmid, ReporterPlasmid.id == PlateWellReporter.reporter_plasmid_id)
        .outerjoin(Trna, Trna.id == ReporterPlasmid.trna_id)
        .where(PlateWellReporter.plate_well_id.in_(well_ids))
        .order_by(PlateWellReporter.plate_well_id, PlateWellReporter.slot)
    ).all()
    boxes: dict[tuple[int, int], list[dict]] = {}
    for box in session.scalars(select(PlateWellReporterBox).where(PlateWellReporterBox.plate_well_id.in_(well_ids)).order_by(PlateWellReporterBox.host_strain)):
        boxes.setdefault((box.plate_well_id, box.slot), []).append({"host_strain": box.host_strain, "box": box.box})
    out: dict[int, list[dict]] = {}
    for link, reporter, trna in rows:
        out.setdefault(link.plate_well_id, []).append(
            {
                "slot": link.slot,
                "is_primary": bool(link.is_primary),
                "reporter_id": reporter.id,
                "reporter_name": reporter.name,
                "trna": _trna_dict(trna),
                "boxes": boxes.get((link.plate_well_id, link.slot), []),
            }
        )
    return out


def synthetase_reporters(session: Session, synthetase_id: int) -> list[dict]:
    """The reporters a synthetase is screened with (over all its wells): one entry per slot and reporter, with the boxes."""
    wells = list(session.scalars(select(PlateWell.id).where(PlateWell.synthetase_id == synthetase_id)))
    merged: dict[tuple[int, int], dict] = {}
    for reporters in well_reporters(session, wells).values():
        for r in reporters:
            entry = merged.setdefault((r["slot"], r["reporter_id"]), {**r, "boxes": []})
            for box in r["boxes"]:
                if box not in entry["boxes"]:
                    entry["boxes"].append(box)
    return [merged[k] for k in sorted(merged)]


def intended_links(session: Session, *, synthetase_id: int | None = None, substrate_id: int | None = None) -> list[dict]:
    """The evidence rows that link synthetases and substrates, with their publications."""
    stmt = (
        select(SynthetaseIntendedSubstrate, Synthetase, Substrate)
        .join(Synthetase, Synthetase.id == SynthetaseIntendedSubstrate.synthetase_id)
        .join(Substrate, Substrate.id == SynthetaseIntendedSubstrate.substrate_id)
        .order_by(Synthetase.name, Substrate.full_name, SynthetaseIntendedSubstrate.id)
    )
    if synthetase_id is not None:
        stmt = stmt.where(SynthetaseIntendedSubstrate.synthetase_id == synthetase_id)
    if substrate_id is not None:
        stmt = stmt.where(SynthetaseIntendedSubstrate.substrate_id == substrate_id)
    rows = session.execute(stmt).all()
    ids = [link.id for link, _, _ in rows]
    references: dict[int, list[Reference]] = {}
    if ids:
        for link_id, reference in session.execute(
            select(SynthetaseIntendedSubstrateReference.synthetase_intended_substrate_id, Reference)
            .join(Reference, Reference.id == SynthetaseIntendedSubstrateReference.reference_id)
            .where(SynthetaseIntendedSubstrateReference.synthetase_intended_substrate_id.in_(ids))
            .order_by(Reference.citation_text)
        ):
            references.setdefault(link_id, []).append(reference)
    return [
        {
            "id": link.id,
            "synthetase": {"id": synthetase.id, "name": synthetase.name},
            "substrate_id": substrate.id,
            "substrate_label": substrate.label,
            "basis": link.basis,
            "confidence": link.confidence,
            "mutation_check": link.mutation_check,
            "evidence": link.evidence,
            "references": references.get(link.id, []),
        }
        for link, synthetase, substrate in rows
    ]


def synthetase_maps(session: Session, synthetase_id: int) -> list[dict]:
    """Plasmid maps whose aaRS ORF equals the synthetase's sequence (the primary one first)."""
    rows = session.execute(
        select(PlasmidMap.id, PlasmidMap.path, PlasmidMap.topology, func.length(PlasmidMap.sequence), SynthetasePlasmidMap.is_primary, SynthetasePlasmidMap.name_hint)
        .join(SynthetasePlasmidMap, SynthetasePlasmidMap.plasmid_map_id == PlasmidMap.id)
        .where(SynthetasePlasmidMap.synthetase_id == synthetase_id)
        .order_by(SynthetasePlasmidMap.is_primary.desc(), PlasmidMap.path)
    ).all()
    return [{"id": r[0], "path": r[1], "topology": r[2], "bp": r[3], "is_primary": bool(r[4]), "name_hint": bool(r[5])} for r in rows]


def synthetase_filter(stmt, *, q: str | None = None, scaffold_id: int | None = None, group_kind: str | None = None,
                      has_sequence: bool | None = None, is_wildtype: bool | None = None, has_map: bool | None = None):
    """Narrow a ``select(Synthetase)``: `q` matches the name, an alias or a mutation written as the lab does (``M241F``);
    `has_map` keeps the synthetases with (True) / without (False) a plasmid map of their own (synthetase_plasmid_map;
    a reporter plasmid's map does not count)."""
    from sqlalchemy import String, cast, or_

    from core.models import ReporterPlasmid, SynthetaseAlias, SynthetaseMutation, SynthetasePlasmidMap, SynthetaseSequence

    if q:
        like = f"%{q.strip()}%"
        label = cast(func.coalesce(SynthetaseMutation.wildtype_residue, ""), String).concat(cast(SynthetaseMutation.position, String)).concat(SynthetaseMutation.mutant_residue)
        stmt = stmt.where(
            or_(
                Synthetase.name.ilike(like),
                Synthetase.aliases.any(SynthetaseAlias.alias.ilike(like)),
                Synthetase.mutations.any(label.ilike(like)),
            )
        )
    if scaffold_id is not None:
        stmt = stmt.where(Synthetase.parent_scaffold_id == scaffold_id)
    if group_kind:
        stmt = stmt.where(
            Synthetase.id.in_(
                select(SynthetaseGroupMember.synthetase_id)
                .join(SynthetaseGroup, SynthetaseGroup.id == SynthetaseGroupMember.synthetase_group_id)
                .where(SynthetaseGroup.kind == group_kind)
            )
        )
    if has_sequence is not None:
        have = select(SynthetaseSequence.synthetase_id)
        stmt = stmt.where(Synthetase.id.in_(have) if has_sequence else Synthetase.id.not_in(have))
    if is_wildtype is not None:
        stmt = stmt.where(Synthetase.is_wildtype == is_wildtype)
    if has_map is not None:
        reporter_maps = select(ReporterPlasmid.plasmid_map_id).where(ReporterPlasmid.plasmid_map_id.is_not(None))
        mapped = select(SynthetasePlasmidMap.synthetase_id).where(SynthetasePlasmidMap.plasmid_map_id.not_in(reporter_maps))
        stmt = stmt.where(Synthetase.id.in_(mapped) if has_map else Synthetase.id.not_in(mapped))
    return stmt


def substrate_options() -> list:
    """Eager loading for lists of substrates (offers and inventory are read in lists)."""
    return [selectinload(Substrate.supplier_offers), selectinload(Substrate.inventory)]


def synthetase_activity_calls(session: Session, synthetase_id: int) -> list[dict]:
    """The literature calls on a synthetase (``synthetase_substrate_activity``): per substrate and paper whether the paper found the substrate incorporated (active) or not (inactive),
    with the number it gives where there is one and the structured measurements behind it. Substrates by name, then active before inactive."""
    return _activity_calls(session, synthetase_id=synthetase_id)


def substrate_activity_calls(session: Session, substrate_id: int) -> list[dict]:
    """The same calls seen from a substrate: per synthetase and paper. Synthetases by name, then active before inactive."""
    return _activity_calls(session, substrate_id=substrate_id)


def _activity_calls(session: Session, *, synthetase_id: int | None = None, substrate_id: int | None = None) -> list[dict]:
    """The calls of one synthetase or one substrate; every call names both sides (the page of a synthetase lists the substrates, that of a substrate the synthetases), sorted by the other side."""
    from core.models import Reference, Substrate, Synthetase, SynthetaseSubstrateActivity

    stmt = (
        select(SynthetaseSubstrateActivity, Substrate, Synthetase, Reference)
        .join(Substrate, Substrate.id == SynthetaseSubstrateActivity.substrate_id)
        .join(Synthetase, Synthetase.id == SynthetaseSubstrateActivity.synthetase_id)
        .join(Reference, Reference.id == SynthetaseSubstrateActivity.reference_id)
        .options(selectinload(SynthetaseSubstrateActivity.measurements))
    )
    if synthetase_id is not None:
        stmt = stmt.where(SynthetaseSubstrateActivity.synthetase_id == synthetase_id)
    if substrate_id is not None:
        stmt = stmt.where(SynthetaseSubstrateActivity.substrate_id == substrate_id)
    rows = session.execute(stmt).all()
    calls = [
        {
            "id": a.id,
            "substrate_id": s.id,
            "substrate_label": s.abbreviation or s.full_name,
            "substrate_full_name": s.full_name,
            "synthetase_id": y.id,
            "synthetase_name": y.name,
            "outcome": a.outcome,
            "reference": {"id": r.id, "citation_type": r.citation_type, "citation_text": r.citation_text, "url_or_doi": r.url_or_doi},
            "relative_activity": a.relative_activity,
            "metric": a.metric,
            "units": a.units,
            "temperature_c": a.temperature_c,
            "source": a.source,
            "measurements": [
                {
                    "metric_name": m.metric_name, "value": m.value, "lower_value": m.lower_value, "upper_value": m.upper_value, "units": m.units, "assay_type": m.assay_type,
                    "assay_readout": m.assay_readout, "normalization_type": m.normalization_type, "normalization_reference": m.normalization_reference,
                    "figure_label": m.figure_label, "is_approximate": bool(m.is_approximate), "notes": m.notes,
                }
                for m in sorted(a.measurements, key=lambda m: m.id)
            ],
        }
        for a, s, y, r in rows
    ]
    side = "synthetase_name" if substrate_id is not None else "substrate_label"
    calls.sort(key=lambda c: (c[side].lower(), c["outcome"] != "active", c["reference"]["citation_text"].lower()))
    return calls


def substrate_literature(session: Session, substrate_id: int) -> list[dict]:
    """Publications about a substrate, with the published PylRS system of the paper where there is one."""
    from core.models import SubstratePylrsSystemReference, SubstrateReference

    rows = session.execute(
        select(Reference, SubstratePylrsSystemReference)
        .select_from(SubstrateReference)
        .join(Reference, Reference.id == SubstrateReference.reference_id)
        .outerjoin(
            SubstratePylrsSystemReference,
            (SubstratePylrsSystemReference.substrate_id == SubstrateReference.substrate_id)
            & (SubstratePylrsSystemReference.reference_id == SubstrateReference.reference_id),
        )
        .where(SubstrateReference.substrate_id == substrate_id)
        .order_by(Reference.citation_text)
    ).all()
    return [
        {
            "reference": reference,
            "system": system.system if system else None,
            "used_concentration": system.used_concentration if system else None,
            "side_effects": system.side_effects if system else None,
        }
        for reference, system in rows
    ]
