from typing import Any

from django.db import transaction
from django.db.models import Count
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers as drf_serializers
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.authz.permissions import CanEditCultivation, IsStaff, RolePermissionsMixin
from apps.shared.errors import JobAlreadyRunning
from apps.shared.request_utils import body
from core.serializers import ErrorResponseSerializer

from ..errors import (
    NoBatchesToPlace,
    NoPlotsAvailable,
    NumSolutionsOutOfRange,
    PlanSolveAlreadyRunning,
)
from ..models import CultivationPlanSolution, SolverSettings
from ..query_params import validate_query_params
from ..schemas import catalogue_param
from ..serializers import (
    CultivationPlanSolutionSerializer,
    CultivationPlanSolutionWithDetailsSerializer,
)
from ..services.placements import ProposedPlacement, choose_solution, save_placements


def _whole_number(value: object) -> int | None:
    """``value`` as an int when it is a whole number (or its digits), else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            return None
    return None


class CultivationPlanSolutionViewSet(
    RolePermissionsMixin, viewsets.ReadOnlyModelViewSet
):
    """Candidate placement plans produced by the solver.

    Read-only for the plans themselves (they are generated, not authored), plus
    three actions: kick off a solver run, mark a candidate as *the* plan, and
    store a hand-adjusted set of placements.
    """

    read_permission = IsStaff
    write_permission = CanEditCultivation
    serializer_class = CultivationPlanSolutionSerializer

    def get_queryset(self):
        # metrics reads every placement, so prefetch — otherwise listing N
        # candidates is N queries.
        qs = (
            CultivationPlanSolution.objects.annotate(placement_count=Count("details"))
            .prefetch_related("details__batch")
            .order_by("-year", "version")
        )
        year = validate_query_params(self.request, optional=["year"])["year"]
        if year is not None:
            qs = qs.filter(year=year)
        return qs

    def get_serializer_class(self):
        # The detail view carries every placement so the planner grid renders
        # from a single request.
        if self.action == "retrieve":
            return CultivationPlanSolutionWithDetailsSerializer
        return CultivationPlanSolutionSerializer

    @extend_schema(parameters=[catalogue_param("year", required=False)])
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    @extend_schema(
        request=inline_serializer(
            name="RunCultivationSolverRequest",
            fields={
                "year": drf_serializers.IntegerField(),
                "num_solutions": drf_serializers.IntegerField(
                    required=False,
                    min_value=1,
                    max_value=SolverSettings.MAX_NUM_SOLUTIONS,
                    help_text="Defaults to the tenant's solver setting.",
                ),
            },
        ),
        responses={
            202: inline_serializer(
                name="RunCultivationSolverResponse",
                fields={
                    "job_id": drf_serializers.UUIDField(),
                    "kind": drf_serializers.CharField(),
                    "status": drf_serializers.CharField(),
                },
            ),
            400: ErrorResponseSerializer,
            409: ErrorResponseSerializer,
        },
    )
    @action(detail=False, methods=["post"], url_path="run")
    def run(self, request: Request) -> Response:
        """Enqueue a solver run for a year; poll the returned job for progress.

        Inputs are validated synchronously so an unplannable year is a 400 here
        rather than a job that fails minutes later.
        """
        from apps.notifications.jobs import enqueue_job

        from ..optimizer.loading import load_batches, load_plots
        from ..tasks import run_cultivation_solver

        data = body(request)
        year = _whole_number(data.get("year"))
        if year is None:
            raise NoBatchesToPlace("A year is required.", field="year")
        num_solutions = None
        if data.get("num_solutions") not in (None, ""):
            num_solutions = _whole_number(data.get("num_solutions"))
            if num_solutions is None or not (
                1 <= num_solutions <= SolverSettings.MAX_NUM_SOLUTIONS
            ):
                raise NumSolutionsOutOfRange(
                    "num_solutions must be a whole number from 1 to "
                    f"{SolverSettings.MAX_NUM_SOLUTIONS}.",
                    field="num_solutions",
                )

        if not load_batches(year):
            raise NoBatchesToPlace(
                f"No finalized batches with a bed demand exist for {year}.",
                field="year",
            )
        if not any(plot.cell_capacity > 0 for plot in load_plots()):
            raise NoPlotsAvailable(
                "No outdoor plot has beds configured — add plot contents first."
            )

        # One run per tenant at a time: a solve may hold a worker for hours,
        # and the pool is shared with every tenant's mails and sweeps.
        try:
            with transaction.atomic():
                job = enqueue_job(
                    kind="cultivation.solve_plan",
                    task=run_cultivation_solver,
                    task_kwargs={"year": year, "num_solutions": num_solutions},
                    created_by=(
                        request.user if request.user.is_authenticated else None
                    ),
                    exclusive=True,
                )
        except JobAlreadyRunning as error:
            raise PlanSolveAlreadyRunning(
                "A solver run is still queued or running."
            ) from error
        return Response(
            {"job_id": job.id, "kind": job.kind, "status": job.status},
            status=status.HTTP_202_ACCEPTED,
        )

    # request=None: the action takes no body (the pk in the URL is the whole
    # input), otherwise the generated client demands a pointless payload.
    @extend_schema(request=None, responses={200: CultivationPlanSolutionSerializer})
    @action(detail=True, methods=["post"], url_path="choose")
    def choose(self, request: Request, pk: str | None = None) -> Response:
        """Mark this candidate as the year's chosen plan (unsets any other)."""
        choose_solution(self.get_object())
        # Re-read through get_queryset for the placement_count annotation and
        # the prefetch the metrics need, as the list view serves them.
        solution = self.get_queryset().get(pk=pk)
        return Response(CultivationPlanSolutionSerializer(solution).data)

    @extend_schema(
        request=inline_serializer(
            name="SavePlacementsRequest",
            fields={
                "placements": drf_serializers.ListField(
                    child=drf_serializers.DictField(
                        child=drf_serializers.CharField(),
                        help_text="{batch, plot, start_cell}",
                    )
                ),
            },
        ),
        responses={200: CultivationPlanSolutionWithDetailsSerializer},
    )
    @action(detail=True, methods=["post"], url_path="save_placements")
    def save_placements(self, request: Request, pk: str | None = None) -> Response:
        """Replace this plan's placements with a hand-adjusted set.

        Only physically impossible states are rejected (out of bounds, or two
        crops sharing a cell in the same week) — agronomic judgement stays with
        the gardener.
        """
        solution = self.get_object()
        raw = body(request).get("placements") or []
        proposed = [
            ProposedPlacement(
                batch_id=str(item["batch"]),
                plot_id=str(item["plot"]),
                start_cell=int(item["start_cell"]),
            )
            for item in raw
        ]
        save_placements(solution, proposed)
        solution = (
            CultivationPlanSolution.objects.annotate(placement_count=Count("details"))
            .prefetch_related("details__batch__vegetable")
            .get(pk=solution.pk)
        )
        return Response(CultivationPlanSolutionWithDetailsSerializer(solution).data)
