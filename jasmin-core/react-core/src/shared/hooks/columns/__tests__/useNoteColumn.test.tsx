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

import { useNoteColumn } from "../useNoteColumn";

describe("useNoteColumn", () => {
  it("is an optional free-text note, 25em wide, under the common title", () => {
    const { result } = renderHook(() => useNoteColumn());

    expect(result.current.noteColumn).toMatchObject({
      dataIndex: "note",
      key: "note",
      inputType: "text",
      required: false,
      width: "25em",
    });
    render(<>{result.current.noteColumn.title}</>);
    expect(screen.getByText("commissioning.note")).toBeInTheDocument();
    expect(screen.queryByRole("img")).not.toBeInTheDocument();
  });

  it("names a page's own note and explains it beside the title", () => {
    const { result } = renderHook(() =>
      useNoteColumn({ titleKey: "commissioning.note_forecast", tooltipTitle: "What the note is for" }),
    );

    render(<>{result.current.noteColumn.title}</>);
    expect(screen.getByText("commissioning.note_forecast")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "What the note is for" })).toBeInTheDocument();
  });

  it("leaves the width open and the text at the left when the note fills the row", () => {
    const { result } = renderHook(() => useNoteColumn({ fillRow: true }));

    expect(result.current.noteColumn).not.toHaveProperty("width");
    expect(result.current.noteColumn.align).toBe("left");
  });

  it("keeps the same column across renders with equal options", () => {
    const { result, rerender } = renderHook(() => useNoteColumn({ disabled: true }));
    const first = result.current.noteColumn;

    rerender();

    expect(result.current.noteColumn).toBe(first);
  });
});
