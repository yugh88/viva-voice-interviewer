"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { Button, Card, ErrorState, FieldError, Input, Label } from "@/components/ui";
import { api, errMsg } from "@/lib/api";

const loginSchema = z.object({ email: z.string().email("Enter a valid email."), password: z.string().min(1, "Enter your password.") });
// Public demo account, prefilled on the sign-in page so reviewers can get in with one click.
// Set at build time on purpose: anyone who opens /login can use this account.
const DEMO = { email: process.env.NEXT_PUBLIC_DEMO_EMAIL ?? "", password: process.env.NEXT_PUBLIC_DEMO_PASSWORD ?? "" };

const signupSchema = loginSchema.extend({
  name: z.string().min(1, "Enter your name."),
  org_name: z.string().min(1, "Enter your company name."),
  password: z.string().min(8, "Use at least 8 characters."),
});

export function AuthForm({ mode }: { mode: "login" | "signup" }) {
  const router = useRouter();
  const params = useSearchParams();
  const qc = useQueryClient();
  const [err, setErr] = useState<string | null>(null);
  const schema = mode === "login" ? loginSchema : signupSchema;
  type F = z.infer<typeof signupSchema>;
  const { register, handleSubmit, formState } = useForm<F>({
    resolver: zodResolver(schema as typeof signupSchema),
    defaultValues: mode === "login" ? { email: DEMO.email, password: DEMO.password } : undefined,
  });
  const e = formState.errors;

  const onSubmit = async (v: F) => {
    setErr(null);
    try {
      await api(`/api/auth/${mode}`, { method: "POST", json: v });
      await qc.invalidateQueries({ queryKey: ["me"] });
      router.push(params.get("next") ?? "/candidates");
    } catch (x) { setErr(errMsg(x)); }
  };

  return (
    <div className="grid min-h-[100dvh] place-items-center px-4">
      <main id="main" className="w-full max-w-sm">
        <Link href="/" className="mb-8 block text-center text-[20px] font-semibold tracking-tight">Viva</Link>
        <Card className="p-6">
          <h1 className="text-[24px] font-semibold tracking-tight">{mode === "login" ? "Sign in" : "Create your account"}</h1>
          {mode === "login" && DEMO.password && <p className="mt-2 text-[13px] text-muted">The demo recruiter account is filled in. Just sign in.</p>}
          <form className="mt-5 space-y-4" onSubmit={handleSubmit(onSubmit)} noValidate>
            {mode === "signup" && (
              <>
                <div><Label htmlFor="name">Your name</Label><Input id="name" autoComplete="name" aria-invalid={!!e.name} {...register("name")} /><FieldError>{e.name?.message}</FieldError></div>
                <div><Label htmlFor="org">Company</Label><Input id="org" autoComplete="organization" aria-invalid={!!e.org_name} {...register("org_name")} /><FieldError>{e.org_name?.message}</FieldError></div>
              </>
            )}
            <div><Label htmlFor="email">Work email</Label><Input id="email" type="email" autoComplete="email" aria-invalid={!!e.email} {...register("email")} /><FieldError>{e.email?.message}</FieldError></div>
            <div><Label htmlFor="pw">Password</Label><Input id="pw" type="password" autoComplete={mode === "login" ? "current-password" : "new-password"} aria-invalid={!!e.password} {...register("password")} /><FieldError>{e.password?.message}</FieldError></div>
            {err && <ErrorState message={err} />}
            <Button type="submit" className="w-full" loading={formState.isSubmitting}>{mode === "login" ? "Sign in" : "Create account"}</Button>
          </form>
        </Card>
        <p className="mt-4 text-center text-[13px] text-muted">
          {mode === "login" ? <>New here? <Link className="text-accent-ink underline" href="/signup">Create an account</Link></> : <>Have an account? <Link className="text-accent-ink underline" href="/login">Sign in</Link></>}
        </p>
      </main>
    </div>
  );
}
