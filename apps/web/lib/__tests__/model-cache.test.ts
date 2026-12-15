import { Chess } from "chess.js";
import { expect, it, vi } from "vitest";

const fake = vi.hoisted(() => ({ sessions: new Map<string, { release: ReturnType<typeof vi.fn> }>() }));
vi.mock("onnxruntime-web/wasm", () => ({
  env: { wasm: {} },
  Tensor: class {},
  InferenceSession: { create: vi.fn(async (url: string) => {
    const session = { inputNames: ["planes"], release: vi.fn(), run: async () => ({
      policy: { data: new Float32Array(4096) }, wdl: { data: new Float32Array(3) },
    }) };
    fake.sessions.set(url, session);
    return session;
  }) },
}));

it("releases an idle older model after switching between opponents", async () => {
  const { predict } = await import("../bot/model");
  for (const name of ["opponent-a", "opponent-b", "opponent-c"]) await predict(name, new Chess());
  await Promise.resolve();
  expect(fake.sessions.get("opponent-a")!.release).toHaveBeenCalledOnce();
  expect(fake.sessions.get("opponent-b")!.release).not.toHaveBeenCalled();
  expect(fake.sessions.get("opponent-c")!.release).not.toHaveBeenCalled();
});
