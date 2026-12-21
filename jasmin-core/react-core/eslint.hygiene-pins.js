// Hygiene debt register for the size/complexity gates in eslint.config.js.
//
// Each entry pins ONE file at the worst value it currently has, instead of
// switching the rule off for that file. A pin is a ceiling: the file cannot get
// worse, and a new oversized function added to an already-listed file still
// fails. Switching the rule off per file would have blinded these exact files —
// the ones most likely to grow — which is the opposite of what the gate is for.
//
// The numbers are measured, not chosen. To shrink one: split the function or the
// file, re-run `npm run lint`, and lower the number to whatever the file now
// reports (delete the entry once it drops under the global threshold). A change
// that adds a few lines to a pinned function or file may raise its pin to the
// new measured value; growth beyond that means splitting instead — pins raised
// by whole features are how a gate quietly stops gating.
//
// Global thresholds live in eslint.config.js: complexity 25,
// max-lines-per-function 400, max-lines 1000.

// Cyclomatic complexity per function; worst function in each file.
export const complexityPins = {
  "src/features/abos/modals/AdminConfirmationModalSubscriptions.tsx": 27,
  "src/features/abos/modals/NewSubscriptionModal.tsx": 91,
  "src/features/auth/pages/LoginPage.tsx": 32,
  "src/features/commissioning/components/OrderInfoPanel.tsx": 32,
  "src/features/commissioning/hooks/columns/useOrderColumns.tsx": 31,
  "src/features/commissioning/modals/ShareTypeVariationModal.tsx": 26,
  "src/features/commissioning/pdfs/forResellers/InvoicePDF.tsx": 27,
  "src/features/commissioning/pdfs/zugferd.ts": 32,
  "src/features/configuration/pages/ConfigurationGeneral.tsx": 26,
  "src/features/members/modals/AdminConfirmationModalMembers.tsx": 29,
  "src/features/members/modals/CoopSharesModal.tsx": 33,
  "src/features/members/modals/DeliveryStationMemberModal.tsx": 42,
  "src/features/members/pages/Members.tsx": 43,
  "src/features/public/pages/PublicLegalNoticePage.tsx": 58,
  "src/shared/modals/UserInfoModal.tsx": 49,
  "src/shared/services/api.ts": 29,
  "src/shared/tables/BasicEditableTable/EditableCell.tsx": 32,
  "src/shared/tables/BasicEditableTable/EditableTable.tsx": 48,
  "src/shared/tables/BasicEditableTable/FormInput.tsx": 30,
  "src/shared/tables/BasicEditableTable/useEditableTable.ts": 33,
  "src/shared/ui/JobProgressDrawer.tsx": 27,
};

// Longest function per file, blank lines and comments excluded.
export const functionLengthPins = {
  "src/features/abos/hooks/columns/useSubscriptionListColumns.tsx": 577,
  "src/features/abos/modals/NewSubscriptionModal.tsx": 883,
  "src/features/abos/pages/WaitingListSubscriptions.tsx": 456,
  "src/features/commissioning/hooks/useOrdersData.ts": 487,
  "src/features/commissioning/modals/DeliveryStationDetailModal.tsx": 406,
  "src/features/commissioning/modals/ShareTypeVariationModal.tsx": 425,
  "src/features/commissioning/pages/Forecast.tsx": 406,
  "src/features/commissioning/pages/Invoices.tsx": 565,
  "src/features/commissioning/pages/LoggingStorage.tsx": 451,
  "src/features/commissioning/pages/Orders.tsx": 450,
  "src/features/commissioning/pages/PlanningShareContentBase.tsx": 807,
  "src/features/commissioning/pages/PlanningShareContentLongTermBase.tsx": 493,
  "src/features/commissioning/pages/PurchaseList.tsx": 472,
  "src/features/members/modals/CoopSharesModal.tsx": 439,
  "src/features/members/pages/Members.tsx": 749,
  "src/shared/tables/BasicEditableTable/EditableTable.tsx": 693,
  "src/shared/tables/BasicEditableTable/FormInput.tsx": 412,
  "src/shared/tables/BasicEditableTable/useEditableTable.ts": 460,
};

// Total file length, blank lines and comments INCLUDED — a file you have to
// scroll is a file you have to scroll.
export const fileLengthPins = {
  "src/features/abos/modals/NewSubscriptionModal.tsx": 1269,
  "src/features/commissioning/pages/PlanningShareContentBase.tsx": 1184,
  "src/features/commissioning/pages/__tests__/DocumentationWaste.test.tsx": 1012,
};
