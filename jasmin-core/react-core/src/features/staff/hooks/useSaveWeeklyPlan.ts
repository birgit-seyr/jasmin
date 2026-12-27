import { useCallback, useRef } from "react";
import { useIsMutating, useQueryClient } from "@tanstack/react-query";
import type { Mutation } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import type { WeeklyPlanGrid } from "@shared/api/generated/models";
import {
  getStaffWeeklyPlanCreateMutationKey,
  getStaffWeeklyPlanGridRetrieveQueryKey,
  staffWeeklyPlanCreate,
  useStaffWeeklyPlanCreate,
} from "@shared/api/generated/staff/staff";
import type { StaffWeeklyPlanCreateMutationVariables } from "@shared/api/generated/staff/staff";
import { notify } from "@shared/utils";
import { getErrorMessage } from "@shared/utils/apiError";
import { gridWithCells } from "@features/staff/utils/weeklyPlanCells";

interface PlanWeek {
  year: number;
  week: number;
}

/** The running saves of one week, whichever visit to the page started them. */
const savesOfWeek = ({ year, week }: PlanWeek) => ({
  mutationKey: getStaffWeeklyPlanCreateMutationKey(),
  predicate: (mutation: Mutation) => {
    const saved = mutation.state.variables as
      | StaffWeeklyPlanCreateMutationVariables
      | undefined;
    return saved?.data.year === year && saved.data.week === week;
  },
});

/**
 * Saves the shown week of the staff plan as a whole. The cached week takes each
 * edit at once and loses it again when the server refuses it.
 */
export function useSaveWeeklyPlan({ year, week }: PlanWeek) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  // Each week as the server last confirmed it, for a refused save to put back.
  const confirmedGridsRef = useRef(new Map<string, WeeklyPlanGrid>());
  // Counts the saves started, so only the newest edit is written to the cache.
  const saveCountRef = useRef(0);

  // A refused save is reported here, so the app-wide mutation toast stays
  // silent. Each save sends the whole week, so they run one after the other: an
  // earlier one must never land last.
  const {
    mutate,
    isPending: isSaving,
    isError: saveFailed,
  } = useStaffWeeklyPlanCreate({
    mutation: {
      mutationKey: getStaffWeeklyPlanCreateMutationKey(),
      scope: { id: "weekly-plan-save" },
      meta: { silent: true },
      // The server refuses a save built on another state of the week than the
      // one it holds. Read as the save starts, not as it is queued: the save
      // before it has brought the week's new revision by then.
      mutationFn: ({ data }) =>
        staffWeeklyPlanCreate({
          ...data,
          base_revision: queryClient.getQueryData<WeeklyPlanGrid>(
            getStaffWeeklyPlanGridRetrieveQueryKey({
              year: data.year,
              week: data.week,
            }),
          )?.revision,
        }),
      onSuccess: (grid, { data }) => {
        confirmedGridsRef.current.set(`${data.year}|${data.week}`, grid);
        // Only the revision: the cached cells may hold a newer edit already.
        queryClient.setQueryData<WeeklyPlanGrid>(
          getStaffWeeklyPlanGridRetrieveQueryKey({
            year: data.year,
            week: data.week,
          }),
          (cached) => cached && { ...cached, revision: grid.revision },
        );
      },
      onError: (error, { data }) => {
        // Keyed, so the queued saves a conflict refuses in turn show one toast.
        notify.error(
          getErrorMessage(error, t("staff.save_failed")),
          "weekly-plan-save",
        );
        // A newer save of the week replaces it as a whole, so only the last one
        // puts the week back. The failing save still counts as running here.
        if (queryClient.isMutating(savesOfWeek(data)) > 1) return;
        const queryKey = getStaffWeeklyPlanGridRetrieveQueryKey({
          year: data.year,
          week: data.week,
        });
        const confirmed = confirmedGridsRef.current.get(
          `${data.year}|${data.week}`,
        );
        if (confirmed) queryClient.setQueryData(queryKey, confirmed);
        void queryClient.invalidateQueries({ queryKey, exact: true });
      },
    },
  });

  const saveWeek = useCallback(
    (cells: Record<string, string>) => {
      const queryKey = getStaffWeeklyPlanGridRetrieveQueryKey({ year, week });
      const cachedGrid = queryClient.getQueryData<WeeklyPlanGrid>(queryKey);
      if (cachedGrid && !queryClient.isMutating(savesOfWeek({ year, week }))) {
        confirmedGridsRef.current.set(`${year}|${week}`, cachedGrid);
      }
      const saveNumber = ++saveCountRef.current;
      // Each save replaces the whole week, so the cached week has to hold this
      // edit: coming back to the week, the next save would delete it otherwise.
      // A fetch still running read the week before the edit. Written once the
      // fetch is cancelled, which puts back what was cached when it started.
      void queryClient.cancelQueries({ queryKey, exact: true }).then(() => {
        if (saveNumber !== saveCountRef.current) return;
        queryClient.setQueryData<WeeklyPlanGrid>(
          queryKey,
          (cached) => cached && gridWithCells(cached, cells),
        );
      });
      const assignments = Object.entries(cells).map(([key, employeeId]) => {
        const [categoryId = "", rowIndex, day] = key.split("|");
        return {
          category_id: categoryId,
          row_index: Number(rowIndex),
          day: Number(day),
          employee_id: employeeId,
        };
      });
      mutate({ data: { year, week, assignments } });
    },
    [queryClient, mutate, year, week],
  );

  const isSavingWeek = useIsMutating(savesOfWeek({ year, week })) > 0;
  return { saveWeek, isSaving, isSavingWeek, saveFailed };
}
