"use client";

import { useEffect, useState } from "react";
import { usePathname } from "next/navigation";
import { api } from "@/lib/api";

export default function UserMenu() {
  const [user, setUser] = useState<{ username: string } | null | undefined>(undefined);
  const path = usePathname();
  useEffect(() => {
    api.me().then((r) => setUser(r.user)).catch(() => setUser(null));
  }, []);
  if (user === undefined) return null;
  if (!user) {
    return (
      <a href={`/api/auth/lichess/login?returnTo=${encodeURIComponent(path)}`} className="whitespace-nowrap rounded-full bg-raised px-3 py-1 hover:bg-line">
        Sign in<span className="hidden sm:inline"> with Lichess</span>
      </a>
    );
  }
  return (
    <span className="flex items-center gap-2">
      <span className="max-w-28 truncate text-mint">{user.username}</span>
      <button className="text-xs text-muted hover:text-fg" onClick={() => api.logout().then(() => setUser(null))}>Sign out</button>
    </span>
  );
}
