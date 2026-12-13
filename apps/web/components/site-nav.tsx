"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Swords, Crosshair } from "lucide-react";
import UserMenu from "./user-menu";

export default function SiteNav() {
  const path = usePathname();
  return (
    <header className="site-header print:hidden">
      <div className="mx-auto flex w-full max-w-[1320px] flex-wrap items-center justify-between gap-x-6 gap-y-4 px-4 py-5 md:px-10">
        <Link href="/" className="flex items-center gap-2.5" aria-label="Skewer home">
          <span className="brand-mark" aria-hidden>
            <Crosshair size={22} />
          </span>
          <span className="text-2xl font-bold tracking-tight">
            skewer<span className="text-mint">.</span>
          </span>
        </Link>
        <nav
          aria-label="Main navigation"
          className="order-3 flex w-full items-center gap-5 overflow-x-auto text-sm font-medium sm:order-none sm:w-auto"
        >
          {[
            { href: "/opponents", label: "Opponents" },
            { href: "/scout", label: "Scout" },
            { href: "/play", label: "Play opponent" },
            { href: "/board", label: "Analysis" },
            { href: "/watchlist", label: "Watchlist" },
          ].map((l) => (
            <Link
              key={l.href}
              href={l.href}
              aria-current={path === l.href || path.startsWith(`${l.href}/`) ? "page" : undefined}
              className="nav-item whitespace-nowrap"
            >
              {l.href === "/play" && <Swords size={15} />}
              {l.label}
            </Link>
          ))}
        </nav>
        <div className="text-sm text-soft">
          <UserMenu />
        </div>
      </div>
    </header>
  );
}
