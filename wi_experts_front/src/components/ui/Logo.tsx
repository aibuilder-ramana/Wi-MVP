import Image from "next/image";
// Imported straight from the design system so there is one copy of the mark.
import logo from "../../../design-system/assets/Logos/wi-logo.png";

/**
 * The Wi mark. 28px in screen headers, 40px in chat headers, 56–66px in hero
 * moments (design-system/assets/Logos/README.md). Never recolor or stretch.
 */
export function Logo({ size = 28, className }: { size?: number; className?: string }) {
  return <Image src={logo} alt="Wi" width={size} height={size} className={className} priority />;
}
