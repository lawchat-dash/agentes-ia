import {
  Activity, ArrowLeftRight, BadgeCheck, Bell, BellOff, BookX, Bot, BotOff, CirclePause, ClipboardList, Contact, EarOff, FileCheck, FileMinus, FileSearch, FileSignature,
  FileText, FileX, Filter, Hand, Handshake, HeartPulse, IdCard, Image, MapPinOff, MessageCircle, MessageCircleOff, MessageSquareWarning, MessagesSquare, PenOff, PhoneCall,
  Printer, Scale, ShieldAlert, Shuffle, UserPlus, UserX, type LucideIcon,
} from "lucide-react";
import type { TelaWebhooks } from "./tipos";

/** O mesmo desenho e a mesma cor que o evento tem em Ferramentas › Avisos (o nome do ícone vem do catálogo do servidor). */
const ICONES: Record<string, LucideIcon> = {
  "user-plus": UserPlus, "badge-check": BadgeCheck, handshake: Handshake, "clipboard-list": ClipboardList, "file-signature": FileSignature, "file-check": FileCheck,
  "user-x": UserX, scale: Scale, "book-x": BookX, contact: Contact, shuffle: Shuffle, image: Image, "map-pin-off": MapPinOff, printer: Printer, "bot-off": BotOff,
  hand: Hand, "file-search": FileSearch, "phone-call": PhoneCall, "message-warning": MessageSquareWarning, "ear-off": EarOff, "pen-off": PenOff, "file-x": FileX,
  "shield-alert": ShieldAlert, "messages-square": MessagesSquare, "arrow-left-right": ArrowLeftRight, "message-circle-off": MessageCircleOff, "bell-off": BellOff,
  "file-minus": FileMinus, "circle-pause": CirclePause,
};
const DO_GRUPO: Record<string, LucideIcon> = { funil: Filter, lead: MessageCircle, contrato: FileText, sistema: Bot };
const DO_BLOCO: Record<string, LucideIcon> = { caso: HeartPulse, departamento: ArrowLeftRight, atendimento: MessagesSquare, contrato: FileSignature, dados_contrato: IdCard, mensagem: MessageCircle };

export function IconeEvento({ dados, evento, pequeno = false }: { dados: TelaWebhooks; evento: string; pequeno?: boolean }) {
  const grupo = dados.grupos.find((g) => g.eventos.some((e) => e.chave === evento));
  const Icone = ICONES[grupo?.eventos.find((e) => e.chave === evento)?.icone ?? ""] ?? Bell;
  return <span className={`wh-ic g-${grupo?.chave ?? "outro"}${pequeno ? " p" : ""}`} aria-hidden><Icone /></span>;
}
export function IconeGrupo({ grupo }: { grupo: string }) {
  const Icone = DO_GRUPO[grupo] ?? Bell;
  return <span className={`wh-ic g-${grupo}`} aria-hidden><Icone /></span>;
}
export function IconeBloco({ bloco }: { bloco: string }) {
  const Icone = DO_BLOCO[bloco] ?? Activity;
  return <span className="wh-ic" aria-hidden><Icone /></span>;
}
