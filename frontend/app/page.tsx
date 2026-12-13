import { QuickScout, RecentScouts } from "@/components/scout/quick-scout";

const FEATURES = [
  {
    title: "Opening lab",
    body: "Walk their opening tree move by move, from both colours. Every move shows how often they play it, how they score, and when they last did. Lines to prepare are ranked by how often they reach them and how much worse they do there.",
  },
  {
    title: "Mistake lab",
    body: "Their largest drops in winning chances, each searched again deeper. Filter by phase, colour and severity; see what they played, what was better, and how to punish it.",
  },
  {
    title: "Training",
    body: "Puzzles built from real positions right after their mistakes. Every move that keeps nearly the best winning chances counts, and any other move is checked by Stockfish.",
  },
  {
    title: "Battle plan",
    body: "One page for the game: what they will likely play against your colour, what to aim for, what to avoid, their habits with the numbers behind them, and positions to practise.",
  },
];

export default function Home() {
  return (
    <main className="mx-auto flex w-full max-w-[1250px] flex-col gap-12 px-4 pb-20 pt-6 md:px-12 md:pt-12">
      <section className="grid items-center gap-10 lg:grid-cols-[1.1fr_1fr]">
        <div className="flex flex-col gap-6">
          <h1 className="font-[family-name:var(--font-display)] text-4xl font-extrabold leading-[1.05] tracking-tight md:text-6xl">
            Know your opponent before your first move.
          </h1>
          <p className="max-w-[560px] text-base leading-relaxed text-soft">
            Skewer reads a player&apos;s public Lichess or Chess.com games, scores every position with Stockfish, and turns it into a
            preparation workspace: what they play, where they go wrong, and positions to practise. Every claim shows the games it rests on.
          </p>
          <QuickScout />
          <RecentScouts />
        </div>
        <div className="pointer-events-none relative hidden h-[460px] lg:block" aria-hidden>
          <div className="absolute inset-0 bg-contain bg-center bg-no-repeat opacity-90" style={{ backgroundImage: "url('/chess-homepage.png')" }} />
        </div>
      </section>

      <section aria-labelledby="what" className="flex flex-col gap-4">
        <h2 id="what" className="text-xs uppercase tracking-widest text-muted">What you get</h2>
        <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-4">
          {FEATURES.map((f) => (
            <article key={f.title} className="rounded-xl border border-line bg-panel p-4">
              <h3 className="font-semibold text-fg">{f.title}</h3>
              <p className="mt-2 text-sm leading-relaxed text-soft">{f.body}</p>
            </article>
          ))}
        </div>
      </section>

      <section aria-labelledby="how" className="grid gap-6 rounded-2xl border border-line bg-panel p-5 md:grid-cols-3 md:p-6">
        <h2 id="how" className="sr-only">How it works</h2>
        <Step n={1} title="Download">Their recent games through the platforms&apos; public APIs. Later scouts fetch only new games.</Step>
        <Step n={2} title="Score">Stockfish scores every position once at depth 12; positions seen before come from the cache. Mistakes in the report are searched again at depth 18.</Step>
        <Step n={3} title="Prepare">Numbers come with their sample size and a 95% range. Small samples are flagged, and findings that do not pass the checks are not shown.</Step>
      </section>

      <p className="text-xs text-faint">
        For preparation before or after a game only. Skewer reads public game archives, does not track anything else, and must not be used during a game.
      </p>
    </main>
  );
}

function Step({ n, title, children }: { n: number; title: string; children: React.ReactNode }) {
  return (
    <div>
      <p className="text-xs font-semibold text-mint">0{n}</p>
      <h3 className="mt-1 font-semibold">{title}</h3>
      <p className="mt-1 text-sm leading-relaxed text-soft">{children}</p>
    </div>
  );
}
