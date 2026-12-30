import Image from "next/image";
// Imported straight from the design system so there is one copy of the mark.
import logo from "../../../design-system/assets/Logos/wi-logo.svg";

/**
 * The Wi mark (`size` is its height). 28px in screen headers, 40px in chat headers, 56–66px in hero
 * moments (design-system/assets/Logos/README.md). Never recolor or stretch.
 * Pass alt="" when the name is written next to it.
 */
export function Logo({ size = 28, className, alt = "Wi" }: { size?: number; className?: string; alt?: string }) {
  return <Image src={logo} alt={alt} width={Math.round(size * 1.29)} height={size} className={className} priority />;
}
