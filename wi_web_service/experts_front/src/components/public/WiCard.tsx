// The line under an expert's share QR code.
export function askLine(askMe: string | null): string {
  if (!askMe) return "Scan to ask me a question";
  return /^ask me\b/i.test(askMe) ? askMe : `Ask me ${askMe.replace(/^[A-Z]/, (c) => c.toLowerCase())}`;
}
