"""Page data of the administration page (tasks, their last runs, the job output) and the task start, for the SolidJS frontend."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from app.deps import get_db
from core.admin.gpu import gpu_names
from core.admin import TASKS, AdminError, get_job, list_jobs, log_text, start_task
from core.boltz.jobs import default_campaign
from core.cluster.pair_filter import JOBS, LAB, LABELS, LITERATURE, PRESETS, SUBSTRATES, WILDTYPES, PairFilter, filter_options, filter_pairs
from core.prediction.errors import BoltzError

router = APIRouter(prefix="/api/ui/admin", tags=["ui"])


def _confirm_text(task) -> str | None:
    """The question before a task starts; for a task that needs a GPU on a computer without one it says so."""
    if task.needs_gpu and not gpu_names():
        return (task.confirm + "\n\n" if task.confirm else "") + "No NVIDIA GPU was found on this computer (nvidia-smi), so the task will fail or be extremely slow here. Continue anyway?"
    return task.confirm


def _task_dict(item: dict) -> dict:
    task = item["task"]
    return {
        "id": task.id,
        "title": task.title,
        "description": task.description,
        "script": task.script,
        "group": task.group,
        "confirm": _confirm_text(task),
        "needs_gpu": task.needs_gpu,
        "gpu_hint": task.gpu_hint,
        "gpus": gpu_names() if task.needs_gpu else [],
        "has_dry_run": task.has_dry_run,
        "available": task.available,
        "unavailable_reason": task.unavailable_reason,
        "params": [
            {
                "name": p.name, "label": p.label, "kind": p.kind, "choices": list(p.choices), "minimum": p.minimum,
                "help": p.help, "empty_label": p.empty_label, "advanced": p.advanced,
            }
            for p in task.params
        ],
        "running": item["running"],
        "last": item["last"],
        "form_values": item["form_values"],
        "output": item["output"],
    }


@router.get("")
def admin_page():
    context = _panel_context()
    return {
        "tasks": [_task_dict(item) for item in context["tasks"]],
        "groups": [[group, [item["task"].id for item in items]] for group, items in context["groups"]],
        "default_pane": context["default_pane"],
        "jobs": context["jobs"],
        "any_running": context["any_running"],
    }


@router.post("/tasks/{task_id}/run")
async def run_task(task_id: str, request: Request, dry_run: bool = False):
    form = await request.form()
    values = {key: str(value) for key, value in form.items()}
    try:
        start_task(task_id, dry_run=dry_run, params=values)
    except AdminError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"started": task_id}


def _filter_from(text: str) -> PairFilter:
    try:
        return PairFilter.from_json(text)
    except BoltzError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/pair-filter/options")
def pair_filter_options(db: Session = Depends(get_db)):
    """What the pair filter of the job creator offers: the organisms, scaffolds and parent amino acids (with their number of synthetases / substrates), the choices of the
    selects with their labels, and the presets (the fixed selectors as filters)."""
    options = filter_options(db)
    choices = {"wildtype": WILDTYPES, "substrate": SUBSTRATES, "lab": LAB, "literature": LITERATURE, "jobs": JOBS}
    return {
        "organisms": [{"name": name, "count": count} for name, count in options.organisms],
        "scaffolds": [{"name": name, "count": count} for name, count in options.scaffolds],
        "derived_from": [{"name": name, "count": count} for name, count in options.derived_from],
        "n_synthetases": options.n_synthetases,
        "n_substrates": options.n_substrates,
        "choices": {key: [{"key": value, "label": LABELS[key][value]} for value in values] for key, values in choices.items()},
        "presets": [{"name": name, "filter": PairFilter.from_dict(raw).to_dict()} for name, raw in PRESETS.items()],
        "default_campaign": default_campaign(),
    }


@router.get("/pair-filter/preview")
def pair_filter_preview(select: str = Query(""), campaign: str = Query(""), db: Session = Depends(get_db)):
    """How many pairs a filter selects (whether or not they have a job in the campaign: job folders that exist are left as they are when the jobs are made)."""
    pair_filter = _filter_from(select)
    try:
        selected = filter_pairs(db, pair_filter, campaign.strip() or None, materialize=False)
    except BoltzError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {
        "count": selected.count,
        "n_synthetases": selected.n_synthetases,
        "n_substrates": selected.n_substrates,
        "levels": selected.levels,
        "left_out": [{"reason": reason, "count": count} for reason, count in selected.left_out.items()],
        "left_out_total": sum(selected.left_out.values()),
        "description": pair_filter.describe(),
        "filter": pair_filter.effective().to_dict(),
        "examples": [pair.label for pair in selected.pairs[:5]],
    }


@router.get("/jobs/{job_id}")
def job_page(job_id: str):
    job = get_job(job_id)
    if job is None:
        raise HTTPException(404, "Job not found")
    return {"job": job, "log": log_text(job_id)}


# ─────────────────────────────────────────────────────────────────
# helpers (they were part of the Jinja pages)
# ─────────────────────────────────────────────────────────────────


GROUP_ORDER = ("Dashboard", "Import", "Substrate data", "Boltz", "Embeddings")  # the headings of the task list; others follow


def _panel_context(error: str | None = None, submitted: dict[str, dict[str, str]] | None = None) -> dict:
    """`submitted`: task id -> the values just sent for it (kept in the form when they were rejected)."""
    jobs = list_jobs(limit=20)
    running_tasks = {j["task_id"] for j in jobs if j.get("status") == "running"}
    last_by_task: dict[str, dict] = {}
    for job in jobs:  # newest first
        last_by_task.setdefault(job["task_id"], job)
    items = []
    for task in TASKS:
        last = last_by_task.get(task.id)
        # a form starts with what the task was last run with, or with the defaults
        remembered = (last or {}).get("params") or {}
        entered = (submitted or {}).get(task.id, {})
        form_values = {p.name: entered.get(p.name, remembered.get(p.name, p.start)) for p in task.params}
        items.append(
            {
                "task": task,
                "running": task.id in running_tasks,
                "last": last,
                "form_values": form_values,  # not "values": item.values would be the dict method in Jinja
                # the output of a dry run or of a run in progress is shown right in the task's pane
                "output": log_text(last["id"]) if last and (last.get("dry_run") or last.get("status") == "running") else None,
            }
        )
    groups: dict[str, list[dict]] = {}  # the task list's headings, in the order of TASKS
    for item in items:
        groups.setdefault(item["task"].group, []).append(item)
    first_running = next((i["task"].id for i in items if i["running"]), None)
    return {
        "tasks": items,
        "groups": sorted(groups.items(), key=lambda g: GROUP_ORDER.index(g[0]) if g[0] in GROUP_ORDER else len(GROUP_ORDER)),
        "default_pane": first_running or items[0]["task"].id,
        "jobs": jobs,
        "any_running": bool(running_tasks),
        "admin_error": error,
    }
