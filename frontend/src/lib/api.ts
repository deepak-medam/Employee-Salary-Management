// Backend client: JSON requests with the session's CSRF token, typed by the generated API schema.
import type { components } from "./api-schema";

export type Schema = components["schemas"];
export type EmployeeRow = Schema["EmployeeRow"];
export type EmployeeDetail = Schema["EmployeeDetail"];
export type Compensation = Schema["Compensation"];
export type Reference = Schema["Reference"];
export type References = Schema["References"];
export type Report = Schema["Report"];
export type Group = Schema["Group"];
export type Snapshot = Schema["SnapshotReport"];
export type Trend = Schema["TrendReport"];
export type Page<T> = { items: T[]; total: number; page: number; page_size: number; data_revision?: number | null };

type QueryValue = string | number | boolean | null | undefined | (string | number)[];
type Options = {
  method?: "GET" | "POST" | "PATCH";
  body?: unknown;
  headers?: Record<string, string>;
  signal?: AbortSignal;
};

/** Dispatched when a request finds the session expired, so the app can return to sign-in. */
export const SESSION_EXPIRED = "acme-session-expired";

let csrfToken = "";
export function setCSRF(token: string) {
  csrfToken = token;
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code: string,
    readonly details: { field?: string | null; code?: string }[] = [],
  ) {
    super(message);
    this.name = "ApiError";
  }
}

/** ``path`` with a query string; arrays repeat their key and empty values are left out. */
export function withQuery(path: string, values: Record<string, QueryValue>) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) {
    if (Array.isArray(value)) value.forEach((item) => params.append(key, String(item)));
    else if (value !== undefined && value !== null && value !== "") params.set(key, String(value));
  }
  return params.size ? path + "?" + params.toString() : path;
}

async function request(path: string, options: Options = {}) {
  const method = options.method ?? "GET";
  const headers: Record<string, string> = { ...options.headers };
  let body: BodyInit | undefined;
  if (options.body instanceof FormData) body = options.body;
  else if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(options.body);
  }
  if (method !== "GET" && csrfToken) headers["X-CSRF-Token"] = csrfToken;
  let response: Response;
  try {
    response = await fetch("/api/v1" + path, {
      method,
      credentials: "same-origin",
      headers,
      body,
      signal: options.signal,
      cache: "no-store",
    });
  } catch (error) {
    if (error instanceof Error && error.name === "AbortError") throw error;
    throw new ApiError("Cannot connect to the server. Check that the backend is running.", 0, "NETWORK_ERROR");
  }
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    if (response.status === 401 && !path.startsWith("/auth/")) window.dispatchEvent(new Event(SESSION_EXPIRED));
    throw new ApiError(
      payload?.error?.message || `Request failed (${response.status})`,
      response.status,
      payload?.error?.code || "HTTP_ERROR",
      payload?.error?.details || [],
    );
  }
  return response;
}

export async function api<T>(path: string, options: Options = {}): Promise<T> {
  const response = await request(path, options);
  return response.status === 204 ? (undefined as T) : ((await response.json()) as T);
}

/** Save a file response, using the server's file name when it provides one. */
export async function download(path: string, options: Options = {}, fallback = "report.xlsx") {
  const response = await request(path, options);
  const href = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = href;
  link.download = response.headers.get("content-disposition")?.match(/filename="?([^";]+)"?/i)?.[1] || fallback;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(href), 1000);
}
