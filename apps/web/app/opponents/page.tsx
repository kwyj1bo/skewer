import Link from "next/link";
import { OpponentLibrary } from "@/components/play/opponent-library";

export default function OpponentsPage() {
  return (
    <main className="page-shell flex flex-col gap-10">
      <header className="flex flex-wrap items-end justify-between gap-5">
        <div className="flex max-w-2xl flex-col gap-4">
          <p className="eyebrow">Preparation desk</p>
          <h1 className="page-title">
            Every opponent.
            <br />A plan you can practise.
          </h1>
          <p className="text-lg leading-relaxed text-soft">
            Return to your reports, refine a line, or rehearse a game against a specific player.
          </p>
        </div>
        <Link href="/scout" className="primary-action">
          Scout an opponent
        </Link>
      </header>
      <OpponentLibrary />
      <p className="text-sm text-muted">
        Recent reports are kept on this device. Open a saved report URL to add it here.
      </p>
    </main>
  );
}
