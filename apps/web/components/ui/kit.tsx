// Small presentational primitives shared by the scouting workspace.
import { cn } from "@/lib/utils";
import { wilson } from "@/lib/stats";

export function Panel({ title, hint, aside, className, children }: {
  title?: string; hint?: React.ReactNode; aside?: React.ReactNode; className?: string; children: React.ReactNode;
}) {
  return (
    <section className={cn("rounded-xl border border-line bg-panel p-4 md:p-5", className)}>
      {(title || aside) && (
        <header className="mb-3 flex items-start justify-between gap-3">
          <div>
            {title && <h2 className="text-sm font-semibold tracking-wide text-fg">{title}</h2>}
            {hint && <p className="mt-0.5 text-sm leading-relaxed text-muted">{hint}</p>}
          </div>
          {aside}
        </header>
      )}
      {children}
    </section>
  );
}

export function Stat({ label, value, sub, tone }: { label: string; value: React.ReactNode; sub?: React.ReactNode; tone?: "good" | "bad" }) {
  return (
    <div className="rounded-xl border border-line bg-panel px-4 py-3">
      <p className="text-[11px] uppercase tracking-widest text-muted">{label}</p>
      <p className={cn("tabular mt-1 text-2xl font-bold", tone === "good" && "text-win", tone === "bad" && "text-loss")}>{value}</p>
      {sub && <p className="tabular text-xs text-faint">{sub}</p>}
    </div>
  );
}

export function Badge({ tone = "neutral", children, title }: { tone?: "neutral" | "good" | "bad" | "warn" | "mint"; children: React.ReactNode; title?: string }) {
  return (
    <span title={title} className={cn("inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wider",
      tone === "neutral" && "bg-raised text-soft",
      tone === "good" && "bg-win/15 text-win",
      tone === "bad" && "bg-loss/15 text-loss",
      tone === "warn" && "bg-warn/15 text-warn",
      tone === "mint" && "bg-mint/15 text-mint")}>
      {children}
    </span>
  );
}

export function Segmented<T extends string>({ value, options, onChange, label }: {
  value: T; options: { value: T; label: React.ReactNode }[]; onChange: (v: T) => void; label: string;
}) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex rounded-lg border border-line bg-ink p-0.5 text-xs">
      {options.map((o) => (
        <button key={o.value} type="button" role="radio" aria-checked={value === o.value}
          tabIndex={value === o.value ? 0 : -1}
          onKeyDown={(event) => {
            const step = event.key === "ArrowRight" || event.key === "ArrowDown" ? 1 : event.key === "ArrowLeft" || event.key === "ArrowUp" ? -1 : 0;
            if (!step && event.key !== "Home" && event.key !== "End") return;
            event.preventDefault();
            const current = options.findIndex((item) => item.value === o.value);
            const next = event.key === "Home" ? 0 : event.key === "End" ? options.length - 1 : (current + step + options.length) % options.length;
            onChange(options[next].value);
            event.currentTarget.parentElement?.querySelectorAll<HTMLButtonElement>('[role="radio"]')[next]?.focus();
          }} onClick={() => onChange(o.value)}
          className={cn("rounded-md px-3 py-1.5 font-semibold transition-colors",
            value === o.value ? "bg-mint text-on-mint" : "text-soft hover:text-fg")}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

/** Win/draw/loss bar from the scouted player's point of view. */
export function WDLBar({ w, d, l, className }: { w: number; d: number; l: number; className?: string }) {
  const n = w + d + l;
  if (n === 0) return <div className={cn("h-1.5 rounded-full bg-raised", className)} />;
  return (
    <div className={cn("flex h-1.5 overflow-hidden rounded-full bg-raised", className)}
      title={`${w} won, ${d} drawn, ${l} lost`} aria-label={`${w} won, ${d} drawn, ${l} lost`} role="img">
      <span className="bg-win" style={{ width: `${(100 * w) / n}%` }} />
      <span className="bg-draw/70" style={{ width: `${(100 * d) / n}%` }} />
      <span className="bg-loss" style={{ width: `${(100 * l) / n}%` }} />
    </div>
  );
}

/** Score with its 95% interval, e.g. "62% (48–74)", dimmed when the sample is small. */
export function ScoreWithCI({ w, d, l }: { w: number; d: number; l: number }) {
  const n = w + d + l;
  if (n === 0) return <span className="text-faint">–</span>;
  const p = (w + d / 2) / n;
  const [lo, hi] = wilson(p, n);
  return (
    <span className={cn("tabular", n < 10 && "text-faint")} title={`95% interval ${Math.round(lo * 100)}–${Math.round(hi * 100)}% over ${n} games`}>
      {Math.round(p * 100)}%<span className="ml-1 text-[10px] text-faint">({Math.round(lo * 100)}–{Math.round(hi * 100)})</span>
    </span>
  );
}

export function Empty({ children }: { children: React.ReactNode }) {
  return <p className="rounded-lg border border-dashed border-line px-4 py-6 text-center text-sm text-muted">{children}</p>;
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cn("animate-pulse rounded-lg bg-raised", className)} />;
}
