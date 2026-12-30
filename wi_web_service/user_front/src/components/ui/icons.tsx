// design-system/README.md › Iconography
// Wi's icons are Lucide (lucide.dev): line icons on a 24×24 grid, 1.75px stroke,
// round caps/joins, currentColor. Screens import them from here, never from
// lucide-react directly, so every icon gets Wi's default size (20px) and the
// set stays one list (design-system/components/Icons/README.md).
// Never use emoji as icons.
import {
  ArrowLeft,
  ArrowUp,
  ArrowDown,
  Search,
  Copy,
  Award,
  Inbox,
  Bot,
  BotOff,
  BriefcaseBusiness,
  Calculator,
  Calendar,
  Check,
  CheckCheck,
  CircleCheck,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Clock,
  EllipsisVertical,
  ExternalLink,
  FileText,
  Globe,
  Folder,
  GraduationCap,
  HeartPulse,
  House,
  IdCard,
  Info,
  Landmark,
  Link,
  Lock,
  MapPin,
  LogIn,
  LogOut,
  Mail,
  Menu,
  MessageCircle,
  Monitor,
  Mic,
  PanelLeftClose,
  PanelLeftOpen,
  Pause,
  Pencil,
  Pin,
  PinOff,
  Plug,
  Plus,
  RefreshCw,
  Scale,
  Send,
  Settings,
  Smartphone,
  Shield,
  ShieldCheck,
  Sparkles,
  Star,
  Trash2,
  Upload,
  User,
  Users,
  Video,
  Wallet,
  X,
  type LucideIcon,
  type LucideProps,
} from "lucide-react";

type IconProps = LucideProps;

/** Default size 20 (Lucide's is 24); decorative unless given an aria-label. */
function wi(Icon: LucideIcon, defaults: Partial<LucideProps> = {}) {
  const WiIcon = ({ size = 20, ...rest }: IconProps) => <Icon size={size} strokeWidth={1.75} {...defaults} {...rest} />;
  WiIcon.displayName = `Wi${Icon.displayName ?? "Icon"}`;
  return WiIcon;
}

export const CheckIcon = wi(Check);
export const CircleCheckIcon = wi(CircleCheck);
export const RefreshIcon = wi(RefreshCw);
export const HeartPulseIcon = wi(HeartPulse);
export const HouseIcon = wi(House);
export const CloseIcon = wi(X);
export const PlusIcon = wi(Plus);
export const InfoIcon = wi(Info);
export const ShieldIcon = wi(Shield);
export const ShieldCheckIcon = wi(ShieldCheck);
export const TrashIcon = wi(Trash2);
/** Filled, like a media control. */
export const PauseIcon = wi(Pause, { fill: "currentColor" });
export const PencilIcon = wi(Pencil);
export const SparkleIcon = wi(Sparkles);
export const StarIcon = wi(Star);
export const MicIcon = wi(Mic);
export const ChevronLeftIcon = wi(ChevronLeft);
export const ChevronRightIcon = wi(ChevronRight);
export const ChevronDownIcon = wi(ChevronDown);
export const LinkIcon = wi(Link);
export const UploadIcon = wi(Upload);
export const CalendarIcon = wi(Calendar);
export const FolderIcon = wi(Folder);
export const UserIcon = wi(User);
export const BankIcon = wi(Landmark);
export const ClockIcon = wi(Clock);
export const IdCardIcon = wi(IdCard);
export const AwardIcon = wi(Award);
export const InboxIcon = wi(Inbox);
export const LockIcon = wi(Lock);
export const UsersIcon = wi(Users);
export const WalletIcon = wi(Wallet);
export const BriefcaseIcon = wi(BriefcaseBusiness);
export const CalculatorIcon = wi(Calculator);
export const GraduationCapIcon = wi(GraduationCap);
export const ScaleIcon = wi(Scale);

// Twin training sources
export const VideoIcon = wi(Video);

// Chats (docs: design-system/components/Icons/README.md)
export const CheckCheckIcon = wi(CheckCheck);
export const ArrowLeftIcon = wi(ArrowLeft);
export const MoreVerticalIcon = wi(EllipsisVertical);
export const PinIcon = wi(Pin);
export const PinOffIcon = wi(PinOff);
export const SendIcon = wi(Send);
export const BotIcon = wi(Bot);
export const BotOffIcon = wi(BotOff);
export const MessageCircleIcon = wi(MessageCircle);
export const SettingsIcon = wi(Settings);

// The Wi web app (src/app/wi): menu, channels and connectors
export const ArrowUpIcon = wi(ArrowUp);
export const ArrowDownIcon = wi(ArrowDown);
export const SearchIcon = wi(Search);
export const CopyIcon = wi(Copy);
export const HamburgerIcon = wi(Menu);
export const LogInIcon = wi(LogIn);
export const LogOutIcon = wi(LogOut);
export const MailIcon = wi(Mail);
export const MonitorIcon = wi(Monitor);
export const PlugIcon = wi(Plug);
export const SmartphoneIcon = wi(Smartphone);
export const PanelLeftCloseIcon = wi(PanelLeftClose);
export const PanelLeftOpenIcon = wi(PanelLeftOpen);
export const MapPinIcon = wi(MapPin);
export const FileTextIcon = wi(FileText);
export const ExternalLinkIcon = wi(ExternalLink);
export const GlobeIcon = wi(Globe);
