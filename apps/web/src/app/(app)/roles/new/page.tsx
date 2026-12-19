"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { Button, Card, ErrorState, FieldError, Input, Label, Select, Textarea } from "@/components/ui";
import { api, errMsg } from "@/lib/api";

const schema = z.object({
  title: z.string().min(2, "Enter a role title."),
  level: z.string().min(1, "Enter a level."),
  target_duration_min: z.coerce.number().refine((v) => [10, 15, 20].includes(v)),
  description: z.string().max(20000),
});
type F = z.input<typeof schema>;

export default function NewRole() {
  const router = useRouter();
  const [err, setErr] = useState<string | null>(null);
  const { register, handleSubmit, formState } = useForm<F>({ resolver: zodResolver(schema), defaultValues: { target_duration_min: 15, description: "" } });
  const e = formState.errors;
  const submit = async (v: F) => {
    setErr(null);
    try {
      const r = await api<{ id: string }>("/api/roles", { method: "POST", json: schema.parse(v) });
      router.push(`/roles/${r.id}?draft=1`);
    } catch (x) { setErr(errMsg(x)); }
  };
  return (
    <div className="mx-auto max-w-2xl">
      <h1 className="text-[32px] font-semibold tracking-tight">New role</h1>
      <p className="text-muted">Paste the job description. Next, Viva drafts a rubric you can edit before locking.</p>
      <Card className="mt-6 p-6">
        <form className="space-y-4" onSubmit={handleSubmit(submit)} noValidate>
          <div className="grid gap-4 sm:grid-cols-3">
            <div className="sm:col-span-2"><Label htmlFor="title">Title</Label><Input id="title" placeholder="Backend Engineer" aria-invalid={!!e.title} {...register("title")} /><FieldError>{e.title?.message}</FieldError></div>
            <div><Label htmlFor="level">Level</Label><Input id="level" placeholder="SDE-1" aria-invalid={!!e.level} {...register("level")} /><FieldError>{e.level?.message}</FieldError></div>
          </div>
          <div><Label htmlFor="dur">Interview length</Label>
            <Select id="dur" {...register("target_duration_min")}><option value={10}>10 minutes</option><option value={15}>15 minutes</option><option value={20}>20 minutes</option></Select>
          </div>
          <div><Label htmlFor="jd">Job description</Label><Textarea id="jd" rows={10} placeholder="Paste the job description here…" {...register("description")} /></div>
          {err && <ErrorState message={err} />}
          <div className="flex justify-end"><Button type="submit" loading={formState.isSubmitting}>Create and draft rubric</Button></div>
        </form>
      </Card>
    </div>
  );
}
