import { useCallback, useEffect, useRef, useState } from "react";

// Rows come from apps/dashboard/encode.py, which lists every field that can appear.
// Exact types here would only repeat that file.
export type Row = Record<string, any>;
export type Paged = { rows: Row[]; page: number; pages: number; total: number; start: number; end: number };

export class ApiError extends Error {
  constructor(message: string, readonly status = 0, readonly stage = "") {
    super(message);
  }
}

const BASE = "/api/dashboard/";
let token = "";
export const setToken = (value: string) => { token = value; };

async function request(path: string, init?: RequestInit) {
  let response: Response;
  try {
    response = await fetch(BASE + path, { credentials: "same-origin", ...init });
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") throw e;
    throw new ApiError("No connection. Check the network and try again.");
  }
  const data = await response.json().catch(() => null);
  if (!response.ok || !data) {
    const message = data?.error ?? (response.status === 403
      ? "This page is out of date. Reload it and try again." : "The request failed. Try again.");
    if (response.status === 401 && data?.stage) window.dispatchEvent(new Event("oms:signed-out"));
    throw new ApiError(message, response.status, data?.stage);
  }
  return data;
}

export const get = (path: string, signal?: AbortSignal) => request(path, { signal });
export const post = (path: string, body: unknown = {}) => request(path, {
  method: "POST",
  headers: { "X-CSRFToken": token, ...(body instanceof FormData ? {} : { "Content-Type": "application/json" }) },
  body: body instanceof FormData ? body : JSON.stringify(body),
});

/** Reload everything on screen after a change. */
export const refresh = () => window.dispatchEvent(new Event("oms:refresh"));

/** Load a path. The old data stays visible while a filter or refresh loads. */
export function useGet(path: string | null) {
  const [state, setState] = useState<{ path: string; data?: Row; error?: ApiError }>({ path: "" });
  const [loading, setLoading] = useState(true);
  const running = useRef<AbortController>(null);
  const load = useCallback(() => {
    if (path === null) return;
    running.current?.abort();
    const control = (running.current = new AbortController());
    setLoading(true);
    get(path, control.signal)
      .then((data) => setState({ path, data }))
      .catch((error) => { if (!control.signal.aborted) setState({ path, error }); })
      .finally(() => { if (!control.signal.aborted) setLoading(false); });
  }, [path]);
  useEffect(() => {
    load();
    window.addEventListener("oms:refresh", load);
    return () => { window.removeEventListener("oms:refresh", load); running.current?.abort(); };
  }, [load]);
  const same = state.path.split("?")[0] === path?.split("?")[0];
  return { data: same ? state.data : undefined, error: same ? state.error : undefined, loading, reload: load };
}
