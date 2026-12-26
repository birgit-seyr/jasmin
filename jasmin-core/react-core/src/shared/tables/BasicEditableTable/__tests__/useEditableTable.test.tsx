import { describe, expect, it, vi, beforeEach } from "vitest";
import { renderHook, act, waitFor } from "@testing-library/react";

// Hoisted mocks — vi.mock factories are hoisted, so any closed-over variable
// must be created via vi.hoisted() to survive the lift.
const { notify, axiosMock, useTenantMock } = vi.hoisted(() => ({
  notify: {
    success: vi.fn(),
    error: vi.fn(),
    warning: vi.fn(),
    info: vi.fn(),
    validationError: vi.fn(),
  },
  axiosMock: {
    get: vi.fn(),
    post: vi.fn(),
    put: vi.fn(),
    patch: vi.fn(),
    delete: vi.fn(),
  },
  useTenantMock: vi.fn(() => ({
    getSetting: (key: string) => (key === "date_format" ? "DD.MM.YYYY" : null),
  })),
}));

vi.mock("@shared/utils", () => ({ notify }));
vi.mock("@shared/services/api", () => ({ default: axiosMock }));
vi.mock("@hooks/configuration/useTenant", () => ({
  useTenant: useTenantMock,
}));
// react-i18next isn't initialised inside vitest — return a tiny stub so the
// hook doesn't log a warning on every render.
vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: string) => fallback ?? key,
    i18n: { language: "en", changeLanguage: vi.fn() },
  }),
  // Full react-i18next surface (CLAUDE.md rule): Trans is load-bearing the
  // moment a component rendering <Trans> enters this import graph.
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  // initReactI18next is consumed by `src/i18n/index.ts` (transitively pulled
  // in by apiError.ts → getErrorMessage's code-translation lookup). Provide a
  // no-op plugin shape that satisfies i18next's `.use()` call.
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

import { useEditableTable } from "../useEditableTable";
import { RowSaveRefused } from "../RowSaveRefused";
import type { EditableColumnConfig, TableRecord } from "../types";

interface Row extends TableRecord {
  id: string;
  key: string;
  name: string;
  amount: number;
}

const baseColumns: EditableColumnConfig<Row>[] = [
  { title: "Name", dataIndex: "name", inputType: "text" },
  { title: "Amount", dataIndex: "amount", inputType: "decimal2" },
];

const sampleRow: Row = { id: "r1", key: "r1", name: "Carrots", amount: 5 };

beforeEach(() => {
  Object.values(notify).forEach((fn) => fn.mockReset());
  Object.values(axiosMock).forEach((fn) => fn.mockReset());
});

describe("useEditableTable", () => {
  it("edit() stores the editing key and seeds the form with the record values", async () => {
    const { result } = renderHook(() =>
      useEditableTable<Row>({ columns: baseColumns }),
    );

    act(() => {
      result.current.setDataWithTransform([sampleRow]);
    });

    await act(async () => {
      await result.current.edit(sampleRow);
    });

    expect(result.current.editingKey).toBe("r1");
    expect(result.current.isEditing(sampleRow)).toBe(true);
    // No <Form/> is rendered, so only the internal store has the values —
    // pass `true` to read every field, registered or not.
    expect(result.current.form.getFieldsValue(true)).toMatchObject({
      name: "Carrots",
      amount: 5,
    });
  });

  it("edit() opens a whole value of an integer column without its zero decimals and leaves a fraction as stored", async () => {
    const integerColumns: EditableColumnConfig<Row>[] = [
      { title: "Name", dataIndex: "name", inputType: "text" },
      { title: "Amount", dataIndex: "amount", inputType: "positive_integer" },
    ];
    // Amounts as a two-decimal field returns them.
    const whole = { ...sampleRow, amount: "8.00" } as unknown as Row;
    const fractional = { ...sampleRow, id: "r2", key: "r2", amount: "2.50" } as unknown as Row;
    const { result } = renderHook(() =>
      useEditableTable<Row>({ columns: integerColumns }),
    );
    act(() => {
      result.current.setDataWithTransform([whole, fractional]);
    });

    await act(async () => {
      await result.current.edit(whole);
    });
    expect(result.current.form.getFieldsValue(true).amount).toBe("8");

    await act(async () => {
      await result.current.edit(fractional);
    });
    expect(result.current.form.getFieldsValue(true).amount).toBe("2.50");
  });

  it("cancel() clears editingKey and removes any unsaved (key=-1) draft row", () => {
    const { result } = renderHook(() =>
      useEditableTable<Row>({ columns: baseColumns }),
    );

    act(() => {
      result.current.setDataWithTransform([
        sampleRow,
        { id: "draft", key: -1, name: "", amount: 0 } as unknown as Row,
      ]);
    });
    expect(result.current.data).toHaveLength(2);

    act(() => {
      result.current.cancel();
    });

    expect(result.current.editingKey).toBe("");
    expect(result.current.data).toEqual([sampleRow]);
    expect(result.current.formErrors).toEqual({});
  });

  it("save() PATCHes via apiFunctions.update and replaces the row in data", async () => {
    const updated: Row = { ...sampleRow, name: "Beets", amount: 9 };
    const apiFunctions = {
      update: vi.fn().mockResolvedValue({ data: updated }),
    };
    const onSaveSuccess = vi.fn();
    const onDataChange = vi.fn();

    const { result } = renderHook(() =>
      useEditableTable<Row>({
        columns: baseColumns,
        apiFunctions,
        onSaveSuccess,
        onDataChange,
      }),
    );

    act(() => {
      result.current.setDataWithTransform([sampleRow]);
    });

    await act(async () => {
      await result.current.save("r1", { name: "Beets", amount: 9 });
    });

    expect(apiFunctions.update).toHaveBeenCalledWith("r1", {
      name: "Beets",
      amount: 9,
    });
    expect(result.current.data[0]).toMatchObject({
      key: "r1",
      name: "Beets",
      amount: 9,
    });
    expect(onSaveSuccess).toHaveBeenCalledWith(updated, "update");
    expect(onDataChange).toHaveBeenCalled();
  });

  it("add() saves the open row first and keeps its new values beside the draft", async () => {
    const updated: Row = { ...sampleRow, name: "Beets" };
    const { result } = renderHook(() =>
      useEditableTable<Row>({
        columns: baseColumns,
        apiFunctions: { update: vi.fn().mockResolvedValue({ data: updated }) },
      }),
    );
    act(() => result.current.setDataWithTransform([sampleRow]));
    act(() => result.current.edit(sampleRow));

    await act(async () => {
      await result.current.add();
    });

    expect(result.current.data.map((row) => [row.key, row.name])).toEqual([
      [-1, undefined],
      ["r1", "Beets"],
    ]);
  });

  it("save() sends a row once while its first save is still running", async () => {
    let answer: (response: { data: Row }) => void = () => {};
    const create = vi.fn(
      () => new Promise<{ data: Row }>((resolve) => (answer = resolve)),
    );
    const { result } = renderHook(() =>
      useEditableTable<Row>({ columns: baseColumns, apiFunctions: { create } }),
    );
    act(() =>
      result.current.setDataWithTransform([{ key: -1 } as unknown as Row]),
    );

    let saves: Promise<boolean>[] = [];
    await act(async () => {
      saves = [1, 2].map(() => result.current.save(-1, { name: "Kale" }));
      await Promise.resolve();
    });
    expect(result.current.loading).toBe(true);

    await act(async () => {
      answer({ data: { ...sampleRow, id: "new1" } });
      expect(await Promise.all(saves)).toEqual([true, true]);
    });
    expect(create).toHaveBeenCalledTimes(1);
    expect(result.current.loading).toBe(false);
  });

  it("save() POSTs via apiFunctions.create when the row is the (key=-1) draft", async () => {
    const created: Row = { id: "new1", key: "new1", name: "Kale", amount: 3 };
    const apiFunctions = {
      create: vi.fn().mockResolvedValue({ data: created }),
    };
    const onSaveSuccess = vi.fn();

    const { result } = renderHook(() =>
      useEditableTable<Row>({
        columns: baseColumns,
        apiFunctions,
        onSaveSuccess,
      }),
    );

    act(() => {
      result.current.setDataWithTransform([
        { id: "draft", key: -1, name: "", amount: 0 } as unknown as Row,
      ]);
    });

    await act(async () => {
      await result.current.save(-1, { name: "Kale", amount: 3 });
    });

    expect(apiFunctions.create).toHaveBeenCalledWith({
      name: "Kale",
      amount: 3,
    });
    // Draft row should be replaced by the server response, keyed by id.
    expect(result.current.data[0]).toMatchObject({
      key: "new1",
      name: "Kale",
      amount: 3,
    });
    expect(onSaveSuccess).toHaveBeenCalledWith(created, "create");
  });

  it("drops a saved row the page's list leaves out instead of pinning it", async () => {
    const created = { id: "new1", key: "new1", name: "Kale", amount: 3, gone: true };
    const updated = { ...sampleRow, gone: true };
    const apiFunctions = {
      create: vi.fn().mockResolvedValue({ data: created }),
      update: vi.fn().mockResolvedValue({ data: updated }),
    };
    const onSaveSuccess = vi.fn();
    const { result } = renderHook(() =>
      useEditableTable<Row>({
        columns: baseColumns,
        apiFunctions,
        onSaveSuccess,
        savedRowLeavesList: (record) => Boolean((record as { gone?: boolean }).gone),
      }),
    );
    act(() => {
      result.current.setDataWithTransform([
        { id: "draft", key: -1, name: "", amount: 0 } as unknown as Row,
        sampleRow,
      ]);
    });

    await act(async () => {
      await result.current.save(-1, { name: "Kale", amount: 3 });
    });
    expect(result.current.data.map((row) => row.key)).toEqual(["r1"]);
    expect(result.current.recentlyAddedIds).toEqual([]);
    expect(onSaveSuccess).toHaveBeenCalledWith(created, "create");

    await act(async () => {
      await result.current.save("r1", { name: "Kale", amount: 3 });
    });
    expect(result.current.data).toEqual([]);
    expect(onSaveSuccess).toHaveBeenCalledWith(updated, "update");
  });

  it.each([
    "integer", "positive_integer", "negative_integer", "decimal2", "decimal3",
    "positive_decimal2", "positive_decimal3", "kw",
  ] as const)(
    "save() sends a cleared optional %s cell as null, a required one and a text cell as typed",
    async (inputType) => {
      const apiFunctions = { update: vi.fn().mockResolvedValue({ data: sampleRow }) };
      const columns: EditableColumnConfig<Row>[] = [
        { title: "Name", dataIndex: "name", inputType: "text" },
        { title: "Amount", dataIndex: "amount", inputType, required: false },
        { title: "Number", dataIndex: "number", inputType },
        { title: "Count", dataIndex: "count", inputType, required: true },
      ];
      const { result } = renderHook(() => useEditableTable<Row>({ columns, apiFunctions }));
      act(() => {
        result.current.setDataWithTransform([sampleRow]);
      });

      await act(async () => {
        await result.current.save("r1", { name: "", amount: "", number: "  ", count: "" });
      });

      expect(apiFunctions.update).toHaveBeenCalledWith("r1", {
        name: "",
        amount: null,
        number: null,
        count: "",
      });
    },
  );

  it("save() hands customSave a cleared number cell as typed and sends what customSave leaves blank as null", async () => {
    const apiFunctions = { update: vi.fn().mockResolvedValue({ data: sampleRow }) };
    const columns: EditableColumnConfig<Row>[] = [
      { title: "Amount", dataIndex: "amount", inputType: "decimal2" },
      { title: "Number", dataIndex: "number", inputType: "integer" },
    ];
    const customSave = vi.fn((row: Record<string, unknown>) => ({
      ...row,
      amount: row.amount === "" ? 0 : row.amount,
    }));
    const { result } = renderHook(() =>
      useEditableTable<Row>({ columns, apiFunctions, customSave }),
    );
    act(() => {
      result.current.setDataWithTransform([sampleRow]);
    });

    await act(async () => {
      await result.current.save("r1", { amount: "", number: "" });
    });

    expect(customSave.mock.calls[0]![0]).toEqual({ amount: "", number: "" });
    expect(apiFunctions.update).toHaveBeenCalledWith("r1", { amount: 0, number: null });
  });

  it("customSave returning null aborts the save without hitting the API", async () => {
    const apiFunctions = { update: vi.fn() };
    const customSave = vi.fn(() => null);

    const { result } = renderHook(() =>
      useEditableTable<Row>({
        columns: baseColumns,
        apiFunctions,
        customSave,
      }),
    );

    act(() => {
      result.current.setDataWithTransform([sampleRow]);
    });

    await act(async () => {
      await result.current.save("r1", { name: "X", amount: 1 });
    });

    expect(customSave).toHaveBeenCalled();
    expect(apiFunctions.update).not.toHaveBeenCalled();
  });

  it("a RowSaveRefused from customSave keeps the row open, shows its message and marks the fields it names", async () => {
    const apiFunctions = { update: vi.fn() };
    const customSave = vi.fn(() => {
      throw new RowSaveRefused("Amount is taken", { amount: "Amount is taken" });
    });

    const { result } = renderHook(() =>
      useEditableTable<Row>({ columns: baseColumns, apiFunctions, customSave }),
    );
    act(() => {
      result.current.setDataWithTransform([sampleRow]);
    });
    await act(async () => {
      await result.current.edit(sampleRow);
    });

    await act(async () => {
      await result.current.save("r1", { name: "Carrots", amount: 7 });
    });

    expect(apiFunctions.update).not.toHaveBeenCalled();
    expect(result.current.saveErrorMessage).toBe("Amount is taken");
    expect(result.current.formErrors).toEqual({ amount: "Amount is taken" });
    expect(result.current.editingKey).toBe("r1");
  });

  it("a plain Error from customSave shows its message without marking a field", async () => {
    const apiFunctions = { update: vi.fn() };
    const customSave = vi.fn(() => {
      throw new Error("Not now");
    });

    const { result } = renderHook(() =>
      useEditableTable<Row>({ columns: baseColumns, apiFunctions, customSave }),
    );
    act(() => {
      result.current.setDataWithTransform([sampleRow]);
    });

    await act(async () => {
      await result.current.save("r1", { name: "Carrots", amount: 7 });
    });

    expect(apiFunctions.update).not.toHaveBeenCalled();
    expect(result.current.saveErrorMessage).toBe("Not now");
    expect(result.current.formErrors).toEqual({});
  });

  it("refuses a period that overlaps another row of the column's overlap group", async () => {
    const apiFunctions = { update: vi.fn() };
    const periodColumns: EditableColumnConfig<Row>[] = [
      ...baseColumns,
      {
        title: "Valid from",
        dataIndex: "valid_from",
        inputType: "text",
        overlapGroup: ["name"],
      },
      { title: "Valid until", dataIndex: "valid_until", inputType: "text" },
    ];
    const { result } = renderHook(() =>
      useEditableTable<Row>({
        columns: periodColumns,
        apiFunctions,
      }),
    );
    act(() => {
      result.current.setDataWithTransform([
        { ...sampleRow, valid_from: "2026-01-05", valid_until: "2026-06-28" },
        {
          id: "r2",
          key: "r2",
          name: "Carrots",
          amount: 2,
          valid_from: "2026-06-29",
          valid_until: null,
        },
      ]);
    });

    await act(async () => {
      await result.current.save("r1", {
        name: "Carrots",
        amount: 5,
        valid_from: "2026-01-05",
        valid_until: "2026-07-26",
      });
    });

    expect(apiFunctions.update).not.toHaveBeenCalled();
    expect(Object.keys(result.current.formErrors)).toEqual(["valid_until"]);
    expect(result.current.saveErrorMessage).toBe(
      result.current.formErrors.valid_until,
    );
  });

  it("customSave returning the __deleteOnSave sentinel deletes the row instead of updating", async () => {
    // Clearing an order's amount removes the OrderContent (offers
    // with no order are placeholder stubs, not null-amount rows). The offers
    // customSave returns { __deleteOnSave: true } for a cleared EXISTING row;
    // the save handler must route that to apiFunctions.delete + remove the
    // row, NOT to update. Covers the "works with 0 but not with an empty
    // field" case — here the value is empty ("").
    const apiFunctions = {
      update: vi.fn(),
      delete: vi.fn().mockResolvedValue(undefined),
    };
    const onDeleteSuccess = vi.fn();
    const customSave = vi.fn(() => ({ __deleteOnSave: true }));

    const { result } = renderHook(() =>
      useEditableTable<Row>({
        columns: baseColumns,
        apiFunctions,
        customSave,
        onDeleteSuccess,
      }),
    );

    act(() => {
      result.current.setDataWithTransform([sampleRow]);
    });

    await act(async () => {
      // Empty amount — the user cleared the field rather than typing 0.
      await result.current.save("r1", { name: "Carrots", amount: "" });
    });

    expect(customSave).toHaveBeenCalled();
    expect(apiFunctions.update).not.toHaveBeenCalled();
    expect(apiFunctions.delete).toHaveBeenCalledWith("r1");
    expect(onDeleteSuccess).toHaveBeenCalledWith("r1");
    expect(result.current.data.find((r) => r.key === "r1")).toBeUndefined();
  });

  it("uniqueCheck blocks the save when another row already has the same value", async () => {
    const apiFunctions = { update: vi.fn() };

    const { result } = renderHook(() =>
      useEditableTable<Row>({
        columns: baseColumns,
        apiFunctions,
        uniqueCheck: "name",
        uniqueCheckMessage: "Name must be unique",
      }),
    );

    act(() => {
      result.current.setDataWithTransform([
        sampleRow,
        { id: "r2", key: "r2", name: "Beets", amount: 1 },
      ]);
    });

    await act(async () => {
      await result.current.save("r1", { name: "Beets", amount: 5 });
    });

    expect(apiFunctions.update).not.toHaveBeenCalled();
    // Unique-check failures surface in the table banner (saveErrorMessage),
    // not a toast. The red border still comes from formErrors.
    await waitFor(() => {
      expect(result.current.saveErrorMessage).toBe("Name must be unique");
    });
    expect(result.current.formErrors.name).toBe("Name must be unique");
  });

  it("save() captures server-side field errors into formErrors when the API rejects", async () => {
    const apiFunctions = {
      update: vi.fn().mockRejectedValue({
        isAxiosError: true,
        response: { data: { name: "already taken" } },
      }),
    };

    const { result } = renderHook(() =>
      useEditableTable<Row>({ columns: baseColumns, apiFunctions }),
    );

    act(() => {
      result.current.setDataWithTransform([sampleRow]);
    });
    await act(async () => {
      await result.current.edit(sampleRow);
    });

    await act(async () => {
      await result.current.save("r1", { name: "Dup", amount: 5 });
    });

    await waitFor(() => {
      expect(result.current.formErrors).toEqual({ name: "already taken" });
    });
    // Save errors keep the row in edit mode so the user can retry.
    expect(result.current.editingKey).toBe("r1");
  });

  it("add() inserts a (key=-1) draft row at the top and switches to edit mode on it", async () => {
    const { result } = renderHook(() =>
      useEditableTable<Row>({ columns: baseColumns }),
    );

    act(() => {
      result.current.setDataWithTransform([sampleRow]);
    });

    await act(async () => {
      await result.current.add();
    });

    expect(result.current.data[0]?.key).toBe(-1);
    expect(result.current.data).toHaveLength(2);
    expect(result.current.editingKey).toBe(-1);
  });

  it("deleteRecord() calls apiFunctions.delete and removes the row from data", async () => {
    const apiFunctions = { delete: vi.fn().mockResolvedValue({}) };
    const onDeleteSuccess = vi.fn();

    const { result } = renderHook(() =>
      useEditableTable<Row>({
        columns: baseColumns,
        apiFunctions,
        onDeleteSuccess,
      }),
    );

    act(() => {
      result.current.setDataWithTransform([
        sampleRow,
        { id: "r2", key: "r2", name: "Beets", amount: 1 },
      ]);
    });

    await act(async () => {
      await result.current.deleteRecord("r1");
    });

    expect(apiFunctions.delete).toHaveBeenCalledWith("r1");
    expect(result.current.data).toEqual([
      { id: "r2", key: "r2", name: "Beets", amount: 1 },
    ]);
    expect(onDeleteSuccess).toHaveBeenCalledWith("r1");
  });

  it("deleteRecord() keeps the row and reports why when the API rejects", async () => {
    const apiFunctions = {
      delete: vi.fn().mockRejectedValue(new Error("boom")),
    };
    // deleteRecord logs the error — silence noise.
    const errSpy = vi.spyOn(console, "error").mockImplementation(() => {});

    const { result } = renderHook(() =>
      useEditableTable<Row>({ columns: baseColumns, apiFunctions }),
    );

    act(() => {
      result.current.setDataWithTransform([sampleRow]);
    });

    await act(async () => {
      await result.current.deleteRecord("r1");
    });

    expect(result.current.deleteErrorMessage).toBe("boom");
    // Row stayed in data because the delete failed.
    expect(result.current.data).toEqual([sampleRow]);
    errSpy.mockRestore();
  });
});
