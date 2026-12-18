"""Administration tasks (maintenance scripts) that can be run from the admin page.

    tasks    the registry of available tasks (``TASKS``)
    jobs     starting a task and reading job state and logs (``admin/`` of the data folder)
    worker   the detached process that runs a task's script
"""

from core.admin.errors import AdminError
from core.admin.jobs import get_job, list_jobs, log_text, start_task
from core.admin.tasks import TASKS, AdminParam, AdminTask, get_task

__all__ = [
    "TASKS",
    "AdminError",
    "AdminParam",
    "AdminTask",
    "get_job",
    "get_task",
    "list_jobs",
    "log_text",
    "start_task",
]
