"use client";
// The Wi card, small size (up to 464px): the "i" of the Wi logo - the photo is
// the dot, the blue shape is the stem with one white panel holding the QR code.
// Everything comes from the expert's own record.
import { WiQr } from "./WiQr";

export const WI = {
  page: "#F5F8FD", white: "#FFFFFF", ink: "#0E2F6B", secondary: "#44587A", fine: "#5A6B88", blue: "#1F5FD1",
  onBlue: "#E3EDFC", hairline: "#DCE5F4", control: "#C9D6EC", photo: "#6DB33F", verifiedText: "#1E6B35",
  verifiedTick: "#1E7E3E", selected: "#F2F7FF",
};

export function Photo({ url, initials, size, fontSize }: { url: string | null; initials: string; size: number; fontSize: number }) {
  return url ? (
    // eslint-disable-next-line @next/next/no-img-element -- the expert's photo URL
    <img src={url} alt="" width={size} height={size} referrerPolicy="no-referrer"
         style={{ width: size, height: size }} className="shrink-0 rounded-full object-cover" />
  ) : (
    <span aria-hidden="true" style={{ width: size, height: size, background: WI.photo, color: WI.ink, fontSize }}
          className="flex shrink-0 items-center justify-center rounded-full font-display font-bold tracking-[-0.02em]">
      {initials}
    </span>
  );
}

export function askLine(askMe: string | null): string {
  if (!askMe) return "Scan to ask me a question";
  return /^ask me\b/i.test(askMe) ? askMe : `Ask me ${askMe.replace(/^[A-Z]/, (c) => c.toLowerCase())}`;
}

export function WiCardSmall({ name, initials, photo, askMe, url }: {
  name: string; initials: string; photo: string | null; askMe: string | null; url: string;
}) {
  return (
    <div className="flex w-full max-w-[464px] items-start" style={{ gap: 7 }}>
      <div style={{ marginTop: -6 }}><Photo url={photo} initials={initials} size={104} fontSize={34} /></div>
      <div className="flex min-w-0 flex-1 items-center gap-3"
           style={{ minHeight: 120, background: WI.blue, borderRadius: 34, padding: 6, paddingLeft: 18 }}>
        <div className="flex min-w-0 flex-1 flex-col gap-1 py-2">
          <span className="font-display font-bold leading-[1.1] tracking-[-0.02em] [overflow-wrap:anywhere]"
                style={{ color: WI.white, fontSize: name.length > 22 ? 17 : 21 }}>{name}</span>
          <span className="leading-[1.3] [overflow-wrap:anywhere]" style={{ color: WI.onBlue, fontSize: 13.5 }}>
            {askLine(askMe)}
          </span>
        </div>
        <div className="shrink-0" style={{ background: WI.white, borderRadius: 28, padding: 12 }}>
          <WiQr value={url} size={84} label={`QR code for ${name}'s Wi page`} />
        </div>
      </div>
    </div>
  );
}
