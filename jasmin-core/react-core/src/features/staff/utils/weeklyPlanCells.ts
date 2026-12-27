import type { WeeklyPlanGrid } from "@shared/api/generated/models";

export const cellKey = (categoryId: string, rowIndex: number, day: number) =>
  `${categoryId}|${rowIndex}|${day}`;

/** The filled cells of a week's grid, keyed by `cellKey`. */
export function cellsFromGrid(grid: WeeklyPlanGrid): Record<string, string> {
  const filled: Record<string, string> = {};
  grid.categories.forEach((category) =>
    category.rows.forEach((row) =>
      Object.entries(row.days).forEach(([day, employeeId]) => {
        if (employeeId) {
          filled[cellKey(category.id, row.row_index, Number(day))] = employeeId;
        }
      }),
    ),
  );
  return filled;
}

/** The week's grid with `cells` filled in and nothing else. */
export function gridWithCells(
  grid: WeeklyPlanGrid,
  cells: Record<string, string>,
): WeeklyPlanGrid {
  return {
    ...grid,
    categories: grid.categories.map((category) => ({
      ...category,
      rows: category.rows.map((row) => ({
        ...row,
        days: Object.fromEntries(
          Object.keys(row.days).map((day) => [
            day,
            cells[cellKey(category.id, row.row_index, Number(day))] ?? null,
          ]),
        ),
      })),
    })),
  };
}
