import type { Metadata } from "next";
import Link from "next/link";
import { JetBrains_Mono, Nunito } from "next/font/google";
import "./globals.css";
import { cn } from "@/lib/utils";
import UserMenu from "@/components/user-menu";

const mono = JetBrains_Mono({ subsets: ["latin"], variable: "--font-mono" });
const nunito = Nunito({ subsets: ["latin"], weight: ["700", "800"], variable: "--font-display" });

export const metadata: Metadata = {
  title: "Skewer: scout your chess opponent",
  description: "Openings, mistakes and habits of any Lichess or Chess.com player, with a board to practise against their moves.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className={cn("h-full antialiased font-mono", mono.variable, nunito.variable)}>
      <body className="flex min-h-full flex-col bg-[#182527] text-[#e9f3f0]">
        <header className="mx-auto flex w-full max-w-[1250px] items-center justify-between px-6 py-5 md:px-12">
          <Link href="/" className="flex items-center gap-2">
            <span className="h-6 w-[3px] rounded-full bg-[#1ce0ad]" aria-hidden />
            <span className="font-[family-name:var(--font-display)] text-2xl font-extrabold tracking-tight">skewer.</span>
          </Link>
          <nav className="flex items-center gap-5 text-sm text-[#cfe0dc]">
            <Link href="/scout" className="hover:text-[#1dd5a0]">Scout</Link>
            <Link href="/board" className="hover:text-[#1dd5a0]">Board</Link>
            <Link href="/watchlist" className="hover:text-[#1dd5a0]">Watchlist</Link>
            <UserMenu />
          </nav>
        </header>
        {children}
      </body>
    </html>
  );
}
