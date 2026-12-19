"use client";
// A small pencil next to a section the expert can change, shown only on their own Profile
// (the public page never has it). Owner, 2026-12-19.
import Link from "next/link";
import { PencilIcon } from "@/components/ui";

export function EditButton({ href, label, tone = "light", className = "" }: {
  href: string; label: string; tone?: "light" | "onBlue"; className?: string;
}) {
  const look = tone === "onBlue"
    ? "bg-white/15 text-white hover:bg-white/25"
    : "border border-[#C9D6EC] bg-white text-[#1F5FD1] hover:bg-[#F2F7FF]";
  return (
    <Link href={href} aria-label={label} title={label}
          className={`inline-flex size-8 shrink-0 items-center justify-center rounded-full no-underline transition-colors ${look} ${className}`}>
      <PencilIcon size={15} />
    </Link>
  );
}
