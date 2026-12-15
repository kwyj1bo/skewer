// Thin client for the Go API. In the browser, /api is proxied to the
// backend by next.config.ts, so cookies and CORS stay same-origin.
import type { BookMove, BotInfo, EngineLine, Scout, ScoutGame, SimilarMistake, WatchItem } from "./types";

export class ApiError extends Error {
  constructor(public status: number, message: string, public retryAfter?: number) {
    super(message);
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, { ...init, headers: { "content-type": "application/json", ...init?.headers } });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    const ra = Number(res.headers.get("retry-after")) || undefined;
    throw new ApiError(res.status, body?.error ?? `Request failed (${res.status})`, ra);
  }
  return body as T;
}

export const api = {
  createScout: (b: { platform: string; username: string; timeClass: string; maxGames: number }) =>
    call<Scout>("/api/scouts", { method: "POST", body: JSON.stringify(b) }),
  scout: (id: string, signal?: AbortSignal) => call<Scout>(`/api/scouts/${id}`, { signal }),
  scoutGames: (id: string, signal?: AbortSignal) => call<{ games: ScoutGame[] }>(`/api/scouts/${id}/games`, { signal }),
  requestDeep: (id: string) => call<{ queued: boolean; done?: boolean }>(`/api/scouts/${id}/deep`, { method: "POST" }),
  book: (playerId: number, fen: string, timeClass?: string, scoutId?: string) => {
    const q = new URLSearchParams({ fen });
    if (timeClass && timeClass !== "all") q.set("timeClass", timeClass);
    if (scoutId) q.set("scout", scoutId);
    return call<{ total: number; moves: BookMove[] }>(`/api/players/${playerId}/moves?${q}`);
  },
  bot: (playerId: number, timeClass = "all", modelFamily: "resnet" | "maia3" = "resnet") =>
    call<BotInfo>(`/api/players/${playerId}/bot?${new URLSearchParams({ timeClass, modelFamily })}`),
  trainBot: (playerId: number, timeClass?: string, fullHistory = true, modelFamily: "resnet" | "maia3" = "resnet") => {
    const query = new URLSearchParams({ fullHistory: String(fullHistory), modelFamily });
    if (timeClass && timeClass !== "all") query.set("timeClass", timeClass);
    return call<{ queued: boolean }>(`/api/players/${playerId}/bot?${query}`, { method: "POST" });
  },
  calibrateBot: (playerId: number, timeClass = "all") =>
    call<{ queued: boolean }>(`/api/players/${playerId}/bot/calibrate?${new URLSearchParams({ timeClass })}`, { method: "POST" }),
  analyse: (fen: string, multiPv = 3, moveTimeMs = 500, signal?: AbortSignal, searchMoves?: string[], nodes?: number) =>
    call<{ lines: EngineLine[]; gameOver?: string; engineVersion?: string }>("/api/analyse", {
      method: "POST", body: JSON.stringify({ fen, multiPv, moveTimeMs, searchMoves, nodes }), signal,
    }),
  upload: async (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    const res = await fetch("/api/uploads", { method: "POST", body: fd });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new ApiError(res.status, body?.error ?? "Upload failed");
    return body as { games: number; added: number; players: { username: string; games: number }[] };
  },
  similar: (gameId: number, ply: number) => call<{ similar: SimilarMistake[] }>(`/api/mistakes/${gameId}/${ply}/similar`),
  watchlist: () => call<{ items: WatchItem[] }>("/api/watchlist"),
  follow: (playerId: number, timeClass: string) =>
    call<{ following: boolean }>("/api/watchlist", { method: "POST", body: JSON.stringify({ playerId, timeClass }) }),
  unfollow: (playerId: number) => call<{ following: boolean }>(`/api/watchlist/${playerId}`, { method: "DELETE" }),
  markRead: (playerId: number) =>
    call<{ ok: boolean }>("/api/notifications/read", { method: "POST", body: JSON.stringify({ playerId }) }),
  me: () => call<{ user: { id: number; username: string } | null }>("/api/me"),
  logout: () => call<{ ok: boolean }>("/api/auth/logout", { method: "POST" }),
};
