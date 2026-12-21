"""Starting a solver run: one per tenant at a time, since a solve may hold a
shared background worker for hours, and a ``num_solutions`` within the range
the solver settings allow."""

from __future__ import annotations

from types import SimpleNamespace
from unittest import mock

import pytest
from django.urls import reverse
from rest_framework import status

from apps.notifications.models import BackgroundJob

RUN_URL = reverse("plan_solutions-run")
KIND = "cultivation.solve_plan"


@pytest.fixture
def plannable_year(tenant):
    """A year the run's synchronous checks accept, without building a model, and
    no run of this tenant in flight."""
    BackgroundJob.objects.filter(
        kind=KIND,
        status__in=[BackgroundJob.STATUS_QUEUED, BackgroundJob.STATUS_RUNNING],
    ).update(status=BackgroundJob.STATUS_FAILED)
    with (
        mock.patch(
            "apps.cultivation.optimizer.loading.load_batches", return_value=[object()]
        ),
        mock.patch(
            "apps.cultivation.optimizer.loading.load_plots",
            return_value=[SimpleNamespace(cell_capacity=4)],
        ),
        mock.patch("apps.cultivation.tasks.run_cultivation_solver") as task,
    ):
        yield task


@pytest.mark.django_db
class TestSolverRun:
    def test_a_run_is_queued_with_the_asked_number_of_plans(
        self, api_client, tenant, plannable_year, django_capture_on_commit_callbacks
    ):
        with django_capture_on_commit_callbacks(execute=True):
            resp = api_client.post(
                RUN_URL, {"year": 2027, "num_solutions": "3"}, format="json"
            )

        assert resp.status_code == status.HTTP_202_ACCEPTED, resp.content
        plannable_year.assert_called_once()
        assert plannable_year.call_args.kwargs["year"] == 2027
        assert plannable_year.call_args.kwargs["num_solutions"] == 3

    def test_without_a_number_the_setting_decides(
        self, api_client, tenant, plannable_year, django_capture_on_commit_callbacks
    ):
        with django_capture_on_commit_callbacks(execute=True):
            resp = api_client.post(RUN_URL, {"year": 2027}, format="json")

        assert resp.status_code == status.HTTP_202_ACCEPTED, resp.content
        assert plannable_year.call_args.kwargs["num_solutions"] is None

    def test_a_second_run_waits_for_the_first(self, api_client, tenant, plannable_year):
        BackgroundJob.objects.create(kind=KIND, status=BackgroundJob.STATUS_RUNNING)
        before = BackgroundJob.objects.filter(kind=KIND).count()

        resp = api_client.post(RUN_URL, {"year": 2027}, format="json")

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.json()["code"] == "cultivation.plan_solve_already_running"
        assert BackgroundJob.objects.filter(kind=KIND).count() == before

    def test_a_finished_run_does_not_block_the_next(
        self, api_client, tenant, plannable_year
    ):
        BackgroundJob.objects.create(kind=KIND, status=BackgroundJob.STATUS_DONE)

        resp = api_client.post(RUN_URL, {"year": 2027}, format="json")

        assert resp.status_code == status.HTTP_202_ACCEPTED, resp.content

    @pytest.mark.parametrize(
        "num_solutions", [0, 21, -1, "many", 2.5, True, "--5", "²"]
    )
    def test_a_number_out_of_range_is_refused(
        self, api_client, tenant, plannable_year, num_solutions
    ):
        resp = api_client.post(
            RUN_URL, {"year": 2027, "num_solutions": num_solutions}, format="json"
        )

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.json()["code"] == "cultivation.num_solutions_out_of_range"
        assert resp.json()["field"] == "num_solutions"
        plannable_year.assert_not_called()

    @pytest.mark.parametrize("year", [None, "", "next year", "--2027", "²"])
    def test_a_run_needs_a_year(self, api_client, tenant, plannable_year, year):
        resp = api_client.post(RUN_URL, {"year": year}, format="json")

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.json()["code"] == "cultivation.no_batches_to_place"
        assert resp.json()["field"] == "year"
