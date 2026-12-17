import { render, renderHook, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

const articles = vi.hoisted(() => [
  {
    value: "art-apple",
    label: "Apples",
    default_movement_unit: "KG",
    is_purchased: true,
    seller_1: "seller-orchard",
  },
]);
vi.mock("../../useShareArticles", () => ({
  useShareArticles: () => ({ shareArticles: articles }),
}));

// ``useRoles`` is real; it reads the roles of the signed-in user from here.
const auth = vi.hoisted(() => ({ roles: ["office"] as string[] }));
vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: { roles: auth.roles } }),
}));

vi.mock("../../../modals/ShareArticleEditModal", () => ({
  default: ({ shareArticleId }: { shareArticleId: string }) => (
    <div role="dialog">article {shareArticleId}</div>
  ),
}));

import { useShareArticleColumn } from "../useShareArticleColumn";

// A reseller line's form: tiers at 1 and 5 PU, one PU per unit.
const lineForm = (values: Record<string, unknown>) => {
  const fields: Record<string, unknown> = { amount_per_pu: "1", ...values };
  return {
    fields,
    getFieldValue: (name: string) => fields[name],
    setFieldValue: (name: string, value: unknown) => {
      fields[name] = value;
    },
    setFieldsValue: (patch: Record<string, unknown>) => {
      Object.assign(fields, patch);
    },
  };
};

const typeAmount = (typed: string, form: ReturnType<typeof lineForm>) => {
  const { result } = renderHook(() =>
    useShareArticleColumn({ autofillContext: "reseller", finalTiers: [1, 5] }),
  );
  result.current.handleAmountChange(typed, {}, form);
};

describe("useShareArticleColumn amount handler", () => {
  it("prices a line by the tier its amount reaches", () => {
    const form = lineForm({ price_1: "2.00", price_2: "1.80" });

    typeAmount("6", form);

    expect(form.fields.price_per_unit).toBe(1.8);
  });

  it("reads an amount typed with a decimal comma", () => {
    const form = lineForm({ price_1: "2.00", price_2: "1.80" });

    typeAmount("5,5", form);

    expect(form.fields.price_per_unit).toBe(1.8);
  });

  it("keeps the price of a saved line, which has no tier prices", () => {
    const form = lineForm({ price_per_unit: "3.50" });

    typeAmount("12", form);

    expect(form.fields.price_per_unit).toBe("3.50");
  });

  it("keeps a typed price when the article has no tier prices", () => {
    const form = lineForm({
      price_per_unit: "4.20",
      price_1: 0,
      price_2: 0,
      price_3: 0,
    });

    typeAmount("2", form);

    expect(form.fields.price_per_unit).toBe("4.20");
  });
});

describe("useShareArticleColumn supplier suggestion", () => {
  const handlers = (options: Parameters<typeof useShareArticleColumn>[0]) =>
    renderHook(() =>
      useShareArticleColumn({ autofillContext: "purchase", ...options }),
    ).result.current;
  const sellers = [{ value: "seller-orchard" }];
  type Pick = (value: string, record: object, form: object) => unknown;

  it("fills in the article's supplier on a page with a supplier column", () => {
    const form = lineForm({});

    (handlers({ sellers }).shareArticleColumn.onFieldChange as unknown as Pick)(
      "art-apple", {}, form,
    );

    expect(form.fields).toMatchObject({
      seller: "seller-orchard",
      seller_name: "seller-orchard",
    });
  });

  it("leaves the supplier out on a page without that column", () => {
    const form = lineForm({});

    (handlers({}).shareArticleColumn.onFieldChange as unknown as Pick)(
      "art-apple", {}, form,
    );

    expect(form.fields).not.toHaveProperty("seller");
  });

  it("keeps a supplier picked by hand when the unit changes", () => {
    const form = lineForm({ share_article: "art-apple", seller_name: "seller-other" });

    handlers({ sellers }).handleUnitChange("PCS", {}, form);

    expect(form.fields.seller_name).toBe("seller-other");
  });
});

describe("useShareArticleColumn edit arrow", () => {
  const renderCell = (
    record: Record<string, unknown>,
    options: Parameters<typeof useShareArticleColumn>[0] = {},
  ) => {
    const { result } = renderHook(() => useShareArticleColumn(options));
    const { render: renderValue } = result.current.shareArticleColumn;
    return render(
      <>{renderValue?.("Carrots", { key: "1", ...record }, 0)}</>,
    );
  };

  beforeEach(() => {
    auth.roles = ["office"];
  });

  it("opens the article's edit dialog on the page from the arrow after its name", async () => {
    renderCell({ share_article: "art-carrot" });

    expect(screen.getByText("Carrots")).toBeInTheDocument();
    await userEvent.click(
      screen.getByRole("button", { name: "commissioning.edit_share_article" }),
    );

    expect(screen.getByRole("dialog")).toHaveTextContent("article art-carrot");
  });

  it("puts the arrow after a caller's own cell", () => {
    renderCell(
      { share_article: "art-carrot" },
      { overrides: { render: (value: unknown) => <b>{`${value}!`}</b> } },
    );

    expect(screen.getByText("Carrots!")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "commissioning.edit_share_article" }),
    ).toBeInTheDocument();
  });

  it("shows no arrow on a row without an article", () => {
    renderCell({});

    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("shows no arrow to anyone but the office", () => {
    auth.roles = ["gardener"];
    renderCell({ share_article: "art-carrot" });

    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});
