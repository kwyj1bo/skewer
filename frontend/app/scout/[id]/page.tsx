"use client";

import Link from "next/link";
import { use, useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { Scout } from "@/lib/types";
import ReportView from "@/components/report/report-view";

type Progress = { status: Scout["status"]; progress: number; message: string; error?: string };

export default function ScoutPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const [scout, setScout] = useState<Scout | null>(null);
  const [progress, setProgress] = useState<Progress | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let closed = false;
    api.scout(id).then((s) => {
      setScout(s);
      setProgress(s);
      if (s.status === "done" || s.status === "failed") return;
      // Live progress over Server-Sent Events; the browser reconnects on its own.
      const es = new EventSource(`/api/scouts/${id}/events`);
      es.addEventListener("progress", (e) => {
        const p = JSON.parse((e as MessageEvent).data) as Progress;
        setProgress(p);
        if (p.status === "done" || p.status === "failed") {
          es.close();
          if (!closed) api.scout(id).then(setScout).catch(() => {});
        }
      });
      cleanup = () => es.close();
    }).catch((e) => setError(e.message));
    let cleanup = () => {};
    return () => { closed = true; cleanup(); };
  }, [id]);

  if (error) return <Centered><p className="text-[#ffb4b4]">{error}</p><Link href="/scout" className="text-[#1dd5a0]">Start a new scout</Link></Centered>;
  if (!scout || !progress) return <Centered><p className="text-[#8fb3aa]">Loading…</p></Centered>;

  if (progress.status === "failed") {
    return (
      <Centered>
        <p className="text-lg text-[#ffb4b4]">{progress.error ?? "The scout failed."}</p>
        <Link href="/scout" className="text-[#1dd5a0]">Try another player</Link>
      </Centered>
    );
  }
  if (progress.status !== "done" || !scout.report) {
    const pct = Math.round(progress.progress * 100);
    return (
      <Centered>
        <p className="text-sm uppercase tracking-widest text-[#8fb3aa]">{progress.status === "queued" ? "Waiting for a worker" : progress.status}</p>
        <div className="h-2 w-72 overflow-hidden rounded-full bg-[#20302f]">
          <div className="h-full bg-[#1dd5a0] transition-all duration-500" style={{ width: `${Math.max(3, pct)}%` }} />
        </div>
        <p className="text-[#cfe0dc]">{progress.message || "Starting…"}</p>
      </Centered>
    );
  }
  return <ReportView report={scout.report} scoutId={scout.id} />;
}

function Centered({ children }: { children: React.ReactNode }) {
  return <main className="flex flex-1 flex-col items-center justify-center gap-4 px-6 py-24 text-center">{children}</main>;
}
