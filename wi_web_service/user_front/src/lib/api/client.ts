// The one HTTP client of the user app. Same origin: wi_web_service serves this
// app and /api together (in development the Next rewrite proxies /api).
//
// Error bodies come back as {"detail": "text"}, {"detail": {"code": ...}} or a
// FastAPI validation list; ApiError normalizes all three.

export class ApiError extends Error {
  status: number;
  code?: string;

  constructor(status: number, message: string, code?: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

function messageForCode(code: string | undefined, status: number): string {
  if (code === "sign_in_required") return "Sign up with your WhatsApp number to keep chatting with Wi - it's free.";
  return status === 429 ? "Too many requests. Please wait a moment." : "Something went wrong. Please try again.";
}

async function readBody(response: Response): Promise<unknown> {
  const text = await response.text();
  if (!text) return null;
  try {
    return JSON.parse(text) as unknown;
  } catch {
    return text;
  }
}

function normalizeError(status: number, body: unknown): ApiError {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return new ApiError(status, detail);
  if (Array.isArray(detail)) {
    const first = detail[0] as { msg?: string } | undefined;
    return new ApiError(status, first?.msg ?? "Some of the information isn't valid.", "validation");
  }
  if (detail && typeof detail === "object") {
    const code = typeof (detail as { code?: unknown }).code === "string" ? (detail as { code: string }).code : undefined;
    const message = (detail as { message?: unknown }).message;
    if ((code === "credits_exhausted" || code === "credits_unavailable") && typeof message === "string") {
      return new ApiError(status, message, code);
    }
    return new ApiError(status, messageForCode(code, status), code);
  }
  return new ApiError(status, messageForCode(undefined, status));
}

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(path, { credentials: "same-origin", ...init });
  if (response.status === 401) {
    // Signed out (or the session expired): back to the chat, where a visitor
    // can chat and sign up (owner, 2026-12-16: the first page is never a sign-in page).
    // Never from the chat itself, so a 401 there can't reload it over and over.
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- a full load: the session changed
    if (typeof window !== "undefined" && window.location.pathname !== "/") window.location.assign("/");
    throw new ApiError(401, "Please sign in again.");
  }
  if (!response.ok) throw normalizeError(response.status, await readBody(response));
  if (response.status === 204) return undefined as T;
  return (await readBody(response)) as T;
}

export function apiJson<T>(path: string, method: "POST" | "PATCH" | "PUT" | "DELETE", body?: unknown): Promise<T> {
  return apiFetch<T>(path, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}
