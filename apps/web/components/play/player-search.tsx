"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { playLink } from "@/lib/opponent";
import { Segmented } from "@/components/ui/kit";
import type { TimeClass } from "@/lib/types";

export default function PlayerSearch() {
  const router = useRouter();
  const [platform, setPlatform] = useState<"lichess" | "chesscom">("lichess");
  const [username, setUsername] = useState("");
  const [tc, setTC] = useState<TimeClass>("rapid");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (busy || !username.trim()) return;
    setBusy(true);
    setError("");
    try {
      const scout = await api.createScout({ platform, username: username.trim(), timeClass: tc, maxGames: 100 });
      router.push(playLink(scout.id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load this player. Try again.");
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-5" aria-label="Choose a player to play against">
      <Segmented
        label="Player platform"
        value={platform}
        onChange={setPlatform}
        options={[
          { value: "lichess", label: "Lichess" },
          { value: "chesscom", label: "Chess.com" },
        ]}
      />
      <label className="flex flex-col gap-2 text-sm font-medium">
        Opponent’s username
        <input
          required
          maxLength={100}
          autoComplete="off"
          spellCheck={false}
          value={username}
          onChange={(e) => setUsername(e.target.value)}
          placeholder={platform === "lichess" ? "Their Lichess username" : "Their Chess.com username"}
          className="field"
        />
      </label>
      <label className="flex flex-col gap-2 text-sm font-medium">
        Games to learn from
        <select value={tc} onChange={(e) => setTC(e.target.value as TimeClass)} className="field capitalize">
          {["rapid", "blitz", "classical", "bullet", "all"].map((t) => (
            <option key={t} value={t}>
              {t === "all" ? "All time controls" : t}
            </option>
          ))}
        </select>
      </label>
      <button disabled={busy || !username.trim()} className="primary-action">
        {busy ? "Finding their games…" : "Prepare this opponent"}
      </button>
      <p className="text-sm leading-relaxed text-muted">
        We scout their latest 100 games first. Then choose your colour and play their repertoire. Personal training runs
        in the background.
      </p>
      {error && (
        <p role="alert" className="text-sm text-loss">
          {error}
        </p>
      )}
    </form>
  );
}
