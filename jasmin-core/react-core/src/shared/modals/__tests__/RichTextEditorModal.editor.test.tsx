/**
 * RichTextEditorModal with the real editor, which reads the stored HTML it is
 * given as soon as the modal opens.
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

// The canonical mock, with one `t` for every render as react-i18next keeps it:
// the editor re-validates its text whenever `t` changes.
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

import RichTextEditorModal from "../RichTextEditorModal";

// Word's list markup, with an element that would run code once upgraded.
const WORD_LIST_HTML =
  '<html xmlns:w="urn:schemas-microsoft-com:office:word"><body>' +
  '<p style="mso-list:l0 level1">Bring&nbsp;a&nbsp;bag<word-list-probe></word-list-probe></p>' +
  "</body></html>";

// Saved with the earlier editor: a blank line and a bulleted list.
const STORED_HTML =
  "<h2>Pick-up</h2>" +
  "<p>Collect&nbsp;at&nbsp;the&nbsp;<strong>barn</strong>.</p>" +
  "<p><br></p>" +
  "<ul><li>Bring&nbsp;a&nbsp;bag</li></ul>" +
  '<p><a href="https://example.org/map">Map</a></p>';

describe("RichTextEditorModal with the editor", () => {
  it("opens Word list markup without running anything in it", async () => {
    const constructed = vi.fn();
    customElements.define(
      "word-list-probe",
      class extends HTMLElement {
        constructor() {
          super();
          constructed();
        }
      },
    );

    render(
      <RichTextEditorModal
        visible
        value={WORD_LIST_HTML}
        onSave={vi.fn()}
        onClose={vi.fn()}
      />,
    );

    expect(await screen.findByText("Bring a bag")).toBeInTheDocument();
    expect(constructed).not.toHaveBeenCalled();
  });

  it("saves the stored HTML unchanged when nothing was edited", async () => {
    const onSave = vi.fn();
    const onClose = vi.fn();
    render(
      <RichTextEditorModal
        visible
        value={STORED_HTML}
        onSave={onSave}
        onClose={onClose}
      />,
    );
    expect(await screen.findByText("Map")).toHaveAttribute(
      "href",
      "https://example.org/map",
    );

    await userEvent.click(screen.getByRole("button", { name: /common\.save/ }));

    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
    expect(onSave).toHaveBeenCalledWith(STORED_HTML);
  });

  it("keeps the blank line and the bullets once the text is edited", async () => {
    const onSave = vi.fn();
    render(
      <RichTextEditorModal
        visible
        value={STORED_HTML}
        onSave={onSave}
        onClose={vi.fn()}
        maxLines={10}
      />,
    );

    // The cursor starts in the heading, which turns into a paragraph.
    await userEvent.click(
      await screen.findByRole("button", {
        name: "common.rich_text.clear_formatting",
      }),
    );
    await userEvent.click(screen.getByRole("button", { name: /common\.save/ }));

    await waitFor(() => expect(onSave).toHaveBeenCalledTimes(1));
    const saved = onSave.mock.lastCall?.[0] as string;
    expect(saved).toMatch(/^<p>Pick-up<\/p>/);
    expect(saved).toContain("<p><br></p>");
    expect(saved).toContain("<ul><li>Bring&nbsp;a&nbsp;bag</li></ul>");
    expect(screen.getByText("common.lines: 4 / 10")).toBeInTheDocument();
  });
});
