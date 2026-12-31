// An expert's QR code, drawn by Wi's server from their page's address on each request
// (wi-expert, expert_chats/qr_code.py; owner, 2026-12-31: nothing stored). The Profile,
// the public page's Wi card and the downloads all show this one code: black on white,
// error correction H, a 4-module quiet zone, so it scans on screen and in print.

/** The code's address: the SVG for the page, the 1024 px PNG or the SVG to save. */
export function qrImage(expertId: string, kind: "svg" | "png", download = false): string {
  return `/api/public/experts/${encodeURIComponent(expertId)}/qr.${kind}${download ? "?download=1" : ""}`;
}

export function WiQr({ expertId, size, label }: { expertId: string; size: number; label: string }) {
  return (
    // eslint-disable-next-line @next/next/no-img-element -- an image Wi's server draws
    <img src={qrImage(expertId, "svg")} alt={label} width={size} height={size}
         className="block shrink-0 bg-white" />
  );
}
