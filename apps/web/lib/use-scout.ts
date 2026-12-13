"use client";

import { useEffect, useState } from "react";
import { api } from "./api";
import type { Scout } from "./types";

export type ScoutState =
  | { kind: "loading" }
  | { kind: "error"; message: string }
  | { kind: "progress"; scout: Scout }
  | { kind: "ready"; scout: Scout };

const ENRICH_POLL_MS = 4000;
// The deep check may run up to 10 minutes after the report is ready.
const ENRICH_MAX_MS = 12 * 60_000;

/**
 * Loads a scout and keeps it current: live progress over SSE while it runs,
 * then a slow poll until the background enrichments (mistake patterns and the
 * deep check) land in the report. Every request belongs to one effect run, so
 * a response for a scout the user has left never replaces the current one.
 */
export function useScout(id: string): ScoutState {
  const [state, setState] = useState<ScoutState>({ kind: "loading" });

  useEffect(() => {
    const ctl = new AbortController();
    let es: EventSource | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let requestedDeep = false;
    let readyAt: number | null = null; // when the report was first seen ready
    const live = () => !ctl.signal.aborted;

    const settle = (s: Scout) => {
      if (!live()) return;
      if (s.status === "failed") {
        setState({ kind: "error", message: s.error ?? "The scout failed." });
        return;
      }
      if (s.status !== "done" || !s.report) {
        setState({ kind: "progress", scout: s });
        return;
      }
      setState({ kind: "ready", scout: s });
      readyAt ??= Date.now();
      const r = s.report;
      // Reports from before the deep check have no "deep" key: ask for it once.
      if (r.deep === undefined && !requestedDeep) {
        requestedDeep = true;
        void api.requestDeep(s.id).catch(() => {});
      }
      const waiting = r.patterns === null || !r.deep;
      if (waiting && Date.now() - readyAt < ENRICH_MAX_MS) {
        timer = setTimeout(() => void load(), ENRICH_POLL_MS);
      }
    };

    const load = async (attempt = 0): Promise<void> => {
      try {
        settle(await api.scout(id, ctl.signal));
      } catch (e) {
        if (!live()) return;
        if (attempt < 2) {
          timer = setTimeout(() => void load(attempt + 1), 1000 * (attempt + 1));
          return;
        }
        setState({ kind: "error", message: e instanceof Error ? e.message : "Could not load the scout." });
      }
    };

    void (async () => {
      try {
        const s = await api.scout(id, ctl.signal);
        if (!live()) return;
        settle(s);
        if (s.status === "done" || s.status === "failed") return;
        es = new EventSource(`/api/scouts/${id}/events`);
        es.addEventListener("progress", (e) => {
          let p: Pick<Scout, "status" | "progress" | "message" | "error">;
          try {
            p = JSON.parse((e as MessageEvent).data);
          } catch {
            return; // a malformed event is ignored; the next one carries the full state
          }
          if (!live()) return;
          if (p.status === "done" || p.status === "failed") {
            es?.close();
            void load(); // the event has no report: fetch the finished scout
            return;
          }
          setState((prev) => prev.kind === "progress" ? { kind: "progress", scout: { ...prev.scout, ...p } } : prev);
        });
      } catch (e) {
        if (live()) setState({ kind: "error", message: e instanceof Error ? e.message : "Could not load the scout." });
      }
    })();

    return () => {
      ctl.abort();
      es?.close();
      clearTimeout(timer);
    };
  }, [id]);

  return state;
}
