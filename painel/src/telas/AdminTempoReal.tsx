// Superadmin > Tempo real (dono, 19/12): um campo só com todos os escritórios (componentes/CampoTempoReal.tsx). O clique no
// lead abre a conversa ao vivo num pop-up. Dados: GET /api/admin/tempo-real a cada 2 s (app/gestao/rotas_tempo_real.py).
import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { ExternalLink, FileText, X } from "lucide-react";
import { api } from "../api";
import { Campo, ETAPAS, textoDaFase, useRepetir, useTempoReal, type Lead } from "../componentes/CampoTempoReal";
import { Carregando } from "../componentes/ui";
import "./tempoReal.css";

type Parte = { tipo: string; texto: string | null; url: string | null };
/** entendido: o que a IA ouviu no áudio ou leu na foto/no documento. */
type Mensagem = Parte & { id: string; autor: "lead" | "ia" | "humano"; entendido: string | null; falhou: boolean; em: string };
type Conversa = { id: string; nome: string; escritorio: string; agente: string | null; vivo: Lead | null; a_enviar: Parte[]; mensagens: Mensagem[] };

/** Texto como no WhatsApp: *negrito*, _itálico_ e links que abrem. */
function TextoDoChat({ texto }: { texto: string }) {
  return <p>{texto.split(/(https?:\/\/[^\s<>]+|\*[^*\n]+\*|(?<![\p{L}\p{N}])_[^_\n]+_(?![\p{L}\p{N}]))/u).map((t, i) => {
    if (i % 2 === 0) return t;
    if (t.startsWith("http")) return <a key={i} href={t} target="_blank" rel="noopener noreferrer">{t}</a>;
    return t.startsWith("*") ? <strong key={i}>{t.slice(1, -1)}</strong> : <em key={i}>{t.slice(1, -1)}</em>;
  })}</p>;
}

const NOME_DO_TIPO: Record<string, string> = { audio: "Áudio", video: "Vídeo", imagem: "Foto", documento: "Documento", figurinha: "Figurinha" };

function Arquivo({ tipo, url }: { tipo: string; url: string }) {
  const [falhou, setFalhou] = useState(false);
  const abrir = (texto: string) => <a className="tr-abrir" href={url} target="_blank" rel="noopener noreferrer"><ExternalLink size={13} />{texto}</a>;
  const nome = NOME_DO_TIPO[tipo] ?? "Arquivo";
  if (falhou) return <div className="tr-arquivo"><span className="tr-doc"><FileText size={18} />Não abriu aqui</span>{abrir(`Abrir ${nome.toLowerCase()}`)}</div>;
  if (tipo === "audio") return <div className="tr-arquivo"><audio controls preload="metadata" src={url} onError={() => setFalhou(true)} />{abrir("Abrir áudio")}</div>;
  if (tipo === "video") return <div className="tr-arquivo"><video controls preload="metadata" playsInline src={url} onError={() => setFalhou(true)} />{abrir("Abrir vídeo")}</div>;
  if (tipo === "imagem" || tipo === "figurinha") return (
    <a className={`tr-foto${tipo === "figurinha" ? " figurinha" : ""}`} href={url} target="_blank" rel="noopener noreferrer" title="Abrir em tamanho real">
      <img src={url} alt={`${nome} da conversa`} referrerPolicy="no-referrer" onError={() => setFalhou(true)} /></a>);
  const ext = url.split("?")[0].split(".").pop() ?? "";
  return <div className="tr-arquivo"><span className="tr-doc"><FileText size={18} />Documento{ext.length <= 4 ? ` ${ext.toUpperCase()}` : ""}</span>{abrir("Abrir documento")}</div>;
}

/** O que a IA entendeu do arquivo. Texto longo abre fechado, para não empurrar a conversa. */
function Entendido({ tipo, texto }: { tipo: string; texto: string }) {
  const longo = texto.length > 260;
  const [aberto, setAberto] = useState(false);
  return (
    <div className="tr-entendido">
      <span>{tipo === "audio" || tipo === "video" ? "Transcrição" : "O que a IA leu"}</span>
      <p className={longo && !aberto ? "corta" : ""}>{texto}</p>
      {longo && <button type="button" onClick={() => setAberto(!aberto)}>{aberto ? "Mostrar menos" : "Ver tudo"}</button>}
    </div>
  );
}

const hora = (iso: string) => new Date(iso).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });

function Balao({ m, rodape, classe }: { m: Parte & Partial<Mensagem>; rodape: string; classe: string }) {
  return (
    <div className={`tr-msg ${classe}${m.url ? " com-arquivo" : ""}`}>
      {m.autor === "humano" && <small>Equipe</small>}
      {m.url && <Arquivo tipo={m.tipo} url={m.url} />}
      {m.texto && <TextoDoChat texto={m.texto} />}
      {m.entendido && <Entendido tipo={m.tipo} texto={m.entendido} />}
      <time>{m.falhou && <b>Não entregue · </b>}{rodape}</time>
    </div>
  );
}

function PainelConversa({ id, aoFechar }: { id: string; aoFechar: () => void }) {
  const [c, setC] = useState<Conversa | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const caixa = useRef<HTMLDivElement>(null);
  const noFim = useRef(true);
  const ler = useCallback(async () => { setC(await api<Conversa>(`/admin/tempo-real/${id}`)); }, [id]);
  useEffect(() => { setC(null); noFim.current = true; }, [id]);
  useRepetir(ler, setErro);
  useEffect(() => {
    const fechar = (e: KeyboardEvent) => { if (e.key === "Escape") aoFechar(); };
    window.addEventListener("keydown", fechar);
    return () => window.removeEventListener("keydown", fechar);
  }, [aoFechar]);
  // Foto e vídeo só ganham altura depois de carregar: desce de novo se a pessoa estava no fim da conversa.
  const descer = useCallback(() => { if (noFim.current && caixa.current) caixa.current.scrollTop = caixa.current.scrollHeight; }, []);
  useEffect(descer, [c, descer]);
  const janela = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const antes = document.activeElement as HTMLElement | null;
    janela.current?.focus();
    return () => antes?.focus?.({ preventScroll: true });
  }, []);
  const v = c?.vivo;
  // Fora da página (portal): o mapa atrás não muda de tamanho. A classe "tr" leva as cores das fases.
  return createPortal(
    <div className="tr tr-fundo" onMouseDown={(e) => { if (e.target === e.currentTarget) aoFechar(); }}>
    <div className="tr-conversa" role="dialog" aria-modal="true" aria-label="Conversa ao vivo" tabIndex={-1} ref={janela}>
      <header>
        <div><b>{c?.nome ?? "Abrindo…"}</b><span>{c ? [c.agente, c.escritorio].filter(Boolean).join(" · ") : ""}</span></div>
        <button type="button" className="tr-fechar" onClick={aoFechar} aria-label="Fechar conversa"><X size={17} /></button>
      </header>
      {c && <div className={`tr-faixa ${v ? `f-${v.fase}` : "fora"}`}>
        <i />{v ? textoDaFase(v, v.segundos) : "Fora do mapa: parado há alguns minutos"}{v?.etapa && <span>{ETAPAS[v.etapa] ? `${ETAPAS[v.etapa].emoji} ${ETAPAS[v.etapa].nome}` : v.etapa}</span>}</div>}
      <div className="tr-msgs" ref={caixa} onLoadCapture={descer} onLoadedMetadataCapture={descer} onScroll={(e) => { const d = e.currentTarget; noFim.current = d.scrollHeight - d.scrollTop - d.clientHeight < 60; }}>
        {erro && !c && <p className="tr-vazio-msg">{erro}</p>}
        {c?.mensagens.map((m) => <Balao key={m.id} m={m} rodape={hora(m.em)} classe={m.autor} />)}
        {c?.a_enviar.map((p, i) => <Balao key={`f${i}`} m={p} rodape={i === 0 ? "enviando agora" : "na sequência"} classe="ia fila" />)}
        {v?.fase === "pensando" && <div className="tr-msg ia pensando"><span className="tr-pontos"><i /><i /><i /></span></div>}
      </div>
    </div>
    </div>, document.body);
}

export function TelaAdminTempoReal() {
  const [aberto, setAberto] = useState<string | null>(null);
  const fechar = useCallback(() => setAberto(null), []);
  const { dados, erro, agora, grupos } = useTempoReal("/admin/tempo-real", { ocupado: Boolean(aberto) });
  return (
    <div className="tr tr-tela">
      <h1 className="tr-so-leitor">Tempo real</h1>
      {!dados ? <Carregando erro={erro} />
        : <Campo grupos={grupos} agora={agora} fica={dados.fica_s} caiu={Boolean(erro)} pausado={Boolean(aberto)} aoAbrir={setAberto} />}
      {aberto && <PainelConversa id={aberto} aoFechar={fechar} />}
    </div>
  );
}
