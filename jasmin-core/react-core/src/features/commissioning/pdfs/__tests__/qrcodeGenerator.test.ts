/**
 * The EPC ("GiroCode") payment QR code on reseller invoices: built only when a
 * banking app could pay from it.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { TFunction } from "i18next";

const { toDataURL } = vi.hoisted(() => ({ toDataURL: vi.fn() }));

vi.mock("qrcode", () => ({ default: { toDataURL } }));

import { generatePaymentQRCode } from "../qrcodeGenerator";

const t = ((key: string) => key) as unknown as TFunction;
const bank = {
  iban: "DE02 1203 0000 0000 2020 51",
  bic: "BYLADEM1001",
  beneficiary: "Green Farm",
};
const invoice = {
  prefix: "RE",
  invoice_number: 7,
  total_brutto: 11.9,
  currency: "EUR",
};

beforeEach(() => {
  toDataURL.mockReset().mockResolvedValue("data:image/png;base64,qr");
});

describe("generatePaymentQRCode", () => {
  it("encodes the transfer in the EPC format", async () => {
    await expect(generatePaymentQRCode(invoice, bank, t)).resolves.toBe(
      "data:image/png;base64,qr",
    );
    expect(toDataURL.mock.calls[0]![0]).toBe(
      [
        "BCD",
        "002",
        "1",
        "SCT",
        "BYLADEM1001",
        "Green Farm",
        "DE02120300000000202051",
        "EUR11.90",
        "",
        "",
        "commissioning.invoice RE-7",
        "",
      ].join("\n"),
    );
  });

  it("keeps the BIC's line when the farm has none", async () => {
    await generatePaymentQRCode(invoice, { ...bank, bic: undefined }, t);

    const lines = (toDataURL.mock.calls[0]![0] as string).split("\n");
    expect(lines.slice(3, 7)).toEqual([
      "SCT",
      "",
      "Green Farm",
      "DE02120300000000202051",
    ]);
  });

  it.each([
    ["no IBAN", { ...bank, iban: "" }, invoice],
    ["a blank IBAN", { ...bank, iban: "  " }, invoice],
    ["no beneficiary", { ...bank, beneficiary: "" }, invoice],
    ["a zero total", bank, { ...invoice, total_brutto: 0 }],
    ["a negative total", bank, { ...invoice, total_brutto: -5 }],
    ["a total that isn't a number", bank, { ...invoice, total_brutto: NaN }],
    ["an amount in CHF", bank, { ...invoice, currency: "CHF" }],
    ["an amount in USD", bank, { ...invoice, currency: "USD" }],
  ])("builds no code with %s", async (_case, bankDetails, invoiceData) => {
    await expect(
      generatePaymentQRCode(invoiceData, bankDetails, t),
    ).resolves.toBeNull();
    expect(toDataURL).not.toHaveBeenCalled();
  });
});
