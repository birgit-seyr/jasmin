import { render, renderHook, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

// One `t` for every render, as react-i18next keeps it.
const i18nMock = vi.hoisted(() => ({
  t: (key: string, fallback?: unknown) =>
    typeof fallback === "string" ? fallback : key,
}));

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: i18nMock.t,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

import { useIsActiveColumn } from "../useIsActiveColumn";

describe("useIsActiveColumn", () => {
  it("is an optional, sortable checkbox on is_active with an explained title", () => {
    const { result } = renderHook(() => useIsActiveColumn());

    expect(result.current).toMatchObject({
      dataIndex: "is_active",
      key: "is_active",
      inputType: "checkbox",
      required: false,
      sortable: true,
    });
    render(<>{result.current.title}</>);
    expect(screen.getByText("commissioning.is_active")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "tooltip.is_active_description" })).toBeInTheDocument();
  });

  it("lets the caller's options win", () => {
    const options = { disabled: true, width: "6em", sortable: false };
    const { result } = renderHook(() => useIsActiveColumn(options));

    expect(result.current).toMatchObject({ dataIndex: "is_active", disabled: true, width: "6em", sortable: false });
  });

  it("explains the column with the caller's tooltip, which stays out of the column config", () => {
    const options = { tooltipTitle: "An inactive station gets no amounts." };
    const { result } = renderHook(() => useIsActiveColumn(options));

    expect(result.current).not.toHaveProperty("tooltipTitle");
    render(<>{result.current.title}</>);
    expect(screen.getByRole("img", { name: "An inactive station gets no amounts." })).toBeInTheDocument();
    expect(screen.queryByRole("img", { name: "tooltip.is_active_description" })).not.toBeInTheDocument();
  });

  it("hands back the same column on every render without options", () => {
    const { result, rerender } = renderHook(() => useIsActiveColumn());
    const first = result.current;

    rerender();

    expect(result.current).toBe(first);
  });
});
