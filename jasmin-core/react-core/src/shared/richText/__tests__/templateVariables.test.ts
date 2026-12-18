import { describe, expect, it } from "vitest";
import {
  chipsToPlaceholders,
  chipsToPlainText,
  placeholdersToChips,
  plainTextToChips,
} from "../templateVariables";

const LABELS = { "user.first_name": "Vorname Mitglied" };

// A chip as the earlier editor wrote it, its label wrapped in markup of its own.
const WRAPPED_CHIP =
  '<span class="email-tpl-var" data-var="user.first_name" contenteditable="false">﻿<span contenteditable="false">Vorname Mitglied</span>﻿</span>';

describe("chipsToPlaceholders", () => {
  it("turns chips back into placeholders and leaves the rest as it is", () => {
    const html = placeholdersToChips(
      "<p>Hallo <strong>{{ user.first_name }}</strong>, {{ tenant_name }}!</p>",
      LABELS,
    );

    expect(chipsToPlaceholders(html)).toBe(
      "<p>Hallo <strong>{{ user.first_name }}</strong>, {{ tenant_name }}!</p>",
    );
  });

  it("turns a chip with inner markup into its placeholder", () => {
    expect(chipsToPlaceholders(`<p>${WRAPPED_CHIP} kommt</p>`)).toBe(
      "<p>{{ user.first_name }} kommt</p>",
    );
  });

  it("keeps entities, links and line breaks", () => {
    const html =
      '<p>a &amp; b &lt; c&nbsp;d<br><a href="https://farm.example/?a=1&amp;b=2" rel="noopener noreferrer" target="_blank">Hof</a></p>';

    expect(chipsToPlaceholders(html)).toBe(html);
  });

  it("returns an empty string for empty input", () => {
    expect(chipsToPlaceholders("")).toBe("");
  });
});

describe("chipsToPlainText", () => {
  it("turns chips back into placeholders", () => {
    const html = `<p>Hallo ${plainTextToChips("{{ user.first_name }}", LABELS)}!</p>`;

    expect(chipsToPlainText(html)).toBe("Hallo {{ user.first_name }}!");
  });

  it("turns a chip with inner markup into its placeholder", () => {
    expect(chipsToPlainText(`<p>${WRAPPED_CHIP} kommt</p>`)).toBe(
      "{{ user.first_name }} kommt",
    );
  });

  it("joins line breaks and paragraphs with a space", () => {
    expect(chipsToPlainText("<p>Erste<br>Zeile</p><p>Zweite</p>")).toBe(
      "Erste Zeile Zweite",
    );
  });

  it("decodes entities once, so a typed &lt; stays &lt;", () => {
    expect(chipsToPlainText("<p>a &amp;lt; b &lt; c&nbsp;&amp; d</p>")).toBe(
      "a &lt; b < c & d",
    );
  });

  it("round-trips typed text through plainTextToChips", () => {
    const typed = "Preise &lt; <b>alt</b> & {{ user.first_name }}";

    expect(chipsToPlainText(plainTextToChips(typed, LABELS))).toBe(typed);
  });

  it("keeps only the text of nested tags", () => {
    expect(
      chipsToPlainText("<p><em><strong>fett</strong> kursiv</em></p>"),
    ).toBe("fett kursiv");
    expect(chipsToPlainText('<p>a<b title="x>y">b</b></p>')).toBe("ab");
  });

  it("reads an emptied subject as no text", () => {
    expect(chipsToPlainText("<p><br></p>")).toBe("");
  });

  it("returns an empty string for empty input", () => {
    expect(chipsToPlainText("")).toBe("");
  });
});
