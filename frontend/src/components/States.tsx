import type { ReactNode } from "react";

export function Loading({ label = "Loading…" }: { label?: string }) {
  return (
    <div className="state" role="status" aria-live="polite">
      <span className="spinner" aria-hidden="true" />
      {label}
    </div>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="state empty">
      <strong>{title}</strong>
      {children && <div className="muted">{children}</div>}
    </div>
  );
}

export function ErrorState({ message, onRetry, title = "Could not load this section" }: { message: string; onRetry?: () => void; title?: string }) {
  return (
    <div className="state error" role="alert">
      <strong>{title}</strong>
      <div>{message}</div>
      {onRetry && (
        <button type="button" className="btn" onClick={onRetry}>
          Try again
        </button>
      )}
    </div>
  );
}

/** Status is never colour alone: icon + word + colour. */
export function StatusPill({ kind, children }: { kind: "good" | "warning" | "serious" | "critical"; children: ReactNode }) {
  const icon = { good: "✓", warning: "!", serious: "!", critical: "✕" }[kind];
  return (
    <span className={`pill pill-${kind}`}>
      <span aria-hidden="true">{icon}</span> {children}
    </span>
  );
}
