"use client";

// Development-only showcase of the chat components in all their states, for
// design review (E10). It is `page.dev.tsx`: next.config.ts only registers the
// "dev.tsx" page extension when NODE_ENV !== "production", so the route does not
// exist in the static export. Open http://localhost:3000/experts/ui
import { useState, type ReactNode } from "react";
import {
  AgendaRow,
  AnswerChoice,
  Avatar,
  BotIcon,
  Button,
  CalendarIcon,
  ChatBubble,
  ChatHeader,
  ChatHeaderSkeleton,
  ChatMarkdown,
  ChatListHeader,
  ChatListItem,
  ChangeNotice,
  ChatListSkeleton,
  ChipField,
  ComingSoon,
  Composer,
  ConnectionBanner,
  ConsentCheck,
  ConsultationRow,
  DayChips,
  GroundingNote,
  InfoCard,
  JoinCard,
  LearnedItem,
  PromptChips,
  ProposedRule,
  QuestionGrid,
  SourceRow,
  MessageCircleIcon,
  Menu,
  MessageList,
  NewMessagesButton,
  NextConsultationCard,
  PinIcon,
  PinOffIcon,
  ProfileHeader,
  ProfileSection,
  ScreenHeader,
  SelectionBar,
  SettingsIcon,
  Sheet,
  SlotOptions,
  StagePills,
  Switch,
  SystemMessage,
  TabBar,
  Ticks,
  TimeRangeField,
  ToTeachRow,
  TrashIcon,
  TypingIndicator,
  UserIcon,
  WeekStrip,
  type TickStatus,
  type Weekday,
} from "@/components/ui";

const noop = () => {};

function Frame({
  title,
  note,
  surface = "bg-surface-page",
  children,
}: {
  title: string;
  note?: string;
  surface?: string;
  children: ReactNode;
}) {
  return (
    <section className="flex flex-col gap-2">
      <h2 className="type-overline m-0 px-5 text-text-muted uppercase">{title}</h2>
      {note && <p className="caption m-0 px-5 text-text-secondary">{note}</p>}
      <div className={`flex flex-col gap-3 border-y border-border-subtle py-4 ${surface}`}>{children}</div>
    </section>
  );
}

const swatches: Array<[string, string]> = [
  ["tick-sent", "bg-tick-sent"],
  ["tick-read-ai", "bg-tick-read-ai"],
  ["tick-read-human", "bg-tick-read-human"],
  ["chat-bubble-mine", "bg-chat-bubble-mine"],
  ["chat-bubble-mine-ink", "bg-chat-bubble-mine-ink"],
  ["chat-bubble-mine-meta", "bg-chat-bubble-mine-meta"],
  ["chat-bubble-theirs", "bg-chat-bubble-theirs"],
  ["chat-surface", "bg-chat-surface"],
  ["unread-badge", "bg-unread-badge"],
  ["switch-off", "bg-switch-off"],
  ["scrim", "bg-scrim"],
];

const statuses: TickStatus[] = ["sending", "sent", "delivered", "read-ai", "read-human"];

type Chat = {
  id: string;
  name: string;
  wi?: boolean;
  last: string;
  time: string;
  ticks?: TickStatus;
  unread?: number;
  pinned?: boolean;
  twinPaused?: boolean;
  youAsked?: boolean;
  expertChat?: boolean;
};

const chats: Chat[] = [
  { id: "wi", name: "Wi", wi: true, last: "Here are three vets near you that I'd trust.", time: "4:32 PM", unread: 2, pinned: true },
  { id: "arjun", name: "Arjun Mehta", last: "Here's how I'd approach hiring your first engineers, starting with one senior person who sets the bar.", time: "4:10 PM", unread: 124, expertChat: true },
  { id: "priya", name: "Priya Nair", last: "Thanks, that helps a lot", time: "Yesterday", ticks: "read-human", twinPaused: true, expertChat: true },
  { id: "dana", name: "Dana", last: "Can you share the contract?", time: "Yesterday", ticks: "delivered", youAsked: true },
  { id: "none", name: "Wi user", last: "I have a question about my taxes", time: "3 Dec", ticks: "read-ai", pinned: true, expertChat: true },
  { id: "sam", name: "Sam Okafor", last: "Sending…", time: "3 Dec", ticks: "sending", expertChat: true },
];

function ChatListDemo() {
  const [selected, setSelected] = useState<string[]>([]);
  const [paused, setPaused] = useState<string[]>(["priya"]);
  const [pinned, setPinned] = useState<string[]>(["wi", "none"]);
  const mode = selected.length > 0;
  const toggle = (id: string) => setSelected((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]));
  const expertChats = chats.filter((c) => c.expertChat);
  const allSelected = expertChats.every((c) => selected.includes(c.id));
  const onlyExperts = selected.every((id) => chats.find((c) => c.id === id)?.expertChat);

  return (
    <div className="bg-surface-card">
      {mode ? (
        <SelectionBar
          count={selected.length}
          onClose={() => setSelected([])}
          selectAll={{
            checked: allSelected,
            onToggle: () => setSelected(allSelected ? [] : expertChats.map((c) => c.id)),
          }}
          actions={[
            ...(allSelected
              ? []
              : [
                  {
                    id: "pin",
                    label: selected.every((id) => pinned.includes(id)) ? "Unpin" : "Pin",
                    icon: selected.every((id) => pinned.includes(id)) ? <PinOffIcon /> : <PinIcon />,
                    onClick: () =>
                      setPinned((p) => (selected.every((id) => p.includes(id)) ? p.filter((x) => !selected.includes(x)) : [...new Set([...p, ...selected])])),
                  },
                ]),
            ...(onlyExperts
              ? [
                  {
                    id: "twin",
                    label: "AI twin",
                    switch: {
                      checked: !selected.some((id) => paused.includes(id)),
                      onChange: (on: boolean) =>
                        setPaused((p) => (on ? p.filter((x) => !selected.includes(x)) : [...new Set([...p, ...selected])])),
                    },
                  },
                ]
              : []),
          ]}
        />
      ) : (
        <ChatListHeader />
      )}
      <ul className="m-0 p-0">
        {chats.map((c) => (
          <ChatListItem
            key={c.id}
            name={c.name}
            wi={c.wi}
            lastMessage={c.last}
            time={c.time}
            ticks={c.ticks}
            unread={c.unread}
            pinned={pinned.includes(c.id)}
            twinPaused={c.expertChat && paused.includes(c.id)}
            youAsked={c.youAsked}
            selectionMode={mode}
            selected={selected.includes(c.id)}
            onPress={() => (mode ? toggle(c.id) : undefined)}
            onLongPress={() => toggle(c.id)}
            action={c.id === "none" ? { label: "Open", onClick: noop } : undefined}
          />
        ))}
      </ul>
      <p className="caption m-0 px-4 py-3 text-text-muted">
        Long-press (or right-click) a row to select. Select all chats leaves only the twin toggle. The “Wi user” row shows the optional action slot (“Open”).
      </p>
    </div>
  );
}

/** The JoinCard in its four states; "not yet" three times, to show the countdown steps. */
function JoinCardDemo() {
  const [base] = useState(() => Date.now());
  const inFuture = (seconds: number) => new Date(base + seconds * 1_000).toISOString();
  const past = new Date(base - 60_000).toISOString();
  return (
    <div className="flex flex-col gap-3 px-5">
      <JoinCard state="not_yet" opensAt={inFuture(3 * 86_400 + 600)} meetUrl={null} />
      <JoinCard state="not_yet" opensAt={inFuture(23 * 3_600 + 600)} meetUrl={null} />
      <JoinCard state="not_yet" opensAt={inFuture(59 * 60)} meetUrl={null} />
      <JoinCard state="open" opensAt={past} meetUrl="https://meet.google.com/abc-defg-hij" />
      <JoinCard state="closed" opensAt={past} meetUrl={null} />
      <JoinCard state="canceled" opensAt={past} meetUrl={null} />
    </div>
  );
}

function SwitchDemo() {
  const [a, setA] = useState(true);
  const [b, setB] = useState(false);
  return (
    <div className="flex flex-col gap-1 px-5">
      <Switch label="AI twin answers in all my chats" checked={a} onChange={setA} />
      <Switch label="Off by default" checked={b} onChange={setB} />
      <Switch label="Disabled, on" checked disabled onChange={noop} />
      <Switch label="Disabled, off" checked={false} disabled onChange={noop} />
    </div>
  );
}

function OnboardingFieldsDemo() {
  const [accepted, setAccepted] = useState(false);
  const [items, setItems] = useState<string[]>(["Veterinary medicine"]);
  return (
    <div className="flex flex-col gap-3 px-5">
      <ConsentCheck checked={accepted} onChange={setAccepted}>
        I agree to the <span className="text-brand-blue underline">Terms</span> and the{" "}
        <span className="text-brand-blue underline">Privacy Notice</span>.
      </ConsentCheck>
      <ChipField
        label="Your main expertise"
        values={items}
        onChange={setItems}
        placeholder="Add your main expertise"
        helper="One word is enough. You can add two, three or more."
      />
    </div>
  );
}

function ExpertHeaderDemo() {
  const [on, setOn] = useState(true);
  return (
    <ChatHeader variant="expert" name="Priya Nair" twin={{ on, onChange: setOn }} onBack={noop} typing={false} />
  );
}

function SheetDemo() {
  const [open, setOpen] = useState(false);
  const [row, setRow] = useState<number | null>(null);
  const rows = [
    [30, "$40"],
    [45, "$60"],
    [60, "₹1,500"],
  ] as const;
  return (
    <div className="px-5">
      <Button variant="secondary" onClick={() => setOpen(true)}>
        Open the Consultations sheet
      </Button>
      <Sheet open={open} onClose={() => setOpen(false)} title="Consultations with Arjun">
        <ul className="m-0 flex list-none flex-col gap-2 p-0">
          {rows.map(([minutes, fee]) => (
            <li key={minutes}>
              <ConsultationRow
                duration={`${minutes} min`}
                price={fee}
                expanded={row === minutes}
                onToggle={() => setRow(row === minutes ? null : minutes)}
                onCancel={() => setRow(null)}
                onConfirm={() => setOpen(false)}
              />
            </li>
          ))}
        </ul>
      </Sheet>
    </div>
  );
}

const demoOptions = [
  { id: "slot-1", label: "Tue 8 Dec, 10:00 AM" },
  { id: "slot-2", label: "Wed 9 Dec, 3:00 PM" },
  { id: "slot-3", label: "Thu 10 Dec, 5:00 PM" },
];

function SlotsDemo() {
  const [picked, setPicked] = useState<string | null>(null);
  return (
    <div className="flex flex-col gap-3 px-3">
      <ChatBubble
        from="them"
        variant="twin"
        sender={{ name: "Arjun Mehta" }}
        time="09:48"
        footer={<SlotOptions options={demoOptions} picked={picked} timezone="Asia/Kolkata" onPick={setPicked} />}
      >
        Pick the time that suits you best.
      </ChatBubble>
      <ChatBubble
        from="them"
        variant="twin"
        sender={{ name: "Arjun Mehta" }}
        footer={<SlotOptions options={demoOptions} pendingId="slot-2" timezone="Asia/Kolkata" onPick={noop} />}
      >
        Sending the pick…
      </ChatBubble>
      <ChatBubble
        from="them"
        variant="twin"
        sender={{ name: "Arjun Mehta" }}
        footer={
          <SlotOptions options={demoOptions} timezone="Asia/Kolkata" onPick={noop} error="We couldn't book that time. Please try again." />
        }
      >
        Pick the time that suits you best.
      </ChatBubble>
      {picked && <SystemMessage>Consultation booked (simulated; nothing is charged).</SystemMessage>}
    </div>
  );
}

const expertTabs = [
  { id: "chats", label: "Chats", icon: <MessageCircleIcon />, href: "/ui#tabbar" },
  { id: "twin", label: "Twin", icon: <BotIcon />, href: "/ui#tabbar" },
  { id: "profile", label: "Profile", icon: <UserIcon />, href: "/ui#tabbar" },
  { id: "settings", label: "Settings", icon: <SettingsIcon />, href: "/ui#tabbar" },
];

const calendarTabs = [
  { id: "chats", label: "Chats", icon: <MessageCircleIcon />, href: "/ui#tabbar" },
  { id: "twin", label: "Twin", icon: <BotIcon />, href: "/ui#tabbar" },
  { id: "calendar", label: "Calendar", icon: <CalendarIcon />, href: "/ui#tabbar" },
  { id: "profile", label: "Profile", icon: <UserIcon />, href: "/ui#tabbar" },
];

const weekDays = [
  { date: "2026-12-07", weekday: "M", day: 7 },
  { date: "2026-12-08", weekday: "T", day: 8 },
  { date: "2026-12-09", weekday: "W", day: 9 },
  { date: "2026-12-10", weekday: "T", day: 10 },
  { date: "2026-12-11", weekday: "F", day: 11 },
  { date: "2026-12-12", weekday: "S", day: 12 },
  { date: "2026-12-13", weekday: "S", day: 13 },
];

function CalendarPiecesDemo() {
  const [selectedDate, setSelectedDate] = useState("2026-12-10");
  const [days, setDays] = useState<Weekday[]>([1, 2, 3, 4, 5]);
  const [hours, setHours] = useState({ start: 9 * 60, end: 18 * 60 });
  return (
    <>
      <Frame title="NextConsultationCard" note="The next consultation; STARTING SOON within 10 minutes. While the Meet room is open, the footer action is the link. Texts arrive formatted.">
        <div className="flex flex-col gap-3 px-5">
          <NextConsultationCard when="NEXT · TODAY 4:00 PM" name="Kevin Patel" topic="Hiring your first engineers" duration="30 min" price="$90" onOpen={noop} />
          <NextConsultationCard when="STARTING SOON" name="Kevin Patel" topic="Hiring your first engineers" duration="30 min" price="$90" onOpen={noop} join={{ state: "open", meetUrl: "https://meet.google.com/abc-defg-hij" }} />
        </div>
      </Frame>

      <Frame title="JoinCard" note="The Meet room, decided by the server: disabled before it opens, the link while open, then ended or canceled.">
        <JoinCardDemo />
      </Frame>

      <Frame title="WeekStrip" note="Dots on days with consultations; today marked; selected day outlined. Arrows move the week.">
        <div className="px-5">
          <WeekStrip
            days={weekDays.map((d) => ({ ...d, today: d.date === "2026-12-10", hasConsultations: ["2026-12-10", "2026-12-11", "2026-12-12"].includes(d.date) }))}
            selected={selectedDate}
            onSelect={setSelectedDate}
            onPrev={noop}
            onNext={noop}
          />
        </div>
      </Frame>

      <Frame title="AgendaRow" note="Time · name · duration · price. New has not been opened; Canceled keeps the row.">
        <div className="flex flex-col gap-2 px-5">
          <AgendaRow time="4:00 PM" name="Kevin Patel" duration="30 min" price="$90" status="new" onOpen={noop} />
          <AgendaRow time="10:00 AM" name="Ana Ruiz" duration="45 min" price="$120" onOpen={noop} />
          <AgendaRow time="9:00 AM" name="Sam Lee" duration="30 min" price="$90" status="canceled" />
        </div>
      </Frame>

      <Frame title="StagePills" note="Indicators only: before, now (from 10 minutes before until the end) and after.">
        <div className="flex flex-col gap-3 px-5">
          <StagePills stage="before" />
          <StagePills stage="now" />
          <StagePills stage="after" />
        </div>
      </Frame>

      <Frame title="DayChips" note="Multi-select; Monday = 1 … Sunday = 7.">
        <div className="px-5">
          <DayChips value={days} onChange={setDays} />
        </div>
      </Frame>

      <Frame title="TimeRangeField" note="From / To in 30-minute steps; the range is always valid.">
        <div className="px-5">
          <TimeRangeField startMinute={hours.start} endMinute={hours.end} onChange={(start, end) => setHours({ start, end })} />
          <p className="caption mt-2 mb-0 text-text-muted">Times in America/New_York</p>
        </div>
      </Frame>

      <Frame title="ToTeachRow" note="Up to three rows on Twin; the total is the tab's badge.">
        <div className="flex flex-col gap-2 px-5">
          <ToTeachRow text="Kevin asked: “Can I bring my dog to the consult?”. Your twin couldn't answer." actionLabel="Teach" onAction={noop} />
          <ToTeachRow text="Ear care notes.pdf: 2 things Wi learned, to check." actionLabel="Review" onAction={noop} />
          <ToTeachRow text="Changed answer: “Vaccines every 6 months”." actionLabel="Check" onAction={noop} />
        </div>
      </Frame>
    </>
  );
}

export default function UiShowcase() {
  const [tab, setTab] = useState("chats");
  return (
    <div className="flex w-full max-w-screen-mobile flex-col gap-6 bg-surface-page pb-10 text-ink">
      <header className="flex flex-col gap-2 px-5 pt-6">
        <h1 className="h1 m-0">Components</h1>
        <p className="body-lg m-0 text-text-secondary">
          Development-only showcase (not in the production build). Every new component, in every state.
        </p>
      </header>

      <Frame title="New tokens">
        <div className="grid grid-cols-2 gap-2 px-5">
          {swatches.map(([name, cls]) => (
            <div key={name} className="flex items-center gap-2">
              <span className={`size-6 shrink-0 rounded-sm border border-border-subtle ${cls}`} />
              <span className="caption min-w-0 truncate">{name}</span>
            </div>
          ))}
        </div>
      </Frame>

      <Frame title="Avatar" note="Initials: two words -> 2 letters, one word -> 1, no name -> Wi user -> WU. Sizes sm, md, list (48), lg.">
        <div className="flex flex-wrap items-center gap-3 px-5">
          <Avatar name="Arjun Mehta" />
          <Avatar name="Arjun" />
          <Avatar name="Wi user" />
          <Avatar name="" />
          <Avatar name="María José del Río" />
          <Avatar name="Wi" logo />
        </div>
        <div className="flex flex-wrap items-center gap-3 px-5">
          <Avatar name="Arjun Mehta" size="sm" />
          <Avatar name="Arjun Mehta" size="md" />
          <Avatar name="Arjun Mehta" size="list" />
          <Avatar name="Arjun Mehta" size="lg" />
          <Avatar name="Wi" size="list" logo />
          <Avatar name="Wi" size="lg" logo />
        </div>
      </Frame>

      <Frame title="Ticks" note="One token set: on white (list rows), inside my bubble and on the chat surface. Each has a text alternative.">
        <div className="flex flex-col gap-2 px-5">
          {statuses.map((s) => (
            <div key={s} className="flex items-center gap-4">
              <span className="caption w-24">{s}</span>
              <Ticks status={s} />
              <span className="inline-flex rounded-sm bg-chat-bubble-mine px-3 py-1.5">
                <Ticks status={s} />
              </span>
              <span className="inline-flex rounded-sm bg-chat-surface px-3 py-1.5">
                <Ticks status={s} />
              </span>
            </div>
          ))}
        </div>
      </Frame>

      <Frame title="TypingIndicator" note="Spinner inside the twin's bubble while the reply is generated.">
        <div className="flex px-5">
          <ChatBubble from="them" variant="twin" sender={{ name: "Arjun" }} thinking />
        </div>
      </Frame>

      <Frame title="ChatBubble · user's view" note="D23: the twin is the expert (name + sparkle by the time); no AI twin tag." surface="bg-chat-surface">
        <div className="flex flex-col gap-3 px-4">
          <SystemMessage>Today</SystemMessage>
          <ChatBubble from="me" time="4:30 PM" ticks="read-ai">
            How can I hire my first engineers?
          </ChatBubble>
          <ChatBubble from="me" variant="expert-human" time="4:31 PM" ticks="read-human">
            And what should I pay them?
          </ChatBubble>
          <ChatBubble from="them" variant="expert-ai" sender={{ name: "Arjun Mehta" }} time="4:31 PM">
            I understand your concern about hiring. Here&apos;s how I&apos;d approach it: start with one strong senior hire who can set the
            bar for the rest.
          </ChatBubble>
          <ChatBubble from="them" variant="expert-ai" sender={{ name: "Arjun Mehta" }} thinking />
          <ChatBubble
            from="them"
            variant="expert-ai"
            sender={{ name: "Arjun Mehta" }}
            time="4:33 PM"
            footer={
              <Button size="compact" icon={<CalendarIcon size={18} />}>
                Book a consultation
              </Button>
            }
          >
            This depends on your case. A one-to-one would help.
          </ChatBubble>
          <SystemMessage>Arjun will reply personally.</SystemMessage>
          <ChatBubble from="them" variant="expert-human" sender={{ name: "Arjun Mehta" }} time="5:02 PM">
            Hi, Arjun here. Happy to dig into it.
          </ChatBubble>
          <ChatBubble from="me" time="5:03 PM" ticks="sending">
            Great, thank you!
          </ChatBubble>
          <ChatBubble from="them" variant="expert-ai" sender={{ name: "Arjun Mehta" }} time="5:04 PM">
            Great — let me find a time for our 30-minute consultation.
          </ChatBubble>
        </div>
      </Frame>

      <Frame title="ChatBubble · expert's view" note="The twin and the expert are on my side (right); the user is on the left." surface="bg-chat-surface">
        <div className="flex flex-col gap-3 px-4">
          <ChatBubble from="them" time="4:30 PM">
            How can I hire my first engineers?
          </ChatBubble>
          <ChatBubble from="me" variant="twin" sender={{ name: "Arjun Mehta" }} time="4:31 PM" ticks="read-human">
            Start with one strong senior hire who can set the bar.
          </ChatBubble>
          <ChatBubble from="me" variant="twin" sender={{ name: "Arjun Mehta" }} thinking />
          <SystemMessage>You paused the AI twin</SystemMessage>
          <ChatBubble from="me" time="5:02 PM" ticks="delivered">
            Hi, Arjun here.
          </ChatBubble>
        </div>
      </Frame>

      <Frame title="ChatBubble · legacy (onboarding twin preview)" surface="bg-surface-page">
        <div className="flex flex-col gap-3 px-5">
          <ChatBubble from="me">How can I hire my first engineers?</ChatBubble>
          <ChatBubble from="them" sender={{ name: "Arjun Mehta", label: "Arjun's AI twin", ai: true }}>
            Arjun would start with one strong senior hire.
          </ChatBubble>
        </div>
      </Frame>

      <Frame title="ChatHeader">
        <ChatHeader
          variant="user"
          name="Arjun Mehta"
          headline="Engineering leadership coach for early-stage founders"
          onBack={noop}
          menuItems={[
            { id: "profile", label: "Expert profile", icon: <UserIcon />, onSelect: noop },
            { id: "consultations", label: "Consultations", icon: <CalendarIcon />, onSelect: noop },
          ]}
        />
        <ChatHeader
          variant="user"
          name="Arjun Mehta"
          headline="Engineering coach"
          typing
          onBack={noop}
          menuItems={[{ id: "profile", label: "Expert profile", onSelect: noop }]}
        />
        <ExpertHeaderDemo />
        <ChatHeader variant="expert" name="Wi user" twin={{ on: false, onChange: noop }} typing onBack={noop} />
        <ChatHeader variant="expert" name="Priya Nair" twin={{ on: false, disabled: true, onChange: noop }} onBack={noop} />
        <ChatHeader
          variant="expert"
          name="Priya Nair"
          twin={{ on: true, onChange: noop }}
          compact
          onBack={noop}
          menuItems={[
            { id: "teach", label: "Teach your twin from this chat", icon: <BotIcon />, onSelect: noop },
            { id: "pin", label: "Pin", icon: <PinIcon />, onSelect: noop },
          ]}
        />
        <ChatHeader variant="wi" name="Wi" onBack={noop} />
      </Frame>

      <Frame title="ChatListItem · SelectionBar" note="Long-press a row. Pin and the AI twin switch; Select all chats.">
        <ChatListDemo />
      </Frame>

      <Frame title="ChatListSkeleton" note="The list while it loads.">
        <ChatListSkeleton rows={3} />
      </Frame>

      <Frame title="Switch">
        <SwitchDemo />
      </Frame>

      <Frame title="Menu" note="No items, no menu button (an empty Menu renders nothing). Destructive action last, in red after a separator.">
        <div className="flex min-h-72 flex-col items-end gap-2 px-5">
          <Menu
            label="Chat options"
            items={[
              { id: "profile", label: "Expert profile", icon: <UserIcon />, onSelect: noop },
              { id: "consultations", label: "Consultations", icon: <CalendarIcon />, onSelect: noop },
            ]}
          />
          <Menu
            label="Twin options"
            items={[
              { id: "knows", label: "What it knows", icon: <BotIcon />, onSelect: noop },
              { id: "rules", label: "Your rules", icon: <SettingsIcon />, onSelect: noop },
              { id: "delete", label: "Delete everything", icon: <TrashIcon />, tone: "danger", onSelect: noop },
            ]}
          />
          <Menu label="Chat list options" items={[]} />
        </div>
      </Frame>

      <Frame title="Sheet">
        <SheetDemo />
      </Frame>

      <Frame title="SlotOptions" note="Inside the twin's bubble: open, the pick on its way (locked, marked), and a failed pick. Tap a time in the first one.">
        <SlotsDemo />
      </Frame>

      <Frame title="ProfileHeader · ScreenHeader with back">
        <ScreenHeader label="Expert profile" logo={false} onBack={noop} backLabel="Back to chat" />
        <div className="flex flex-col gap-5 px-5">
          <ProfileHeader name="Pedro Gómez" headline="Pet care and training" facts={["Mumbai", "8 years of experience"]} verified />
          <ProfileSection title="Expertise">
            <div className="flex min-h-touch items-center justify-between gap-3 rounded-xl border border-border-subtle bg-surface-card px-4 py-2">
              <span className="label text-ink">Dog training</span>
            </div>
          </ProfileSection>
          <ProfileSection title="Consultations">
            <ConsultationRow duration="30 min" price="₹1,500" />
          </ProfileSection>
        </div>
      </Frame>

      <Frame title="TabBar" note="Expert with the calendar flag (4 tabs, badge on Twin), expert today (Settings), user (2). Active tab is marked and has aria-current." surface="bg-chat-surface">
        <div id="tabbar" className="flex flex-col gap-4">
          <TabBar items={calendarTabs.map((t) => ({ ...t, badge: t.id === "twin" ? 3 : undefined, badgeLabel: t.id === "twin" ? "3 to teach" : undefined }))} activeId={tab} />
          <TabBar items={expertTabs.map((t) => ({ ...t }))} activeId="settings" />
          <TabBar
            items={[calendarTabs[0], calendarTabs[3]].map((t) => ({ ...t }))}
            activeId="chats"
          />
          <div className="flex flex-wrap gap-2 px-5">
            {calendarTabs.map((t) => (
              <Button key={t.id} variant="secondary" size="compact" className="w-auto" onClick={() => setTab(t.id)}>
                {t.label}
              </Button>
            ))}
          </div>
        </div>
      </Frame>

      <Frame title="Composer" note="Normal, with a status strip (the expert's side: why the twin switch is disabled), and disabled.">
        <Composer onSend={noop} />
        <Composer onSend={noop} notice="Your AI twin is paused in all chats." />
        <Composer onSend={noop} disabled />
      </Frame>

      <Frame
        title="The Wi row"
        note="The user's conversation with Wi (D35, D39): the same one as on WhatsApp. The user writes in the Composer; Wi's buttons are compact secondary Buttons in the bubble's footer, gone once one is tapped; Wi's bubble thinks while the answer is on its way."
        surface="bg-chat-surface"
      >
        <div className="flex flex-col gap-2 px-3">
          <ChatBubble from="me" time="09:40">
            My dog limps after long walks. Who can help?
          </ChatBubble>
          <ChatBubble
            from="them"
            variant="wi"
            time="09:41"
            footer={
              <div className="flex flex-wrap gap-2">
                <Button variant="secondary" size="compact" onClick={noop}>
                  Yes, track it
                </Button>
                <Button variant="secondary" size="compact" onClick={noop}>
                  No
                </Button>
              </div>
            }
          >
            <ChatMarkdown text={"I can connect you with **Pedro**, a dog walker who knows joint care. Want Wi to track this with you?"} />
          </ChatBubble>
          <ChatBubble from="them" variant="wi" thinking />
        </div>
        <Composer onSend={noop} placeholder="Message Wi" disabled />
      </Frame>

      <Frame title="ChatMarkdown" note="The twin's text: bold, lists, links (external: new tab; /c/ and /experts/: in the app). HTML and javascript: links stay inert.">
        <div className="px-3">
          <ChatBubble from="them" variant="twin" sender={{ name: "Pedro Gómez" }} time="09:48">
            <ChatMarkdown
              onInternalLink={noop}
              text={"I understand your concern about **summer walks**. A few tips:\n\n- Walk early in the *morning* or late evening.\n- Bring water and `check the pavement`.\n\nRead more at [ASPCA](https://www.aspca.org) or open [my chat](/experts/chat?c=1). <script>alert(1)</script> [bad](javascript:alert(1))"}
            />
          </ChatBubble>
        </div>
      </Frame>

      <Frame title="MessageList · NewMessagesButton · ChatHeaderSkeleton" note="The chat surface with a failed message of mine, a disabled Book button and the floating pill.">
        <ChatHeaderSkeleton onBack={noop} />
        <div className="flex h-72 flex-col">
          <MessageList floating={<NewMessagesButton onClick={noop} />} label="Example chat">
            <ChatBubble from="me" time="09:47" ticks="sending" error="Not sent. Tap to retry" onClick={noop}>
              Can you walk on Sundays?
            </ChatBubble>
            <ChatBubble
              from="them"
              variant="twin"
              sender={{ name: "Pedro Gómez" }}
              time="09:48"
              footer={
                <Button variant="secondary" size="compact" disabled>
                  Book a consultation
                </Button>
              }
            >
              If you&apos;d like to go deeper, Pedro can take it from here in a one-to-one consultation.
            </ChatBubble>
          </MessageList>
        </div>
      </Frame>

      <Frame title="ChangeNotice" note="A changed answer the expert should check; the card shows the question.">
        <div className="px-4">
          <ChangeNotice
            title="Your twin now answers something differently"
            action="Check it"
            onAction={noop}
          >
            Is it urgent if my dog keeps shaking his head?
          </ChangeNotice>
        </div>
      </Frame>

      <Frame title="QuestionGrid" note="The 2×2 training questions; the second one is selected.">
        <div className="px-4">
          <QuestionGrid
            questions={[
              { id: "q1", text: "What should a beginner know about a puppy's first vaccination?" },
              { id: "q2", text: "Where do you disagree with what people read online about dog food?" },
              { id: "q3", text: "What do you tell clients that nobody else tells them?" },
              { id: "q4", text: "A question you'd love a client to ask" },
            ]}
            selectedId="q2"
            onPick={noop}
          />
        </div>
      </Frame>

      <Frame title="AnswerChoice" note="Default, correct (with “This one sounds like me”), incorrect and the chosen one.">
        <div className="flex flex-col gap-3 px-4">
          <AnswerChoice text="Keep the ear dry and see a vet today if there is pain, discharge or a head tilt." grounding="sources" onCorrect={noop} onIncorrect={noop} />
          <AnswerChoice text="Ask how long it has been going on and what the dog eats before giving any advice." grounding="teaching" state="correct" onCorrect={noop} onIncorrect={noop} onBest={noop} />
          <AnswerChoice text="Put a few drops of olive oil in the ear and wait a week." grounding="general" state="incorrect" onCorrect={noop} onIncorrect={noop} />
          <AnswerChoice text="Keep the ear dry and see a vet today if there is pain, discharge or a head tilt." grounding="sources" state="best" onCorrect={noop} onIncorrect={noop} onBest={noop} />
        </div>
      </Frame>

      <Frame title="GroundingNote" note="The three origins, as a line.">
        <div className="flex flex-col gap-2 px-4">
          <GroundingNote grounding="sources" />
          <GroundingNote grounding="teaching" />
          <GroundingNote grounding="general" />
        </div>
      </Frame>

      <Frame title="ProposedRule" note="The general rule after a correction.">
        <div className="px-4">
          <ProposedRule
            rule="Always ask how long the symptom has lasted and what the pet eats before giving advice."
            onYes={noop}
            onEdit={noop}
            onOnlyThis={noop}
          />
        </div>
      </Frame>

      <Frame title="PromptChips" note="Challenge triggers; tapping one fills the composer.">
        <div className="px-4">
          <PromptChips
            prompts={[
              "What does a beginner always get wrong?",
              "Where do you disagree with what people read online?",
              "What do you tell clients that nobody else tells them?",
              "A question you'd love a client to ask",
            ]}
            onPick={noop}
          />
        </div>
      </Frame>

      <Frame title="SourceRow" note="Active, to review, reading and failed; own and reference.">
        <div className="flex flex-col gap-3 px-4">
          <SourceRow href="/ui" title="My site" kind="link" role="own" status="active" detail="12 points" />
          <SourceRow href="/ui" title="Ear care notes.pdf" kind="file" role="reference" status="review" />
          <SourceRow title="A talk on puppy nutrition" kind="video" role="own" status="reading" />
          <SourceRow title="A page that blocks robots" kind="link" role="own" status="failed" />
        </div>
      </Frame>

      <Frame title="LearnedItem" note="Pending, kept and dropped; tapping toggles kept.">
        <div className="flex flex-col gap-1 px-4">
          <LearnedItem text="Ear irritation can have several causes; the vet examines the ear to tell which." state="pending" onToggle={noop} />
          <LearnedItem text="Keep the ear dry and do not use cotton buds." state="kept" onToggle={noop} />
          <LearnedItem text="Give olive oil drops and wait a week." state="dropped" onToggle={noop} />
        </div>
      </Frame>

      <Frame title="ConnectionBanner" note="Under the header while the live connection is down.">
        <ConnectionBanner />
      </Frame>

      <Frame title="SystemMessage · InfoCard · TypingIndicator">
        <div className="flex flex-col gap-3 px-5">
          <div className="flex flex-col items-center gap-2">
            <SystemMessage>Consultation booked: Tue 12 Dec, 4:00 PM (simulated; nothing is charged).</SystemMessage>
            <SystemMessage>Arjun is replying personally</SystemMessage>
          </div>
          <InfoCard icon={<BotIcon size={18} />} title="Your AI twin">
            Soon you&apos;ll train and set up your AI twin here: what it knows, how it talks, and what it should never answer.
          </InfoCard>
          <InfoCard>Your profile will live here.</InfoCard>
          <span className="inline-flex w-fit items-center gap-2 rounded-sm border border-border-subtle bg-surface-card px-3.5 py-2.5">
            <TypingIndicator />
          </span>
        </div>
      </Frame>

      <CalendarPiecesDemo />

      <Frame title="ConsentCheck · ChipField" note="The v2 onboarding's terms row and the main expertise field.">
        <OnboardingFieldsDemo />
      </Frame>

      <Frame title="ComingSoon" note="A tab the expert cannot use yet (D42): no calls behind it, the tab bar stays.">
        <div className="flex flex-col gap-3 px-5">
          <ComingSoon icon={<BotIcon size={26} />} title="Twin" />
        </div>
      </Frame>
    </div>
  );
}
