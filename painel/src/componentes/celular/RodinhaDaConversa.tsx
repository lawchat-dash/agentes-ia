import { useEffect, useRef, useState, type CSSProperties, type PointerEvent } from "react";
import { createPortal } from "react-dom";
import { useLocation } from "react-router-dom";
import { Bot, CalendarClock, ExternalLink, FileDown, LayoutGrid, Loader2, MessagesSquare, ScrollText, Search, SlidersHorizontal, X, type LucideIcon } from "lucide-react";
import { api } from "../../api";
import { useTelaCheia } from "@/lib/telaCheia";
import { PainelDoLead, useLeadIA, type LeadIA } from "../ControleIA";
import { Folha } from "./Folha";

/*
 * Botão flutuante do Atendimento no celular (dono, 29/12). No computador a plataforma mostra os botões da conversa (desativar
 * IA, resumo, agendar...); no celular ela esconde. O círculo abre uma rodinha com os mesmos apps, já com os dados da conversa.
 *  - conversa aberta por uma lista do painel: o painel sabe quem é;
 *  - aberta pela lista da própria plataforma: ele não tem como saber (é outro site dentro do quadro), então mostra as
 *    últimas conversas para a pessoa só tocar no nome (a busca fica de apoio e não abre o teclado sozinha). Pergunta a cada
 *    toque no círculo, com a última escolhida em primeiro: a pessoa pode ter aberto outra conversa nesse meio tempo, e a
 *    rodinha ficava presa na anterior (02/01).
 * O nome fica sempre no meio da rodinha, para ninguém mexer na conversa errada.
 */
interface Atalhos { id_lead: string; nome: string; sessao: string | null; contato: string | null; apps: { codigo: string; url: string }[] }
type Conversa = LeadIA & { falou_em?: string | null };
interface Quem { id: string; nome: string }

const APPS: Record<string, { rotulo: string; titulo: string; Icone: LucideIcon; cor: string }> = {
  ia: { rotulo: "IA", titulo: "Ligar ou desativar a IA", Icone: Bot, cor: "#0a8f35" },
  resumo: { rotulo: "Resumo", titulo: "Resumo da conversa", Icone: ScrollText, cor: "#7c3aed" },
  agendar: { rotulo: "Agendar", titulo: "Mensagem agendada", Icone: CalendarClock, cor: "#d97706" },
  analista: { rotulo: "Analista", titulo: "Law IA Analista", Icone: MessagesSquare, cor: "#2563eb" },
  exportar: { rotulo: "PDF", titulo: "Conversa em PDF", Icone: FileDown, cor: "#dc2626" },
  comandos: { rotulo: "Comandos", titulo: "Comandos da equipe LawChat", Icone: SlidersHorizontal, cor: "#0c1811" },
};
const CHAVE = "agentesia_rodinha_lugar";
const TAMANHO = 54;

function lerLugar(): { lado: "e" | "d"; y: number } {
  try {
    const l = JSON.parse(localStorage.getItem(CHAVE) || "null");
    if (l && (l.lado === "e" || l.lado === "d") && l.y >= 0 && l.y <= 1) return l;
  } catch { /* lugar padrão */ }
  return { lado: "d", y: 0.62 };
}

export function RodinhaDaConversa({ escritorio }: { escritorio: string }) {
  const { pathname } = useLocation();
  const cheia = useTelaCheia();
  const [escolhido, setEscolhido] = useState<Quem | null>(null);
  const [ultima, setUltima] = useState<Conversa | null>(null);
  const { navegou, continuaNela } = useNavegouNaPlataforma(cheia);
  const [aberta, setAberta] = useState(false);
  const [perguntando, setPerguntando] = useState(false);
  const [app, setApp] = useState<string | null>(null);
  const [atalhos, setAtalhos] = useState<Atalhos | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  // Mudou a conversa aberta (ou saiu dela): esquece quem tinha sido escolhido.
  useEffect(() => { setEscolhido(null); setAberta(false); setApp(null); }, [cheia, escritorio, pathname]);
  useEffect(() => { setUltima(null); }, [escritorio]);

  const quem = escolhido ?? (cheia?.id ? { id: cheia.id, nome: cheia.nome ?? "Lead" } : null);
  const idQuem = quem?.id;
  useEffect(() => {
    setAtalhos(null); setErro(null);
    if (!aberta || !idQuem) return;
    let vale = true;
    api<Atalhos>(`/controle-ia/atalhos?id_lead=${encodeURIComponent(idQuem)}`)
      .then((a) => { if (vale) setAtalhos(a); }).catch((e) => { if (vale) setErro((e as Error).message); });
    return () => { vale = false; };
  }, [aberta, idQuem]);
  useEffect(() => {
    if (!aberta) return;
    const tecla = (e: KeyboardEvent) => { if (e.key === "Escape") setAberta(false); };
    window.addEventListener("keydown", tecla);
    return () => window.removeEventListener("keydown", tecla);
  }, [aberta]);

  if (!/^\/atendimento\/?$/.test(pathname)) return null;
  const itens = atalhos ? ["ia", ...atalhos.apps.map((a) => a.codigo).filter((c) => APPS[c])] : [];
  const link = atalhos?.apps.find((a) => a.codigo === app)?.url;
  const raio = 112;
  return (
    <>
      <Circulo aoTocar={() => {
        if (cheia?.id && !navegou()) { setEscolhido(null); setAberta(true); } else setPerguntando(true);
      }} />
      <Folha aberta={perguntando} aoFechar={() => setPerguntando(false)} titulo="Escolha a conversa" cheia classe="rod-folha">
        <EscolherConversa primeiro={ultima} aoEscolher={(l) => { setUltima(l); if (l.id_lead === cheia?.id) continuaNela(); setEscolhido({ id: l.id_lead, nome: l.nome }); setPerguntando(false); setAberta(true); }} />
      </Folha>
      {aberta && quem && createPortal(
        <div className="rod-veu" role="dialog" aria-modal="true" aria-label={`Ações da conversa de ${quem.nome}`} onClick={() => setAberta(false)}>
          <div className="rod" onClick={(e) => e.stopPropagation()}>
            <div className="rod-meio">
              <small>Conversa de</small><b>{quem.nome}</b>
              {!atalhos && !erro && <Loader2 className="cia-gira" size={18} aria-label="Carregando" />}
              {erro && <em role="alert">{erro}</em>}
              {atalhos && !atalhos.sessao && <em>Sem atendimento aberto: só a IA</em>}
              <button type="button" onClick={() => { setAberta(false); setPerguntando(true); }}>Trocar</button>
            </div>
            {itens.map((codigo, i) => {
              const { rotulo, Icone, cor } = APPS[codigo];
              const giro = (i / itens.length) * 2 * Math.PI - Math.PI / 2;
              return (
                <button key={codigo} type="button" className="rod-item" onClick={() => { setAberta(false); setApp(codigo); }}
                  style={{ "--x": `${Math.round(Math.cos(giro) * raio)}px`, "--y": `${Math.round(Math.sin(giro) * raio)}px`, "--c": cor, animationDelay: `${i * 28}ms` } as CSSProperties}>
                  <i aria-hidden><Icone /></i><span>{rotulo}</span>
                </button>
              );
            })}
          </div>
          <button type="button" className="rod-fechar" onClick={() => setAberta(false)} aria-label="Fechar"><X aria-hidden /></button>
        </div>, document.body)}
      <AbreApp app={app} quem={quem} atalhos={atalhos} link={link} aoFechar={() => setApp(null)} />
    </>
  );
}

/**
 * A conversa foi aberta por uma lista do painel, mas a pessoa pode voltar e abrir outra dentro da própria plataforma. Ela não
 * avisa; só que cada tela nova dela entra no histórico do navegador. Cresceu depois de assentar: a rodinha pergunta de quem é.
 */
const ASSENTA_MS = 15_000;
function useNavegouNaPlataforma(cheia: unknown) {
  const base = useRef(window.history.length);
  useEffect(() => {
    base.current = window.history.length;
    const fim = Date.now() + ASSENTA_MS;
    const t = window.setInterval(() => { base.current = window.history.length; if (Date.now() > fim) window.clearInterval(t); }, 500);
    return () => window.clearInterval(t);
  }, [cheia]);
  return { navegou: () => window.history.length !== base.current, continuaNela: () => { base.current = window.history.length; } };
}

const haQuanto = (iso?: string | null) => {
  if (!iso) return "";
  const min = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60_000));
  return min < 1 ? "agora" : min < 60 ? `${min} min` : min < 1440 ? `${Math.floor(min / 60)} h` : `${Math.floor(min / 1440)} d`;
};

/** As últimas conversas, prontas para tocar. Digitou: procura em todas (com ou sem acento, telefone com ou sem o 9). */
export function EscolherConversa({ aoEscolher, primeiro }: { aoEscolher: (l: LeadIA) => void; primeiro?: LeadIA | null }) {
  const [q, setQ] = useState("");
  const [recentes, setRecentes] = useState<Conversa[] | null>(null);
  const [achados, setAchados] = useState<{ termo: string; lista: Conversa[] } | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [vez, setVez] = useState(0);
  const termo = q.trim();
  const procurando = termo.length >= 2;
  useEffect(() => {
    let vale = true;
    const t = window.setTimeout(() => {
      setErro(null);
      api<Conversa[]>(procurando ? `/controle-ia/buscar?q=${encodeURIComponent(termo)}` : "/controle-ia/recentes")
        .then((lista) => { if (!vale) return; if (procurando) setAchados({ termo, lista }); else setRecentes(lista); })
        .catch((e) => { if (vale) setErro((e as Error).message || "Não deu para carregar as conversas."); });
    }, procurando ? 300 : 0);
    return () => { vale = false; window.clearTimeout(t); };
  }, [termo, procurando, vez]);
  const ultimas = recentes && primeiro ? [recentes.find((l) => l.id_lead === primeiro.id_lead) ?? primeiro as Conversa, ...recentes.filter((l) => l.id_lead !== primeiro.id_lead)] : recentes;
  const lista = procurando ? (achados?.termo === termo ? achados.lista : null) : ultimas;
  return (
    <div className="rod-escolha">
      <label className="rod-busca">
        <Search size={18} aria-hidden />
        <input type="search" enterKeyHint="search" autoComplete="off" autoCorrect="off" value={q} onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} placeholder="Nome ou telefone" aria-label="Buscar conversa" />
      </label>
      <h3>{procurando ? "Resultado da busca" : "Últimas conversas"}</h3>
      {erro ? <div className="rod-vazio" role="alert"><p>{erro}</p><button type="button" className="btn" onClick={() => setVez((v) => v + 1)}>Tentar de novo</button></div>
        : !lista ? <div className="rod-vazio"><Loader2 className="cia-gira" size={22} aria-label="Carregando" /></div>
        : !lista.length ? <div className="rod-vazio"><p>{procurando ? "Ninguém com esse nome ou telefone. Conversas de um número sem IA não aparecem aqui." : "Nenhuma conversa com a IA ainda."}</p></div>
        : <ul>
          {lista.map((l) => (
            <li key={l.id_lead}>
              <button type="button" onClick={() => aoEscolher(l)}>
                <i aria-hidden>{(l.nome || "?").trim().charAt(0).toUpperCase()}</i>
                <span><b>{l.nome}</b><small>{l.telefone ?? "Sem telefone"} · {l.encerrado ? "encerrada" : l.ia_ligada ? "IA ligada" : "IA desativada"}</small></span>
                <time>{!procurando && l.id_lead === primeiro?.id_lead ? "última usada" : haQuanto(l.falou_em)}</time>
              </button>
            </li>
          ))}
        </ul>}
    </div>
  );
}

function AbreApp({ app, quem, atalhos, link, aoFechar }: { app: string | null; quem: Quem | null; atalhos: Atalhos | null; link?: string; aoFechar: () => void }) {
  // Os dados ficam guardados enquanto a folha está aberta: a rodinha já fechou e limpou os dela.
  const guardado = useRef<{ atalhos: Atalhos; link?: string } | null>(null);
  if (app && atalhos) guardado.current = { atalhos, link };
  if (!app) guardado.current = null;
  const g = guardado.current;
  const def = app ? APPS[app] : null;
  return (
    <Folha aberta={!!def} aoFechar={aoFechar} titulo={def?.titulo ?? ""} cheia classe={`rod-folha${app && app !== "ia" ? " rod-app" : ""}`}
      acao={g?.link ? <a className="cel-folha-x" href={g.link} target="_blank" rel="noopener noreferrer" aria-label="Abrir fora do painel"><ExternalLink aria-hidden /></a> : undefined}>
      {app === "ia" && g && <IADaConversa atalhos={g.atalhos} />}
      {app && app !== "ia" && g?.link && <Quadro key={g.link} titulo={`${def?.titulo} · ${quem?.nome ?? ""}`} url={g.link} />}
    </Folha>
  );
}

function IADaConversa({ atalhos }: { atalhos: Atalhos }) {
  const [alvo] = useState(() => ({ idLead: atalhos.id_lead, sessao: atalhos.sessao ?? undefined, contato: atalhos.contato ?? undefined }));
  const ctl = useLeadIA(alvo, true);
  return <PainelDoLead ctl={ctl} alvo={alvo} aoBuscar={false} />;
}

function Quadro({ titulo, url }: { titulo: string; url: string }) {
  const [pronto, setPronto] = useState(false);
  return (
    <div className="rod-quadro">
      {!pronto && <span className="rod-espera"><Loader2 className="cia-gira" size={22} aria-label="Abrindo" /></span>}
      <iframe title={titulo} src={url} onLoad={() => setPronto(true)} allow="clipboard-read; clipboard-write; microphone" />
    </div>
  );
}

/** O círculo: toca para abrir, arrasta para tirar da frente. Gruda na beirada mais perto e lembra o lugar neste aparelho. */
function Circulo({ aoTocar }: { aoTocar: () => void }) {
  const [lugar, setLugar] = useState(lerLugar);
  const [solto, setSolto] = useState<{ x: number; y: number } | null>(null);
  const inicio = useRef<{ x: number; y: number; andou: boolean } | null>(null);
  const arrastou = useRef(false);
  const desceu = (e: PointerEvent<HTMLButtonElement>) => {
    inicio.current = { x: e.clientX, y: e.clientY, andou: false };
    arrastou.current = false;
    e.currentTarget.setPointerCapture(e.pointerId);
  };
  const moveu = (e: PointerEvent) => {
    const i = inicio.current;
    if (!i || (!i.andou && Math.hypot(e.clientX - i.x, e.clientY - i.y) < 8)) return;
    i.andou = true;
    setSolto({ x: e.clientX, y: e.clientY });
  };
  const parou = (e: PointerEvent) => {
    if (inicio.current?.andou) {
      arrastou.current = true;
      const novo = { lado: e.clientX < window.innerWidth / 2 ? "e" as const : "d" as const, y: Math.min(0.86, Math.max(0.16, e.clientY / window.innerHeight)) };
      setLugar(novo);
      try { localStorage.setItem(CHAVE, JSON.stringify(novo)); } catch { /* só nesta vez */ }
    }
    inicio.current = null; setSolto(null);
  };
  const estilo: CSSProperties = solto ? { left: solto.x - TAMANHO / 2, top: solto.y - TAMANHO / 2 }
    : { top: `calc(${lugar.y * 100}% - ${TAMANHO / 2}px)`, ...(lugar.lado === "e" ? { left: "max(10px, var(--cel-esq))" } : { right: "max(10px, var(--cel-dir))" }) };
  return (
    <button type="button" className={`rod-circulo${solto ? " solto" : ""}`} style={estilo} aria-label="Ações da conversa" aria-haspopup="dialog"
      onPointerDown={desceu} onPointerMove={moveu} onPointerUp={parou} onPointerCancel={parou}
      onClick={() => { if (arrastou.current) { arrastou.current = false; return; } aoTocar(); }}>
      <LayoutGrid aria-hidden />
    </button>
  );
}
