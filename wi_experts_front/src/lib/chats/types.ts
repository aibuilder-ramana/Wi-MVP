// The chats API's JSON, exactly as it comes (snake_case). Source of truth:
// wi_web_service/expert_chats/schemas.py.

export type ChatRole = "user" | "expert";
export type Tick = "sent" | "delivered" | "read_ai" | "read_human";

export interface Avatar {
  url: string | null;
  initials: string;
}

export interface LastMessage {
  preview: string;
  /** "wi" and a null `at` only on the fixed preview of the Wi agent row. */
  sender: "user" | "twin" | "expert" | "system" | "wi";
  at: string | null;
  /** Only on my own messages. */
  ticks: Tick | null;
}

/** Only on chats where I am the expert. */
export interface TwinBrief {
  /** This chat's own switch. */
  enabled: boolean;
  /** The expert's global pause (the Twin screen switch). */
  global_enabled: boolean;
  /** Both on and the twin still has messages left. */
  effective: boolean;
}

export type NeedsYouReason = "starting_soon" | "twin_cannot_answer" | "unread_twin_paused" | "booking_unconfirmed";

export interface ChatSummary {
  /** A UUID, or "wi" for the agent's chat. */
  id: string;
  kind: "expert" | "wi";
  role: ChatRole;
  title: string;
  subtitle: string | null;
  avatar: Avatar;
  last_message: LastMessage | null;
  unread: number;
  pinned_at: string | null;
  twin: TwinBrief | null;
  you_asked: boolean;
  /** The expert's Home (X11): only on the expert's rows and with the flag on. */
  needs_you?: boolean;
  needs_you_reason?: NeedsYouReason | null;
  /** The consultation behind "Starting soon" / "New booking to check". */
  consultation_id?: string | null;
}

/** One consultation booked for today, in the expert's zone (X11/X12). */
export interface TodayConsultation {
  chat_id: string;
  title: string;
  avatar: Avatar;
  starts_at: string;
  duration_minutes: number | null;
}

export interface Message {
  id: string;
  seq: number;
  sender: "user" | "twin" | "expert" | "system";
  kind: "text" | "system" | "slots";
  body: string;
  meta: Record<string, unknown>;
  status: "done" | "pending" | "failed";
  created_at: string;
  ticks: Tick | null;
  mine: boolean;
  /** The id the sender's client gave it: only on my own messages (the optimistic one is matched by it), else null. */
  client_id: string | null;
}

export interface ExpertParty {
  first_name: string;
  name: string;
  headline: string | null;
  avatar: Avatar;
}

export interface UserParty {
  first_name: string | null;
  name: string | null;
  avatar: Avatar;
}

export interface TwinDetail {
  id: string;
  enabled: boolean;
  chat_enabled: boolean;
  turns: number;
  effective: boolean;
}

export interface ChatDetail {
  chat: ChatSummary;
  expert: ExpertParty;
  user: UserParty;
  twin: TwinDetail;
  messages: Message[];
  has_more: boolean;
}

/** One expertise Wi backs (no credential needed, or a verified one). No badge per expertise. */
export interface ProfileExpertise {
  id: string;
  name: string;
}

/** One consultation the expert offers; `price` comes formatted ("₹1,500", "$40"). */
export interface Offering {
  duration_minutes: number;
  price: string;
  price_minor: number;
  currency: string;
}

/** GET /api/chats/{id}/expert: the expert's public profile (nothing private). */
export interface ExpertProfile {
  first_name: string;
  name: string;
  headline: string | null;
  city: string | null;
  years_experience: number | null;
  about: string | null;
  avatar: Avatar;
  /** The real person was verified by Wi: one "Verified by Wi" badge for the whole profile. */
  verified: boolean;
  expertises: ProfileExpertise[];
  offerings: Offering[];
}

/** POST /api/chats/{id}/consultation: Wi's `pending` bubble (the text and the slots follow by the stream). */
export interface ConsultationOut {
  message: Message;
}

/** POST /api/chats/{id}/slots/{message_id}: the slots message with `meta.picked` set, and the "booked" line. */
export interface PickOut {
  slots: Message;
  booked: Message;
}

export interface MessagesPage {
  messages: Message[];
  has_more: boolean;
}

/** POST /api/chats/{id}/arrive: `started` when this call began the twin's first reply; `message` is its `pending` bubble. */
export interface ArriveOut {
  started: boolean;
  message: Message | null;
}

export interface ChatsList {
  chats: ChatSummary[];
  /** Only for the expert and with the Home flag on. */
  today?: TodayConsultation[];
}

export interface MeUser {
  id: string;
  first_name: string | null;
  name: string | null;
  avatar: Avatar;
}

/** `id` is null until the first chat with this expert exists. */
export interface MeTwin {
  id: string | null;
  enabled: boolean;
  /** The Twin tab's badge (things to teach); 0 when training/calendar are off. */
  to_teach: number;
}

/** GET /api/chats/me: what the app shell needs (who I am, am I an expert, my global twin switch). */
export interface ChatsMe {
  user: MeUser;
  is_expert: boolean;
  twin: MeTwin | null;
}

export interface TwinGlobalOut {
  twin: MeTwin;
  chats: ChatSummary[];
}

/** POST /api/chats/{id}/twin: the chat's row and the system line, if the behaviour changed. */
export interface TwinChatOut {
  chat: ChatSummary;
  message: Message | null;
}

// ------------------------------------------------ events of GET /api/chats/events
// Source of truth: wi_web_service/expert_chats/schemas.py (MessageEvent, TicksEvent, TypingEvent, ChatEvent).

/** `message`: a message was saved or finished (a twin `pending` that became `done`), as my GET would show it. */
export interface MessageEvent {
  chat_id: string;
  message: Message;
}

/** `ticks`: the delivered / read marks of a chat (ISO or null). The front derives the ticks itself (ticks.ts). */
export interface TickMarks {
  user_delivered_at: string | null;
  user_read_at: string | null;
  expert_delivered_at: string | null;
  expert_read_at: string | null;
  twin_read_at: string | null;
}

export interface TicksEvent extends TickMarks {
  chat_id: string;
}

export type TypingWho = "user" | "expert" | "twin" | "wi";

/** `typing`: the other side is (or stopped) writing. Only to the other side; not repeated more than once per 3 s. */
export interface TypingEvent {
  chat_id: string;
  who: TypingWho;
  on: boolean;
}

/** `chat`: a row of my list changed (last message, unread, pin, twin). */
export interface ChatEvent {
  chat: ChatSummary;
}

/** `consultation_changed`: a consultation was booked, seen or canceled. */
export interface ConsultationChangedEvent {
  consultation_id: string;
  chat_id: string | null;
  status: "booked" | "canceled";
}
