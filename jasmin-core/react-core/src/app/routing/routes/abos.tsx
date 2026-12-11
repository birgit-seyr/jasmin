import { lazy } from "react";
import { RequireMembersAndSubscriptions, RequireRole } from "@shared/auth";
import type { AppRoute } from "../types";

// Lazy load all abos components - only loaded when the specific route is accessed
const DashboardSubscriptions = lazy(
  () => import("@features/abos/pages/DashboardSubscriptions"),
);
const SubscriptionEmails = lazy(
  () => import("@features/abos/pages/SubscriptionEmails"),
);
const Subscriptions = lazy(() => import("@features/abos/pages/Subscriptions"));
const DebitsSubscriptions = lazy(
  () => import("@features/abos/pages/DebitsSubscriptions"),
);
const ChargesSubscriptions = lazy(
  () => import("@features/abos/pages/ChargesSubscriptions"),
);
const Jokers = lazy(() => import("@features/abos/pages/Jokers"));

const WaitingListSubscriptions = lazy(
  () => import("@features/abos/pages/WaitingListSubscriptions"),
);
const ShareDeliveries = lazy(
  () => import("@features/abos/pages/ShareDeliveries"),
);
const SepaMandates = lazy(() => import("@features/abos/pages/SepaMandates"));

export const abosRoutes: AppRoute[] = [
  {
    path: "/abos/dashboard",
    element: (
      <RequireMembersAndSubscriptions>
        <RequireRole flag="isOffice">
          <DashboardSubscriptions />
        </RequireRole>
      </RequireMembersAndSubscriptions>
    ),
  },
  {
    path: "/abos/abos-emails",
    element: (
      <RequireMembersAndSubscriptions>
        <RequireRole flag="isOffice">
          <SubscriptionEmails />
        </RequireRole>
      </RequireMembersAndSubscriptions>
    ),
  },
  {
    path: "/abos/share-deliveries",
    element: (
      <RequireMembersAndSubscriptions>
        <RequireRole flag="isOffice">
          <ShareDeliveries />
        </RequireRole>
      </RequireMembersAndSubscriptions>
    ),
  },
  {
    path: "/abos/abos",
    element: (
      <RequireMembersAndSubscriptions>
        <RequireRole flag="isOffice">
          <Subscriptions />
        </RequireRole>
      </RequireMembersAndSubscriptions>
    ),
  },

  {
    path: "/abos/debits-abos",
    element: (
      <RequireMembersAndSubscriptions>
        <RequireRole flag="isOffice">
          <DebitsSubscriptions />
        </RequireRole>
      </RequireMembersAndSubscriptions>
    ),
  },
  {
    path: "/abos/charges",
    element: (
      <RequireMembersAndSubscriptions>
        <RequireRole flag="isOffice">
          <ChargesSubscriptions />
        </RequireRole>
      </RequireMembersAndSubscriptions>
    ),
  },
  {
    path: "/abos/jokers",
    element: (
      <RequireMembersAndSubscriptions>
        <RequireRole flag="isOffice">
          <Jokers />
        </RequireRole>
      </RequireMembersAndSubscriptions>
    ),
  },

  {
    path: "/abos/waiting-list-abos",
    element: (
      <RequireMembersAndSubscriptions>
        <RequireRole flag="isOffice">
          <WaitingListSubscriptions />
        </RequireRole>
      </RequireMembersAndSubscriptions>
    ),
  },
  {
    path: "/abos/sepa-mandates",
    element: (
      <RequireMembersAndSubscriptions>
        <RequireRole flag="isOffice">
          <SepaMandates />
        </RequireRole>
      </RequireMembersAndSubscriptions>
    ),
  },
];
