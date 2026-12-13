import { Suspense } from "react";
import PlayRoom from "@/components/play/play-room";

export default function PlayPage() {
  return (
    <Suspense
      fallback={
        <main className="page-shell" aria-busy="true">
          Loading rehearsal room…
        </main>
      }
    >
      <PlayRoom />
    </Suspense>
  );
}
