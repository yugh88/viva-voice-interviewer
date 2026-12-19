"use client";

export default function ErrorBoundary({ reset }: { error: Error; reset: () => void }) {
  return (
    <main id="main" className="grid min-h-[100dvh] place-items-center px-6 text-center">
      <div>
        <h1 className="text-[32px] font-semibold tracking-tight">Something went wrong</h1>
        <p className="mt-2 max-w-md text-muted">This page hit an unexpected problem. Nothing you did caused it. Please try again.</p>
        <button onClick={reset} className="mt-6 inline-flex h-10 items-center rounded-[10px] bg-accent px-4 font-medium text-on-accent hover:bg-accent-ink">Try again</button>
      </div>
    </main>
  );
}
