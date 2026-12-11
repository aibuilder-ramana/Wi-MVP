"use client";
// Circle Intelligence: who in the user's network knows what - ask who to talk
// to about something, browse the circles and people, and see (and correct)
// what Wi thinks each person knows. The same data and ranking the WhatsApp
// "people you might ask" uses (wi_web_service/api/circle.py).
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { CloseIcon, Spinner, UsersIcon, cn } from "@/components/ui";
import { Card, SectionLabel, WiPage, buttonPrimary, buttonSecondary } from "@/components/wi/parts";
import { ApiError } from "@/lib/api/client";
import {
  askCircle,
  disputeTopic,
  getCircleOverview,
  getCirclePeople,
  getCirclePerson,
  type CircleAsk,
  type CircleOverview,
  type CirclePerson,
  type CirclePersonDetail,
} from "@/lib/api/circle";

function Initial({ letter, color }: { letter: string; color?: string }) {
  return (
    <span
      className="flex size-9 shrink-0 items-center justify-center rounded-pill bg-tint-blue text-sm font-bold text-text-chip"
      style={color ? { boxShadow: `inset 0 0 0 2px ${color}` } : undefined}
    >
      {letter}
    </span>
  );
}

export default function Circle() {
  const [overview, setOverview] = useState<CircleOverview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [answer, setAnswer] = useState<CircleAsk | null>(null);
  const [circle, setCircle] = useState<string | undefined>(undefined);
  const [search, setSearch] = useState("");
  const [people, setPeople] = useState<CirclePerson[]>([]);
  const [total, setTotal] = useState(0);
  const [loadingPeople, setLoadingPeople] = useState(false);
  const [personId, setPersonId] = useState<string | null>(null);

  useEffect(() => {
    getCircleOverview().then(setOverview, (e) => setError(e instanceof ApiError ? e.message : "Couldn't load your circle."));
  }, []);

  const loadPeople = useCallback(async (offset: number, filters: { circle?: string; q?: string }) => {
    setLoadingPeople(true);
    try {
      const page = await getCirclePeople({ ...filters, offset });
      setPeople((prev) => (offset ? [...prev, ...page.people] : page.people));
      setTotal(page.total);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't load people.");
    } finally {
      setLoadingPeople(false);
    }
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => void loadPeople(0, { circle, q: search.trim() || undefined }), search ? 300 : 0);
    return () => window.clearTimeout(timer);
  }, [circle, search, loadPeople]);

  const ask = async (event: FormEvent) => {
    event.preventDefault();
    if (!question.trim()) return;
    setAsking(true);
    setError(null);
    try {
      setAnswer(await askCircle(question.trim()));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't search your circle.");
    } finally {
      setAsking(false);
    }
  };

  const colorOf = (key: string) => overview?.circles.find((c) => c.key === key)?.color;

  return (
    <WiPage title="Circle Intelligence" intro="Who in your network knows what. Wi works it out from your conversations, and you can correct it.">
      {error && <p className="caption m-0 rounded-md bg-warning-tint px-4 py-3 text-warning-ink" role="alert">{error}</p>}

      <Card>
        <form onSubmit={ask} className="flex flex-col gap-3">
          <label htmlFor="circle-ask" className="text-base font-semibold">
            Who should I ask about…
          </label>
          <div className="flex flex-wrap gap-2">
            <input
              id="circle-ask"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="e.g. buying a used car, visa for Canada, a good dentist"
              maxLength={300}
              className="h-11 min-w-[220px] flex-1 rounded-md border border-border-control px-3 text-base text-ink outline-none focus:border-brand-blue"
            />
            <button type="submit" className={buttonPrimary} disabled={!question.trim() || asking}>
              {asking ? "Looking…" : "Ask"}
            </button>
          </div>
        </form>
        {answer && !answer.matched && (
          <p className="caption m-0 text-text-secondary">Nobody in your circle matches that yet. Try other words.</p>
        )}
        {answer?.matched && (
          <div className="flex flex-col gap-2">
            <p className="caption m-0 text-text-secondary">Best people to ask about {answer.topics.join(", ")}:</p>
            {answer.results.map((row) => (
              <button
                key={row.id}
                type="button"
                onClick={() => setPersonId(row.id)}
                className="flex items-center gap-3 rounded-md border border-border-subtle bg-surface-card px-3 py-2.5 text-left hover:border-brand-blue"
              >
                <Initial letter={row.initial} color={colorOf(row.circle)} />
                <span className="flex min-w-0 flex-1 flex-col">
                  <span className="text-[15px] font-semibold text-ink">{row.name}</span>
                  <span className="caption truncate text-text-secondary">
                    {row.circle_label} · {row.line}
                  </span>
                </span>
              </button>
            ))}
          </div>
        )}
      </Card>

      {!overview && !error && <Spinner size={24} className="text-brand-blue" />}

      {overview && overview.total_people === 0 && (
        <Card>
          <div className="flex items-center gap-3">
            <UsersIcon className="text-brand-blue" />
            <p className="body m-0 text-text-secondary">
              Your circle is empty for now. As Wi reads your conversations, the people you know and what they know show up here.
            </p>
          </div>
        </Card>
      )}

      {overview && overview.total_people > 0 && (
        <>
          <section className="flex flex-col gap-3">
            <SectionLabel>
              YOUR CIRCLES · {overview.total_people} PEOPLE{overview.on_wi_count ? ` · ${overview.on_wi_count} ON WI` : ""}
            </SectionLabel>
            <div className="grid grid-cols-2 gap-3 md:grid-cols-3">
              {overview.circles
                .filter((c) => c.count > 0)
                .map((c) => {
                  const active = circle === c.key;
                  return (
                    <button
                      key={c.key}
                      type="button"
                      aria-pressed={active}
                      onClick={() => setCircle(active ? undefined : c.key)}
                      className={cn(
                        "flex flex-col gap-1.5 rounded-xl border bg-surface-card p-4 text-left",
                        active ? "border-brand-blue bg-tint-selected" : "border-border-subtle hover:border-border-selected",
                      )}
                    >
                      <span className="flex items-center gap-2">
                        <span className="size-2.5 rounded-pill" style={{ background: c.color }} aria-hidden="true" />
                        <span className="text-[15px] font-semibold text-ink">{c.label}</span>
                        <span className="caption ml-auto text-text-muted">{c.count}</span>
                      </span>
                      <span className="caption text-text-secondary">{c.top_topics.length ? c.top_topics.join(", ") : "No strong topics yet"}</span>
                    </button>
                  );
                })}
            </div>
          </section>

          <section className="flex flex-col gap-3">
            <div className="flex flex-wrap items-center gap-3">
              <SectionLabel>{circle ? `${overview.circles.find((c) => c.key === circle)?.label.toUpperCase()} · ${total}` : `EVERYONE · ${total}`}</SectionLabel>
              <label htmlFor="circle-search" className="sr-only">
                Search people
              </label>
              <input
                id="circle-search"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search by name or topic"
                maxLength={100}
                className="ml-auto h-10 w-full max-w-[280px] rounded-md border border-border-control px-3 text-base text-ink outline-none focus:border-brand-blue"
              />
            </div>
            <div className="flex flex-col overflow-hidden rounded-xl border border-border-subtle bg-surface-card">
              {people.map((p) => (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => setPersonId(p.id)}
                  className="flex items-center gap-3 border-b border-border-subtle px-4 py-3 text-left last:border-b-0 hover:bg-surface-page"
                >
                  <Initial letter={p.initial} color={colorOf(p.circle)} />
                  <span className="flex min-w-0 flex-1 flex-col">
                    <span className="flex items-center gap-2 text-[15px] font-semibold text-ink">
                      {p.name}
                      {p.on_wi && <span className="tag rounded-pill bg-ai-tint px-2 py-0.5 text-ai-ink">On Wi</span>}
                    </span>
                    <span className="caption truncate text-text-secondary">
                      {[p.role, p.tie_label, p.last_contact && `last talked ${p.last_contact}`].filter(Boolean).join(" · ")}
                    </span>
                  </span>
                  <span className="hidden max-w-[40%] flex-wrap justify-end gap-1 sm:flex">
                    {p.top_topics.map((t) => (
                      <span key={t.topic_id} className="tag rounded-pill bg-tint-blue px-2 py-1 text-text-chip">
                        {t.label}
                      </span>
                    ))}
                  </span>
                </button>
              ))}
              {!loadingPeople && people.length === 0 && <p className="caption m-0 px-4 py-4 text-text-muted">Nobody matches.</p>}
            </div>
            {loadingPeople && <Spinner size={20} className="text-brand-blue" />}
            {!loadingPeople && people.length < total && (
              <button
                type="button"
                className={`${buttonSecondary} self-start`}
                onClick={() => void loadPeople(people.length, { circle, q: search.trim() || undefined })}
              >
                Show more
              </button>
            )}
          </section>
        </>
      )}

      {personId && <PersonPanel id={personId} onClose={() => setPersonId(null)} onOpen={setPersonId} />}
    </WiPage>
  );
}

function PersonPanel({ id, onClose, onOpen }: { id: string; onClose: () => void; onOpen: (id: string) => void }) {
  const [person, setPerson] = useState<CirclePersonDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    getCirclePerson(id).then(
      (p) => live && setPerson(p),
      () => live && setError("Couldn't load this person."),
    );
    return () => {
      live = false;
    };
  }, [id]);

  const flip = async (topicId: string, disputed: boolean) => {
    setBusy(topicId);
    try {
      setPerson(await disputeTopic(id, topicId, disputed));
    } catch {
      setError("Couldn't save that. Please try again.");
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex justify-end" role="dialog" aria-modal="true" aria-label={person?.name ?? "Person"}>
      <button type="button" aria-label="Close" className="flex-1 bg-scrim" onClick={onClose} />
      <div className="flex h-full w-full max-w-[460px] flex-col gap-4 overflow-y-auto bg-surface-card p-5 shadow-card">
        <div className="flex items-start gap-3">
          {person && <Initial letter={person.initial} />}
          <div className="flex min-w-0 flex-1 flex-col">
            <span className="h3 m-0">{person?.name ?? ""}</span>
            {person && (
              <span className="caption text-text-secondary">
                {person.circle_label} · {person.role} · {person.tie_label}
                {person.last_contact ? ` · last talked ${person.last_contact}` : ""}
              </span>
            )}
          </div>
          <button type="button" aria-label="Close" onClick={onClose} className="flex size-11 items-center justify-center text-ink">
            <CloseIcon />
          </button>
        </div>
        {error && <p className="caption m-0 text-danger-text">{error}</p>}
        {!person && !error && <Spinner size={22} className="text-brand-blue" />}
        {person && (
          <>
            <p className="caption m-0 text-text-muted">{person.circle_source}</p>
            <SectionLabel>WHAT THEY KNOW</SectionLabel>
            {person.topics.length === 0 && <p className="caption m-0 text-text-muted">Nothing yet.</p>}
            {person.topics.map((t) => (
              <div key={t.topic_id} className={cn("flex flex-col gap-1.5 rounded-xl border p-3.5", t.disputed ? "border-border-subtle opacity-70" : "border-border-subtle")}>
                <div className="flex items-center gap-2">
                  <span className="text-[15px] font-semibold">{t.topic}</span>
                  <span className="tag rounded-pill bg-tint-blue px-2 py-0.5 text-text-chip">{t.kind}</span>
                  {t.score !== null && <span className="caption ml-auto text-text-muted">{t.score}</span>}
                </div>
                {t.claim && <p className="caption m-0 text-text-secondary">{t.claim}</p>}
                {t.disputed && <p className="caption m-0 text-text-muted">You said this isn&apos;t right - Wi won&apos;t suggest them for it.</p>}
                <button
                  type="button"
                  disabled={busy === t.topic_id}
                  onClick={() => void flip(t.topic_id, !t.disputed)}
                  className="caption self-start font-semibold text-brand-blue disabled:opacity-60"
                >
                  {t.disputed ? "Actually, it's right" : "This isn't right"}
                </button>
              </div>
            ))}
            {person.knows.length > 0 && (
              <>
                <SectionLabel>KNOWS</SectionLabel>
                <div className="flex flex-wrap gap-2">
                  {person.knows.map((k) => (
                    <button
                      key={k.id}
                      type="button"
                      onClick={() => onOpen(k.id)}
                      className="min-h-touch rounded-pill border border-border-control px-3 text-sm text-ink hover:border-brand-blue"
                    >
                      {k.name}
                    </button>
                  ))}
                </div>
              </>
            )}
          </>
        )}
      </div>
    </div>
  );
}
