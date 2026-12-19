import Link from "next/link";

export default function NotFound() {
  return (
    <main id="main" className="grid min-h-[100dvh] place-items-center px-6 text-center">
      <div>
        <p className="smallcaps text-muted">404</p>
        <h1 className="mt-2 text-[32px] font-semibold tracking-tight">We couldn&apos;t find that <span className="display-accent text-accent">page</span>.</h1>
        <p className="mt-2 text-muted">The link may be old or mistyped.</p>
        <Link href="/" className="mt-6 inline-flex h-10 items-center rounded-[10px] bg-accent px-4 font-medium text-on-accent hover:bg-accent-ink">Go home</Link>
      </div>
    </main>
  );
}
