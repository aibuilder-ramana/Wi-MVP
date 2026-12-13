// Mobile numbers for India (+91) and the US (+1, NANP). Stored as E.164
// ("+919876543210", "+14155550123"); shown formatted as typed. v1 opens India
// and the US at the same time; the UK comes later (decision log D7). The
// backend also checks the area code, since +1 is shared with Canada and the
// Caribbean.
//
// Why 6546546545 passes and 4564564564 doesn't: Indian mobile numbers are 10
// digits starting with 6, 7, 8 or 9 (TRAI numbering plan); 1–5 are landline /
// special ranges. US numbers: area code and exchange can't start with 0 or 1
// and can't be N11 (211, 411, 911…).

export type CountryId = "in" | "us";

export type Country = {
  id: CountryId;
  /** ISO code shown in the selector. */
  code: string;
  name: string;
  dial: string;
  /** Placeholder: what a number looks like here. */
  example: string;
  /** Explains what's wrong when 10 digits don't make a valid number. */
  invalid: string;
  valid: (digits: string) => boolean;
  format: (digits: string) => string;
};

const isN11 = (three: string) => three[1] === "1" && three[2] === "1";

export const countries: Country[] = [
  {
    id: "in",
    code: "IN",
    name: "India",
    dial: "+91",
    example: "98765 43210",
    invalid: "Indian mobile numbers start with 6, 7, 8 or 9",
    valid: (d) => /^[6-9]\d{9}$/.test(d),
    // 98765 43210
    format: (d) => (d.length > 5 ? `${d.slice(0, 5)} ${d.slice(5)}` : d),
  },
  {
    id: "us",
    code: "US",
    name: "United States",
    dial: "+1",
    example: "(415) 555-0123",
    invalid: "That isn't a valid US number",
    valid: (d) =>
      /^[2-9]\d{2}[2-9]\d{6}$/.test(d) && !isN11(d.slice(0, 3)) && !isN11(d.slice(3, 6)),
    // (415) 555-0123 — separators only once the next digit exists, so
    // backspace never gets stuck on a ")" or "-".
    format: (d) => {
      if (d.length <= 3) return d.length ? `(${d}` : "";
      if (d.length <= 6) return `(${d.slice(0, 3)}) ${d.slice(3)}`;
      return `(${d.slice(0, 3)}) ${d.slice(3, 6)}-${d.slice(6)}`;
    },
  },
];

export const PHONE_DIGITS = 10;

/** Where the number being verified is kept between the phone and OTP screens. */
export const PHONE_STORAGE_KEY = "wi_expert_phone";

export const countryById = (id: CountryId) => countries.find((c) => c.id === id)!;

/** "+14155550123" → { country: us, digits: "4155550123" }. India by default. */
export function parsePhone(e164: string): { country: Country; digits: string } {
  const country = countries.find((c) => e164.startsWith(c.dial)) ?? countries[0];
  return { country, digits: e164.startsWith(country.dial) ? e164.slice(country.dial.length) : "" };
}

/** For display: "+91 98765 43210", "+1 (415) 555-0123". */
export function prettyPhone(e164: string): string {
  const { country, digits } = parsePhone(e164);
  return digits ? `${country.dial} ${country.format(digits)}` : e164;
}

/** What was typed or pasted → the national digits. Drops a pasted country
 *  code ("+91 98765…") or trunk prefix ("098765…", "1 415…"). */
export function nationalDigits(input: string, country: Country): string {
  let d = input.replace(/\D/g, "");
  const dial = country.dial.slice(1);
  if (d.length > PHONE_DIGITS && d.startsWith(dial)) d = d.slice(dial.length);
  if (d.length > PHONE_DIGITS && d.startsWith("0")) d = d.slice(1);
  return d.slice(0, PHONE_DIGITS);
}
