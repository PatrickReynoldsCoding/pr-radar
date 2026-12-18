import asyncio
from datetime import time, timedelta

import pytest
from builders import ME, NOW, comment, pull_request, thread

from pr_radar.config import AlertConfig, Config
from pr_radar.github import OpenPrs, PrFingerprints, fingerprints_of
from pr_radar.groups import MoveInto, NewGroup, UnknownPr
from pr_radar.models import WeeklyActivity
from pr_radar.radar import Radar
from pr_radar.reminders import ReminderSettings
from pr_radar.store import StateStore
from pr_radar.sync import RateLimit


RATE = RateLimit(limit=5000, remaining=4000, reset_at=NOW, cost=1)


class FakeGitHub:
    def __init__(self) -> None:
        self.mine = [pull_request()]
        self.full_checks = 0
        self.light_checks = 0

    async def fetch_open_prs(self) -> OpenPrs:
        self.full_checks += 1
        return OpenPrs(login=ME, mine=self.mine, review_requests=[], rate_limit=RATE)

    async def fetch_fingerprints(self) -> PrFingerprints:
        self.light_checks += 1
        open_prs = OpenPrs(login=ME, mine=self.mine, review_requests=[], rate_limit=RATE)
        return PrFingerprints(by_pr_id=fingerprints_of(open_prs), rate_limit=RATE)

    async def fetch_weekly_activity(self, since):
        return WeeklyActivity(merged=[], opened=[], reviewed=[])


class FakeJira:
    async def fetch_issues(self, keys):
        return {}


class FakeNotifier:
    def __init__(self) -> None:
        self.titles: list[str] = []

    def send(self, title, subtitle, message, url, group) -> None:
        self.titles.append(title)


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self):
        return self.now


def build(tmp_path):
    always_working = AlertConfig(work_days=list(range(7)), work_start=time(0), work_end=time(23, 59), morning_summary_at=time(23, 59))
    github, notifier, clock = FakeGitHub(), FakeNotifier(), Clock()
    radar = Radar(Config(alerts=always_working), github, FakeJira(), notifier, StateStore(tmp_path / "state.json"), clock)
    return radar, github, notifier, clock


def add_comment_from_sam(github):
    github.mine = [pull_request(threads=[thread("T1", [comment("C1", "sam", 0)])])]


def test_new_comment_sends_one_alert_and_no_duplicate_reminder(tmp_path):
    radar, github, notifier, clock = build(tmp_path)
    asyncio.run(radar.check())
    assert notifier.titles == []
    add_comment_from_sam(github)
    clock.now += timedelta(minutes=2)
    asyncio.run(radar.check())
    assert notifier.titles == ["💬 New comment"]
    clock.now += timedelta(hours=23)
    asyncio.run(radar.check())
    assert notifier.titles == ["💬 New comment"]
    clock.now += timedelta(hours=2)
    asyncio.run(radar.check())
    assert notifier.titles == ["💬 New comment", "⏰ Still waiting on you"]


def test_focus_mode_holds_alerts_then_sends_one_summary(tmp_path):
    radar, github, notifier, clock = build(tmp_path)
    asyncio.run(radar.check())
    radar.start_focus(25)
    add_comment_from_sam(github)
    clock.now += timedelta(minutes=2)
    asyncio.run(radar.check())
    assert notifier.titles == []
    clock.now += timedelta(minutes=25)
    asyncio.run(radar.check())
    assert notifier.titles == ["🎯 Focus time is done"]


def test_quiet_pr_alerts_again_every_stale_days_until_it_changes(tmp_path):
    radar, github, notifier, clock = build(tmp_path)
    radar.update_reminders(ReminderSettings(quiet_days=3))
    asyncio.run(radar.check())
    for _ in range(4):
        clock.now += timedelta(days=1)
        asyncio.run(radar.check())
    assert notifier.titles == ["💤 PR has gone quiet"]
    clock.now += timedelta(days=2)
    asyncio.run(radar.check())
    assert notifier.titles == ["💤 PR has gone quiet"] * 2
    github.mine = [pull_request(updated_minutes_ago=-60 * 24 * 6)]
    asyncio.run(radar.check())
    clock.now += timedelta(days=2)
    asyncio.run(radar.check())
    assert notifier.titles == ["💤 PR has gone quiet"] * 2
    clock.now += timedelta(days=1)
    asyncio.run(radar.check())
    assert notifier.titles == ["💤 PR has gone quiet"] * 3


def test_quiet_alert_waits_for_focus_time_to_end(tmp_path):
    radar, github, notifier, clock = build(tmp_path)
    radar.update_reminders(ReminderSettings(quiet_days=3))
    asyncio.run(radar.check())
    clock.now += timedelta(days=3)
    radar.start_focus(25)
    asyncio.run(radar.check())
    assert notifier.titles == []
    clock.now += timedelta(minutes=25)
    asyncio.run(radar.check())
    assert notifier.titles == ["💤 PR has gone quiet"]


def test_state_survives_a_restart(tmp_path):
    radar, github, notifier, clock = build(tmp_path)
    asyncio.run(radar.check())
    restarted = Radar(radar._config, github, FakeJira(), notifier, StateStore(tmp_path / "state.json"), clock)
    add_comment_from_sam(github)
    asyncio.run(restarted.check())
    assert notifier.titles == ["💬 New comment"]


def test_menubar_says_checking_before_the_first_check(tmp_path):
    radar, github, notifier, clock = build(tmp_path)
    assert radar.menubar().splitlines()[0] == "📡 …"
    asyncio.run(radar.check())
    assert radar.menubar().splitlines()[0] == "✅"


def test_quick_check_without_change_does_no_full_check(tmp_path):
    radar, github, notifier, clock = build(tmp_path)
    asyncio.run(radar.tick())
    clock.now += timedelta(seconds=10)
    asyncio.run(radar.tick())
    assert (github.full_checks, github.light_checks) == (1, 1)


def test_quick_check_that_sees_a_change_runs_a_full_check(tmp_path):
    radar, github, notifier, clock = build(tmp_path)
    asyncio.run(radar.tick())
    github.mine = [pull_request(updated_minutes_ago=0, threads=[thread("T1", [comment("C1", "sam", 0)])])]
    clock.now += timedelta(seconds=10)
    asyncio.run(radar.tick())
    assert (github.full_checks, github.light_checks) == (2, 1)
    assert notifier.titles == ["💬 New comment"]


def test_safety_full_check_runs_after_the_set_minutes(tmp_path):
    radar, github, notifier, clock = build(tmp_path)
    asyncio.run(radar.tick())
    clock.now += timedelta(minutes=5)
    asyncio.run(radar.tick())
    assert github.full_checks == 2


def test_new_speed_is_saved_and_survives_a_restart(tmp_path):
    radar, github, notifier, clock = build(tmp_path)
    radar.update_sync(light_check_seconds=30, full_check_minutes=None)
    restarted = Radar(radar._config, github, FakeJira(), notifier, StateStore(tmp_path / "state.json"), clock)
    assert (restarted.sync_settings.light_check_seconds, restarted.sync_settings.full_check_minutes) == (30, 5)


def test_reminder_settings_default_to_the_chosen_days_and_survive_a_restart(tmp_path):
    radar, github, notifier, clock = build(tmp_path)
    assert radar.dashboard().reminders.unreplied_comments_days == 1
    assert radar.dashboard().reminders.quiet_days == 2
    radar.update_reminders(ReminderSettings(unreplied_comments_days=3))
    restarted, _, _, _ = build(tmp_path)
    assert restarted.dashboard().reminders.unreplied_comments_days == 3


def test_longer_reminder_time_holds_back_the_reminder(tmp_path):
    radar, github, notifier, clock = build(tmp_path)
    asyncio.run(radar.check())
    add_comment_from_sam(github)
    clock.now += timedelta(minutes=2)
    asyncio.run(radar.check())
    radar.update_reminders(ReminderSettings(unreplied_comments_days=2, quiet_days=30))
    clock.now += timedelta(days=1, hours=1)
    asyncio.run(radar.check())
    assert notifier.titles == ["💬 New comment"]
    clock.now += timedelta(days=1)
    asyncio.run(radar.check())
    assert notifier.titles == ["💬 New comment", "⏰ Still waiting on you"]


def test_silenced_pr_sends_no_alerts_until_unsilenced(tmp_path):
    radar, github, notifier, clock = build(tmp_path)
    asyncio.run(radar.check())
    radar.silence(radar.dashboard().views[0].id)
    add_comment_from_sam(github)
    clock.now += timedelta(minutes=2)
    asyncio.run(radar.check())
    clock.now += timedelta(hours=30)
    asyncio.run(radar.check())
    assert notifier.titles == []
    assert radar.dashboard().events == []
    radar.unsilence(radar.dashboard().views[0].id)
    asyncio.run(radar.check())
    assert notifier.titles == ["⏰ Still waiting on you"]


def test_silence_survives_a_restart(tmp_path):
    radar, github, notifier, clock = build(tmp_path)
    radar.silence("PR_1")
    restarted = Radar(radar._config, github, FakeJira(), notifier, StateStore(tmp_path / "state.json"), clock)
    assert restarted.dashboard().silenced == ["PR_1"]


def test_groups_and_pr_placements_are_kept_after_a_restart(tmp_path):
    radar, github, notifier, clock = build(tmp_path)
    asyncio.run(radar.check())
    radar.create_group(NewGroup(name="Login"))
    radar.move_pr_into("PR_1", MoveInto(parent_id="login"))
    restarted = Radar(radar._config, github, FakeJira(), notifier, StateStore(tmp_path / "state.json"), clock)
    asyncio.run(restarted.check())
    assert [pr.id for pr in restarted.groups().focus[0].prs] == ["PR_1"]


def test_placing_a_pr_that_is_not_open_is_refused(tmp_path):
    radar, *_ = build(tmp_path)
    asyncio.run(radar.check())
    radar.create_group(NewGroup(name="Login"))
    with pytest.raises(UnknownPr):
        radar.move_pr_into("PR_closed", MoveInto(parent_id="login"))


def test_a_merged_pr_leaves_its_group(tmp_path):
    radar, github, _, clock = build(tmp_path)
    asyncio.run(radar.check())
    radar.create_group(NewGroup(name="Login"))
    radar.move_pr_into("PR_1", MoveInto(parent_id="login"))
    github.mine = []
    clock.now += timedelta(minutes=2)
    asyncio.run(radar.check())
    assert [entry.kind for entry in radar._state.groups.entries] == ["group"]
