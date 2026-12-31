// The one HTTP client for the expert API. All requests are same-origin: in
// development the Next rewrite proxies /api and /auth to the local backend;
// in production the static front and the API are served by wi_web_service.
//
// Three error shapes come back from the backend:
//   - domain errors: {"detail": {"code": "...", ...}}
//   - login / generic 401/404: {"detail": "text"}
//   - FastAPI validation: {"detail": [{loc, msg, type}, ...]}
// ApiError normalizes all three.
import { leaveForSignIn } from "@/lib/expert/leave";

const BASE_PATH = process.env.NEXT_PUBLIC_BASE_PATH ?? "";

/** Prefix an app path with the basePath. API paths must NOT be prefixed. */
export function appPath(path: string): string {
  return path.startsWith("/") ? `${BASE_PATH}${path}` : path;
}

export class ApiError extends Error {
  status: number;
  code?: string;
  extra: Record<string, unknown>;

  constructor(status: number, message: string, code?: string, extra: Record<string, unknown> = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.extra = extra;
  }
}

function messageForCode(code: string | undefined, status: number): string {
  switch (code) {
    case "no_whatsapp":
      return "Send Wi a message on WhatsApp first - this chat is the same conversation.";
    case "market_not_open":
      return "Wi Experts is open in India and the US for now.";
    case "consent_required":
      return "Please accept the current terms to continue.";
    case "expert_exists":
      return "Your expert profile already exists.";
    case "name_locked":
      return "Your name is locked after verification.";
    case "incomplete":
      return "Some steps are still missing.";
    case "ai_budget":
      return "You've reached today's AI limit. Try again tomorrow, or skip this step.";
    case "ai_failed":
      return "The AI step failed. Please try again.";
    case "linkedin_not_found":
      return "We couldn't read that profile. Check the link or upload your résumé.";
    case "provider_failed":
      return "The provider failed. Please try again.";
    case "no_text":
      return "No readable text: a scanned PDF? Upload a PDF with text, or a .docx.";
    case "source_missing":
      return "Add your LinkedIn or résumé first.";
    case "wrong_lifecycle":
      return "That step isn't available yet.";
    case "already_verified":
      return "This is already verified.";
    case "check_in_progress":
      return "A check is already in progress.";
    case "too_many_attempts":
      return "Too many attempts. Try again later.";
    case "identity_check_unavailable":
      return "We'll verify your identity soon.";
    case "file_too_large":
      return "That file is too large.";
    case "unsupported_file":
      return "That file type isn't supported.";
    case "file_not_needed":
      return "This register is checked online; you don't need to upload a file.";
    case "no_pending_credential":
      return "Send your registration first.";
    case "no_expert":
      return "You haven't started the expert onboarding yet.";
    case "no_expertise":
      return "That expertise isn't on your profile.";
    case "expertise_not_confirmed":
      return "Confirm that expertise first.";
    case "credential_not_required":
      return "That expertise doesn't need a credential.";
    case "validation":
      return "Some of the information isn't valid.";
    case "unsafe_url":
      return "That link isn't allowed. Use a public website or page.";
    case "source_not_ready":
      return "That source is still being read.";
    case "reupload":
      return "Upload the file again from Add a source.";
    case "twin_budget":
      return "You've reached today's training limit. Try again tomorrow.";
    case "twin_sources_budget":
      return "You've added a lot today. Try again tomorrow.";
    case "question_expired":
      return "Those questions expired. Get four new ones.";
    case "answers_not_ready":
      return "Generate the answers first.";
    case "challenge_invalid":
      return "That challenge expired. Ask your twin again.";
    case "example_not_found":
    case "rule_not_found":
    case "message_not_found":
      return "We couldn't find that.";
    default:
      return status === 429 ? "Too many requests. Please wait a moment." : "Something went wrong. Please try again.";
  }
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
  if (typeof detail === "string") {
    return new ApiError(status, detail);
  }
  if (Array.isArray(detail)) {
    const first = detail[0] as { msg?: string; loc?: unknown } | undefined;
    return new ApiError(status, first?.msg ?? "Some of the information isn't valid.", "validation", {
      fields: detail,
    });
  }
  if (detail && typeof detail === "object") {
    const record = detail as Record<string, unknown>;
    const code = typeof record.code === "string" ? record.code : undefined;
    if ((code === "credits_exhausted" || code === "credits_unavailable" || code === "task_limit" || code === "daily_budget") && typeof record.message === "string") {
      window.dispatchEvent(new CustomEvent("wi:credits", { detail: record.message }));
      return new ApiError(status, record.message, code, record);
    }
    return new ApiError(status, messageForCode(code, status), code, record);
  }
  return new ApiError(status, messageForCode(undefined, status));
}

function redirectToLogin() {
  if (typeof window === "undefined") return;
  // A page anyone may open (the public page, legal, the demo inbox) stays put; the
  // expert app's layout decides the rest (lib/expert/leave.ts), once.
  const current = window.location.pathname;
  if (current.startsWith("/@") || current.startsWith(appPath("/legal")) || current.startsWith(appPath("/demo-inbox"))) return;
  leaveForSignIn();
}

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(path, {
    credentials: "same-origin",
    ...init,
  });
  if (response.status === 401) {
    // /auth/* is the login itself. /api/chats/* belongs to the chats area, whose guard sends
    // people to /login?next=... (the onboarding phone screen is only for the onboarding API).
    if (!path.startsWith("/auth/") && !path.startsWith("/api/chats")) redirectToLogin();
    throw new ApiError(401, "Please sign in again.");
  }
  if (!response.ok) {
    throw normalizeError(response.status, await readBody(response));
  }
  if (path.includes("/twin/train/") || path.endsWith("/availability/interpret") ||
      (init.method === "POST" && path === "/api/chat/messages")) {
    window.dispatchEvent(new Event("wi:credits"));
  }
  if (response.status === 204) return undefined as T;
  const body = await readBody(response);
  return body as T;
}

export function apiJson<T>(path: string, method: "POST" | "PATCH" | "PUT" | "DELETE", body?: unknown): Promise<T> {
  return apiFetch<T>(path, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

export function apiForm<T>(path: string, method: "POST" | "PUT", form: FormData): Promise<T> {
  return apiFetch<T>(path, { method, body: form });
}
