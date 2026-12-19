export class ApiError extends Error {
  constructor(public status: number, message: string, public body?: unknown) {
    super(message);
  }
}

const FRIENDLY: Record<number, string> = {
  0: "We couldn't reach the server. Check your connection and try again.",
  429: "Too many requests. Please wait a moment and try again.",
  500: "Something went wrong on our side. Please try again.",
  502: "A service we depend on didn't respond. Please try again.",
  503: "This service is temporarily unavailable. Please try again shortly.",
};

export async function api<T = unknown>(path: string, init: RequestInit & { json?: unknown; resume?: string | null } = {}): Promise<T> {
  const headers = new Headers(init.headers);
  let body = init.body;
  if (init.json !== undefined) {
    headers.set("content-type", "application/json");
    body = JSON.stringify(init.json);
  }
  if (init.resume) headers.set("x-resume-secret", init.resume);
  let res: Response;
  try {
    res = await fetch(path, { ...init, body, headers, credentials: "include", cache: "no-store" });
  } catch {
    throw new ApiError(0, FRIENDLY[0]);
  }
  const ct = res.headers.get("content-type") ?? "";
  const data = ct.includes("application/json") ? await res.json().catch(() => null) : null;
  if (!res.ok) {
    const detail = data && typeof data === "object" && "detail" in data ? String((data as { detail: unknown }).detail) : null;
    throw new ApiError(res.status, detail ?? FRIENDLY[res.status] ?? FRIENDLY[500], data);
  }
  return data as T;
}

export function errMsg(e: unknown): string {
  return e instanceof Error ? e.message : "Something went wrong.";
}
