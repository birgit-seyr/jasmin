"""``run_periodic_tasks_now`` fails on a task that raised, on a name it doesn't
know and on both options at once."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

_COMMAND = "apps.shared.tenants.management.commands.run_periodic_tasks_now"


@pytest.fixture
def first():
    return Mock(return_value={"rows": 1})


@pytest.fixture
def second():
    return Mock(return_value=None)


@pytest.fixture(autouse=True)
def tasks(first, second):
    found = [
        ("apps.example.tasks.first", SimpleNamespace(call_local=first)),
        ("apps.example.tasks.second", SimpleNamespace(call_local=second)),
    ]
    with patch(f"{_COMMAND}.periodic_tasks", return_value=found):
        yield


class TestRunPeriodicTasksNow:
    def test_every_task_runs_once(self, first, second):
        call_command("run_periodic_tasks_now")

        first.assert_called_once_with()
        second.assert_called_once_with()

    @pytest.mark.parametrize("options", [{"only": ["second"]}, {"skip": ["first"]}])
    def test_the_options_choose_the_tasks(self, first, second, options):
        call_command("run_periodic_tasks_now", **options)

        first.assert_not_called()
        second.assert_called_once_with()

    @pytest.mark.parametrize("option", ["only", "skip"])
    def test_an_unknown_name_is_refused_before_anything_runs(
        self, first, second, option
    ):
        with pytest.raises(CommandError, match="thrid"):
            call_command("run_periodic_tasks_now", **{option: ["first", "thrid"]})

        first.assert_not_called()
        second.assert_not_called()

    def test_both_options_at_once_are_refused(self, first, second):
        with pytest.raises(CommandError, match="mutually exclusive"):
            call_command("run_periodic_tasks_now", only=["first"], skip=["second"])

        first.assert_not_called()
        second.assert_not_called()

    def test_a_failed_task_fails_the_command_after_the_others_ran(self, first, second):
        first.side_effect = RuntimeError("broken")

        with pytest.raises(CommandError, match="1 failed"):
            call_command("run_periodic_tasks_now")

        second.assert_called_once_with()
