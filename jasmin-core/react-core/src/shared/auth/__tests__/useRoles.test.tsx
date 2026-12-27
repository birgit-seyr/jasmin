import { renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

const session = vi.hoisted(() => ({ roles: [] as string[] }));

vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: { roles: session.roles } }),
}));

import { useRoles } from "../useRoles";

const flagsFor = (...roles: string[]) => {
  session.roles = roles;
  return renderHook(() => useRoles()).result.current;
};

describe("useRoles", () => {
  it("gives management everything the office has, and the economics pages", () => {
    const flags = flagsFor("management");

    expect(flags.isOffice).toBe(true);
    expect(flags.canEdit).toBe(true);
    expect(flags.canEditCultivation).toBe(true);
    expect(flags.isStaff).toBe(true);
    expect(flags.isManagement).toBe(true);
    expect(flags.isAdmin).toBe(false);
  });

  it("keeps the economics pages and the admin pages from the office", () => {
    const flags = flagsFor("office");

    expect(flags.isOffice).toBe(true);
    expect(flags.isManagement).toBe(false);
    expect(flags.isAdmin).toBe(false);
  });

  it("gives the crew no office flag, and only the gardener the cultivation pages", () => {
    const staff = flagsFor("staff");
    const gardener = flagsFor("gardener");

    expect(staff.canEdit).toBe(true);
    expect(staff.isOffice).toBe(false);
    expect(staff.canEditCultivation).toBe(false);
    expect(gardener.isOffice).toBe(false);
    expect(gardener.canEditCultivation).toBe(true);
  });

  it("gives the admin every flag", () => {
    const flags = flagsFor("admin");

    expect(flags.isOffice).toBe(true);
    expect(flags.isManagement).toBe(true);
    expect(flags.isAdmin).toBe(true);
  });
});
