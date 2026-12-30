import { type FormEvent, type ReactNode, useId, useRef, useState } from "react";
import { ApiError, post, refresh } from "./api";
import { type FieldSpec, type FormSpec, useSession } from "./session";
import { Button, cx, type Look, Modal, type Size, toast } from "./ui";

export const input = "w-full rounded-md border border-line-strong bg-raised px-3 text-base text-ink transition-colors placeholder:text-ink-faint hover:border-ink-faint focus-visible:border-accent focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-accent/35 disabled:cursor-not-allowed disabled:bg-subtle disabled:text-ink-faint";

export function Labelled({ label, required = true, children, wide }: {
  label: string; required?: boolean; wide?: boolean; children: (id: string) => ReactNode;
}) {
  const id = useId();
  return (
    <div className={cx("min-w-0", wide && "sm:col-span-2")}>
      <label htmlFor={id} className="mb-1.5 block text-sm font-medium">{label}
        {required ? <span className="text-danger" aria-hidden> *</span> : <span className="font-normal text-ink-faint"> (optional)</span>}</label>
      {children(id)}
    </div>
  );
}
export function Switch({ label, checked, onChange }: { label: string; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="flex min-h-9 cursor-pointer items-center gap-3 text-base sm:col-span-2">
      <input type="checkbox" role="switch" checked={checked} onChange={(e) => onChange(e.target.checked)}
        className="relative h-5 w-9 shrink-0 appearance-none rounded-full bg-line-strong transition-colors after:absolute after:top-0.5 after:left-0.5 after:size-4 after:rounded-full after:bg-white after:shadow-sm after:transition-transform checked:bg-accent checked:after:translate-x-4" />{label}
    </label>
  );
}

type Values = Record<string, string | boolean | string[]>;
type Given = Record<string, unknown>;

function start(spec: FormSpec, given: Given): Values {
  return Object.fromEntries(spec.fields.map((f) => {
    const v = given[f.name];
    if (f.type === "checkbox") return [f.name, Boolean(v)];
    if (f.type === "multiple") return [f.name, (v as string[] | undefined) ?? []];
    if (f.type === "select") return [f.name, v == null ? (f.choices?.[0]?.[0] ?? "") : String(v)];
    return [f.name, v == null ? "" : String(v)];
  }));
}

function Control({ field: f, value, set }: { field: FieldSpec; value: Values[string]; set: (v: Values[string]) => void }) {
  if (f.type === "checkbox") return <Switch label={f.label} checked={Boolean(value)} onChange={set} />;
  if (f.type === "multiple") {
    const chosen = value as string[];
    return <fieldset className="sm:col-span-2"><legend className="mb-1.5 text-sm font-medium">{f.label}</legend><div className="flex flex-wrap gap-2">
      {f.choices!.map(([k, text]) => <label key={k} className="flex h-8 cursor-pointer items-center gap-2 rounded-full border bg-raised px-3 text-sm shadow-soft has-checked:bg-accent-soft has-checked:text-accent-ink">
        <input type="checkbox" className="accent-accent" checked={chosen.includes(k)} onChange={(e) => set(e.target.checked ? [...chosen, k] : chosen.filter((x) => x !== k))} />{text}</label>)}</div></fieldset>;
  }
  const text = String(value);
  const shared = { required: f.required, placeholder: f.placeholder, value: text, name: f.name,
    onChange: (e: { target: { value: string } }) => set(e.target.value) };
  return (
    <Labelled label={f.label} required={f.required} wide={f.type === "textarea"}>{(id) =>
      f.type === "select" ? <select id={id} {...shared} className={cx(input, "h-9")}>{f.choices!.map(([k, label]) => <option key={k} value={k}>{label}</option>)}</select>
      : f.type === "textarea" ? <textarea id={id} {...shared} rows={4} maxLength={f.maxLength} className={cx(input, "py-2")} />
      : <input id={id} {...shared} type={f.type} step={f.type === "number" ? "any" : undefined} min={f.min} max={f.max} minLength={f.minLength} maxLength={f.maxLength}
          autoComplete="off" className={cx(input, "h-9")} />}
    </Labelled>
  );
}

/** Send one action. A failed request keeps its key, so a retry can never run it twice. */
export function useAction(name: string, done?: (message: string) => void) {
  const key = useRef(crypto.randomUUID());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const run = async (data: Given) => {
    if (busy) return;
    if (!navigator.onLine) {
      setError("You are offline. Nothing was sent.");
      return toast("You are offline. Nothing was sent.", false);
    }
    setBusy(true);
    setError("");
    try {
      const { message, ok } = await post(`actions/${name}`, { key: key.current, data });
      if (name === "scan") navigator.vibrate?.(ok ? 50 : [80, 40, 80]);
      toast(message, ok);
      if (ok) { key.current = crypto.randomUUID(); refresh(); }
      else setError(message);
      done?.(message);
    } catch (e) {
      const message = e instanceof ApiError ? e.message : "The request failed. Try again.";
      setError(message);
      toast(message, false);
    } finally { setBusy(false); }
  };
  return { run, busy, error };
}

export function Confirm({ text, label, danger, onYes, onClose }: {
  text: string; label: string; danger?: boolean; onYes: () => void; onClose: () => void;
}) {
  return <Modal title={label} onClose={onClose}><p className="text-base">{text}</p><div className="mt-6 flex justify-end gap-2">
    <Button size="md" onClick={onClose}>Go back</Button>
    <Button size="md" look={danger ? "danger" : "primary"} onClick={() => { onClose(); onYes(); }}>{label}</Button></div></Modal>;
}

type ActionProps = {
  name: string; label?: string; hidden?: Given; defaults?: Given;
  /** Choices that the page knows better than the server form, such as suppliers. */
  choices?: Record<string, [string, string][]>;
  /** Fields that this page needs, although the server form leaves them open. */
  required?: string[];
};

/** Report a button whose fixed values do not match the server form. The browser tests fail on it. */
function verify(name: string, spec: FormSpec, hidden: Given) {
  const known = spec.fields.map((f) => f.name);
  const wrong = Object.keys(hidden).filter((k) => !known.includes(k) || hidden[k] === undefined);
  const missing = spec.fields.filter((f) => f.type === "hidden" && f.required && !(f.name in hidden)).map((f) => f.name);
  if (wrong.length || missing.length) console.error(`Action ${name}: check ${[...wrong, ...missing].join(", ")}`);
}

/** An open form for one action. It renders nothing when the role may not use the action. */
export function ActionForm({ name, label, hidden = {}, defaults = {}, choices = {}, required = [], columns = 2, onDone, children }: ActionProps & {
  columns?: 1 | 2; onDone?: () => void; children?: (set: (name: string, update: (old: string) => string) => void) => ReactNode;
}) {
  const spec = useSession().forms[name];
  return spec ? <Fields {...{ spec, name, label, hidden, defaults, choices, required, columns, onDone, children }} /> : null;
}
function Fields({ spec, name, label, hidden = {}, defaults = {}, choices = {}, required = [], columns, onDone, children }: ActionProps & {
  spec: FormSpec; columns: 1 | 2; onDone?: () => void; children?: (set: (name: string, update: (old: string) => string) => void) => ReactNode;
}) {
  verify(name, spec, hidden);
  // A page may show or hide fields while the form is open, so every field keeps its value.
  const all = spec.fields.filter((f) => f.type !== "hidden")
    .map((f) => ({ ...f, required: f.required || required.includes(f.name), ...(choices[f.name] && { type: "select" as const, choices: choices[f.name] }) }));
  const fields = all.filter((f) => !(f.name in hidden));
  const [values, setValues] = useState(() => start({ ...spec, fields: all }, defaults));
  const [asking, setAsking] = useState(false);
  const { run, busy, error } = useAction(name, (message) => {
    if (message.startsWith("Rejected")) return;
    setValues(start({ ...spec, fields: all }, name === "customer" || name === "product" ? values : defaults));
    onDone?.();
  });
  const send = () => void run({ ...values, ...hidden });
  const submit = (e: FormEvent) => { e.preventDefault(); if (spec.confirm) setAsking(true); else send(); };
  return (
    <form onSubmit={submit} aria-label={label ?? spec.label}>
      {children?.((n, update) => setValues((v) => ({ ...v, [n]: update(String(v[n] ?? "")) })))}
      <div className={cx("grid grid-cols-1 gap-4", columns === 2 && "sm:grid-cols-2")}>{fields.map((f) =>
        <Control key={f.name} field={f} value={values[f.name]} set={(v) => setValues((old) => ({ ...old, [f.name]: v }))} />)}</div>
      {error && <p role="alert" className="mt-3 text-sm text-danger-ink">{error}</p>}
      <div className="mt-4 flex justify-end"><Button type="submit" look={spec.danger ? "danger" : "primary"} size="md" busy={busy}>{label ?? spec.label}</Button></div>
      {asking && <Confirm text={spec.confirm} label={label ?? spec.label} danger={spec.danger} onYes={send} onClose={() => setAsking(false)} />}
    </form>
  );
}

/** A button for one action. It opens a dialog when the action needs entries. */
export function ActionButton({ look, size, icon, title, sub, ...action }: ActionProps & {
  look?: Look; size?: Size; icon?: ReactNode; title?: string; sub?: ReactNode;
}) {
  const spec = useSession().forms[action.name];
  const [open, setOpen] = useState(false);
  const { run, busy } = useAction(action.name);
  if (!spec) return null;
  verify(action.name, spec, action.hidden ?? {});
  const label = action.label ?? spec.label;
  const asks = spec.fields.some((f) => f.type !== "hidden" && !(f.name in (action.hidden ?? {})));
  const click = () => (asks || spec.confirm ? setOpen(true) : void run(action.hidden ?? {}));
  return (
    <>
      <Button look={look ?? (spec.danger ? "danger" : "secondary")} size={size} busy={busy} onClick={click}>{icon}{label}</Button>
      {open && (asks ? <Modal title={title ?? label} sub={sub} onClose={() => setOpen(false)}><ActionForm {...action} onDone={() => setOpen(false)} /></Modal>
        : <Confirm text={spec.confirm} label={label} danger={spec.danger} onYes={() => void run(action.hidden ?? {})} onClose={() => setOpen(false)} />)}
    </>
  );
}
