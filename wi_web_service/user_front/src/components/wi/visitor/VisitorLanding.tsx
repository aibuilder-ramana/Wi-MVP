"use client";
// The visitor's home (site/ landing-v3): the page on the right, the real conversation with Wi
// in a panel once it starts, and stays there (it can't be closed; on a phone it lowers). Styles: design-system/landing.css.
import Link from "next/link";
import { useRef, useState, type FormEvent, type ReactNode } from "react";
import invited from "@/assets/landing/experts-invited.jpg";
import reverse from "@/assets/landing/wi-reverse.svg";
import { ArrowUpIcon, Wordmark } from "@/components/ui";
import { openSignUp } from "@/components/wi/WhatsAppSignUp";
import { landingExperts, type LandingExpert } from "./experts";

const years = (e: LandingExpert) => `${e.area} · ${e.years} years`;

/** The message box on the page; what is sent continues in the panel. */
function Ask({ id, onSend }: { id: string; onSend: (text: string) => void }) {
  const [text, setText] = useState("");
  const submit = (event?: FormEvent) => {
    event?.preventDefault();
    if (!text.trim()) return;
    onSend(text.trim());
    setText("");
  };
  return (
    <form onSubmit={submit} className="wi-composer wl-ask">
      <label htmlFor={id} className="sr-only">Message Wi</label>
      <textarea
        id={id}
        rows={1}
        value={text}
        maxLength={4000}
        placeholder="How can Wi help?"
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) submit(e);
        }}
      />
      <button type="submit" aria-label="Send" disabled={!text.trim()} className="wi-send">
        <ArrowUpIcon size={16} />
      </button>
    </form>
  );
}

export function VisitorLanding({ children, open, onSend, onTalk, whatsappNumber }: {
  /** The conversation with Wi: transcript and message box. */
  children: ReactNode;
  open: boolean;
  onSend: (text: string) => void;
  onTalk: (opener: string) => void;
  whatsappNumber?: string;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [viewing, setViewing] = useState<LandingExpert | null>(null);
  // Phone: the sheet opens at 75% of the screen; its handle (tap or drag) lowers it to 25%.
  const [low, setLow] = useState(false);
  const dragFrom = useRef<number | null>(null);
  return (
    <div className="wl" data-open={open}>
      <aside className="wl-panel" aria-label="Conversation" hidden={!open} data-low={low}
             onFocus={(e) => {
               if (e.target instanceof HTMLTextAreaElement) setLow(false);   // writing: room to read
             }}>
        <button type="button" className="wl-handle" aria-expanded={!low}
                aria-label={low ? "Expand conversation" : "Lower conversation"}
                onPointerDown={(e) => {
                  dragFrom.current = e.clientY;
                  e.currentTarget.setPointerCapture(e.pointerId);
                }}
                onPointerUp={(e) => {
                  if (dragFrom.current === null) return;
                  const moved = e.clientY - dragFrom.current;
                  dragFrom.current = null;
                  setLow((was) => (Math.abs(moved) < 24 ? !was : moved > 0));
                }}
                onClick={(e) => {
                  if (e.detail === 0) setLow((was) => !was);   // keyboard: no pointer events
                }} />
        <div className="wl-panelhead">
          <h2 className="m-0"><Wordmark /></h2>
        </div>
        {children}
      </aside>

      <div className="wl-page">
        <header className="wl-inner wl-header">
          <Link href="/" aria-label="Wi home" className="no-underline"><Wordmark /></Link>
          <nav aria-label="Primary">
            <a className="wl-link" href="#experts">Experts</a>
            <a className="wl-link" href="#how">How it works</a>
            <a className="wl-link" href="#for-experts">For experts</a>
          </nav>
          <button type="button" onClick={openSignUp} className="wi-btn wi-btn--secondary">Sign in</button>
        </header>

        <main>
          <section className="wl-inner wl-hero">
            <h1>Real problems.<br />Real solutions.</h1>
            <div>
              <p className="wl-lead">Talk it through with someone who has been there.</p>
              <Ask id="wl-ask-hero" onSend={onSend} />
            </div>
          </section>

          <section className="wl-inner wl-experts" id="experts" aria-label="Experts">
            <ul className="wl-grid">
              {landingExperts.map((e) => (
                <li key={e.name} className="wl-person">
                  {/* eslint-disable-next-line @next/next/no-img-element -- a static export */}
                  <img src={e.photo} alt="" loading="lazy" />
                  <span className="wl-quote">“{e.quote}”</span>
                  <span className="wl-who">
                    <b>{e.name}</b>
                    <small>{years(e)}</small>
                  </span>
                  <button type="button" className="wl-open" aria-haspopup="dialog" aria-label={`About ${e.name}`}
                          onClick={() => {
                            setViewing(e);
                            dialog.current?.showModal();
                          }} />
                </li>
              ))}
            </ul>
          </section>

          <section className="wl-section wl-petrol" id="how">
            <div className="wl-inner wl-split">
              <div>
                <h2>You don’t need to know who to ask.</h2>
                <ol className="wl-steps">
                  <li>
                    <h3>Say what’s going on.</h3>
                    <p>Write to Wi in your own words.</p>
                  </li>
                  <li>
                    <h3>Meet the person who knows it.</h3>
                    <p>When someone’s experience fits, Wi introduces you.</p>
                  </li>
                  <li>
                    <h3>Keep going with them.</h3>
                    <p>Their AI persona picks up where you were. The expert can join you personally.</p>
                  </li>
                </ol>
              </div>
              <div className="wl-surface">
                <div>
                  <span className="meta text-text-muted">Sophie’s persona · AI</span>
                  <p className="body">I understand you’re thinking about a change and want more independence. What would you keep from your work today?</p>
                </div>
                <p className="body wi-msg-own wl-own">The people. I don’t want to work alone.</p>
                <p className="caption text-center text-text-muted">Sophie joined the conversation</p>
                <div>
                  <span className="meta text-text-muted">Sophie Martin</span>
                  <p className="body">That matters more than it sounds. Who are the two you’d miss most, and why?</p>
                </div>
              </div>
            </div>
          </section>

          <section className="wl-section wl-coral" id="for-experts">
            <div className="wl-inner wl-split">
              <div>
                <h2>Your knowledge can go further.</h2>
                <p className="wl-lead">Work with your knowledge. Extend your reach. Stay in control.</p>
                <Link href="/expert" className="wi-btn wi-btn--primary">Become a Wi expert</Link>
              </div>
              {/* eslint-disable-next-line @next/next/no-img-element -- a static export */}
              <img src={invited.src} width={invited.width} height={invited.height} loading="lazy"
                   alt="A craftsman showing a younger colleague the detail of a piece" />
            </div>
          </section>
        </main>

        <footer className="wl-petrol wl-closing">
          <div className="wl-inner">
            <h2>Human knowledge. Real progress.</h2>
            <p className="wl-lead">Start with your question.</p>
            <Ask id="wl-ask-closing" onSend={onSend} />
            <div className="wl-legal">
              {/* eslint-disable-next-line @next/next/no-img-element -- a static export */}
              <img src={reverse.src} alt="Wi" width={48} height={31} />
              <a href="https://getwi.app/privacy-policy.html" target="_blank" rel="noopener noreferrer">Privacy Policy</a>
              <a href="https://getwi.app/terms.html" target="_blank" rel="noopener noreferrer">Terms</a>
              {whatsappNumber && /^[1-9]\d{7,14}$/.test(whatsappNumber) && (
                <a href={`https://wa.me/${whatsappNumber}`} target="_blank" rel="noopener noreferrer">Chat on WhatsApp</a>
              )}
            </div>
          </div>
        </footer>
      </div>

      <div className="wl-mobile-ask">
        <Ask id="wl-ask-phone" onSend={onSend} />
      </div>

      <dialog ref={dialog} className="wl-dialog" aria-labelledby="wl-profile-name">
        {viewing && (
          <div className="flex flex-col gap-4">
            <div className="flex items-center gap-4">
              {/* eslint-disable-next-line @next/next/no-img-element -- a static export */}
              <img src={viewing.photo} alt={viewing.name} />
              <div>
                <h3 id="wl-profile-name" className="h3 m-0">{viewing.name}</h3>
                <p className="caption m-0 text-text-muted">{years(viewing)}</p>
              </div>
            </div>
            <p className="wl-quote m-0">“{viewing.quote}”</p>
            <p className="body m-0">{viewing.about}</p>
            <div className="flex gap-2">
              <button type="button" className="wi-btn wi-btn--primary"
                      onClick={() => {
                        dialog.current?.close();
                        onTalk(viewing.opener);
                      }}>
                Talk to {viewing.name.split(" ")[0]}
              </button>
              <button type="button" className="wi-btn wi-btn--ghost" onClick={() => dialog.current?.close()}>Close</button>
            </div>
          </div>
        )}
      </dialog>
    </div>
  );
}
