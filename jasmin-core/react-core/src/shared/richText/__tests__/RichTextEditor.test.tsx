/**
 * RichTextEditor with the real Tiptap editor: what it loads from stored HTML,
 * what it writes back, its toolbar, and the template-variable chips.
 */
import type { Editor } from "@tiptap/react";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { MutableRefObject } from "react";
import { describe, expect, it, vi } from "vitest";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

import RichTextEditor from "../RichTextEditor";
import { fromEditorHtml } from "../storedHtml";

type EditorRef = MutableRefObject<Editor | null>;

function renderEditor(
  props: Partial<React.ComponentProps<typeof RichTextEditor>> = {},
) {
  const onChange = vi.fn();
  const editorRef: EditorRef = { current: null };
  const view = render(
    <RichTextEditor
      ariaLabel="Text"
      onChange={onChange}
      editorRef={editorRef}
      {...props}
    />,
  );
  const editor = () => {
    if (!editorRef.current) throw new Error("The editor is not mounted.");
    return editorRef.current;
  };
  return { ...view, onChange, editor };
}

const textbox = () => screen.getByRole("textbox", { name: "Text" });

/** What the editor writes for its current text, as a change emits it. */
const savedHtml = (editor: Editor) => fromEditorHtml(editor.getHTML());

describe("RichTextEditor — stored HTML", () => {
  it("shows the stored text", () => {
    renderEditor({ value: "<p>Collect at the <strong>barn</strong>.</p>" });

    expect(textbox()).toHaveTextContent("Collect at the barn.");
    expect(textbox().querySelector("strong")).toHaveTextContent("barn");
  });

  it("writes semantic lists, blank lines, links and colours as the backend keeps them", () => {
    const stored =
      "<h2>Pick-up</h2>" +
      "<p>Collect&nbsp;at&nbsp;the&nbsp;<strong>barn</strong>.</p>" +
      "<p><br></p>" +
      "<ul><li>Bring a bag</li><li>Ring the <em>bell</em></li></ul>" +
      '<p><a href="https://example.org/map" target="_blank">Map</a> and ' +
      '<span style="color: rgb(230, 0, 0);">hours</span> ' +
      '<span style="background-color: rgb(255, 255, 0);">today</span> <s>never</s> <u>always</u></p>';
    const { editor } = renderEditor({ value: stored, strike: true });

    const html = savedHtml(editor());

    expect(html).toContain("<h2>Pick-up</h2>");
    expect(html).toContain("<p><br></p>");
    expect(html).toContain(
      "<ul><li>Bring a bag</li><li>Ring the <em>bell</em></li></ul>",
    );
    expect(html).toContain('href="https://example.org/map"');
    expect(html).toContain('<span style="color: rgb(230, 0, 0);">hours</span>');
    expect(html).toContain(
      '<span style="background-color: rgb(255, 255, 0);">today</span>',
    );
    expect(html).toContain("<s>never</s>");
    expect(html).toContain("<u>always</u>");
    expect(html).not.toContain("<mark");
  });

  it("keeps the bullets of an editing-surface list", () => {
    const { editor } = renderEditor({
      value:
        '<ol><li data-list="bullet"><span class="ql-ui" contenteditable="false"></span>Bag</li>' +
        '<li data-list="ordered">Ring</li></ol>',
    });

    expect(savedHtml(editor())).toBe(
      "<ul><li>Bag</li></ul><ol><li>Ring</li></ol>",
    );
  });

  it("drops a link with a scheme the backend refuses", () => {
    const { editor } = renderEditor({
      value: '<p><a href="javascript:alert(1)">Click</a> <a href="ftp://x.test">Files</a></p>',
    });

    const html = savedHtml(editor());

    expect(html).not.toContain("<a");
    expect(html).toContain("Click");
  });

  it("drops what the backend's allowlist doesn't keep", () => {
    const { editor } = renderEditor({
      value:
        "<blockquote>Quote</blockquote><pre><code>code</code></pre><hr><p><mark>marked</mark> <code>x</code></p>",
    });

    const html = savedHtml(editor());

    expect(html).not.toMatch(/<(blockquote|pre|code|hr|mark)/);
    expect(html).toContain("Quote");
    expect(html).toContain("marked");
  });

  it("loads stored HTML without running anything in it", () => {
    const constructed = vi.fn();
    customElements.define(
      "editor-html-probe",
      class extends HTMLElement {
        constructor() {
          super();
          constructed();
        }
      },
    );
    const setInnerHtml = vi.spyOn(Element.prototype, "innerHTML", "set");

    renderEditor({
      value:
        '<p>Hi&nbsp;there<img src="x" onerror="window.alert(1)"><editor-html-probe></editor-html-probe></p>',
    });

    expect(textbox()).toHaveTextContent("Hi there");
    expect(constructed).not.toHaveBeenCalled();
    const pageWrites = setInnerHtml.mock.calls.filter(([html], call) => {
      const element = setInnerHtml.mock.contexts[call];
      return (
        html.includes("Hi&nbsp;there") &&
        element instanceof Element &&
        element.ownerDocument === document
      );
    });
    expect(pageWrites).toEqual([]);
  });

  it("takes a new value from outside without reporting it as a change", () => {
    const { rerender, onChange } = renderEditor({ value: "<p>First</p>" });

    rerender(
      <RichTextEditor ariaLabel="Text" onChange={onChange} value="<p>Second</p>" />,
    );

    expect(textbox()).toHaveTextContent("Second");
    expect(onChange).not.toHaveBeenCalled();
  });

  it("writes an emptied editor as one blank line", () => {
    const { editor, onChange } = renderEditor({ value: "<p>Gone</p>" });

    act(() => {
      editor().commands.clearContent(true);
    });

    expect(onChange).toHaveBeenLastCalledWith("<p><br></p>");
  });
});

describe("RichTextEditor — toolbar", () => {
  it("names every control", () => {
    renderEditor({ strike: true });

    const toolbar = screen.getByRole("toolbar", { name: "common.rich_text.toolbar" });
    for (const name of [
      "bold",
      "italic",
      "underline",
      "strike",
      "ordered_list",
      "bullet_list",
      "text_color",
      "background_color",
      "link",
      "clear_formatting",
    ]) {
      expect(
        screen.getByRole("button", { name: `common.rich_text.${name}` }),
      ).toBeInTheDocument();
    }
    expect(toolbar).toContainElement(
      screen.getByRole("combobox", { name: "common.rich_text.text_style" }),
    );
  });

  it("offers strikethrough only where asked", () => {
    renderEditor();

    expect(
      screen.queryByRole("button", { name: "common.rich_text.strike" }),
    ).not.toBeInTheDocument();
  });

  it("makes the selected text bold and shows the button pressed", async () => {
    const { editor, onChange } = renderEditor({ value: "<p>Fresh eggs</p>" });
    act(() => {
      editor().commands.setTextSelection({ from: 1, to: 6 });
    });

    await userEvent.click(
      screen.getByRole("button", { name: "common.rich_text.bold" }),
    );

    expect(onChange).toHaveBeenLastCalledWith(
      "<p><strong>Fresh</strong> eggs</p>",
    );
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "common.rich_text.bold" }),
      ).toHaveAttribute("aria-pressed", "true"),
    );
  });

  it("turns a line into a bulleted list", async () => {
    const { onChange } = renderEditor({ value: "<p>Carrots</p>" });

    await userEvent.click(
      screen.getByRole("button", { name: "common.rich_text.bullet_list" }),
    );

    expect(onChange).toHaveBeenLastCalledWith("<ul><li>Carrots</li></ul>");
  });

  it("links the selected text to a typed address", async () => {
    const { editor, onChange } = renderEditor({ value: "<p>Our map</p>" });
    act(() => {
      editor().commands.setTextSelection({ from: 5, to: 8 });
    });

    await userEvent.click(
      screen.getByRole("button", { name: "common.rich_text.link" }),
    );
    await userEvent.type(
      await screen.findByRole("textbox", { name: "common.rich_text.link_address" }),
      "farm.example/map{Enter}",
    );

    expect(onChange.mock.lastCall?.[0]).toContain(
      '<a href="https://farm.example/map">map</a>',
    );
  });

  it("refuses a link the backend would drop", async () => {
    const { editor, onChange } = renderEditor({ value: "<p>Click</p>" });
    act(() => {
      editor().commands.setTextSelection({ from: 1, to: 6 });
    });

    await userEvent.click(
      screen.getByRole("button", { name: "common.rich_text.link" }),
    );
    await userEvent.type(
      await screen.findByRole("textbox", { name: "common.rich_text.link_address" }),
      "javascript:alert(1){Enter}",
    );

    expect(screen.getByText("common.rich_text.invalid_link")).toBeInTheDocument();
    expect(onChange).not.toHaveBeenCalled();
  });

  it("colours the selected text from the palette as a span style", async () => {
    const { editor, onChange } = renderEditor({ value: "<p>Red</p>" });
    act(() => {
      editor().commands.setTextSelection({ from: 1, to: 4 });
    });

    await userEvent.click(
      screen.getByRole("button", { name: "common.rich_text.text_color" }),
    );
    await userEvent.click(
      await screen.findByRole("button", { name: "common.rich_text.color.red" }),
    );
    await userEvent.click(
      screen.getByRole("button", { name: "common.rich_text.background_color" }),
    );
    const backgrounds = await screen.findByRole("group", {
      name: "common.rich_text.background_color",
    });
    await userEvent.click(
      within(backgrounds).getByRole("button", {
        name: "common.rich_text.color.yellow",
      }),
    );

    // The DOM may write a colour back as rgb().
    expect(onChange.mock.lastCall?.[0]).toMatch(
      /^<p><span style="color: (#e60000|rgb\(230, 0, 0\)); background-color: (#ffff00|rgb\(255, 255, 0\));?">Red<\/span><\/p>$/,
    );
  });

  it("takes the colour off again", async () => {
    const { editor, onChange } = renderEditor({
      value: '<p><span style="color: rgb(230, 0, 0);">Red</span></p>',
    });
    act(() => {
      editor().commands.setTextSelection({ from: 1, to: 4 });
    });

    await userEvent.click(
      screen.getByRole("button", { name: "common.rich_text.text_color" }),
    );
    await userEvent.click(
      await screen.findByRole("button", { name: "common.rich_text.remove_color" }),
    );

    expect(onChange).toHaveBeenLastCalledWith("<p>Red</p>");
  });
});

describe("RichTextEditor — template variables", () => {
  const CHIP =
    '<span class="email-tpl-var" data-var="user.first_name" contenteditable="false">Vorname Mitglied</span>';

  it("reads and writes the chip markup", () => {
    const { editor } = renderEditor({
      variables: true,
      value: `<p>Hallo ${CHIP}!</p>`,
    });

    expect(savedHtml(editor())).toBe(`<p>Hallo ${CHIP}!</p>`);
  });

  it("inserts a chip at the cursor", () => {
    const { editor, onChange } = renderEditor({
      variables: true,
      value: "<p>Hallo !</p>",
    });

    act(() => {
      editor()
        .chain()
        .setTextSelection(7)
        .insertContent({
          type: "tplVar",
          attrs: { name: "user.first_name", label: "Vorname Mitglied" },
        })
        .run();
    });

    expect(onChange).toHaveBeenLastCalledWith(`<p>Hallo ${CHIP}!</p>`);
  });

  it("keeps the subject on one line: Enter starts no other", async () => {
    const { onChange } = renderEditor({
      singleLine: true,
      variables: true,
      value: `<p>Hallo ${CHIP}</p>`,
    });

    expect(screen.queryByRole("toolbar")).not.toBeInTheDocument();
    await userEvent.click(textbox());
    await userEvent.keyboard("{Enter}");

    expect(onChange).not.toHaveBeenCalled();
    expect(textbox().querySelectorAll("p")).toHaveLength(1);
  });

  it("shows a read-only text without a toolbar", () => {
    renderEditor({ readOnly: true, variables: true, value: `<p>${CHIP}</p>` });

    expect(screen.queryByRole("toolbar")).not.toBeInTheDocument();
    expect(textbox()).toHaveAttribute("contenteditable", "false");
  });
});
