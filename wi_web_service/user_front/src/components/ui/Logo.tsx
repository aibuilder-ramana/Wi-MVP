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
