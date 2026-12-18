from datetime import date, datetime
from pathlib import Path

from pydantic import BaseModel

from pr_radar.events import Event, PrSnapshot
from pr_radar.groups import GroupBoard
from pr_radar.reminders import ReminderSettings
from pr_radar.sync import SyncSettings

_MAX_EVENTS = 300


class AppState(BaseModel):
    # None means GitHub has never been checked, so the next check only records a baseline.
    snapshots: dict[str, PrSnapshot] | None = None
    events: list[Event] = []
    last_alerted: dict[str, datetime] = {}
    # The quiet period of each PR at its last "gone quiet" alert.
    quiet_alerted: dict[str, int] = {}
    snoozed_until: dict[str, datetime] = {}
    # Silenced PRs never send an alert, until they are unsilenced.
    silenced: set[str] = set()
    focus_until: datetime | None = None
    held_messages: list[str] = []
    last_morning_summary: date | None = None
    # None means: use the speeds from the config file. The Settings panel saves its choice here.
    sync: SyncSettings | None = None
    reminders: ReminderSettings = ReminderSettings()
    groups: GroupBoard = GroupBoard()


def keep_latest_events(events: list[Event]) -> list[Event]:
    return sorted(events, key=lambda event: event.created_at, reverse=True)[:_MAX_EVENTS]


class StateStore:
    def __init__(self, path: Path) -> None:
        self._path = path

    def load(self) -> AppState:
        if not self._path.exists():
            return AppState()
        return AppState.model_validate_json(self._path.read_text())

    def save(self, state: AppState) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._path.with_suffix(".tmp")
        temporary.write_text(state.model_dump_json(indent=2))
        temporary.replace(self._path)
