// Equipe × IA (pedido do dono, 10/12): o que a equipe faz com os leads que a IA começou a atender. Só métrica (não
// muda a IA). Dados de GET /api/relatorios/equipe-ia (cliente) ou /api/admin/equipe-ia (Placar da IA).
// Card movido para etapa de contrato (contrato, assinatura, assinado) conta como contrato IA + equipe direto (regra do
// dono, 11/12). Os que só têm sinal (link da ZapSign, pedido de documentos) ficam "a conferir": abre a conversa numa
// janela no formato do WhatsApp (lead à esquerda; IA e equipe à direita; avisos do sistema no meio), já no link do
// contrato, e marca "Assinou", "Não assinou" ou "Não dá para saber" (POST /api/equipe-ia/conferir).
import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { Ban, Building2, Check, ChevronDown, HelpCircle, MessagesSquare, Package, Search, Users, X } from "lucide-react";
import { toast } from "sonner";
import { api } from "../../api";
import { useCarregar } from "../../componentes/ui";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { IconeProduto, type ProdutoVisual } from "../../componentes/IconeProduto";
import { useConversaAoVivo, useRolagemDaConversa, type MensagemDaConversa } from "./conversaAoVivo";
import "./inicioNovo.css";

export interface LeadConferir {
  id: string; nome: string | null; equipe_em: string; etapa_na_entrada: string; sinais: string[];
  conferido: boolean | null; sem_direito?: boolean; pelo_card?: boolean; escritorio?: string | null; produto?: string | null;
  /** por que contou sozinho, sem conferência: card movido pela equipe, a conversa mostrou a assinatura, ou o sistema */
  contou_por?: "card" | "conversa" | "sistema" | null;
}

/** Texto do selo e do rodapé da conversa para o que contou sozinho. */
const CONTOU_POR: Record<string, [string, string]> = {
  card: ["Contrato (card movido pela equipe)", "a equipe moveu o card para a etapa de contrato"],
  conversa: ["Assinou (visto na conversa)", "a conversa mostra o contrato assinado"],
  sistema: ["Assinado no sistema", "o contrato consta como assinado no sistema"],
};
const contouPor = (l: LeadConferir) => CONTOU_POR[l.contou_por ?? "card"] ?? CONTOU_POR.card;
interface EquipeIA {
  dias: number;
  leads_ia: number;
  equipe_entrou: number;
  equipe_entrou_pct: number | null;
  equipe_por_etapa: { etapa: string; leads: number }[];
  conversao_por_etapa: { etapa: string; leads: number; contratos: number; pct: number | null }[];
  card_movido_pela_equipe: number;
  link_contrato_equipe: number;
  pediu_documentos: number;
  contratos_com_ajuda_da_ia: number;
  contratos_ia_mais_equipe: number;
  a_conferir: number;
  contratos_so_ia: number;
  contratos_assinados?: number;
  contratos_fora_do_horario?: number;
  contratos_fora_do_horario_pct?: number | null;
  interrupcao?: {
    interrompeu: BlocoInterrupcao; ajudou: BlocoInterrupcao; interrompeu_por_etapa: { etapa: string; leads: number }[];
  };
  opcoes_escritorios?: { id: string; nome: string }[];
  opcoes_produtos?: string[];
  leads_para_conferir: LeadConferir[];
  calculado_em?: string;
}
interface BlocoInterrupcao { leads: number; pct: number | null; minutos_mediana: number | null; ate_5_min: number; contratos: number; conversao: number | null }
export type Mensagem = MensagemDaConversa;

const pct = (v: number | null | undefined) => (v == null ? "—" : `${v.toLocaleString("pt-BR", { maximumFractionDigits: 1 })}%`);
const n = (v: number) => v.toLocaleString("pt-BR");
const data = (iso: string) => new Date(iso).toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit" });
const hora = (iso: string | null) => (iso ? new Date(iso).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "");

const URL_RE = /(https?:\/\/[^\s\]]+)/g;
const MIDIA_ENVIADA = /\[mídia enviada:\s*(https?:\/\/[^\s\]]+)\]/i;
const CONTEUDO_MIDIA = /^\s*\[conteúdo da mídia:\s*([\s\S]*?)\]\s*$/i;
const PLACEHOLDER = /^\s*\[(audio|áudio|video|vídeo|imagem|image|documento|sticker|figurinha)\]\s*$/i;

function tipoPelaUrl(url: string): string {
  const u = url.toLowerCase().split("?")[0];
  if (/\.(mp3|ogg|oga|opus|m4a|wav|aac)$/.test(u) || u.includes("/audio/")) return "audio";
  if (/\.(mp4|mov|webm|3gp)$/.test(u) || u.includes("/video/")) return "video";
  if (/\.(jpe?g|png|webp|gif)$/.test(u) || u.includes("/image")) return "imagem";
  return "documento";
}

function Midia({ url, tipo }: { url: string; tipo: string }) {
  if (tipo === "audio") return <audio controls preload="metadata" src={url} className="lc-eq-audio" />;
  if (tipo === "video") return <video controls preload="none" src={url} className="lc-equipe-chat__video" />;
  if (tipo === "imagem") return <a href={url} target="_blank" rel="noreferrer"><img src={url} alt="Imagem da conversa" className="lc-equipe-chat__img" /></a>;
  return <a href={url} target="_blank" rel="noreferrer">📎 Abrir arquivo</a>;
}

/** Texto com os links clicáveis (o do contrato em destaque). */
function Texto({ texto }: { texto: string }) {
  const partes = texto.split(URL_RE);
  return (
    <div className="lc-equipe-chat__texto">
      {partes.map((p, i) => (i % 2 === 1
        ? <a key={i} href={p} target="_blank" rel="noreferrer" className={/zapsign/i.test(p) ? "is-contrato" : ""}>{/zapsign/i.test(p) ? "🔗 Link do contrato (ZapSign)" : p}</a>
        : <Fragment key={i}>{p}</Fragment>))}
    </div>
  );
}

/** "[O atendente enviou um áudio. O que ele disse: …]" → a fala; "[O atendente enviou um áudio ao lead.]" → "" (só o aviso). */
const AUDIO_TRANSCRITO = /^\[\s*(?:o|a)\s+(?:atendente|lead|cliente|equipe)[^\]]*?enviou (?:um )?áudio[^\]]*?(?:o que (?:ele|ela) disse:\s*([\s\S]*?))?\.?\s*\]$/i;

function Transcricao({ texto }: { texto: string }) {
  const [aberto, setAberto] = useState(false);
  const longo = texto.length > 220;
  return (
    <div className="lc-eq-transc">
      <span className="lc-eq-transc__rot">📝 Transcrição do áudio</span>
      <p className={longo && !aberto ? "is-curto" : ""}>“{texto}”</p>
      {longo && <button type="button" onClick={() => setAberto((v) => !v)}>{aberto ? "Ver menos" : "Ver tudo"}</button>}
    </div>
  );
}

export function Balao({ m }: { m: Mensagem }) {
  const texto = (m.texto || "").trim();
  const audioTexto = texto.match(AUDIO_TRANSCRITO);
  if (audioTexto) {
    const fala = (audioTexto[1] || "").trim();
    const lado = m.autor === "lead" ? "esq" : "dir";
    const rotulo = m.autor === "lead" ? "Lead" : m.autor === "ia" ? "IA" : m.autor === "humano" ? "Equipe" : "Automático";
    if (!m.url_midia && !fala) return <div className="lc-equipe-chat__aviso">🎤 {rotulo} enviou um áudio · {hora(m.enviada_em)}</div>;
    return (
      <div className={`lc-equipe-chat__linha is-${lado}`}>
        <div className={`lc-equipe-chat__msg is-${m.autor} lc-eq-msg-audio`}>
          <small><b>{rotulo}</b> · {hora(m.enviada_em)} · 🎤 áudio</small>
          {m.url_midia ? <audio controls preload="metadata" src={m.url_midia} className="lc-eq-audio" /> : <div className="lc-equipe-chat__sem">Áudio sem arquivo disponível</div>}
          {fala && <Transcricao texto={fala} />}
        </div>
      </div>
    );
  }
  const enviada = texto.match(MIDIA_ENVIADA);
  const descricao = !enviada ? texto.match(CONTEUDO_MIDIA) : null;
  const url = m.url_midia || (enviada ? enviada[1] : null);
  const tipo = m.tipo && m.tipo !== "texto" ? m.tipo : url ? tipoPelaUrl(url) : "texto";
  const corpo = enviada ? texto.replace(MIDIA_ENVIADA, "").replace(/^\[conteúdo da mídia:\s*\]?$/i, "").trim()
    : PLACEHOLDER.test(texto) ? "" : descricao ? descricao[1] : texto;
  if (m.autor === "automacao" && !url && corpo && corpo.length < 160 && !/zapsign/i.test(corpo)) {
    return <div className="lc-equipe-chat__aviso">⚙️ {corpo} · {hora(m.enviada_em)}</div>;
  }
  const lado = m.autor === "lead" ? "esq" : "dir";
  const rotulo = m.autor === "lead" ? "Lead" : m.autor === "ia" ? "IA" : m.autor === "humano" ? "Equipe" : "Automático";
  return (
    <div className={`lc-equipe-chat__linha is-${lado}`}>
      <div className={`lc-equipe-chat__msg is-${m.autor}`}>
        <small><b>{rotulo}</b> · {hora(m.enviada_em)}</small>
        {url && <Midia url={url} tipo={tipo} />}
        {!url && tipo !== "texto" && <div className="lc-equipe-chat__sem">[{tipo} sem arquivo disponível]</div>}
        {corpo && (descricao ? (tipo === "audio" ? <Transcricao texto={corpo} /> : <div className="lc-equipe-chat__desc">📝 {corpo}</div>) : <Texto texto={corpo} />)}
      </div>
    </div>
  );
}

export type Marca = boolean | null | "pular" | "sem_direito";

const LISTA_A_CADA_MS = 90_000;

export function Conversa({ lead, aoFechar, aoMarcar }: { lead: LeadConferir; aoFechar: () => void; aoMarcar: (v: Marca, motivo?: string) => Promise<void> }) {
  // 11/12: a conversa se atualiza sozinha a cada 10 s enquanto a janela está aberta (sem tirar a rolagem do lugar).
  const { mensagens: ao_vivo, erro } = useConversaAoVivo(lead.id);
  const dados = ao_vivo ? { mensagens: ao_vivo } : null;
  const [salvando, setSalvando] = useState(false);
  const caixa = useRef<HTMLDivElement>(null);
  const mensagens = useMemo(() => ao_vivo ?? [], [ao_vivo]);
  const idxContrato = useMemo(() => {
    let k = -1;
    mensagens.forEach((m, i) => { if (/zapsign/i.test(m.texto || "")) k = i; });
    return k;
  }, [mensagens]);
  // Abre no último link do contrato (o que importa é o que veio depois dele); sem link, no fim da conversa.
  const aoRolar = useRolagemDaConversa(caixa, ao_vivo,
    () => (idxContrato >= 0 ? caixa.current?.querySelector<HTMLElement>(`[data-i="${idxContrato}"]`) ?? null : null));
  const marcar = async (v: Marca, motivo?: string) => { setSalvando(true); try { await aoMarcar(v, motivo); } finally { setSalvando(false); } };
  // "Não tem direito" (dono, 12/12): pede o motivo (opcional) antes de salvar; o caso vai para "Casos para estudo".
  const [semDireito, setSemDireito] = useState(false);
  const [motivo, setMotivo] = useState("");
  const campoSemDireito = semDireito && (
    <div className="lc-eq-semdireito">
      <label htmlFor="lc-eq-motivo">Por que não tem direito? <small>(opcional, ajuda a estudar o caso e melhorar a IA)</small></label>
      <textarea id="lc-eq-motivo" rows={2} maxLength={500} value={motivo} onChange={(e) => setMotivo(e.target.value)} autoFocus
        placeholder="Ex.: sem documentação médica da época do acidente" />
      <div className="lc-eq-dialogo__botoes">
        <button type="button" className="lc-eq-bt is-descartado-ok" disabled={salvando} onClick={() => marcar("sem_direito", motivo)}><Ban size={15} /> Confirmar: não tem direito</button>
        <button type="button" className="lc-eq-bt is-link" disabled={salvando} onClick={() => setSemDireito(false)}>Cancelar</button>
      </div>
    </div>
  );
  return (
    <Dialog open onOpenChange={(aberto) => { if (!aberto) aoFechar(); }}>
      <DialogContent className="lc-eq-dialogo max-w-3xl w-[calc(100vw-24px)] p-0 gap-0 overflow-hidden">
        <div className="lc-eq-dialogo__topo">
          <span className="lc-conf-av" aria-hidden>{(lead.nome || "?").trim().charAt(0).toUpperCase()}</span>
          <div style={{ minWidth: 0 }}>
            <DialogTitle className="lc-eq-dialogo__nome">{lead.nome || "Lead sem nome"}</DialogTitle>
            <p className="lc-eq-dialogo__sub">{[lead.escritorio, lead.produto].filter(Boolean).join(" · ") || "Conversa do lead"} · {lead.etapa_na_entrada ? <>equipe entrou na etapa <b>{lead.etapa_na_entrada}</b></> : "só a IA conduziu"}</p>
            {lead.sinais.length > 0 && <div className="lc-conf-sinais" style={{ marginTop: 6 }}>{lead.sinais.map((x) => <span key={x}>{x}</span>)}</div>}
          </div>
        </div>
        <div className="lc-equipe-chat lc-eq-chat" role="log" aria-label="Conversa do lead" ref={caixa} onScroll={aoRolar}>
          {erro && !dados && <p className="lc-eq-chat__vazio">{erro}</p>}
          {!dados && !erro && <p className="lc-eq-chat__vazio">Carregando a conversa…</p>}
          {dados && !mensagens.length && <p className="lc-eq-chat__vazio">Sem mensagens nesta conversa.</p>}
          {mensagens.map((m, i) => (
            <div key={i} data-i={i}>
              {i === idxContrato && <div className="lc-equipe-chat__marco">— último link do contrato —</div>}
              <Balao m={m} />
            </div>
          ))}
        </div>
        <div className="lc-eq-dialogo__rodape">
          {campoSemDireito || (lead.pelo_card ? (
            <>
              <span className="lc-eq-dialogo__ok"><Check size={15} /> Já conta como contrato: {contouPor(lead)[1]}.</span>
              <div className="lc-eq-dialogo__botoes">
                <button type="button" className="lc-eq-bt is-nao" disabled={salvando} onClick={() => marcar(false)}><X size={15} /> Não assinou</button>
                <button type="button" className="lc-eq-bt is-descartado" disabled={salvando} onClick={() => setSemDireito(true)}
                  title="O escritório descartou o caso: o lead não tem direito"><Ban size={15} /> Não tem direito</button>
              </div>
            </>
          ) : <>
            <span className="lc-eq-dialogo__pergunta">Pelo que aconteceu depois do link do contrato, o lead assinou?</span>
            <div className="lc-eq-dialogo__botoes">
              <button type="button" className="lc-eq-bt is-sim" disabled={salvando} onClick={() => marcar(true)}><Check size={15} /> Assinou</button>
              <button type="button" className="lc-eq-bt is-nao" disabled={salvando} onClick={() => marcar(false)}><X size={15} /> Não assinou</button>
              <button type="button" className="lc-eq-bt is-descartado" disabled={salvando} onClick={() => setSemDireito(true)}
                title="O escritório descartou o caso: o lead não tem direito"><Ban size={15} /> Não tem direito</button>
              <button type="button" className="lc-eq-bt" disabled={salvando} onClick={() => marcar("pular")}><HelpCircle size={15} /> Não dá para saber</button>
              {lead.conferido != null && <button type="button" className="lc-eq-bt is-link" disabled={salvando} onClick={() => marcar(null)}>Desfazer</button>}
            </div>
          </>)}
        </div>
      </DialogContent>
    </Dialog>
  );
}

interface OpcaoMenu { valor: string; rotulo: string; visual?: ProdutoVisual | null }

/** Filtro em menu (11/12, dono: "menu de seleção errado"): o mesmo botão com lista e busca do topo do Placar. */
function MenuFiltro({ tipo, opcoes, valor, aoMudar, todos }: {
  tipo: "escritorio" | "produto"; opcoes: OpcaoMenu[]; valor: string; aoMudar: (v: string) => void; todos: string;
}) {
  const [aberto, setAberto] = useState(false);
  const [busca, setBusca] = useState("");
  const atual = opcoes.find((o) => o.valor === valor);
  const termo = busca.trim().toLowerCase();
  const lista = opcoes.filter((o) => !termo || o.rotulo.toLowerCase().includes(termo));
  const escolher = (v: string) => { aoMudar(v); setAberto(false); setBusca(""); };
  const Icone = tipo === "escritorio" ? Building2 : Package;
  const icone = (o?: OpcaoMenu) => (tipo === "produto" && o
    ? <IconeProduto visual={o.visual ? { ...o.visual, nome: o.rotulo } : null} tamanho={22} />
    : <Icone size={16} />);
  return (
    <Popover open={aberto} onOpenChange={setAberto}>
      <PopoverTrigger asChild>
        <button type="button" className={`pl-esc lc-eq-menu${valor ? " on" : ""}`} aria-label={tipo === "escritorio" ? "Filtrar por escritório" : "Filtrar por produto"}>
          {icone(atual)}<span>{atual ? atual.rotulo : todos}</span>
          {valor ? <X size={15} className="pl-esc-limpar" onClick={(e) => { e.stopPropagation(); escolher(""); }} /> : <ChevronDown size={15} />}
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" className="pl-esc-menu">
        {opcoes.length > 6 && (
          <div className="pl-esc-busca"><Search size={15} />
            <input autoFocus placeholder={tipo === "escritorio" ? "Buscar escritório…" : "Buscar produto…"} value={busca} onChange={(e) => setBusca(e.target.value)} /></div>
        )}
        <ul>
          {!termo && <li><button className={!valor ? "on" : ""} onClick={() => escolher("")}><span>{todos}</span>{!valor && <Check size={15} />}</button></li>}
          {lista.map((o) => (
            <li key={o.valor}><button className={`lc-eq-menu__item${o.valor === valor ? " on" : ""}`} onClick={() => escolher(o.valor)}>
              {tipo === "produto" && icone(o)}<span>{o.rotulo}</span>{o.valor === valor && <Check size={15} />}
            </button></li>
          ))}
          {!lista.length && <li className="pl-esc-nada">Nada com esse nome.</li>}
        </ul>
      </PopoverContent>
    </Popover>
  );
}

/** `admin`: usa a rota do Placar (todos os escritórios ou o escolhido); traz os filtros de escritório e produto. */
export function CartaoEquipeIA({ admin = false, escritorio, produtos = [] }: {
  admin?: boolean; escritorio?: string | null; produtos?: { nome: string; visual?: ProdutoVisual | null }[];
}) {
  const [dias, setDias] = useState(30);
  const [esc, setEsc] = useState("");
  const [produto, setProduto] = useState("");
  const [verLista, setVerLista] = useState(true);
  const [aba, setAba] = useState<"abertos" | "feitos">("abertos");
  const [aberto, setAberto] = useState<LeadConferir | null>(null);
  const [pulados, setPulados] = useState<Set<string>>(new Set());
  const escritorioFinal = esc || escritorio || "";
  const caminho = admin
    ? `/admin/equipe-ia?dias=${dias}${escritorioFinal ? `&escritorio=${escritorioFinal}` : ""}${produto ? `&produto=${encodeURIComponent(produto)}` : ""}`
    : (escritorio ? `/relatorios/equipe-ia?dias=${dias}` : null);
  const { dados, erro, carregando, recarregar, setDados } = useCarregar<EquipeIA>(caminho, [escritorioFinal, dias, admin, produto]);
  // 11/12 (dono): a lista e os números se atualizam sozinhos a cada 90 s e quando a aba volta a ficar visível. Sem
  // fresco=1 (o servidor serve do cache que ele mesmo renova); a tela não pisca e a janela aberta não fecha.
  useEffect(() => {
    if (!caminho) return;
    const atualizar = () => { if (!document.hidden) void recarregar(); };
    const t = window.setInterval(atualizar, LISTA_A_CADA_MS);
    document.addEventListener("visibilitychange", atualizar);
    return () => { window.clearInterval(t); document.removeEventListener("visibilitychange", atualizar); };
  }, [caminho, recarregar]);
  // As opções dos filtros ficam guardadas para não sumirem ao filtrar.
  const [opcoesEsc, setOpcoesEsc] = useState<{ id: string; nome: string }[]>([]);
  const [opcoesProd, setOpcoesProd] = useState<string[]>([]);
  useEffect(() => {
    if (dados?.opcoes_escritorios?.length && !escritorioFinal) setOpcoesEsc(dados.opcoes_escritorios);
    if (dados?.opcoes_produtos?.length) setOpcoesProd((p) => [...new Set([...p, ...(dados.opcoes_produtos ?? [])])].sort());
  }, [dados, escritorioFinal]);
  const filtros = (
    <div className="lc-eq-filtros" role="group" aria-label="Filtros">
      {admin && <>
        <MenuFiltro tipo="escritorio" valor={esc} aoMudar={setEsc} todos={escritorio ? "Escritório do Placar" : "Todos os escritórios"}
          opcoes={opcoesEsc.map((o) => ({ valor: o.id, rotulo: o.nome }))} />
        <MenuFiltro tipo="produto" valor={produto} aoMudar={setProduto} todos="Todos os produtos"
          opcoes={opcoesProd.map((p) => ({ valor: p, rotulo: p, visual: produtos.find((x) => x.nome === p)?.visual ?? null }))} />
      </>}
      <div className="lc-eq-seg">
        {[7, 30, 90].map((d) => <button key={d} type="button" className={d === dias ? "on" : ""} aria-pressed={d === dias} onClick={() => setDias(d)}>{d} dias</button>)}
      </div>
    </div>
  );
  // A busca de um filtro falhou: o cartão diz o motivo e os filtros continuam à mão (ele sumia do Placar).
  if (!dados) return !erro ? null : (
    <section className="lc-ini-cartao lc-interacao lc-eq" aria-label="Equipe e IA">
      <header className="lc-eq-cab">
        <div>
          <h3><Users aria-hidden /> Equipe × IA</h3>
          <p>{erro}</p>
        </div>
        {filtros}
      </header>
      <div><button type="button" className="btn sm" disabled={carregando} onClick={() => void recarregar()}>Tentar de novo</button></div>
    </section>
  );
  const aConferir = (l: LeadConferir) => l.conferido == null && !l.pelo_card && !pulados.has(l.id);
  const pendentes = dados.leads_para_conferir.filter(aConferir);
  const feitos = dados.leads_para_conferir.filter((l) => !aConferir(l));
  const lista = aba === "abertos" ? pendentes : feitos;
  const marcar = async (v: Marca, motivo?: string) => {
    if (!aberto) return;
    const lead = aberto;
    const proximo = pendentes.find((l) => l.id !== lead.id) ?? null;
    if (v === "pular") {                       // fica fora da conta e sai da lista nesta abertura
      setPulados((p) => new Set(p).add(lead.id));
      setAberto(proximo);
      return;
    }
    try {
      await api("/equipe-ia/conferir", { metodo: "POST", corpo: v === "sem_direito" ? { id_lead: lead.id, assinou: false, sem_direito: true, motivo } : { id_lead: lead.id, assinou: v } });
    } catch (e) {
      toast.error(`Não deu para salvar: ${(e as Error).message}`);
      return;
    }
    // Sai da lista "a conferir" na hora e abre o próximo; os números vêm do servidor em seguida.
    setDados((d) => (d ? { ...d, leads_para_conferir: d.leads_para_conferir.map((l) => (l.id === lead.id ? { ...l, conferido: v === "sem_direito" ? false : v, sem_direito: v === "sem_direito", pelo_card: false } : l)) } : d));
    toast.success(v === true ? "Marcado: assinou." : v === false ? "Marcado: não assinou." : v === "sem_direito" ? "Marcado: não tem direito. Foi para os casos de estudo." : "Marcação desfeita.");
    setAberto(v === null ? null : proximo);
    void recarregar();
  };
  const irParaLista = () => { setVerLista(true); setAba("abertos"); window.setTimeout(() => document.getElementById("lc-eq-lista")?.scrollIntoView({ behavior: "smooth", block: "start" }), 50); };
  const sinais: [string, string, string?][] = [
    ["A equipe entrou na conversa", `${pct(dados.equipe_entrou_pct)}`, `${n(dados.equipe_entrou)} leads`],
    ["Link de contrato pela equipe", n(dados.link_contrato_equipe)],
    ["Equipe pediu documentos", n(dados.pediu_documentos)],
    ["Cards movidos pela equipe", n(dados.card_movido_pela_equipe)],
    ...(dados.contratos_assinados != null ? [["Contratos fora do horário", n(dados.contratos_fora_do_horario ?? 0), `${pct(dados.contratos_fora_do_horario_pct)} · fora de seg a sex, 8h–18h`] as [string, string, string]] : []),
  ];
  return (
    <section className="lc-ini-cartao lc-interacao lc-eq" aria-label="Equipe e IA">
      <header className="lc-eq-cab">
        <div>
          <h3><Users aria-hidden /> Equipe × IA</h3>
          <p>O que a equipe faz com os <b>{n(dados.leads_ia)}</b> leads que a IA atendeu nos últimos {dados.dias} dias.
            {dados.calculado_em && <span className="lc-eq-atualizado"> Atualizado às {new Date(dados.calculado_em).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" })}; os contratos do card e da conversa entram sozinhos.</span>}</p>
        </div>
        {filtros}
      </header>

      <div className="lc-eq-kpis">
        <div className="lc-eq-kpi is-ia"><span>Contratos só da IA</span><b>{n(dados.contratos_so_ia)}</b><small>a IA gerou o contrato e o lead assinou</small></div>
        <div className="lc-eq-kpi is-junto"><span>Contratos IA + equipe</span><b>{n(dados.contratos_ia_mais_equipe)}</b><small>a IA atendeu e a equipe fechou</small></div>
        <button type="button" className="lc-eq-kpi is-conferir" onClick={irParaLista}>
          <span>A conferir</span><b>{n(pendentes.length)}</b><small>{pendentes.length ? "abrir a lista e marcar →" : "tudo conferido 🎉"}</small>
        </button>
      </div>

      <div className="lc-eq-sinais">
        {sinais.map(([r, v, sub]) => <div key={r}><span>{r}</span><b>{v}</b>{sub && <small>{sub}</small>}</div>)}
      </div>

      <div className="lc-eq-duas">
        {dados.interrupcao && dados.equipe_entrou > 0 && (
          <div className="lc-eq-painel">
            <h4>Interrupção da IA</h4>
            <p className="lc-eq-painel__sub">Quando a equipe entra na conversa</p>
            <div className="lc-interrupcao__par">
              <div className="is-interrompeu">
                <strong>{pct(dados.interrupcao.interrompeu.pct)}</strong>
                <span>entrou com a IA <b>esperando o lead</b> ({n(dados.interrupcao.interrompeu.leads)})</span>
                <small>{dados.interrupcao.interrompeu.minutos_mediana != null ? `${n(dados.interrupcao.interrompeu.minutos_mediana)} min depois da IA (mediana) · ` : ""}{n(dados.interrupcao.interrompeu.ate_5_min)} em até 5 min · contratos: {n(dados.interrupcao.interrompeu.contratos)} ({pct(dados.interrupcao.interrompeu.conversao)})</small>
              </div>
              <div className="is-ajudou">
                <strong>{pct(dados.interrupcao.ajudou.pct)}</strong>
                <span>entrou para <b>responder o lead</b> ({n(dados.interrupcao.ajudou.leads)})</span>
                <small>{dados.interrupcao.ajudou.minutos_mediana != null ? `${n(dados.interrupcao.ajudou.minutos_mediana)} min depois do lead (mediana) · ` : ""}contratos: {n(dados.interrupcao.ajudou.contratos)} ({pct(dados.interrupcao.ajudou.conversao)})</small>
              </div>
            </div>
            {dados.interrupcao.interrompeu_por_etapa.length > 0 && (
              <p className="lc-eq-painel__sub" style={{ marginTop: 8 }}>Onde interrompe: {dados.interrupcao.interrompeu_por_etapa.map((e) => `${e.etapa} ${n(e.leads)}`).join(" · ")}</p>
            )}
          </div>
        )}
        {dados.conversao_por_etapa.length > 0 && (
          <div className="lc-eq-painel">
            <h4>Onde a equipe entra e quanto converte</h4>
            <p className="lc-eq-painel__sub">Leads em que a equipe entrou, por etapa, e quantos viraram contrato</p>
            <ol className="lc-eq-barras">
              {dados.conversao_por_etapa.map((e) => (
                <li key={e.etapa}>
                  <span className="lc-eq-barras__rot">{e.etapa}<small>{n(e.leads)} {e.leads === 1 ? "lead" : "leads"}</small></span>
                  <span className="lc-eq-barras__barra" aria-hidden><i style={{ width: `${Math.max(2, Math.min(100, e.pct ?? 0))}%` }} /></span>
                  <span className="lc-eq-barras__val">{pct(e.pct)}<small>{n(e.contratos)} contr.</small></span>
                </li>
              ))}
            </ol>
          </div>
        )}
      </div>

      {dados.leads_para_conferir.length > 0 && (
        <div id="lc-eq-lista" className="lc-eq-lista">
          <div className="lc-eq-lista__cab">
            <h4>Contratos da equipe</h4>
            <button type="button" className="lc-ini-link" onClick={() => setVerLista((v) => !v)} aria-expanded={verLista}>{verLista ? "Esconder" : "Mostrar"}</button>
          </div>
          {verLista && (
            <>
              <div className="lc-eq-seg" role="tablist">
                <button type="button" role="tab" className={aba === "abertos" ? "on" : ""} aria-selected={aba === "abertos"} onClick={() => setAba("abertos")}>A conferir ({n(pendentes.length)})</button>
                <button type="button" role="tab" className={aba === "feitos" ? "on" : ""} aria-selected={aba === "feitos"} onClick={() => setAba("feitos")}>Contados e conferidos ({n(feitos.length)})</button>
              </div>
              {lista.length === 0 ? <p className="lc-ini-cartao__sub">{aba === "abertos" ? "Nada para conferir agora. 🎉" : "Nenhum ainda."}</p> : (
                <ul className="lc-conf-lista">
                  {lista.map((l) => {
                    const st = l.pelo_card ? ["ok", contouPor(l)[0]] : l.conferido === true ? ["ok", "Assinou"]
                      : l.conferido === false ? (l.sem_direito ? ["nao", "Sem direito (descartado)"] : ["nao", "Não assinou"]) : pulados.has(l.id) ? ["neutro", "Não deu para saber"] : ["pendente", "A conferir"];
                    return (
                      <li key={l.id} className="lc-conf-item">
                        <span className="lc-conf-av" aria-hidden>{(l.nome || "?").trim().charAt(0).toUpperCase()}</span>
                        <div className="lc-conf-meio">
                          <div className="lc-conf-linha1">
                            <button type="button" className="lc-conf-nome" onClick={() => setAberto(l)} title="Abrir a conversa">{l.nome || "Lead sem nome"}</button>
                            <span className={`lc-conf-st is-${st[0]}`}>{st[1]}</span>
                          </div>
                          <div className="lc-conf-linha2">
                            {(l.escritorio || l.produto) && <span className="lc-conf-onde">{[l.escritorio, l.produto].filter(Boolean).join(" · ")}</span>}
                            <span>Equipe entrou em <b>{data(l.equipe_em)}</b>, na etapa <b>{l.etapa_na_entrada}</b></span>
                          </div>
                          {l.sinais.length > 0 && <div className="lc-conf-sinais">{l.sinais.map((x) => <span key={x}>{x}</span>)}</div>}
                        </div>
                        <button type="button" className="lc-conf-abrir" onClick={() => setAberto(l)}><MessagesSquare size={14} />{st[0] === "pendente" ? "Conferir" : "Ver conversa"}</button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </>
          )}
        </div>
      )}
      {aberto && <Conversa key={aberto.id} lead={aberto} aoFechar={() => setAberto(null)} aoMarcar={marcar} />}
    </section>
  );
}
