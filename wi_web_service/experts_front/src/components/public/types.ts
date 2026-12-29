// An expert's public page data (GET /api/public/experts/{id}).
export type Offering = { duration_minutes: number; price: string; price_minor: number; currency: string };
export type OpenTime = { starts_at: string; label: string };
export type PublicExpert = {
  id: string; slug: string | null;
  profile: {
    first_name: string; name: string; headline: string | null; city: string | null; years_experience: number | null;
    about: string | null; avatar: { url: string | null; initials: string }; verified: boolean;
    expertises: { id: string; name: string }[]; offerings: Offering[];
  };
  links: { url: string; label: string; title: string }[];
  open_times: OpenTime[]; open_minutes: number; timezone: string | null;
  open_times_by_length?: Record<string, OpenTime[]>;
  public_url?: string | null; ask_me?: string | null; starter_questions?: string[];
};
