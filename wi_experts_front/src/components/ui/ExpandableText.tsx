"use client";
// design-system/components/ExpandableText/README.md
// Long text the reader already knows (their own "about"): two lines, then
// "More" / "Less" right under it, on the right. The toggle only appears when
// the text is really cut.
import { useLayoutEffect, useRef, useState } from "react";
import { ChevronDownIcon } from "./icons";
import { TextAction } from "./TextAction";
import { cn } from "./cn";

export function ExpandableText({ children, className }: { children: string; className?: string }) {
  const ref = useRef<HTMLParagraphElement>(null);
  const [open, setOpen] = useState(false);
  const [cut, setCut] = useState(false);

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const measure = () => {
      // Measured while clamped; once open it stays expandable.
      if (!el.classList.contains("line-clamp-2")) return;
      setCut(el.scrollHeight > el.clientHeight + 1);
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [children]);

  return (
    <div className="flex flex-col gap-1">
      <p ref={ref} className={cn("m-0", !open && "line-clamp-2", className)}>
        {children}
      </p>
      {(cut || open) && (
        <TextAction
          aria-expanded={open}
          onClick={() => setOpen((o) => !o)}
          className="self-end"
          iconAfter
          icon={<ChevronDownIcon size={14} className={cn("transition-transform", open && "rotate-180")} />}
        >
          {open ? "Less" : "More"}
        </TextAction>
      )}
    </div>
  );
}
