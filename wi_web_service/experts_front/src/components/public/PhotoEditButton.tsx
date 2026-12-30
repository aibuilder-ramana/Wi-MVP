"use client";
// The pencil on the expert's photo, only on their own Profile (owner, 2026-12-19).
// The browser crops the picked image to a square and shrinks it to 512 px JPEG,
// so the upload is small whatever the camera made.
import { useRef, useState } from "react";
import { PencilIcon } from "@/components/ui";
import { uploadPhoto } from "@/lib/api/expert";

const SIDE = 512;

export async function squareJpeg(file: File): Promise<Blob> {
  const bitmap = await createImageBitmap(file);
  const side = Math.min(bitmap.width, bitmap.height);
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = SIDE;
  const context = canvas.getContext("2d");
  if (!context) throw new Error("no canvas");
  context.drawImage(bitmap, (bitmap.width - side) / 2, (bitmap.height - side) / 2, side, side, 0, 0, SIDE, SIDE);
  bitmap.close();
  return new Promise((resolve, reject) =>
    canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error("no image"))), "image/jpeg", 0.88));
}

export function PhotoEditButton({ className = "", empty = false }: { className?: string; empty?: boolean }) {
  const input = useRef<HTMLInputElement>(null);
  const [state, setState] = useState<"idle" | "busy" | "failed">("idle");

  async function picked(file: File | undefined) {
    if (!file) return;
    setState("busy");
    try {
      await uploadPhoto(await squareJpeg(file));
      window.location.reload();
    } catch {
      setState("failed");
    }
  }

  const pick = () => input.current?.click();
  const fileInput = (
    <input ref={input} type="file" accept="image/jpeg,image/png,image/webp" hidden
           onChange={(event) => { void picked(event.target.files?.[0]); event.target.value = ""; }} />
  );

  if (empty) {
    // No photo yet: the whole circle invites one, over the initials.
    return (
      <>
        <button type="button" onClick={pick} disabled={state === "busy"} aria-label="Add your photo"
                className="absolute inset-0 flex flex-col items-center justify-end gap-1 rounded-full pb-7 text-sm font-semibold text-brand-blue transition-colors hover:bg-black/5 disabled:opacity-60">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-border-control bg-white px-3 py-1.5 shadow-sm">
            {state === "busy"
              ? <span className="size-3.5 animate-spin rounded-full border-2 border-brand-blue border-t-transparent" />
              : <PencilIcon size={13} />}
            Add photo
          </span>
          {state === "failed" && <span role="alert" className="text-xs font-normal text-red-600">Couldn’t upload. Try a JPEG or PNG.</span>}
        </button>
        {fileInput}
      </>
    );
  }

  return (
    <div className={`flex flex-col items-center ${className}`}>
      <button type="button" onClick={pick} disabled={state === "busy"}
              aria-label="Change your photo" title="Change your photo"
              className="inline-flex size-9 items-center justify-center rounded-full border border-border-control bg-surface-card text-brand-blue shadow-sm transition-colors hover:bg-tint-selected disabled:opacity-60">
        {state === "busy"
          ? <span className="size-4 animate-spin rounded-full border-2 border-brand-blue border-t-transparent" />
          : <PencilIcon size={15} />}
      </button>
      {state === "failed" && <span role="alert" className="mt-1 whitespace-nowrap text-xs text-red-600">Couldn’t upload. Try a JPEG or PNG.</span>}
      {fileInput}
    </div>
  );
}
