/**
 * ``useSubscriptionListData``: a saved row is written into the page's cached
 * list, which the "needs attention" count reads.
 *
 * Boundary mocked: the list query hook and every option source; the query key
 * helper and the query client are real.
 */
import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import { expect, it, vi } from "vitest";

vi.mock(
  "@shared/api/generated/commissioning/commissioning",
  async (importOriginal) => ({
    ...(await importOriginal<
      typeof import("@shared/api/generated/commissioning/commissioning")
    >()),
    useCommissioningAbosList: () => ({ data: [], isFetching: false }),
  }),
);
vi.mock("../useRefreshCapacity", () => ({ useRefreshCapacity: () => () => {} }));
vi.mock("@hooks/useAllShareTypeVariations", () => ({
  useAllShareTypeVariations: () => ({ shareTypeVariations: [] }),
}));
vi.mock("@hooks/configuration/useDateFormat", () => ({
  useDateFormat: () => ({ dateFormat: "DD.MM.YYYY" }),
}));
vi.mock("@hooks/useDeliveryStationDays", () => ({
  useDeliveryStationDays: () => ({ deliveryStationDays: [] }),
}));
vi.mock("@hooks/useInvalidateAfterTableMutation", () => ({
  useInvalidateAfterTableMutation: () => ({ onDeleteSuccess: () => {} }),
}));
vi.mock("@hooks/useMembers", () => ({ useMembers: () => ({ members: [] }) }));
vi.mock("@hooks/usePaymentCycles", () => ({
  usePaymentCycles: () => ({ paymentCycles: [] }),
}));
vi.mock("@hooks/useShareTypes", () => ({
  useShareTypes: () => ({ shareTypes: [] }),
}));

import { getCommissioningAbosListQueryKey } from "@shared/api/generated/commissioning/commissioning";
import type { Subscription } from "@shared/api/generated/models";
import { useSubscriptionListData } from "../useSubscriptionListData";

const LIST_KEY = getCommissioningAbosListQueryKey({
  on_waiting_list: false,
  waiting_list_offer_declined_or_expired: false,
});

function renderListData() {
  const queryClient = new QueryClient();
  queryClient.setQueryData(LIST_KEY, [
    { id: "sub-1", quantity: 1 } as Subscription,
  ]);
  const { result } = renderHook(() => useSubscriptionListData(), {
    wrapper: ({ children }: { children: React.ReactNode }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    ),
  });
  return {
    result,
    rows: () => queryClient.getQueryData(LIST_KEY),
    isInvalidated: () => queryClient.getQueryState(LIST_KEY)?.isInvalidated,
  };
}

it("puts a created subscription first in the cached list", () => {
  const { result, rows } = renderListData();

  act(() =>
    result.current.onSaveSuccess({ key: "sub-2", id: "sub-2", quantity: 2 }, "create"),
  );

  expect(rows()).toEqual([
    { key: "sub-2", id: "sub-2", quantity: 2 },
    { id: "sub-1", quantity: 1 },
  ]);
});

it.each([
  { name: "refetches the list", previous_subscription: "sub-1", refetches: true },
  { name: "leaves the list as it is", previous_subscription: null, refetches: false },
])(
  "$name after a create whose previous term is $previous_subscription",
  ({ previous_subscription, refetches }) => {
    const { result, isInvalidated } = renderListData();

    act(() =>
      result.current.onSaveSuccess(
        { key: "sub-2", id: "sub-2", previous_subscription },
        "create",
      ),
    );

    expect(isInvalidated()).toBe(refetches);
  },
);

it("replaces an edited subscription in the cached list", () => {
  const { result, rows } = renderListData();

  act(() =>
    result.current.onSaveSuccess({ key: "sub-1", id: "sub-1", quantity: 3 }, "update"),
  );

  expect(rows()).toEqual([{ key: "sub-1", id: "sub-1", quantity: 3 }]);
});

it("keeps a subscription the save put on the waiting list out of the list", () => {
  const { result, rows } = renderListData();

  act(() =>
    result.current.onSaveSuccess(
      { key: "sub-2", id: "sub-2", on_waiting_list: true },
      "create",
    ),
  );

  expect(rows()).toEqual([{ id: "sub-1", quantity: 1 }]);
});
