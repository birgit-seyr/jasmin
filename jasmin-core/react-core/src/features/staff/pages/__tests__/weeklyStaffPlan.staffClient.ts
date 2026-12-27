import { useMutation, useQuery } from "@tanstack/react-query";
import type { UseMutationOptions } from "@tanstack/react-query";

import type {
  StaffWeeklyPlanGridRetrieveParams,
  WeeklyPlanCopyRequest,
  WeeklyPlanGrid,
  WeeklyPlanReplaceRequest,
} from "@shared/api/generated/models";

interface StaffApi {
  fetchGrid: (params: StaffWeeklyPlanGridRetrieveParams) => Promise<WeeklyPlanGrid>;
  replaceWeek: (data: WeeklyPlanReplaceRequest) => Promise<WeeklyPlanGrid>;
  copyWeek: (data: WeeklyPlanCopyRequest) => Promise<WeeklyPlanGrid>;
}

interface MutationOptions<Data> {
  mutation?: UseMutationOptions<WeeklyPlanGrid, unknown, { data: Data }>;
}

/** The generated client's weekly plan hooks, real TanStack hooks around `api`. */
export function staffClientHooks(
  gridQueryKey: (params: StaffWeeklyPlanGridRetrieveParams) => readonly unknown[],
  api: StaffApi,
) {
  return {
    useStaffWeeklyPlanGridRetrieve: (
      params: StaffWeeklyPlanGridRetrieveParams,
      options?: { query?: { enabled?: boolean } },
    ) =>
      useQuery({
        queryKey: gridQueryKey(params),
        queryFn: () => api.fetchGrid(params),
        ...options?.query,
      }),
    staffWeeklyPlanCreate: (data: WeeklyPlanReplaceRequest) =>
      api.replaceWeek(data),
    // As the generated hook: the caller's own `mutationFn` wins.
    useStaffWeeklyPlanCreate: (
      options?: MutationOptions<WeeklyPlanReplaceRequest>,
    ) =>
      useMutation({
        mutationFn: ({ data }: { data: WeeklyPlanReplaceRequest }) =>
          api.replaceWeek(data),
        ...options?.mutation,
      }),
    useStaffWeeklyPlanCopyCreate: (
      options?: MutationOptions<WeeklyPlanCopyRequest>,
    ) =>
      useMutation({
        ...options?.mutation,
        mutationFn: ({ data }: { data: WeeklyPlanCopyRequest }) =>
          api.copyWeek(data),
      }),
  };
}
