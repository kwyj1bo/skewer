import type { Metadata } from "next";

import "./globals.css";

import { AIConnectionProvider } from "@/components/assistant/ai-connection";
import SiteNav from "@/components/site-nav";
import DesignPreferences from "@/components/design-preferences";

export const metadata: Metadata = {
  title: "Skewer: know your opponent before your first move",
  description:
    "Opponent preparation from public Lichess and Chess.com games: opening tree, engine-checked mistakes, puzzles from their errors and a battle plan.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="flex min-h-full flex-col bg-surface text-fg">
        <AIConnectionProvider>
          <SiteNav />
          {children}
          <DesignPreferences />
        </AIConnectionProvider>
      </body>
    </html>
  );
}
