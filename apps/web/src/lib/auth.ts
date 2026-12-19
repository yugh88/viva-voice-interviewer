"use client";

import { useQuery } from "@tanstack/react-query";
import { api, ApiError } from "./api";

export type Me = { id: string; email: string; name: string; org_id: string };

export function useMe() {
  return useQuery({
    queryKey: ["me"],
    queryFn: async () => {
      try { return await api<Me>("/api/auth/me"); } catch (e) { if (e instanceof ApiError && e.status === 401) return null; throw e; }
    },
    staleTime: 60_000,
  });
}
