import { QueryClient, QueryObserver } from "@tanstack/react-query";
import { expect, it, vi } from "vitest";
import { writeIntoQuery } from "../writeIntoQuery";

const queryKey = ["crates"];

it("keeps a save over the answer of a request that started before it", async () => {
  const queryClient = new QueryClient();
  queryClient.setQueryData(queryKey, ["old"]);
  const answers: ((rows: string[]) => void)[] = [];
  const queryFn = vi.fn(
    () => new Promise<string[]>((resolve) => answers.push(resolve)),
  );
  const unsubscribe = new QueryObserver(queryClient, {
    queryKey,
    queryFn,
  }).subscribe(() => {});
  expect(queryFn).toHaveBeenCalledTimes(1);

  writeIntoQuery<string[]>(queryClient, queryKey, () => ["saved"]);
  await vi.waitFor(() => expect(queryFn).toHaveBeenCalledTimes(2));
  answers[0]!(["old"]);
  await Promise.resolve();
  expect(queryClient.getQueryData(queryKey)).toEqual(["saved"]);

  answers[1]!(["saved", "by a colleague"]);
  await vi.waitFor(() =>
    expect(queryClient.getQueryData(queryKey)).toEqual(["saved", "by a colleague"]),
  );
  unsubscribe();
});

it("asks for nothing when no request is running", () => {
  const queryClient = new QueryClient();
  queryClient.setQueryData(queryKey, ["old"]);
  const invalidate = vi.spyOn(queryClient, "invalidateQueries");

  writeIntoQuery<string[]>(queryClient, queryKey, (rows) => [...(rows ?? []), "new"]);

  expect(queryClient.getQueryData(queryKey)).toEqual(["old", "new"]);
  expect(invalidate).not.toHaveBeenCalled();
});
