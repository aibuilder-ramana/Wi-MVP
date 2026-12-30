import { useEffect, useLayoutEffect, useRef } from "react";
import { flushSync } from "react-dom";

function fitText(input: HTMLTextAreaElement) {
  if (CSS.supports("field-sizing", "content")) return;
  input.style.height = "auto";
  input.style.height = input.scrollHeight + "px";
}

export function useVisitorPrompt(visible: boolean, draft: string, setDraft: (text: string) => void) {
  const visitorInput = useRef<HTMLTextAreaElement>(null);

  useLayoutEffect(() => {
    if (visitorInput.current) fitText(visitorInput.current);
  }, [visible, draft]);

  useEffect(() => {
    const input = visitorInput.current;
    if (!visible || !input) return;
    const viewport = window.visualViewport;
    function resize() {
      if (!input) return;
      fitText(input);
      // Mobile browsers may shrink only the visual viewport for the keyboard.
      if (viewport && document.activeElement === input && input.getBoundingClientRect().bottom > viewport.height + viewport.offsetTop) {
        input.scrollIntoView({ block: "center" });
      }
    }
    const target = viewport ?? window;
    target.addEventListener("resize", resize);
    return () => target.removeEventListener("resize", resize);
  }, [visible]);

  function pickIdea(prompt: string) {
    const input = visitorInput.current;
    if (!input || draft.trim() || input.value.trim()) return;
    // Focus within the tap so mobile keyboards open, after React has set the value.
    flushSync(() => setDraft(prompt));
    input.focus();
    input.setSelectionRange(prompt.length, prompt.length);
  }

  return { visitorInput, pickIdea };
}
