import { ChartLine, type LucideIcon, Table2 } from "lucide-react";
import { type ReactNode, useCallback, useRef, useState } from "react";
import { Link } from "react-router";
import { count, shortDay } from "./format";
import { Button, cx, more } from "./ui";

type Color = 1 | 2 | 3 | 4 | 5 | 6;
export type Series = { name: string; values: number[]; color: Color };
const color = (n: number) => `var(--chart-${n})`;

function niceTop(max: number) {
  if (max <= 0) return 4;
  const step = 10 ** Math.floor(Math.log10(max / 4));
  const size = [1, 2, 2.5, 5, 10].map((n) => n * step).find((n) => n * 4 >= max)!;
  return Math.max(4, size * 4);
}

const Key = ({ of }: { of: number }) => <span aria-hidden className="size-2.5 shrink-0 rounded-xs" style={{ background: color(of) }} />;

/** An empty chart keeps its shape, without any mark that could look like a figure. */
const Blank = ({ shape, text }: { shape: "grid" | "ring"; text?: string }) => (
  <div className="relative grid min-h-52 flex-1 place-items-center">
    {shape === "ring" ? <svg aria-hidden viewBox="0 0 160 160" className="size-52"><circle cx={80} cy={80} r={62} fill="none" stroke="var(--chart-grid)" strokeWidth={26} /></svg>
      : <div aria-hidden className="absolute inset-0 flex flex-col justify-between py-1">{[0, 1, 2, 3, 4].map((n) => <span key={n} className="h-px" style={{ background: n === 4 ? "var(--line-strong)" : "var(--chart-grid)" }} />)}</div>}
    <div className={cx("absolute text-center", shape === "ring" ? "top-1/2 -mt-5.5 max-w-24" : "max-w-[34ch] rounded-md bg-solid px-4 py-2")}><p className="text-sm font-medium">No data yet</p>{shape === "grid" && text && <p className="text-sm text-ink-soft">{text}</p>}</div>
    {shape === "ring" && text && <p className="mt-2 text-center text-sm text-ink-soft">{text}</p>}
  </div>
);

/** The frame of every chart: a title, a legend and the same data as a table. */
function Chart({ title, sub, series, head, rows, empty, link, shape = "grid", children }: {
  title: string; sub: string; series: { name: string; color: Color }[]; head: string; rows: [string, ...string[]][]; empty?: string; link?: string;
  shape?: "grid" | "ring"; children: ReactNode;
}) {
  const [table, setTable] = useState(false);
  return (
    <figure className="flex h-full min-w-0 flex-col">
      <figcaption className="mb-3 flex items-start justify-between gap-2"><div><span className="text-xl font-medium">{title}</span><span className="block text-sm text-ink-soft">{sub}</span></div>
        <div className="flex shrink-0 items-center gap-1">{link && <Link className={more} to={link}>See all</Link>}{rows.length > 0 && <Button look="ghost" size="iconSm" aria-pressed={table} aria-label={`${table ? "Show chart" : "Show as table"}: ${title}`} title={table ? "Show chart" : "Show as table"} onClick={() => setTable(!table)}>{table ? <ChartLine /> : <Table2 />}</Button>}</div></figcaption>
      {!rows.length ? <Blank shape={shape} text={empty} /> : table ? <div className="scroll-slim max-h-72 overflow-auto"><table className="w-full text-sm"><thead><tr className="text-left text-ink-soft"><th className="py-1 font-medium">{head}</th>{series.map((s) => <th key={s.name} className="py-1 pl-3 text-right font-medium">{s.name}</th>)}</tr></thead>
        <tbody>{rows.map(([name, ...cells], n) => <tr key={n}><td className="border-t py-1">{name}</td>{cells.map((c, i) => <td key={series[i].name} className="tabular border-t py-1 pl-3 text-right">{c}</td>)}</tr>)}</tbody></table></div>
      : <>{series.length > 1 && <ul className="mb-3 flex flex-wrap gap-x-4 gap-y-1 text-sm text-ink-soft">{series.map((s) => <li key={s.name} className="flex items-center gap-1.5"><Key of={s.color} />{s.name}</li>)}</ul>}{children}</>}
    </figure>
  );
}

const PLOT = 200; // Pixels between the lowest and the highest grid line.
/** Bars side by side for each row. A pointer or a tap shows the exact values. */
export function BarChart({ title, sub, series, rows, format, axis = format, empty, link }: {
  title: string; sub: string; series: { name: string; color: Color }[]; rows: { name: string; detail?: string; values: number[] }[];
  format: (v: number) => string; axis?: (v: number) => string; empty?: string; link?: string;
}) {
  const [at, setAt] = useState<number | null>(null);
  const top = niceTop(Math.max(0, ...rows.flatMap((r) => r.values)));
  const shown = at !== null && rows[at];
  return (
    <Chart {...{ title, sub, series, empty, link }} head="Name" rows={rows.some((r) => r.values.some(Boolean)) ? rows.map((r) => [r.name, ...r.values.map(format)]) : []}>
      <div className="relative flex" role="img" aria-label={`${title}. ${rows.map((r) => `${r.name}: ${series.map((s, i) => `${s.name} ${format(r.values[i])}`).join(", ")}`).join(". ")}`} onPointerLeave={() => setAt(null)}>
        <div className="tabular relative w-13 shrink-0 text-right text-xs text-ink-soft" style={{ height: PLOT + 8 }}>{[0, 1, 2, 3, 4].map((n) => <span key={n} className="absolute right-2 -translate-y-1/2" style={{ top: 8 + PLOT * (1 - n / 4) }}>{axis((top * n) / 4)}</span>)}</div>
        <div className="scroll-slim relative min-w-0 flex-1 overflow-x-auto"><div className="relative pt-2" style={{ minWidth: rows.length * 56 }}>
          {[0, 1, 2, 3, 4].map((n) => <span key={n} className="absolute inset-x-0 h-px" style={{ top: 8 + PLOT * (1 - n / 4), background: n ? "var(--chart-grid)" : "var(--line-strong)" }} />)}
          <div className="relative flex">{rows.map((r, i) => <div key={r.name} className="min-w-0 flex-1 px-1" onPointerEnter={() => setAt(i)} onPointerDown={() => setAt(i)}>
            <div className={cx("flex items-end justify-center gap-0.5 rounded-t-xs", at === i && "bg-subtle")} style={{ height: PLOT }}>{r.values.map((v, j) => <span key={series[j].name} className="max-w-7 flex-1 rounded-t-xs" style={{ height: v > 0 ? Math.max(2, (v / top) * PLOT) : 0, background: color(series[j].color) }} />)}</div>
            <p className="mt-2 line-clamp-3 text-center text-xs leading-tight break-words text-ink-soft">{r.name}</p></div>)}</div></div></div>
        {shown && <div className="pointer-events-none absolute top-1 z-1 min-w-40 rounded-md border bg-solid px-3 py-2 text-sm shadow-pop" style={at! < rows.length / 2 ? { right: 0 } : { left: 56 }}>
          <p className="font-medium">{shown.name}</p>{shown.detail && <p className="text-xs text-ink-soft">{shown.detail}</p>}{series.map((s, i) => <p key={s.name} className="flex items-center gap-2 text-ink-soft"><Key of={s.color} />{s.name}<span className="tabular ml-auto pl-3 font-medium text-ink">{format(shown.values[i])}</span></p>)}</div>}
      </div>
    </Chart>
  );
}

/** Parts of a whole. The legend carries every number, so colour is never the only sign. */
export function Donut({ title, sub, rows, unit, empty, link, format = count, middle = format, head = "Status" }: {
  title: string; sub: string; unit: string; rows: { name: string; value: number; color: number }[]; empty?: string;
  link?: string; format?: (v: number) => string; middle?: (v: number) => string; head?: string;
}) {
  const [at, setAt] = useState<string | null>(null);
  const parts = rows.filter((r) => r.value > 0), total = parts.reduce((n, r) => n + r.value, 0);
  const share = (v: number) => `${Math.round((v / total) * 1000) / 10}%`;
  const radius = 62, round = 2 * Math.PI * radius, gap = parts.length > 1 ? 2 : 0;
  const now = parts.find((r) => r.name === at);
  let before = 0;
  return (
    <Chart {...{ title, sub, empty, link, head }} shape="ring" series={[{ name: "Total", color: 1 }]} rows={parts.map((r) => [r.name, `${format(r.value)} · ${share(r.value)}`])}>
      <div className="flex flex-1 flex-wrap items-center justify-center gap-x-8 gap-y-4">
        <div className="relative size-52"><svg viewBox="0 0 160 160" className="size-full -rotate-90" role="img" aria-label={`${title}. ${parts.map((r) => `${r.name}: ${format(r.value)}`).join(", ")}`}>{parts.map((r) => {
          const length = (r.value / total) * round, offset = -before;
          before += length;
          return <circle key={r.name} cx={80} cy={80} r={radius} fill="none" stroke={color(r.color)} strokeWidth={now?.name === r.name ? 30 : 26} strokeDasharray={`${Math.max(1, length - gap)} ${round}`} strokeDashoffset={offset} onPointerEnter={() => setAt(r.name)} onPointerDown={() => setAt(r.name)} onPointerLeave={() => setAt(null)} />; })}</svg>
          <p className="pointer-events-none absolute inset-0 grid place-content-center text-center"><span className="tabular text-2xl font-semibold">{now ? share(now.value) : middle(total)}</span><span className="max-w-24 text-xs text-ink-soft">{now ? now.name : unit}</span></p></div>
        <ul className="min-w-52 flex-1 text-sm">{parts.map((r) => <li key={r.name} onPointerEnter={() => setAt(r.name)} onPointerLeave={() => setAt(null)} className={cx("flex items-center gap-2 rounded-sm px-2 py-1.5", now?.name === r.name && "bg-subtle")}><Key of={r.color} /><span className="min-w-0 flex-1 truncate">{r.name}</span><span className="tabular font-medium">{format(r.value)}</span><span className="tabular w-12 text-right text-ink-soft">{share(r.value)}</span></li>)}</ul></div>
    </Chart>
  );
}

/** Lines over days, with a pointer readout. */
export function DayChart({ title, sub, days, series, format, axis = format }: {
  title: string; sub: string; days: string[]; series: Series[]; format: (v: number) => string;
  axis?: (v: number) => string;
}) {
  const box = useRef<HTMLDivElement>(null);
  const measure = useCallback((el: HTMLDivElement) => {
    box.current = el;
    const watch = new ResizeObserver(([e]) => setWidth(Math.max(240, e.contentRect.width)));
    watch.observe(el);
    return () => watch.disconnect();
  }, []);
  const [width, setWidth] = useState(640);
  const [at, setAt] = useState<number | null>(null);
  const height = 216, left = 58, bottom = 24, top = 8;
  const max = niceTop(Math.max(0, ...series.flatMap((s) => s.values)));
  const x = (i: number) => left + (days.length < 2 ? 0.5 : i / (days.length - 1)) * (width - left - 10);
  const y = (v: number) => top + (1 - v / max) * (height - top - bottom);
  const path = (v: number[]) => v.map((n, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(n).toFixed(1)}`).join("");
  const every = Math.max(1, Math.ceil(days.length / Math.max(2, Math.floor(width / 84))));
  const point = (clientX: number) => {
    const px = clientX - box.current!.getBoundingClientRect().left;
    setAt(Math.max(0, Math.min(days.length - 1, Math.round(((px - left) / (width - left - 10)) * (days.length - 1)))));
  };
  return (
    <Chart {...{ title, sub, series }} head="Day" empty="No sales in this period."
      rows={series.some((s) => s.values.some(Boolean)) ? days.map((d, i) => [shortDay(d), ...series.map((s) => format(s.values[i]))]) : []}>
      <div ref={measure} className="relative" onPointerMove={(e) => point(e.clientX)} onPointerLeave={() => setAt(null)}>
        <svg width={width} height={height} role="img" aria-label={`${title}. ${sub}`} className="block max-w-full">
          {[0, 1, 2, 3, 4].map((n) => <g key={n}><line x1={left} x2={width - 10} y1={y((max * n) / 4)} y2={y((max * n) / 4)} stroke={n ? "var(--chart-grid)" : "var(--line-strong)"} />
            <text x={left - 8} y={y((max * n) / 4) + 4} textAnchor="end" fontSize="12" fill="var(--ink-soft)">{axis((max * n) / 4)}</text></g>)}
          {days.map((d, i) => i % every === 0 && <text key={d} x={x(i)} y={height - 6} textAnchor={!i ? "start" : x(i) > width - 34 ? "end" : "middle"} fontSize="12" fill="var(--ink-soft)">{shortDay(d)}</text>)}
          {series.map((s) => <path key={s.name} d={`${path(s.values)}L${x(days.length - 1)},${y(0)}L${x(0)},${y(0)}Z`} fill={color(s.color)} fillOpacity={0.12} />)}
          {series.map((s) => <path key={s.name} d={path(s.values)} fill="none" stroke={color(s.color)} strokeWidth={2} strokeLinejoin="round" />)}
          {at !== null && <line x1={x(at)} x2={x(at)} y1={top} y2={y(0)} stroke="var(--line-strong)" />}
          {(at !== null || days.length === 1) && series.map((s) => <circle key={s.name} cx={x(at ?? 0)} cy={y(s.values[at ?? 0])} r={4} fill={color(s.color)} stroke="var(--solid)" strokeWidth={2} />)}
        </svg>
        {at !== null && <div className={cx("pointer-events-none absolute top-1 z-1 rounded-md border bg-solid px-3 py-2 text-sm shadow-pop", x(at) > width / 2 && "-translate-x-full")} style={{ left: x(at) + (x(at) > width / 2 ? -10 : 10) }}>
          <p className="font-medium">{shortDay(days[at])}</p>{series.map((s) => <p key={s.name} className="flex justify-between gap-4 text-ink-soft">{s.name}<span className="tabular font-medium text-ink">{format(s.values[at])}</span></p>)}</div>}
      </div>
    </Chart>
  );
}

type Step = { name: string; value: number; kind: "start" | "minus" | "result" };
/** How one amount becomes another: each cost starts where the bar before it ended. */
export function Waterfall({ title, sub, steps, format, axis, empty, link }: {
  title: string; sub: string; steps: Step[]; format: (v: number) => string; axis: (v: number) => string; empty?: string; link?: string;
}) {
  let level = 0;
  const bars = steps.map((s) => {
    const from = s.kind === "minus" ? level : 0, to = s.kind === "minus" ? level - s.value : s.value;
    level = to;
    return { ...s, high: Math.max(from, to), low: Math.min(from, to) };
  });
  const high = Math.max(0, ...bars.map((b) => b.high)), low = Math.min(0, ...bars.map((b) => b.low));
  const px = PLOT / (high - low || 1), y = (v: number) => (high - v) * px;
  const fill = (s: Step) => (s.kind === "start" ? "var(--chart-1)" : s.kind === "minus" ? "var(--chart-2)" : s.value < 0 ? "var(--danger)" : "var(--chart-3)");
  return (
    <Chart {...{ title, sub, empty, link }} head="Step" series={[{ name: "Amount", color: 1 }]} rows={steps.some((s) => s.value) ? steps.map((s) => [s.name, format(s.kind === "minus" ? -s.value : s.value)]) : []}>
      <div role="img" aria-label={`${title}. ${steps.map((s) => `${s.name}: ${format(s.kind === "minus" ? -s.value : s.value)}`).join(", ")}`}>
        <div className="relative mt-6 flex" style={{ height: PLOT }}>
          <span className="absolute inset-x-0 h-px bg-line-strong" style={{ top: y(0) }} />
          {bars.map((b, i) => <div key={b.name} className="relative flex-1">
            {i < bars.length - 1 && <span className="absolute left-1/2 h-px w-full border-t border-dashed border-line-strong" style={{ top: y(b.kind === "minus" ? b.low : b.value) }} />}
            <span title={format(b.value)} className="absolute left-1/2 w-3/5 max-w-16 -translate-x-1/2 rounded-xs" style={{ top: y(b.high), height: Math.max(2, (b.high - b.low) * px), background: fill(b) }} />
            <span className="tabular absolute inset-x-0 -translate-y-full pb-1 text-center text-sm font-semibold" style={{ top: y(b.high) }}>{(b.kind === "minus" ? b.value > 0 : b.value < 0) ? "−" : ""}{axis(Math.abs(b.value))}</span></div>)}</div>
        <div className="mt-2 flex">{bars.map((b) => <p key={b.name} className="flex-1 px-0.5 text-center text-xs leading-tight text-ink-soft">{b.name}</p>)}</div></div>
    </Chart>
  );
}

/** One percentage on a ring. A dash means that there is nothing to measure yet. */
export const Gauge = ({ name, value, hint, color: hue, to }: { name: string; value: number | null; hint: string; color: Color; to: string }) => {
  const round = 2 * Math.PI * 42;
  return <Link to={to} className="flex flex-col items-center rounded-md px-1 py-2 text-center hover:bg-subtle">
    <span className="relative size-28"><svg aria-hidden viewBox="0 0 100 100" className="size-full -rotate-90"><circle cx={50} cy={50} r={42} fill="none" stroke="var(--chart-grid)" strokeWidth={10} />
      {!!value && <circle cx={50} cy={50} r={42} fill="none" stroke={color(hue)} strokeWidth={10} strokeLinecap="round" strokeDasharray={`${(Math.min(value, 100) / 100) * round} ${round}`} />}</svg>
      <span className="tabular absolute inset-0 grid place-items-center text-xl font-semibold">{value === null ? "—" : `${value}%`}</span></span>
    <span className="mt-1.5 text-sm font-medium">{name}</span><span className="text-xs text-ink-soft">{hint}</span></Link>;
};

/** Steps in order, joined by a line. A step with work in it is filled. */
export const Pipeline = ({ steps }: { steps: { name: string; count: number; icon: LucideIcon; to: string }[] }) => {
  const total = steps.reduce((n, s) => n + s.count, 0);
  return <ol className="grid grid-cols-5">{steps.map((s, i) => <li key={s.name} className="relative text-center">
    {i > 0 && <span aria-hidden className="absolute top-6 right-[calc(50%+1.5rem)] left-[calc(-50%+1.5rem)] h-0.5 bg-line-strong" />}
    <Link to={s.to} className="relative block rounded-md pb-1 hover:underline">
      <span className={cx("relative mx-auto grid size-12 place-items-center rounded-full border-2 [&_svg]:size-5", s.count ? "border-chart-1 bg-chart-1 text-white" : "border-line-strong bg-solid text-ink-faint")}><s.icon aria-hidden /></span>
      <span className="tabular mt-2 block text-xl font-semibold">{count(s.count)}</span><span className="block text-xs leading-tight text-ink-soft sm:text-sm">{s.name}</span>
      <span className="tabular block text-xs text-ink-faint">{total ? `${Math.round((s.count / total) * 100)}%` : "—"}</span></Link></li>)}</ol>;
};
