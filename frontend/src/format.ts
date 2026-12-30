const rupee = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });
const paise = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" });
const IST = "Asia/Kolkata";
const dateFormat = (options: Intl.DateTimeFormatOptions) =>
  new Intl.DateTimeFormat("en-IN", { timeZone: IST, ...options });
const DAY = dateFormat({ day: "numeric", month: "short", year: "numeric" });
const SHORT = dateFormat({ day: "numeric", month: "short" });
const MONTH = dateFormat({ month: "short", year: "2-digit" });
const TIME = dateFormat({ day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
const LONG = dateFormat({ weekday: "long", day: "numeric", month: "long", year: "numeric" });
const HOUR = dateFormat({ hour: "numeric", hourCycle: "h23" });

/** Amounts arrive in paise. */
export const money = (v: number | null | undefined) =>
  v == null ? "—" : (v % 100 ? paise : rupee).format(v / 100);
export const percent = (v: number | null | undefined) => (v == null ? "—" : `${v}%`);
export const count = (v: number) => v.toLocaleString("en-IN");
export const day = (v: string) => DAY.format(new Date(v));
export const shortDay = (v: string | Date) => SHORT.format(new Date(v));
export const month = (v: string) => MONTH.format(new Date(v));
export const time = (v: string) => TIME.format(new Date(v));
export const longDay = (v: Date) => LONG.format(v);
export const iso = (v: Date) => new Intl.DateTimeFormat("en-CA", { timeZone: IST }).format(v);
export const plural = (n: number, one: string, many = `${one}s`) => `${count(n)} ${n === 1 ? one : many}`;

export function greeting() {
  const h = Number(HOUR.format(new Date()));
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}
