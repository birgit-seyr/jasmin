import { describe, expect, it } from "vitest";

import {
  splitSettingsForSave,
  TENANT_FILE_FIELDS,
  tenantToUISettings,
} from "../tenantSettingsMapping";

/**
 * A ``FileField`` serializes to a URL STRING that DRF's ImageField refuses on
 * write, so a file column in a JSON PATCH makes saving ANY scalar on the
 * configuration pages (a checkbox, a phone number) fail with
 *
 *   400 {"code": "validation_error", "field": "app_icon",
 *        "message": "Die übermittelten Daten stellen keine Datei dar…"}
 */
describe("tenant file fields are never sent in a JSON PATCH", () => {
  const tenantFromApi = {
    id: "abc123",
    name: "Test Tenant",
    tenant_language: "de",
    allow_upload_for_data_lists: true,
    logo: "http://test.localhost:3000/media/test/logos/logo.png?st=sig",
    bio_logo: "http://test.localhost:3000/media/test/bio_logos/bio.png?st=sig",
    app_icon:
      "http://test.localhost:3000/media/test/app_icons/app_icon.png?st=sig",
    app_icon_version: "1786917683738717",
  };

  it("keeps them and the read-only icon stamp out of the form", () => {
    const form = tenantToUISettings(tenantFromApi);

    for (const field of [...TENANT_FILE_FIELDS, "app_icon_version"]) {
      expect(form, `${field} must not be in the form`).not.toHaveProperty(field);
    }
    expect(form).toMatchObject({
      name: "Test Tenant",
      allow_upload_for_data_lists: true,
    });
  });

  it("strips them from a save's body", () => {
    const { tenantFields } = splitSettingsForSave(tenantFromApi);

    for (const field of TENANT_FILE_FIELDS) {
      expect(tenantFields, `${field} must not be sent`).not.toHaveProperty(field);
    }
    expect(tenantFields).toMatchObject({
      name: "Test Tenant",
      tenant_language: "de",
      allow_upload_for_data_lists: true,
    });
  });

  it("knows the app icon as a file column", () => {
    expect(TENANT_FILE_FIELDS).toContain("app_icon");
  });
});
