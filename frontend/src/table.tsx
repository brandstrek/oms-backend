import { ArrowLeft, ArrowRight, CalendarDays, ChevronsUpDown, Columns3, Download, Search } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import type { Paged, Row } from "./api";
import { count, iso, shortDay } from "./format";
import { input } from "./form";
import { Button, buttonClass, cx, Empty, FileLink, Menu, MenuItem, Segmented } from "./ui";

/** Read and change the address. A new filter always starts at page one. */
export function useQuery() {
  const [params, setParams] = useSearchParams();
  const change = (next: Record<string, string>) => setParams((old) => {
    const p = new URLSearchParams(old);
    if (!("page" in next)) p.delete("page");
    for (const [k, v] of Object.entries(next)) if (v) p.set(k, v); else p.delete(k);
    return p;
  });
  const query = new URLSearchParams(params);
  query.delete("order"); // The open order panel does not change the list.
  return { params, change, query: query.toString() };
}

const trigger = "flex h-9 items-center gap-2 rounded-md border border-line-strong bg-raised px-3 text-base text-ink-soft hover:border-ink-faint [&_svg]:size-4 [&_svg]:shrink-0";

export function SearchBox({ placeholder }: { placeholder: string }) {
  const { params, change } = useQuery();
  const current = params.get("q") ?? "";
  const [text, setText] = useState(current);
  useEffect(() => setText(current), [current]);
  useEffect(() => {
    if (text.trim() === current) return;
    const timer = setTimeout(() => change({ q: text.trim() }), 350);
    return () => clearTimeout(timer);
  }, [text]);
  return <label className="relative block w-full sm:w-64"><span className="sr-only">Search</span><Search className="pointer-events-none absolute top-2.5 left-3 size-4 text-ink-soft" aria-hidden />
    <input type="search" value={text} placeholder={placeholder} onChange={(e) => setText(e.target.value)} className={cx(input, "h-9 pl-9")} /></label>;
}
export function Filter({ name, label, options }: { name: string; label: string; options: [string, string][] }) {
  const { params, change } = useQuery();
  const value = params.get(name) ?? "";
  const chosen = options.find(([k]) => k === value)?.[1];
  return <Menu align="start" label={label} className={cx(trigger, chosen && "text-ink")} trigger={<>{chosen ?? label}<ChevronsUpDown aria-hidden /></>}>
    <MenuItem checked={!value} onClick={() => change({ [name]: "" })}>All</MenuItem>
    {options.map(([k, text]) => <MenuItem key={k} checked={k === value} onClick={() => change({ [name]: k })}>{text}</MenuItem>)}</Menu>;
}
export function Dates({ label = "Date" }: { label?: string }) {
  const { params, change } = useQuery();
  const from = params.get("from") ?? "", to = params.get("to") ?? "";
  const text = from || to ? `${from ? shortDay(from) : "Start"} – ${to ? shortDay(to) : "today"}` : label;
  return <Menu align="start" label={label} className={cx(trigger, (from || to) && "text-ink")} trigger={<><CalendarDays aria-hidden />{text}</>}>
    <div className="grid gap-3 p-2">{([["from", "From", from], ["to", "To", to]] as const).map(([k, name, v]) =>
      <label key={k} className="grid gap-1 text-sm font-medium">{name}<input type="date" className={cx(input, "h-9")} value={v} max={iso(new Date())} onChange={(e) => change({ [k]: e.target.value })} /></label>)}
      {(from || to) && <Button onClick={() => change({ from: "", to: "" })}>Clear dates</Button>}</div></Menu>;
}
/** The report period: a preset, or exact dates. Preset 0 is all time. */
export function Period({ data }: { data: Row }) {
  const { change } = useQuery();
  const presets = data.presets as [number, string, string][];
  const now = presets.find(([, a, b]) => a === data.start && b === data.end);
  return <><Segmented label="Period" value={String(now?.[0] ?? "")} options={presets.map(([n]) => [String(n), n ? `${n} days` : "All time"])}
    onChange={(k) => { const p = presets.find(([n]) => String(n) === k)!; change({ from: p[1], to: p[2] }); }} /><Dates label="Choose dates" /></>;
}

export type Column = {
  key: string; label: string; cell: (row: Row) => ReactNode; num?: boolean; width?: string;
};

function useHidden(name: string) {
  const key = `oms-columns-${name}`;
  const [hidden, set] = useState<string[]>(() => JSON.parse(localStorage.getItem(key) ?? "[]"));
  return [hidden, (next: string[]) => { localStorage.setItem(key, JSON.stringify(next)); set(next); }] as const;
}

export const Check = ({ label, checked, onChange }: { label: string; checked: boolean; onChange: (v: boolean) => void }) =>
  <input type="checkbox" aria-label={label} checked={checked} onClick={(e) => e.stopPropagation()} onChange={(e) => onChange(e.target.checked)} className="block size-4.5 shrink-0 appearance-none rounded-xs border border-line-strong bg-raised bg-center bg-no-repeat hover:border-ink-faint checked:border-accent checked:bg-accent checked:bg-(image:--tick)" />;

/** One table for every list. On a phone each row becomes a card. */
export function Table({ name, label, columns, rows, id, onOpen, openLabel, actions, filters, exports, paged, selected, onSelect, empty, plain }: {
  name: string; label: string; columns: Column[]; rows: Row[]; id: (r: Row) => string | number;
  onOpen?: (r: Row) => void; openLabel?: (r: Row) => string; actions?: (r: Row) => ReactNode;
  filters?: ReactNode; exports?: string; paged?: Paged; selected?: Set<string>; onSelect?: (s: Set<string>) => void;
  empty: [string, string?];
  /** Leave out the column chooser. */
  plain?: boolean;
}) {
  const [hidden, setHidden] = useHidden(name);
  const [first, ...rest] = columns;
  const shown = [first, ...rest.filter((c) => !hidden.includes(c.key))];
  const toggle = (key: string, on: boolean) => { const s = new Set(selected); if (on) s.add(key); else s.delete(key); onSelect!(s); };
  const every = rows.length > 0 && rows.every((r) => selected?.has(String(id(r))));
  const opener = (r: Row, content: ReactNode) => onOpen
    ? <button type="button" className="block w-full min-w-0 text-left" aria-label={openLabel?.(r)} onClick={(e) => { e.stopPropagation(); onOpen(r); }}>{content}</button> : content;
  return (
    <div>
      {(filters || exports || (!plain && rest.length > 3)) && <div className="no-print mb-3 flex flex-wrap items-center gap-2">{filters}
        <div className="ml-auto flex">{exports && <FileLink look="ghost" size="icon" href={exports} aria-label="Download CSV" title="Download CSV"><Download /></FileLink>}
          {!plain && rest.length > 3 && <span className="hidden md:block"><Menu label="Choose columns" title="Choose columns" className={buttonClass("ghost", "icon")} trigger={<Columns3 />}>
            {rest.map((c) => <label key={c.key} className="flex min-h-8 cursor-pointer items-center gap-2.5 rounded-sm px-2 text-base hover:bg-subtle"><Check label={c.label} checked={!hidden.includes(c.key)}
              onChange={(on) => setHidden(on ? hidden.filter((k) => k !== c.key) : [...hidden, c.key])} />{c.label}</label>)}</Menu></span>}</div></div>}
      <div className="panel overflow-hidden">
        {!rows.length ? <Empty title={empty[0]} text={empty[1]} /> : <>
          <div className="scroll-slim hidden max-h-[72dvh] overflow-auto md:block"><table className="w-full border-separate border-spacing-0" aria-label={label}>
            <thead><tr>{onSelect && <th className="sticky top-0 z-1 w-11 border-b bg-solid pl-4"><Check label="Select all rows" checked={every} onChange={(on) => onSelect(new Set(on ? rows.map((r) => String(id(r))) : []))} /></th>}
              {shown.map((c) => <th key={c.key} scope="col" className={cx("sticky top-0 z-1 h-10 border-b bg-solid px-3 text-left text-sm font-medium whitespace-nowrap text-ink-soft first:pl-4", c.num && "text-right")}>{c.label}</th>)}
              {actions && <th className="sticky top-0 z-1 border-b bg-solid px-3"><span className="sr-only">Actions</span></th>}</tr></thead>
            <tbody>{rows.map((r) => <tr key={id(r)} className={cx("transition-colors hover:bg-subtle/70 [&:last-child>td]:border-0", onOpen && "cursor-pointer")} onClick={onOpen && (() => onOpen(r))}>
              {onSelect && <td className="border-b border-line/70 pl-4"><Check label={`Select ${openLabel?.(r) ?? id(r)}`} checked={selected!.has(String(id(r)))} onChange={(on) => toggle(String(id(r)), on)} /></td>}
              {shown.map((c, i) => <td key={c.key} className={cx("h-12 max-w-60 truncate border-b border-line/70 px-3 py-1.5 first:pl-4", c.num && "tabular text-right")}>{i === 0 ? opener(r, c.cell(r)) : c.cell(r)}</td>)}
              {actions && <td className="border-b border-line/70 px-3 py-1.5" onClick={(e) => e.stopPropagation()}><div className="flex justify-end gap-2">{actions(r)}</div></td>}</tr>)}</tbody></table></div>
          <ul className="divide-y md:hidden" aria-label={label}>{rows.map((r) => <li key={id(r)} className="flex gap-3 px-4 py-3">
            {onSelect && <span className="pt-2"><Check label={`Select ${openLabel?.(r) ?? id(r)}`} checked={selected!.has(String(id(r)))} onChange={(on) => toggle(String(id(r)), on)} /></span>}
            <div className="min-w-0 flex-1">{opener(r, first.cell(r))}
              <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1.5">{rest.map((c) => <div key={c.key} className="min-w-0"><dt className="text-xs text-ink-faint">{c.label}</dt><dd className="truncate text-sm">{c.cell(r) || "—"}</dd></div>)}</dl>
              {actions && <div className="mt-3 flex flex-wrap gap-2">{actions(r)}</div>}</div></li>)}</ul></>}
      </div>
      {paged && <Pager page={paged} />}
    </div>
  );
}
export function Pager({ page: p }: { page: Paged }) {
  const { change } = useQuery();
  if (!p.total) return null;
  return <nav aria-label="Pages" className="no-print mt-3 flex flex-wrap items-center justify-between gap-3 text-sm text-ink-soft"><span className="tabular">{count(p.start)}–{count(p.end)} of {count(p.total)}</span>
    {p.pages > 1 && <span className="flex gap-2"><Button disabled={p.page <= 1} onClick={() => change({ page: String(p.page - 1) })}><ArrowLeft />Previous</Button>
      <Button disabled={p.page >= p.pages} onClick={() => change({ page: String(p.page + 1) })}>Next<ArrowRight /></Button></span>}</nav>;
}
