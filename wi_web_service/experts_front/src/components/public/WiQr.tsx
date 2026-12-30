"use client";
// The Wi card's QR code: error correction M, #343238 on white with a quiet zone.
// Each horizontal run of dark squares is one rounded bar; the three corner
// markers are rounded squares with a round centre. Still a standard QR code.
import QRCode from "qrcode";
import { useMemo } from "react";

// ds-allow: the QR code is exported, outside the stylesheet
const INK = "#343238";
const QUIET = 4;            // modules of clear space on every side (the QR standard)

/** An SVG path for a square of side `w` at (x, y) with corners of radius `r`. */
function roundedSquare(x: number, y: number, w: number, r: number): string {
  const s = w - 2 * r;
  return `M${x + r} ${y}h${s}a${r} ${r} 0 0 1 ${r} ${r}v${s}a${r} ${r} 0 0 1-${r} ${r}h-${s}a${r} ${r} 0 0 1-${r}-${r}v-${s}a${r} ${r} 0 0 1 ${r}-${r}z`;
}

export function WiQr({ value, size, label }: { value: string; size: number; label: string }) {
  const { count, bars } = useMemo(() => {
    const qr = QRCode.create(value, { errorCorrectionLevel: "M" });
    const n = qr.modules.size;
    const dark = (x: number, y: number) => Boolean(qr.modules.get(y, x));
    const inFinder = (x: number, y: number) =>
      (x < 7 && y < 7) || (x >= n - 7 && y < 7) || (x < 7 && y >= n - 7);
    const runs: { x: number; y: number; w: number }[] = [];
    for (let y = 0; y < n; y++) {
      let x = 0;
      while (x < n) {
        if (dark(x, y) && !inFinder(x, y)) {
          const start = x;
          while (x < n && dark(x, y) && !inFinder(x, y)) x++;
          runs.push({ x: start, y, w: x - start });
        } else {
          x++;
        }
      }
    }
    return { count: n, bars: runs };
  }, [value]);

  const total = count + QUIET * 2;
  const finders = [[0, 0], [count - 7, 0], [0, count - 7]];
  return (
    <svg role="img" aria-label={label} width={size} height={size} viewBox={`0 0 ${total} ${total}`}
         shapeRendering="geometricPrecision" style={{ display: "block", background: "#FFFFFF" }}> {/* ds-allow: a QR code needs a white quiet zone */}
      <g transform={`translate(${QUIET} ${QUIET})`} fill={INK}>
        {bars.map((b) => (
          <rect key={`${b.x}-${b.y}`} x={b.x + 0.06} y={b.y + 0.06} width={b.w - 0.12} height={0.88} rx={0.44} />
        ))}
        {finders.map(([fx, fy]) => (
          <g key={`${fx}-${fy}`}>
            {/* Gently rounded (0.7 of a square): rounder corner markers stop common scanners finding them. */}
            <path fillRule="evenodd" d={roundedSquare(fx, fy, 7, 0.7) + roundedSquare(fx + 1, fy + 1, 5, 0.35)} />
            <circle cx={fx + 3.5} cy={fy + 3.5} r={1.5} />
          </g>
        ))}
      </g>
    </svg>
  );
}
