"use client";

import { useQueryClient } from "@tanstack/react-query";
import { Activity, Briefcase, LogOut, Users } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";
import { Skeleton } from "@/components/ui";
import { api } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { cn } from "@/lib/cn";

const NAV = [
  { href: "/candidates", label: "Candidates", icon: Users },
  { href: "/roles", label: "Roles", icon: Briefcase },
  { href: "/ops", label: "Ops", icon: Activity },
];

export default function AppLayout({ children }: { children: React.ReactNode }) {
  const me = useMe();
  const router = useRouter();
  const path = usePathname();
  const qc = useQueryClient();
  useEffect(() => {
    if (me.data === null) router.replace(`/login?next=${encodeURIComponent(path)}`);
  }, [me.data, router, path]);

  const logout = async () => {
    await api("/api/auth/logout", { method: "POST" }).catch(() => undefined);
    qc.clear();
    router.push("/login");
  };

  return (
    <div className="min-h-[100dvh]">
      <header className="sticky top-0 z-20 border-b border-border bg-[rgb(238_240_246/.85)] backdrop-blur">
        <div className="mx-auto flex h-14 max-w-[1200px] items-center gap-6 px-6">
          <Link href="/candidates" className="text-[17px] font-semibold tracking-tight">Viva</Link>
          <nav className="flex gap-1" aria-label="Main">
            {NAV.map(({ href, label, icon: I }) => (
              <Link key={href} href={href} aria-current={path.startsWith(href) ? "page" : undefined}
                className={cn("flex items-center gap-2 rounded-[10px] px-3 py-1.5 text-[13px] font-medium text-muted hover:bg-surface-2 hover:text-ink", path.startsWith(href) && "bg-surface text-ink shadow-[0_1px_2px_rgb(27_31_46/.06)]")}>
                <I className="size-4" aria-hidden /> {label}
              </Link>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-3 text-[13px] text-muted">
            <Link href="/architecture" className="hover:text-ink">Architecture</Link>
            {me.data && <span className="hidden sm:inline">{me.data.name}</span>}
            <button onClick={logout} className="flex items-center gap-1 rounded-[8px] px-2 py-1 hover:bg-surface-2 hover:text-ink"><LogOut className="size-4" aria-hidden /> Sign out</button>
          </div>
        </div>
      </header>
      <main id="main" className="mx-auto max-w-[1200px] px-6 py-8">
        {me.isLoading || !me.data ? <div className="space-y-3"><Skeleton className="h-8 w-48" /><Skeleton className="h-64 w-full" /></div> : children}
      </main>
    </div>
  );
}
