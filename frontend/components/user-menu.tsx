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
      <a href={`/api/auth/lichess/login?returnTo=${encodeURIComponent(path)}`} className="rounded-full bg-[#20302f] px-3 py-1 hover:bg-[#2a3c3b]">
        Sign in with Lichess
      </a>
    );
  }
  return (
    <span className="flex items-center gap-2">
      <span className="text-[#1dd5a0]">{user.username}</span>
      <button className="text-xs text-[#8fb3aa] hover:text-[#e9f3f0]" onClick={() => api.logout().then(() => setUser(null))}>Sign out</button>
    </span>
  );
}
