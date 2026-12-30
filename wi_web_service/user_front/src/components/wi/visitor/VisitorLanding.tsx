import { useEffect, useState, type ReactNode } from "react";
import {
  BriefcaseIcon, CalculatorIcon, GraduationCapIcon, HeartPulseIcon, HouseIcon,
  RefreshIcon, ScaleIcon, SparkleIcon, UsersIcon,
} from "@/components/ui";
import { firstIdeas, promptSuggestions } from "@/lib/promptSuggestions";
import { selectSuggestions } from "@/lib/selectSuggestions";
import { TrustIndicators } from "./TrustIndicators";
import styles from "./visitor.module.css";

const icons: Record<string, typeof UsersIcon> = {
  education: GraduationCapIcon,
  career: BriefcaseIcon,
  finance: CalculatorIcon,
  health: HeartPulseIcon,
  family: UsersIcon,
  legal: ScaleIcon,
  lifestyle: HouseIcon,
  people: UsersIcon,
};

const historyKey = "wi.visitor.ideaIds";

function readHistory(): string[] {
  try {
    const value: unknown = JSON.parse(sessionStorage.getItem(historyKey) ?? "[]");
    return Array.isArray(value) ? value.filter((id) => typeof id === "string").slice(0, 12) : [];
  } catch {
    return [];
  }
}

function nextIdeas(recent: string[]) {
  const items = selectSuggestions(promptSuggestions, recent, firstIdeas);
  const ids = items.map((item) => item.id);
  return { items, recent: [...ids, ...recent.filter((id) => !ids.includes(id))].slice(0, 12) };
}

function PromptSuggestions({ hidden, onPick }: { hidden: boolean; onPick: (prompt: string) => void }) {
  // This component only mounts after the visitor and empty history have loaded on the client.
  const [ideas, setIdeas] = useState(() => nextIdeas(readHistory()));
  useEffect(() => {
    try {
      sessionStorage.setItem(historyKey, JSON.stringify(ideas.recent));
    } catch {
      // Storage is optional. More ideas can still use the in-memory list.
    }
  }, [ideas]);

  if (!ideas.items.length) return null;
  return (
    <div className={styles.ideas} role="group" aria-label="Try asking Wi" hidden={hidden}>
      <div className={styles.chips}>
        {ideas.items.map(({ id, label, prompt, category }) => {
          const Icon = icons[category] ?? SparkleIcon;
          return (
            <button key={id} type="button" className={styles.chip} onClick={() => onPick(prompt)}>
              <Icon size={17} strokeWidth={1.75} aria-hidden />
              {label}
            </button>
          );
        })}
      </div>
      {promptSuggestions.some((item) => item.enabled && !ideas.items.includes(item)) && (
        <button type="button" className={styles.more} onClick={() => setIdeas(nextIdeas(ideas.recent))}>
          <RefreshIcon size={16} strokeWidth={1.75} aria-hidden /> More ideas
        </button>
      )}
      <span className="sr-only" role="status">{ideas.items.map((item) => item.label).join(", ")}</span>
    </div>
  );
}

export function VisitorLanding({ children, hasDraft, onPick, whatsappNumber }: {
  children: ReactNode;
  hasDraft: boolean;
  onPick: (prompt: string) => void;
  whatsappNumber?: string;
}) {
  return (
    <div className={styles.viewport}>
      <div className={styles.landing}>
        <h1>Better decisions, together.</h1>
        <p className={styles.tagline}>
          Get the best of AI and human expertise, from people you know to trusted experts.
        </p>
        <div className={styles.promptArea}>
          {children}
          <PromptSuggestions hidden={hasDraft} onPick={onPick} />
        </div>
        <TrustIndicators whatsappNumber={whatsappNumber} />
      </div>
    </div>
  );
}
