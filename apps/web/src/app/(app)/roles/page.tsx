"use client";

import { useQuery } from "@tanstack/react-query";
import { Briefcase, Lock, Plus } from "lucide-react";
import Link from "next/link";
import { Button, Card, Chip, EmptyState, ErrorState, Skeleton } from "@/components/ui";
import { api, errMsg } from "@/lib/api";

type Role = { id: string; title: string; level: string; target_duration_min: number; sessions: number; locked_plan_version: number | null };

export default function RolesPage() {
  const q = useQuery({ queryKey: ["roles"], queryFn: () => api<Role[]>("/api/roles") });
  return (
    <div>
      <div className="flex items-end justify-between gap-4">
        <div><h1 className="text-[32px] font-semibold tracking-tight">Roles</h1><p className="text-muted">Each role has a rubric and a locked interview plan.</p></div>
        <Button asChild><Link href="/roles/new"><Plus /> New role</Link></Button>
      </div>
      <div className="mt-6">
        {q.isLoading ? <div className="grid gap-4 sm:grid-cols-2">{[0, 1].map((i) => <Skeleton key={i} className="h-28" />)}</div>
          : q.isError ? <ErrorState message={errMsg(q.error)} onRetry={() => q.refetch()} />
          : !q.data?.length ? <EmptyState icon={<Briefcase className="size-8" />} title="No roles yet" body="Create a role, paste the job description, and Viva drafts a rubric for you to edit." action={<Button asChild><Link href="/roles/new">Create a role</Link></Button>} />
          : (
            <div className="grid gap-4 sm:grid-cols-2">
              {q.data.map((r) => (
                <Link key={r.id} href={`/roles/${r.id}`} className="block rounded-[12px] focus-visible:outline-2">
                  <Card className="h-full p-5 transition-colors hover:border-border-strong">
                    <div className="flex items-start justify-between gap-2">
                      <div><h2 className="text-[17px] font-semibold">{r.title}</h2><p className="text-muted">{r.level} · {r.target_duration_min} min</p></div>
                      {r.locked_plan_version ? <Chip tone="success"><Lock className="size-3" /> Plan v{r.locked_plan_version}</Chip> : <Chip tone="warn">Draft</Chip>}
                    </div>
                    <p className="mt-4 text-[13px] text-muted">{r.sessions} interview{r.sessions === 1 ? "" : "s"}</p>
                  </Card>
                </Link>
              ))}
            </div>
          )}
      </div>
    </div>
  );
}
