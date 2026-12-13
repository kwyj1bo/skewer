import Link from "next/link";
import { ArrowRight, BookOpen, ScanSearch, Swords, Target } from "lucide-react";
import { QuickScout } from "@/components/scout/quick-scout";
import { OpponentLibrary } from "@/components/play/opponent-library";
import PreparationPreview from "@/components/preparation-preview";

const WORKFLOW = [
  {
    n: "01",
    title: "Understand their repertoire",
    icon: ScanSearch,
    body: "Separate White and Black. Follow their actual opening choices, with frequency, results and the games behind every line.",
    action: "Scout an opponent",
    href: "/scout",
  },
  {
    n: "02",
    title: "Make the prep your own",
    icon: BookOpen,
    body: "Compare your repertoire with theirs. Save the lines you want to play, add notes and build a battle plan for your colour.",
    action: "Your preparation desk",
    href: "/opponents",
  },
  {
    n: "03",
    title: "Rehearse the encounter",
    icon: Swords,
    body: "Play a specific opponent’s historical repertoire and learned tendencies. Start a full game or revisit a position they mishandled.",
    action: "Play an opponent",
    href: "/play",
  },
];

export default function Home() {
  return (
    <main className="page-shell flex flex-col gap-16 md:gap-20">
      <section className="grid items-center gap-10 lg:grid-cols-[1.15fr_0.85fr] lg:gap-16">
        <div className="flex flex-col gap-6">
          <p className="eyebrow flex items-center gap-2">
            <span className="h-1.5 w-1.5 rounded-full bg-mint" /> The opponent preparation workspace
          </p>
          <h1 className="hero-title">
            The game begins
            <br />
            before <span className="text-mint">move one.</span>
          </h1>
          <p className="max-w-xl text-lg leading-relaxed text-soft">
            Know their repertoire. Find the positions that matter. Then play against their tendencies—before you meet
            across the board.
          </p>
          <QuickScout />
          <Link
            href="/play"
            className="inline-flex items-center gap-2 self-start text-sm font-semibold text-fg hover:text-mint"
          >
            <Swords size={17} /> Already know who you’re facing? Play against them <ArrowRight size={16} />
          </Link>
        </div>
        <PreparationPreview />
      </section>
      <section className="flex flex-col gap-7" aria-labelledby="journey">
        <header className="flex max-w-2xl flex-col gap-3">
          <p className="eyebrow">From research to rehearsal</p>
          <h2 id="journey" className="section-title">
            A report is the start.
            <br />
            Preparation is what you do next.
          </h2>
        </header>
        <div className="grid gap-8 md:grid-cols-3">
          {WORKFLOW.map(({ n, title, icon: Icon, body, action, href }) => (
            <article key={n} className="flex flex-col gap-4 border-t border-line pt-5">
              <div className="flex items-center justify-between text-muted">
                <span className="font-mono text-xs">{n}</span>
                <Icon size={22} strokeWidth={1.4} />
              </div>
              <h3 className="text-xl font-semibold tracking-tight">{title}</h3>
              <p className="flex-1 text-sm leading-relaxed text-soft">{body}</p>
              <Link href={href} className="inline-flex items-center gap-2 text-sm font-semibold text-mint">
                {action}
                <ArrowRight size={15} />
              </Link>
            </article>
          ))}
        </div>
      </section>
      <OpponentLibrary compact />
      <section className="grid items-start gap-8 border-t border-line pt-8 md:grid-cols-[1fr_1.2fr]">
        <div className="flex flex-col gap-3">
          <Target size={24} strokeWidth={1.4} className="text-mint" />
          <h2 className="section-title">Evidence, not a hunch.</h2>
          <p className="max-w-md text-sm leading-relaxed text-muted">
            Preparation should tell you what is known—and where the evidence runs out.
          </p>
        </div>
        <dl className="grid gap-5 sm:grid-cols-2">
          {[
            ["Real historical games", "Public Chess.com and Lichess archives, or games you upload as PGN."],
            [
              "Sample sizes in view",
              "Scores come with their game counts and uncertainty. A few losses do not prove a weakness.",
            ],
            ["Moves you can study", "Engine-checked mistakes become practice positions with legal continuations."],
            [
              "Honest opponent models",
              "Historical replies first. A personal or general model beyond the archive, with fallbacks labelled.",
            ],
          ].map(([title, body]) => (
            <div key={title} className="flex flex-col gap-2">
              <dt className="text-sm font-semibold">{title}</dt>
              <dd className="text-sm leading-relaxed text-muted">{body}</dd>
            </div>
          ))}
        </dl>
      </section>
      <footer className="flex flex-wrap justify-between gap-3 border-t border-line pt-6 text-xs text-muted">
        <span>Skewer · Know the player. Prepare your game.</span>
        <span>For preparation before and after play. Never during a competitive game.</span>
      </footer>
    </main>
  );
}
