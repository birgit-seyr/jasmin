import { describe, expect, it } from "vitest";

import {
  fromEditorHtml,
  isAllowedLink,
  nestQuillLists,
  toDisplayHtml,
  toEditorHtml,
} from "../storedHtml";

const UI = '<span class="ql-ui" contenteditable="false"></span>';

describe("nestQuillLists", () => {
  it("leaves semantic lists as they are", () => {
    const html =
      "<ol><li>Order<ul><li>by Monday</li></ul></li></ol><ul><li>Bring a bag</li></ul>";

    expect(nestQuillLists(html)).toBe(html);
  });

  it("splits an editing-surface list into bulleted and numbered lists", () => {
    expect(
      nestQuillLists(
        "<p>Bring:</p>" +
          `<ol><li data-list="bullet">${UI}Bag</li><li data-list="bullet">${UI}Coins</li>` +
          `<li data-list="ordered">${UI}Ring</li><li data-list="ordered">${UI}Wait</li></ol>` +
          "<p>Thanks!</p>",
      ),
    ).toBe(
      "<p>Bring:</p><ul><li>Bag</li><li>Coins</li></ul>" +
        "<ol><li>Ring</li><li>Wait</li></ol><p>Thanks!</p>",
    );
  });

  it("nests indented items into the item above them", () => {
    expect(
      nestQuillLists(
        '<ol><li data-list="ordered">Order</li>' +
          '<li data-list="bullet" class="ql-indent-1">by Monday</li>' +
          '<li data-list="bullet" class="ql-indent-1">by noon</li>' +
          '<li data-list="ordered">Collect</li></ol>',
      ),
    ).toBe(
      "<ol><li>Order<ul><li>by Monday</li><li>by noon</li></ul></li><li>Collect</li></ol>",
    );
  });

  it("gives an item indented past its parent level an empty parent item", () => {
    expect(
      nestQuillLists(
        '<ol><li data-list="bullet" class="ql-indent-1">Deep</li></ol>',
      ),
    ).toBe("<ul><li><ul><li>Deep</li></ul></li></ul>");
  });

  it("bullets checklist items", () => {
    expect(
      nestQuillLists(
        '<ol><li data-list="checked">Done</li><li data-list="unchecked">Open</li></ol>',
      ),
    ).toBe("<ul><li>Done</li><li>Open</li></ul>");
  });

  it("keeps an item's formatting", () => {
    expect(
      nestQuillLists(
        `<ol><li data-list="bullet">${UI}<strong>Fresh</strong> eggs</li></ol>`,
      ),
    ).toBe("<ul><li><strong>Fresh</strong> eggs</li></ul>");
  });
});

describe("toDisplayHtml", () => {
  it("keeps the editor's formatting, colours and links", () => {
    const html =
      "<h2>Pickup</h2><p><strong>Bring</strong> <em>a</em> <u>bag</u> <s>today</s></p>" +
      '<ol start="3"><li>Ring</li></ol><ul><li>Wait</li></ul>' +
      '<p><span style="color: rgb(230, 0, 0); background-color: rgb(255, 255, 0)">red</span> ' +
      '<a href="https://example.org/map" rel="noopener noreferrer">Map</a></p>';

    expect(toDisplayHtml(html)).toBe(html);
  });

  it("drops what loads, runs, collects input or restyles the page", () => {
    const shown = toDisplayHtml(
      "<style>p { display: none }</style>" +
        '<p onclick="window.alert(1)" class="ant-modal-wrap" id="root">Hi</p>' +
        '<img src="https://tracker.example/pixel.gif">' +
        '<form action="https://evil.example"><input name="iban"><button>Send</button></form>' +
        '<iframe src="https://evil.example"></iframe><script>alert(1)</script>' +
        '<a href="javascript:alert(1)">run</a>',
    );

    expect(shown).toBe("<p>Hi</p>Send<a>run</a>");
  });

  it("keeps only the colours of a style, on any element", () => {
    expect(
      toDisplayHtml(
        '<a href="https://evil.example/login" style="position:fixed;inset:0;opacity:0">x</a>' +
          '<p style="color: red; position: fixed; background-image: url(https://tracker.example/p.gif)">y</p>',
      ),
    ).toBe('<a href="https://evil.example/login">x</a><p style="color: red">y</p>');
  });

  it("shows the earlier editor's bullets as bullets", () => {
    expect(
      toDisplayHtml(`<ol><li data-list="bullet">${UI}Bag</li><li data-list="ordered">${UI}Bell</li></ol>`),
    ).toBe("<ul><li>Bag</li></ul><ol><li>Bell</li></ol>");
  });

  it("keeps the layout a text written elsewhere brings", () => {
    const html =
      '<div><b>Bold</b> <i>italic</i></div><hr><table><tbody><tr><td colspan="2">Cell</td></tr></tbody></table>';

    expect(toDisplayHtml(html)).toBe(html);
  });
});

describe("toEditorHtml", () => {
  it("drops what can run", () => {
    expect(
      toEditorHtml('<p>Hi<img src="x" onerror="window.alert(1)"><script>alert(1)</script></p>'),
    ).toBe('<p>Hi<img src="x"></p>');
  });

  it("reads a stored blank line as an empty paragraph", () => {
    expect(toEditorHtml("<p>Above</p><p><br></p><p>Below</p>")).toBe(
      "<p>Above</p><p></p><p>Below</p>",
    );
  });

  it("nests editing-surface lists", () => {
    expect(
      toEditorHtml(`<ol><li data-list="bullet">${UI}Bag</li></ol>`),
    ).toBe("<ul><li>Bag</li></ul>");
  });

  it("reads a stored empty list item as an empty item", () => {
    expect(toEditorHtml("<ul><li><br></li><li>Bag</li></ul>")).toBe(
      "<ul><li></li><li>Bag</li></ul>",
    );
  });
});

describe("fromEditorHtml", () => {
  it("stores an empty paragraph as a blank line", () => {
    expect(fromEditorHtml("<p>Above</p><p></p><p>Below</p>")).toBe(
      "<p>Above</p><p><br></p><p>Below</p>",
    );
  });

  it("stores an emptied editor as one blank line", () => {
    expect(fromEditorHtml("<p></p>")).toBe("<p><br></p>");
  });

  it("stores an item's only paragraph as the item's bare text", () => {
    expect(
      fromEditorHtml(
        "<ol><li><p>Order <em>early</em></p><ul><li><p>by Monday</p></li></ul></li>" +
          "<li><p></p></li></ol>",
      ),
    ).toBe("<ol><li>Order <em>early</em><ul><li>by Monday</li></ul></li><li><br></li></ol>");
  });

  it("keeps the paragraphs of an item that has two", () => {
    const html = "<ul><li><p>Bag</p><p>or a box</p></li></ul>";
    expect(fromEditorHtml(html)).toBe(html);
  });

  it("leaves paragraphs outside lists alone", () => {
    expect(fromEditorHtml("<p>Above</p><ul><li><p>Bag</p></li></ul>")).toBe(
      "<p>Above</p><ul><li>Bag</li></ul>",
    );
  });
});

describe("isAllowedLink", () => {
  it.each([
    "https://farm.example/map",
    "http://farm.example",
    "mailto:office@farm.example",
    "tel:+431234",
    "sms:+431234",
    "HTTPS://FARM.EXAMPLE",
    "www.farm.example",
    "/privacy",
  ])("allows %s", (url) => {
    expect(isAllowedLink(url)).toBe(true);
  });

  it.each([
    "javascript:alert(1)",
    " javascript:alert(1)",
    "java\tscript:alert(1)",
    "\u0001javascript:alert(1)",
    "data:text/html,<script>alert(1)</script>",
    "ftp://farm.example",
    "vbscript:msgbox(1)",
  ])("refuses %j", (url) => {
    expect(isAllowedLink(url)).toBe(false);
  });
});
