// design-system/README.md › Iconography
// Wi's icons are Lucide (lucide.dev): line icons on a 24×24 grid, 2px stroke,
// round caps/joins, currentColor. Screens import them from here, never from
// lucide-react directly, so every icon gets Wi's default size (20px) and the
// set stays one list (design-system/components/Icons/README.md).
// Never use emoji as icons.
import {
  Award,
  Calendar,
  Check,
  ChevronDown,
  ChevronRight,
  Clock,
  Folder,
  IdCard,
  Info,
  Landmark,
  Link,
  Lock,
  Mic,
  Pause,
  Pencil,
  Plus,
  Shield,
  ShieldCheck,
  Sparkles,
  Trash2,
  Upload,
  User,
  Users,
  Wallet,
  X,
  type LucideIcon,
  type LucideProps,
} from "lucide-react";

type IconProps = LucideProps;

/** Default size 20 (Lucide's is 24); decorative unless given an aria-label. */
function wi(Icon: LucideIcon, defaults: Partial<LucideProps> = {}) {
  const WiIcon = ({ size = 20, ...rest }: IconProps) => <Icon size={size} {...defaults} {...rest} />;
  WiIcon.displayName = `Wi${Icon.displayName ?? "Icon"}`;
  return WiIcon;
}

export const CheckIcon = wi(Check);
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
export const MicIcon = wi(Mic);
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
export const LockIcon = wi(Lock);
export const UsersIcon = wi(Users);
export const WalletIcon = wi(Wallet);
