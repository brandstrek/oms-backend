import { ChevronRight, LoaderCircle, X } from "lucide-react";
import {
  type ButtonHTMLAttributes, type ComponentProps, createContext, type ReactNode, useContext, useEffect, useId,
  useRef, useState,
} from "react";
import { Link } from "react-router";
import type { ApiError, Row } from "./api";

export const cx = (...names: (string | false | null | undefined)[]) => names.filter(Boolean).join(" ");

// Buttons ----------------------------------------------------------------------------

const button = "inline-flex shrink-0 items-center justify-center gap-2 rounded-full font-medium whitespace-nowrap transition-colors disabled:pointer-events-none disabled:opacity-50 [&_svg]:shrink-0";
const looks = {
  primary: "bg-accent text-accent-fg shadow-soft hover:bg-accent-hover",
  secondary: "border bg-raised text-ink shadow-soft hover:bg-subtle",
  danger: "border bg-raised text-danger-ink shadow-soft hover:bg-danger-soft",
  ghost: "text-ink-soft hover:bg-subtle hover:text-ink",
};
const sizes = {
  sm: "h-8 px-3 text-sm [&_svg]:size-3.5", md: "h-9 px-4 text-base [&_svg]:size-4",
  lg: "h-10 px-4 text-base [&_svg]:size-4", icon: "size-9 [&_svg]:size-4", iconSm: "size-8 [&_svg]:size-4",
};
export type Look = keyof typeof looks;
export type Size = keyof typeof sizes;
export const buttonClass = (look: Look = "secondary", size: Size = "sm") => cx(button, looks[look], sizes[size]);

export function Button({ look, size, busy, className, children, ...rest }: {
  look?: Look; size?: Size; busy?: boolean;
} & ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button type="button" {...rest} disabled={busy || rest.disabled} className={cx(buttonClass(look, size), className)}>
      {busy && <LoaderCircle className="animate-spin" aria-hidden />}{children}
    </button>
  );
}
export const ButtonLink = ({ look, size, className, ...rest }: { look?: Look; size?: Size } & ComponentProps<typeof Link>) =>
  <Link {...rest} className={cx(buttonClass(look, size), className)} />;
/** A file made by Django: a PDF, a label sheet or an export. */
export const FileLink = ({ look, size, className, ...rest }: { look?: Look; size?: Size } & ComponentProps<"a">) =>
  <a target="_blank" rel="noopener" {...rest} className={cx(buttonClass(look, size), className)} />;

// Small parts ------------------------------------------------------------------------

const tones = {
  good: "bg-success-soft text-success-ink", warn: "bg-warning-soft text-warning-ink",
  bad: "bg-danger-soft text-danger-ink", info: "bg-info-soft text-info-ink",
  accent: "bg-accent-soft text-accent-ink", muted: "bg-neutral-soft text-ink-soft",
};
export type Tone = keyof typeof tones;
const states: Record<string, Tone> = {};
const groups: [Tone, string][] = [
  ["good", "delivered settled paid free Matched Received Active refunded replaced closed Retry"],
  ["warn", "verify packing pending mismatch refund_due inbound review Partial Ordered advance"],
  ["bad", "rto cancelled expired failed reversed Cancelled RTO"], ["info", "booked shipped out"],
];
for (const [tone, names] of groups) for (const n of names.split(" ")) states[n] = tone;

export const Badge = ({ tone = "muted", children }: { tone?: Tone; children: ReactNode }) =>
  <span className={cx("inline-flex h-5.5 items-center gap-1 rounded-full px-2 text-xs font-medium whitespace-nowrap", tones[tone])}>{children}</span>;
/** A [code, label] pair from the server. */
export const State = ({ of: [code, label], prefix = "" }: { of: [string, string]; prefix?: string }) =>
  <Badge tone={states[code] ?? (code.includes("mismatch") ? "warn" : "muted")}>{prefix}{label}</Badge>;
export const Word = ({ children }: { children: string }) => <State of={[children, children]} />;

const faces: Tone[] = ["info", "good", "accent", "warn", "muted"];
export function Avatar({ name, className = "size-8 text-xs" }: { name: string; className?: string }) {
  const letters = name.split(/\s+/).filter(Boolean);
  const text = (letters[0]?.[0] ?? "?") + (letters.length > 1 ? letters.at(-1)![0] : "");
  const sum = [...name].reduce((n, c) => n + c.charCodeAt(0), 0);
  return <span aria-hidden className={cx("grid shrink-0 place-items-center rounded-full font-medium uppercase select-none", tones[faces[sum % faces.length]], className)}>{text}</span>;
}
export const Photo = ({ src, className = "size-8" }: { src: string; className?: string }) =>
  <img src={src} alt="" loading="lazy" className={cx("shrink-0 rounded-sm border bg-raised object-cover", className)} />;
export const Person = ({ name, detail, lead }: { name: ReactNode; detail?: ReactNode; lead: ReactNode }) => (
  <span className="flex min-w-0 items-center gap-2.5">{lead}
    <span className="min-w-0 leading-tight"><span className="block truncate font-medium">{name}</span>
      {detail && <span className="block truncate text-xs text-ink-soft">{detail}</span>}</span></span>
);

export function Head({ title, sub, children, crumbs }: {
  title: string; sub?: ReactNode; children?: ReactNode; crumbs?: { title: string; to?: string }[];
}) {
  useEffect(() => { document.title = `${title} | GoGully OMS`; }, [title]);
  return (
    <>
      {crumbs && <nav aria-label="Breadcrumb" className="no-print mb-4 min-w-0"><ol className="flex items-center gap-1.5 text-sm text-ink-soft">
        {crumbs.map((c) => <li key={c.title} className="flex items-center gap-1.5 truncate">
          {c.to ? <Link className="hover:text-ink hover:underline" to={c.to}>{c.title}</Link> : c.title}
          <ChevronRight className="size-3.5 text-ink-faint" aria-hidden /></li>)}
        <li aria-current="page" className="truncate text-ink">{title}</li></ol></nav>}
      <header className="mb-6 flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
        <div className="min-w-0"><h1 className="text-3xl font-medium tracking-tight">{title}</h1>
          {sub && <p className="mt-1 max-w-[68ch] text-base text-ink-soft">{sub}</p>}</div>
        {children && <div className="no-print flex flex-wrap items-center gap-2">{children}</div>}
      </header>
    </>
  );
}
export const more = "bg-raised shadow-soft hover:bg-subtle flex h-8 shrink-0 items-center rounded-full border px-3.5 text-sm font-medium";
/** A titled panel. Its label makes it a landmark. */
export function Section({ title, sub, link, action, children, className }: {
  title: string; sub?: ReactNode; link?: { to: string; text?: string }; action?: ReactNode; children: ReactNode; className?: string;
}) {
  return (
    <section aria-label={title} className={cx("min-w-0", className)}>
      <div className="mb-3 flex items-center justify-between gap-3"><div className="min-w-0"><h2 className="text-xl font-medium">{title}</h2>
        {sub && <p className="text-sm text-ink-soft">{sub}</p>}</div>
        {link && <Link className={more} to={link.to}>{link.text ?? "See all"}</Link>}{action}</div>
      {children}
    </section>
  );
}
export const Empty = ({ title, text }: { title: string; text?: string }) => (
  <div className="flex flex-col items-center px-6 py-8 text-center"><p className="font-medium">{title}</p>
    {text && <p className="mt-1 max-w-[44ch] text-sm text-ink-soft">{text}</p>}</div>
);
export const Note = ({ children, tone = "muted" }: { children: ReactNode; tone?: Tone }) =>
  <p className={cx("mb-4 rounded-md px-3.5 py-2.5 text-sm", tones[tone])}>{children}</p>;

export type Stat = { label: string; value: ReactNode; hint?: ReactNode; to?: string; tone?: "warn" | "bad" };
export const Stats = ({ items }: { items: Stat[] }) => (
  <dl className={cx("panel mb-4 grid grid-cols-2 gap-px overflow-hidden bg-line max-sm:[&>*:last-child:nth-child(odd)]:col-span-2", items.length > 6 ? "sm:grid-cols-4" : "sm:flex sm:flex-wrap sm:*:flex-1 sm:*:basis-38")}>
    {items.map((s) => <div key={s.label} className={cx("relative bg-surface px-4 py-3", s.to && "transition-colors hover:bg-subtle")}>
      <dt className="text-sm text-ink-soft">{s.to ? <Link className="after:absolute after:inset-0" to={s.to}>{s.label}</Link> : s.label}</dt>
      <dd className={cx("tabular mt-0.5 text-xl font-semibold tracking-tight", s.tone === "warn" && "text-warning-ink", s.tone === "bad" && "text-danger-ink")}>{s.value}</dd>
      {s.hint && <dd className="text-xs text-ink-faint">{s.hint}</dd>}</div>)}
  </dl>
);
export const Bars = ({ label, rows }: { label: string; rows: { name: string; value: number; text: string }[] }) => {
  const top = Math.max(1, ...rows.map((r) => r.value));
  return <ul className="space-y-2.5" aria-label={label}>{rows.map((r) => <li key={r.name}>
    <span className="flex items-baseline justify-between gap-3 text-sm"><span className="truncate">{r.name}</span><span className="tabular shrink-0 font-medium">{r.text}</span></span>
    <span className="mt-1 block h-1.5 rounded-full bg-neutral-soft" aria-hidden><span className="block h-full rounded-full bg-chart-1" style={{ width: `${(r.value / top) * 100}%` }} /></span></li>)}</ul>;
};
export const Facts = ({ rows }: { rows: [string, ReactNode][] }) => (
  <dl className="grid gap-x-6 gap-y-3 sm:grid-cols-2">{rows.map(([k, v]) => <div key={k} className="min-w-0"><dt className="text-xs text-ink-faint">{k}</dt><dd className="text-base break-words">{v || "—"}</dd></div>)}</dl>
);

export function Skeleton() {
  return <div role="status" aria-label="Loading" className="space-y-4"><div className="h-9 w-56 animate-pulse rounded-full bg-neutral-soft" />
    <div className="h-20 animate-pulse rounded-lg bg-neutral-soft" /><div className="h-80 animate-pulse rounded-lg bg-neutral-soft" /></div>;
}
export const Failure = ({ message, retry }: { message: string; retry?: () => void }) => (
  <div role="alert" className="panel flex flex-col items-center gap-4 px-6 py-12 text-center"><p className="font-medium">{message}</p>
    {retry && <Button onClick={retry}>Try again</Button>}</div>
);
/** Show loading and error states, then the content. */
export function Loaded({ from, children }: {
  from: { data?: Row; error?: ApiError; reload: () => void }; children: (data: Row) => ReactNode;
}) {
  if (from.error) return <Failure message={from.error.message} retry={from.reload} />;
  return from.data ? children(from.data) : <Skeleton />;
}

// Overlays ---------------------------------------------------------------------------

export function Modal({ title, sub, onClose, sheet, children }: {
  title: string; sub?: ReactNode; onClose: () => void; sheet?: boolean; children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const id = useId();
  useEffect(() => { const d = ref.current; if (d && !d.open) d.showModal(); }, []);
  return (
    <dialog ref={ref} aria-labelledby={id} onClose={(e) => { if (e.target === ref.current) onClose(); }}
      onCancel={(e) => { e.preventDefault(); if (e.target === ref.current) onClose(); }}
      onMouseDown={(e) => { if (e.target === ref.current) onClose(); }}
      className={cx("fixed", sheet ? "inset-y-0 right-0 left-auto h-dvh w-full max-w-2xl p-0 sm:p-3" : "top-[10dvh] left-1/2 w-[calc(100vw-1.5rem)] max-w-xl -translate-x-1/2")}>
      <div className={cx("flex flex-col border bg-solid shadow-pop", sheet ? "h-full animate-sheet-in sm:rounded-lg" : "max-h-[80dvh] animate-pop-in rounded-lg")}>
        <header className="flex items-start gap-3 border-b px-5 py-4"><div className="min-w-0 flex-1"><h2 id={id} className="truncate text-lg font-semibold">{title}</h2>
          {sub && <div className="text-sm text-ink-soft">{sub}</div>}</div>
          <Button look="ghost" size="iconSm" aria-label="Close" onClick={onClose}><X /></Button></header>
        <div className="scroll-slim min-h-0 flex-1 overflow-y-auto p-5">{children}</div>
      </div>
    </dialog>
  );
}

const CloseMenu = createContext(() => {});
/** The browser's popover gives light dismissal, Escape and the top layer. */
export function Menu({ trigger, label, className, children, align = "end", title }: {
  trigger: ReactNode; label: string; className: string; children: ReactNode; align?: "start" | "end"; title?: string;
}) {
  const id = useId();
  const button = useRef<HTMLButtonElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const place = () => {
    const a = button.current!.getBoundingClientRect(), b = box.current!;
    const left = align === "end" ? a.right - b.offsetWidth : a.left;
    b.style.left = `${Math.max(8, Math.min(left, innerWidth - b.offsetWidth - 8))}px`;
    const below = a.bottom + 6;
    b.style.top = `${below + b.offsetHeight > innerHeight - 8 ? Math.max(8, a.top - b.offsetHeight - 6) : below}px`;
  };
  useEffect(() => {
    if (!open) return;
    place();
    box.current!.querySelector<HTMLElement>("[role^=menuitem], input, select")?.focus();
    const shut = (e: Event) => { if (!box.current?.contains(e.target as Node)) box.current?.hidePopover(); };
    window.addEventListener("scroll", shut, true);
    return () => window.removeEventListener("scroll", shut, true);
  }, [open]);
  const move = (e: React.KeyboardEvent) => {
    const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    const items = [...box.current!.querySelectorAll<HTMLElement>("[role^=menuitem]")];
    if (!step || !items.length) return;
    e.preventDefault();
    items[(items.indexOf(document.activeElement as HTMLElement) + step + items.length) % items.length].focus();
  };
  return (
    <>
      <button ref={button} type="button" popoverTarget={id} aria-haspopup="menu" aria-expanded={open} aria-label={label} title={title}
        onClick={(e) => e.stopPropagation()} className={className}>{trigger}</button>
      <div ref={box} id={id} popover="auto" role="menu" aria-label={label} onKeyDown={move} onClick={(e) => e.stopPropagation()}
        onToggle={(e) => setOpen(e.newState === "open")}
        className="scroll-slim glass-float fixed inset-auto max-h-[70dvh] min-w-48 overflow-y-auto rounded-[16px] border p-1.5 shadow-pop open:animate-pop-in">
        <CloseMenu value={() => box.current?.hidePopover()}>{open && children}</CloseMenu>
      </div>
    </>
  );
}
const item = "flex min-h-8 w-full items-center gap-2.5 rounded-sm px-2 py-1 text-left text-base outline-none hover:bg-subtle focus:bg-subtle [&_svg]:size-4 [&_svg]:shrink-0 [&_svg]:text-ink-faint";
export function MenuItem({ to, href, onClick, checked, children }: {
  to?: string; href?: string; onClick?: () => void; checked?: boolean; children: ReactNode;
}) {
  const close = useContext(CloseMenu);
  if (to) return <Link role="menuitem" className={item} to={to} onClick={close}>{children}</Link>;
  if (href) return <a role="menuitem" className={item} href={href} target="_blank" rel="noopener" onClick={close}>{children}</a>;
  return <button type="button" role={checked === undefined ? "menuitem" : "menuitemradio"} aria-checked={checked}
    className={cx(item, checked && "font-medium text-accent-ink")} onClick={() => { close(); onClick?.(); }}>{children}</button>;
}
export const MenuLabel = ({ children }: { children: ReactNode }) => <p className="px-2 py-1.5 text-xs text-ink-faint">{children}</p>;

// Toasts -----------------------------------------------------------------------------

type Toast = { id: number; text: string; ok: boolean };
let nextToast = 0;
export const toast = (text: string, ok = true) =>
  window.dispatchEvent(new CustomEvent<Toast>("oms:toast", { detail: { id: ++nextToast, text, ok } }));

export function Toasts() {
  const [rows, setRows] = useState<Toast[]>([]);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const add = (e: Event) => {
      const t = (e as CustomEvent<Toast>).detail;
      setRows((r) => [...r.slice(-2), t]);
      setTimeout(() => setRows((r) => r.filter((x) => x.id !== t.id)), t.ok ? 4500 : 9000);
      // Showing it again moves it above any open dialog.
      if (box.current?.matches(":popover-open")) box.current.hidePopover();
      box.current?.showPopover();
    };
    window.addEventListener("oms:toast", add);
    return () => window.removeEventListener("oms:toast", add);
  }, []);
  return <div ref={box} popover="manual" aria-live="polite" className="pointer-events-none fixed inset-auto right-3 bottom-20 w-[min(24rem,calc(100vw-1.5rem))] space-y-2 bg-transparent lg:bottom-4">
    {rows.map((t) => <p key={t.id} role={t.ok ? "status" : "alert"} className={cx("animate-pop-in rounded-md border bg-solid px-4 py-3 font-medium shadow-pop", t.ok ? "text-ink" : "text-danger-ink")}>{t.text}</p>)}</div>;
}

export const Segmented = ({ label, options, value, onChange }: {
  label: string; options: [string, ReactNode][]; value: string; onChange: (v: string) => void;
}) => (
  <div role="group" aria-label={label} className="inline-flex h-9 max-w-full items-center gap-0.5 overflow-x-auto rounded-full bg-neutral-soft p-0.5">
    {options.map(([k, text]) => <button key={k} type="button" aria-pressed={k === value} onClick={() => onChange(k)}
      className={cx("h-8 shrink-0 rounded-full px-3.5 text-sm font-medium transition-colors hover:text-ink", k === value ? "bg-raised text-ink shadow-soft" : "text-ink-soft")}>{text}</button>)}
  </div>
);
export const Tabs = ({ label, options, value, onChange }: {
  label: string; options: [string, ReactNode][]; value: string; onChange: (v: string) => void;
}) => (
  <div role="group" aria-label={label} className="scroll-slim mb-4 flex gap-5 overflow-x-auto border-b">
    {options.map(([k, text]) => <button key={k} type="button" aria-pressed={k === value} onClick={() => onChange(k)}
      className={cx("-mb-px flex h-10 shrink-0 items-center gap-1.5 border-b-2 text-base transition-colors hover:text-ink", k === value ? "border-accent font-medium text-ink" : "border-transparent text-ink-soft")}>{text}</button>)}
  </div>
);
