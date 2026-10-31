"use client";

import type { CSSProperties } from "react";
import {
  Plus, ArrowLeft, ArrowRight, ArrowUp, ArrowDown, Dices, FileText, Sparkles, BookOpen, RefreshCw, Zap,
  Paintbrush, Shapes, MessageCircle, Check, SquareCheck, CircleCheck, ChevronLeft, ChevronRight,
  X, CloudCheck, Code, ArrowLeftRight, ClipboardList, Trash2, Download, Pencil, PenLine,
  CircleAlert, ChevronDown, Puzzle, ClipboardCheck, FolderOpen, Bold, Italic, List, Quote,
  Underline, LayoutGrid, History, Network, Info, Tag, Map, Maximize2, ExternalLink, LoaderCircle,
  Brain, Redo2, CircleMinus, RotateCcw, Clock, GraduationCap, Search, ScanSearch, SlidersHorizontal,
  Star, Square, Target, Undo2, ChevronsUpDown, Upload, Rows3, EyeOff, TriangleAlert, Copy,
  Hourglass, SquarePen, Archive, Lightbulb, Link, Mic, Circle, Sprout, Wheat, SparklesIcon, WandSparkles,
  SquareIcon, Minimize2, ChevronUp, Maximize, Minimize, PanelLeftClose, PanelLeftOpen, Library, Brain as Neurology,
  FilePlus, PanelRightClose, PanelRightOpen, Save, SearchX, StickyNote, RefreshCcw, ToggleLeft, ToggleRight,
  Compass, Eye, RadioTower, Ellipsis, FileText as Description, FileType, Text, Youtube, Image, AudioLines,
  KeyRound, Bot, Wrench, Heading, ArrowUpRight, type LucideIcon,
} from "lucide-react";

/**
 * 圖示統一入口（筍記 2026-10-31 由 Material Symbols 換成 Lucide 細線）。
 * 舊 call site 用的是 Material 名稱，這裡做對照表，所以 `name` 仍沿用 Material 的 id。
 * 用法：<Icon name="search" size={16} /> 或沿用舊寫法 style={{ fontSize: 16 }}。
 * name 是 IconName 型別：寫錯或用到沒對照的名字，tsc 直接擋（審查 #59：以前全部靜默畫成一個圓）。
 */
const MAP = {
  add: Plus,
  arrow_back: ArrowLeft,
  arrow_forward: ArrowRight,
  arrow_upward: ArrowUp,
  arrow_downward: ArrowDown,
  article: FileText,
  auto_awesome: Sparkles,
  auto_mode: WandSparkles,
  auto_stories: BookOpen,
  casino: Dices,
  menu_book: Library,
  autorenew: RefreshCw,
  refresh: RefreshCw,
  bolt: Zap,
  brush: Paintbrush,
  category: Shapes,
  chat: MessageCircle,
  check: Check,
  check_box: SquareCheck,
  check_circle: CircleCheck,
  chevron_left: ChevronLeft,
  chevron_right: ChevronRight,
  close: X,
  cloud_done: CloudCheck,
  code: Code,
  compare_arrows: ArrowLeftRight,
  content_paste_search: ClipboardList,
  content_copy: Copy,
  delete: Trash2,
  delete_outline: Trash2,
  download: Download,
  edit: Pencil,
  edit_note: PenLine,
  edit_square: SquarePen,
  error: CircleAlert,
  expand_more: ChevronDown,
  extension: Puzzle,
  fact_check: ClipboardCheck,
  folder_open: FolderOpen,
  format_bold: Bold,
  format_italic: Italic,
  format_list_bulleted: List,
  format_quote: Quote,
  format_underlined: Underline,
  grid_view: LayoutGrid,
  history: History,
  hourglass_top: Hourglass,
  hub: Network,
  info: Info,
  inventory_2: Archive,
  label: Tag,
  lightbulb: Lightbulb,
  link: Link,
  map: Map,
  open_in_full: Maximize2,
  open_in_new: ExternalLink,
  progress_activity: LoaderCircle,
  psychology: Brain,
  record_voice_over: Mic,
  redo: Redo2,
  remove_circle_outline: CircleMinus,
  restart_alt: RotateCcw,
  schedule: Clock,
  school: GraduationCap,
  search: Search,
  search_insights: ScanSearch,
  settings: SlidersHorizontal,
  star: Star,
  stop: Square,
  target: Target,
  tune: SlidersHorizontal,
  undo: Undo2,
  unfold_more: ChevronsUpDown,
  upload_file: Upload,
  view_list: Rows3,
  visibility_off: EyeOff,
  warning: TriangleAlert,
  auto_awesome_off: SparklesIcon,
  auto_fix_high: WandSparkles,
  check_box_outline_blank: SquareIcon,
  close_fullscreen: Minimize2,
  expand_less: ChevronUp,
  fullscreen: Maximize,
  fullscreen_exit: Minimize,
  hourglass_empty: Hourglass,
  left_panel_close: PanelLeftClose,
  left_panel_open: PanelLeftOpen,
  library_books: Library,
  neurology: Neurology,
  note_add: FilePlus,
  right_panel_close: PanelRightClose,
  right_panel_open: PanelRightOpen,
  save: Save,
  search_off: SearchX,
  sticky_note_2: StickyNote,
  sync: RefreshCcw,
  toggle_off: ToggleLeft,
  toggle_on: ToggleRight,
  travel_explore: Compass,
  upload: Upload,
  visibility: Eye,
  wifi_tethering: RadioTower,
  more_horiz: Ellipsis,
  description: Description,
  // 筍記新增
  sprout: Sprout,
  harvest: Wheat,
  // 審查 #59 補：筆記來源、設定橫幅、新手教學、編輯器、叢集頁用到但以前沒對照的
  picture_as_pdf: FileType,
  subject: Text,
  smart_display: Youtube,
  image: Image,
  graphic_eq: AudioLines,
  key: KeyRound,
  smart_toy: Bot,
  build: Wrench,
  title: Heading,
  arrow_outward: ArrowUpRight,
} satisfies Record<string, LucideIcon>;

export type IconName = keyof typeof MAP;

type IconProps = {
  name: IconName;
  size?: number;
  className?: string;
  style?: CSSProperties;
  /** 舊 Material 的 .msf（填滿）。Lucide 沒有填滿版，改成粗一點的描邊。 */
  filled?: boolean;
  title?: string;
};

export function Icon({ name, size, className, style, filled, title }: IconProps) {
  // 型別已經擋掉不存在的名字；後端資料帶進來的字串才可能落到 Circle
  const Cmp: LucideIcon = MAP[name] ?? Circle;
  const { fontSize, ...rest } = style ?? {};
  const px = size ?? (typeof fontSize === "number" ? fontSize : 18);
  const spin = className?.includes("animate-spin") || name === "progress_activity";
  return (
    <Cmp
      size={px}
      strokeWidth={filled ? 2.2 : 1.7}
      absoluteStrokeWidth
      aria-hidden={title ? undefined : true}
      role={title ? "img" : undefined}
      aria-label={title}
      className={[className ?? "", spin && !className?.includes("animate-spin") ? "animate-spin" : "", "shrink-0"].filter(Boolean).join(" ")}
      style={{ verticalAlign: "middle", ...rest }}
    />
  );
}
