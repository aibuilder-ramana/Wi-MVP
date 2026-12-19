// Typed calls to the expert API. One function per endpoint in the contract;
// no UI logic and no mapping here.
import { ApiError, apiFetch, apiForm, apiJson } from "./client";
import type {
  AboutDetails,
  AboutYouIn,
  ConsentIn,
  CredentialIn,
  ExpertOut,
  MeResponse,
  UpdateExpertIn,
} from "./types";

export async function getMe(): Promise<MeResponse> {
  return apiFetch<MeResponse>("/api/me");
}

export async function requestOtp(phoneNumber: string): Promise<{ status: string }> {
  return apiJson<{ status: string }>("/auth/otp/request", "POST", { phone_number: phoneNumber });
}

export async function verifyOtp(phoneNumber: string, code: string): Promise<{ status: string; name: string | null }> {
  return apiJson<{ status: string; name: string | null }>("/auth/otp/verify", "POST", {
    phone_number: phoneNumber,
    code,
  });
}

export async function logout(): Promise<{ status: string }> {
  return apiJson<{ status: string }>("/auth/logout", "POST");
}

export async function getExpert(): Promise<ExpertOut | null> {
  try {
    return await apiFetch<ExpertOut>("/api/me/expert");
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
}

export async function createExpert(consents: ConsentIn[]): Promise<ExpertOut> {
  return apiJson<ExpertOut>("/api/me/expert", "POST", { consents });
}

export async function patchExpert(body: UpdateExpertIn): Promise<ExpertOut> {
  return apiJson<ExpertOut>("/api/me/expert", "PATCH", body);
}

/** The About You fields and the links (Edit profile; the same as the sign-up's review). */
export async function saveAboutDetails(details: AboutDetails): Promise<ExpertOut> {
  await apiJson<ExpertOut>("/api/me/expert/links", "PUT", { links: details.public_profiles });
  return apiJson<ExpertOut>("/api/me/expert/about-you/enriched", "PUT", details);
}

export async function acceptConsent(kind: "voice" | "id_check", version: string): Promise<ExpertOut> {
  return apiJson<ExpertOut>("/api/me/expert/consents", "POST", { kind, version });
}

export async function revokeConsent(kind: "voice" | "id_check"): Promise<ExpertOut> {
  return apiJson<ExpertOut>("/api/me/expert/consents", "POST", { kind, revoke: true });
}

/** A browser navigation, not a fetch: the backend redirects to Google. */
export function connectGoogleUrl(): string {
  return "/api/me/expert/google/connect";
}

export async function setLinkedin(linkedinUrl: string): Promise<ExpertOut> {
  return apiJson<ExpertOut>("/api/me/expert/source", "PUT", { kind: "linkedin", linkedin_url: linkedinUrl });
}

export async function uploadResume(file: File): Promise<ExpertOut> {
  const form = new FormData();
  form.append("file", file);
  return apiForm<ExpertOut>("/api/me/expert/source/resume", "POST", form);
}

export async function generateIdeas(): Promise<ExpertOut> {
  return apiJson<ExpertOut>("/api/me/expert/ai/ideas", "POST");
}

export async function transcribe(file: Blob, fileName = "voice.webm"): Promise<{ text: string }> {
  const form = new FormData();
  form.append("file", file, fileName);
  return apiForm<{ text: string }>("/api/me/expert/ai/transcribe", "POST", form);
}

export async function setAboutYou(body: AboutYouIn): Promise<ExpertOut> {
  return apiJson<ExpertOut>("/api/me/expert/about-you", "PUT", body);
}

export async function setMainExpertise(items: string[]): Promise<ExpertOut> {
  return apiJson<ExpertOut>("/api/me/expert/main-expertise", "PUT", { items });
}

export async function generateProfile(): Promise<ExpertOut> {
  return apiJson<ExpertOut>("/api/me/expert/ai/profile", "POST");
}

export async function generateExpertises(): Promise<ExpertOut> {
  return apiJson<ExpertOut>("/api/me/expert/ai/expertises", "POST");
}

export async function setExpertiseStatus(expertise: string, status: "confirmed" | "not_me"): Promise<ExpertOut> {
  return apiJson<ExpertOut>(`/api/me/expert/expertises/${encodeURIComponent(expertise)}`, "PATCH", { status });
}

export async function completeOnboarding(): Promise<ExpertOut> {
  return apiJson<ExpertOut>("/api/me/expert/complete", "POST");
}

export async function startIdentityCheck(document: string, file: File): Promise<ExpertOut> {
  const form = new FormData();
  form.append("document", document);
  form.append("file", file);
  return apiForm<ExpertOut>("/api/me/expert/identity-check", "POST", form);
}

export async function submitCredential(expertise: string, body: CredentialIn): Promise<ExpertOut> {
  return apiJson<ExpertOut>(
    `/api/me/expert/expertises/${encodeURIComponent(expertise)}/credential`,
    "PUT",
    body,
  );
}

export async function uploadCertificate(expertise: string, file: File): Promise<ExpertOut> {
  const form = new FormData();
  form.append("file", file);
  return apiForm<ExpertOut>(
    `/api/me/expert/expertises/${encodeURIComponent(expertise)}/credential/file`,
    "POST",
    form,
  );
}

export async function deleteExpert(): Promise<void> {
  await apiFetch<void>("/api/me/expert", { method: "DELETE" });
}

export async function uploadPhoto(file: Blob): Promise<ExpertOut> {
  const form = new FormData();
  form.append("file", file, "photo.jpg");
  return apiForm<ExpertOut>("/api/me/expert/photo", "POST", form);
}
