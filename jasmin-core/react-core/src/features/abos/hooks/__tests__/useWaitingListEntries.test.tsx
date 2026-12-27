import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook } from "@testing-library/react";
import { expect, it, vi } from "vitest";

vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  getCommissioningAbosListQueryKey: (params?: unknown) => ["abos", params],
  getCommissioningDeliveryStationsDaysListQueryKey: () => ["station-days"],
  getCommissioningShareTypeVariationsListQueryKey: () => ["variations"],
  useCommissioningAbosList: () => ({ data: [], isLoading: false }),
}));

import { useWaitingListEntries } from "../useWaitingListEntries";

it("refetches the free places together with the entries", () => {
  const queryClient = new QueryClient();
  const invalidate = vi.spyOn(queryClient, "invalidateQueries");
  const { result } = renderHook(() => useWaitingListEntries(), {
    wrapper: ({ children }: { children: React.ReactNode }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    ),
  });

  result.current.invalidateData();

  const refetched = invalidate.mock.calls.map(([filters]) => filters?.queryKey);
  expect(refetched).toContainEqual(["abos", { on_waiting_list: true }]);
  expect(refetched).toContainEqual(["station-days"]);
  expect(refetched).toContainEqual(["variations"]);
});
