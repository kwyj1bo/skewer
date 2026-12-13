import type { Metadata } from "next";
import Link from "next/link";
import { JetBrains_Mono, Nunito } from "next/font/google";
import "./globals.css";
import { cn } from "@/lib/utils";
import UserMenu from "@/components/user-menu";

const mono = JetBrains_Mono({ subsets: ["latin"], variable: "--font-mono" });
const nunito = Nunito({ subsets: ["latin"], weight: ["700", "800"], variable: "--font-display" });

export const metadata: Metadata = {
  title: "Skewer: know your opponent before your first move",
  description: "Opponent preparation from public Lichess and Chess.com games: opening tree, engine-checked mistakes, puzzles from their errors and a battle plan.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className={cn("h-full antialiased font-mono", mono.variable, nunito.variable)}>
      <body className="flex min-h-full flex-col bg-surface text-fg">
        <header className="mx-auto flex w-full print:hidden max-w-[1250px] items-center justify-between gap-3 px-4 py-4 md:px-12 md:py-5">
          <Link href="/" className="flex shrink-0 items-center gap-2" aria-label="Skewer home">
            <span className="h-6 w-[3px] rounded-full bg-mint" aria-hidden />
            <span className="font-[family-name:var(--font-display)] text-xl font-extrabold tracking-tight md:text-2xl">skewer.</span>
          </Link>
          <nav className="flex min-w-0 items-center gap-3 text-sm text-soft md:gap-5">
            <Link href="/scout" className="hover:text-mint">Scout</Link>
            <Link href="/board" className="hover:text-mint">Board</Link>
            <Link href="/watchlist" className="hidden hover:text-mint sm:inline">Watchlist</Link>
            <UserMenu />
          </nav>
        </header>
        {children}
      </body>
    </html>
  );
}
