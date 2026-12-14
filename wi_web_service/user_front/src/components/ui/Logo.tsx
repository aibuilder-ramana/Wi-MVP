import Image from "next/image";
// A copy of wi_web_service/experts_front/design-system/assets/Logos/wi-logo.png (the source of the mark).
import logo from "@/assets/wi-logo.png";

/**
 * The Wi mark. 28px in screen headers, 40px in chat headers, 56–66px in hero
 * moments (design-system/assets/Logos/README.md). Never recolor or stretch.
 * Pass alt="" when the name is written next to it.
 */
export function Logo({ size = 28, className, alt = "Wi" }: { size?: number; className?: string; alt?: string }) {
  return <Image src={logo} alt={alt} width={size} height={size} className={className} priority />;
}

/** The calm look's wordmark: "Wi" in the text colour with the logo's green dot. */
export function Wordmark({ size = 19, className }: { size?: number; className?: string }) {
  return (
    <span
      className={`inline-flex items-baseline font-bold text-ink ${className ?? ""}`}
      style={{ fontSize: size, letterSpacing: "-0.04em", lineHeight: 1 }}
    >
      Wi
      <i aria-hidden="true" className="ml-0.5 inline-block size-1.5 rounded-pill bg-brand-green" />
    </span>
  );
}

/** Wi beside its messages: a dark circle with "Wi", so its answers read apart from the user's. */
export function WiAvatar({ size = 28, className }: { size?: number; className?: string }) {
  return (
    <span
      aria-hidden="true"
      className={`inline-flex shrink-0 items-center justify-center rounded-pill bg-ink font-semibold text-white ${className ?? ""}`}
      style={{ width: size, height: size, fontSize: Math.round(size * 0.43), letterSpacing: "-0.03em" }}
    >
      Wi
    </span>
  );
}

/** Google's "G", for "Continue with Google" buttons (Google's sign-in branding asks for it). */
export function GoogleMark({ size = 16 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 48 48" aria-hidden="true">
      <path fill="#EA4335" d="M24 9.5c3.5 0 6.6 1.2 9 3.5l6.7-6.7C35.6 2.4 30.2 0 24 0 14.6 0 6.6 5.4 2.7 13.3l7.8 6C12.4 13.7 17.7 9.5 24 9.5z" />
      <path fill="#4285F4" d="M46.5 24.5c0-1.6-.1-3.1-.4-4.5H24v9h12.7c-.6 3-2.3 5.5-4.8 7.2l7.5 5.8c4.4-4.1 7.1-10.1 7.1-17.5z" />
      <path fill="#FBBC05" d="M10.5 28.7c-.5-1.4-.8-3-.8-4.7s.3-3.2.8-4.7l-7.8-6C1 16.6 0 20.2 0 24s1 7.4 2.7 10.7l7.8-6z" />
      <path fill="#34A853" d="M24 48c6.5 0 11.9-2.1 15.9-5.8l-7.5-5.8c-2.1 1.4-4.9 2.3-8.4 2.3-6.3 0-11.6-4.2-13.5-9.9l-7.8 6C6.6 42.6 14.6 48 24 48z" />
    </svg>
  );
}
