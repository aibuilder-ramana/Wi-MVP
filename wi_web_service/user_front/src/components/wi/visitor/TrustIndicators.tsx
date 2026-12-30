import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { CircleCheckIcon, ShieldCheckIcon } from "@/components/ui";
import { WhatsAppGlyph } from "../PhoneField";
import styles from "./visitor.module.css";

const privacyUrl = "https://getwi.app/privacy-policy.html";

export function TrustIndicators({ whatsappNumber }: { whatsappNumber?: string }) {
  const group = useRef<HTMLDivElement>(null);
  const popover = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState<string | null>(null);
  const whatsappUrl = whatsappNumber && /^[1-9]\d{7,14}$/.test(whatsappNumber)
    ? "https://wa.me/" + whatsappNumber : null;

  // The explanation can wrap to several lines on a narrow phone.
  useLayoutEffect(() => {
    const strip = group.current;
    const panel = popover.current;
    if (!strip || !panel) return;
    const place = () => {
      const spaceBelow = window.innerHeight - strip.getBoundingClientRect().bottom;
      panel.toggleAttribute("data-above", spaceBelow < panel.offsetHeight);
    };
    place();
    window.addEventListener("resize", place);
    return () => window.removeEventListener("resize", place);
  }, [open]);

  useEffect(() => {
    if (!open) return;
    function closeOutside(event: Event) {
      if (!group.current?.contains(event.target as Node)) setOpen(null);
    }
    function onKey(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      const active = group.current?.querySelector<HTMLElement>('[aria-expanded="true"]');
      if (group.current?.contains(document.activeElement)) active?.focus();
      setOpen(null);
    }
    document.addEventListener("pointerdown", closeOutside);
    document.addEventListener("focusin", closeOutside);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", closeOutside);
      document.removeEventListener("focusin", closeOutside);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const items = [
    {
      id: "privacy", label: "Your privacy, your choice", icon: <ShieldCheckIcon size={18} aria-hidden />,
      detail: <>Learn how Wi uses your information and what you can control.{" "}
        <a href={privacyUrl} target="_blank" rel="noopener noreferrer">Privacy Policy</a></>,
    },
    {
      id: "experts", label: "Verified human experts", icon: <CircleCheckIcon size={18} aria-hidden />,
      detail: <>Learn how Wi verifies the people behind the advice. Experts verify their WhatsApp number
        and connect a Google account. Check professional credentials separately.</>,
    },
    {
      id: "whatsapp", label: "Available on WhatsApp", icon: <WhatsAppGlyph />,
      detail: whatsappUrl ? "Chat with Wi on WhatsApp." : "WhatsApp chat is currently unavailable. You can chat with Wi here.",
      href: whatsappUrl,
    },
  ];

  return (
    <div className={styles.trust} role="group" aria-label="About Wi" ref={group}>
      {items.map(({ id, label, icon, detail, href }) => {
        const visible = open === id;
        const panel = "wi-info-" + id;
        const content = <>{icon}<span>{label}</span></>;
        const trigger = {
          className: styles.indicator,
          onFocus: () => setOpen(id),
          "aria-describedby": visible ? panel : undefined,
        };
        return (
          <div key={id} className={styles.item}
            onPointerEnter={(event) => { if (event.pointerType === "mouse") setOpen(id); }}
            onPointerLeave={(event) => {
              if (event.pointerType === "mouse" && !event.currentTarget.contains(document.activeElement)) setOpen(null);
            }}>
            {href ? (
              <a {...trigger} href={href} target="_blank" rel="noopener noreferrer">{content}</a>
            ) : (
              <button {...trigger} type="button" aria-expanded={visible}
                aria-controls={visible ? panel : undefined} onClick={() => setOpen(id)}>{content}</button>
            )}
            {visible && (
              <div ref={popover} id={panel} className={styles.popover}>
                <div>{detail}</div>
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
