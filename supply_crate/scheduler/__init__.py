"""The scheduler: daily restarts, update restarts, the crash guard and alerts, for every server.

`Scheduler` (core.py) runs in a thread inside the manager and coordinates the parts in this package. The rules and
data shapes it follows (settings, crash signs, the restart job) are in supply_crate/schedules.py.
"""

from .core import Scheduler
from .protocol import SchedulerHost

__all__ = ["Scheduler", "SchedulerHost"]
