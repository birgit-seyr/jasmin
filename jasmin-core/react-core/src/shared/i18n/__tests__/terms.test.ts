/**
 * The farm's words for its stations, share types and sizes live in
 * ``terms.ts``; every German text takes them through ``$t(terms.…)``, so the
 * word a farm picks under Configuration › App reaches all of them.
 */

import { afterEach, describe, expect, it } from "vitest";

import i18n, { applyFarmTerms } from "../index";
import de from "../locales/de";
import en from "../locales/en";
import { DEFAULT_TERMS, termsFor } from "../terms";

/** Every set's words, and the older ones for the same things ("Anteilsart",
 * "Variante", "Variation", "Ernte-Anteil"): a text naming any of them is wrong for the
 * farms that picked another. A share option ("Ernteanteile Gemüse") is not a
 * share type and keeps its own name. */
const TERM_WORDS =
  /Verteilstation|Abholort|Depot|Anteilstyp|Produktanteil|Anteilsvariante|Anteilsgr(ö|oe|ö)(ß|ss)e|\bStation(en|stags?|stage)?\b|\bAnteilsart(en)?\b|\bVariante(n|nname)?\b|\bVariation(en)?\b|Ernte-Anteil/i;

/** Texts that name the words without meaning the farm's own: a file name, the
 * packing stations the boxes are packed at, a vegetable's size set against a
 * share's, and Tapir's own word for what it syncs. */
const NOT_A_TEXT = new Set([
  "commissioning.delivery_stations_template.csv",
  "settings.commissioning.number_packing_stations_description",
  "tooltip.weight_per_vegetable_size",
  "explainers.configuration_time_management_synced",
]);

function texts(
  node: unknown,
  prefix: string,
  found: [string, string][] = [],
): [string, string][] {
  if (typeof node === "string") {
    found.push([prefix, node]);
  } else if (node && typeof node === "object") {
    for (const [key, value] of Object.entries(node)) {
      texts(value, prefix ? `${prefix}.${key}` : key, found);
    }
  }
  return found;
}

const { terms: _terms, ...bundle } = de;
const germanTexts = texts(bundle, "");

afterEach(() => {
  applyFarmTerms(DEFAULT_TERMS);
});

describe("the English texts", () => {
  it("call a share type's size a size, never a variation", () => {
    const variation = texts(en, "")
      .filter(([, text]) => /\bvariations?\b/i.test(text))
      .map(([key]) => key);

    expect(variation).toEqual([]);
  });
});

describe("the farm's words in the German texts", () => {
  it("are named in the texts only through the term list", () => {
    const literal = germanTexts
      .filter(
        ([key, text]) =>
          TERM_WORDS.test(text.replace(/\$t\([^)]*\)|\{\{[^}]*\}\}/g, "")) &&
          !NOT_A_TEXT.has(key),
      )
      .map(([key]) => key);

    expect(literal).toEqual([]);
  });

  it("are all forms the term list has", () => {
    const unknown = germanTexts.flatMap(([key, text]) =>
      [...text.matchAll(/\$t\(terms\.([a-z_]+)\)/g)]
        .map((match) => match[1]!)
        .filter((form) => !(form in DEFAULT_TERMS))
        .map((form) => `${key}: ${form}`),
    );

    expect(unknown).toEqual([]);
  });

  it("are the farm's own once it has picked them", async () => {
    await i18n.changeLanguage("de");
    expect(i18n.t("terms.each_station")).toBe("jede Verteilstation");

    applyFarmTerms(termsFor("depot", "product_share"));

    expect(i18n.t("terms.each_station")).toBe("jedes Depot");
    expect(i18n.t("terms.share_types_dative")).toBe("Produktanteilen");
  });

  it.each([
    ["delivery_station", "share_type"],
    ["pickup_location", "product_share"],
    ["depot", "product_share"],
  ])("fill in every text for %s and %s", async (stationTerm, shareTerm) => {
    await i18n.changeLanguage("de");
    applyFarmTerms(termsFor(stationTerm, shareTerm));

    const unresolved = germanTexts
      .filter(([key]) => i18n.t(key).includes("$t("))
      .map(([key]) => key);

    expect(unresolved).toEqual([]);
  });

  it("keep the default where the choice is unknown", () => {
    expect(termsFor("cellar", null)).toEqual(DEFAULT_TERMS);
  });
});
