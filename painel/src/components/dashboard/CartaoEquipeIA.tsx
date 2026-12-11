// Equipe × IA (pedido do dono, 10/12): o que a equipe faz com os leads que a IA começou a atender. Só métrica (não
// muda a IA). Dados de GET /api/relatorios/equipe-ia (cliente) ou /api/admin/equipe-ia (Placar da IA).
// Card movido para etapa de contrato (contrato, assinatura, assinado) conta como contrato IA + equipe direto (regra do
// dono, 11/12). Os que só têm sinal (link da ZapSign, pedido de documentos) ficam "a conferir": abre a conversa numa
// janela no formato do WhatsApp (lead à esquerda; IA e equipe à direita; avisos do sistema no meio), já no link do
// contrato, e marca "Assinou", "Não assinou" ou "Não dá para saber" (POST /api/equipe-ia/conferir).
import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { Check, HelpCircle, MessagesSquare, Users, X } from "lucide-react";
import { toast } from "sonner";
import { api } from "../../api";
import { useCarregar } from "../../componentes/ui";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import "./inicioNovo.css";

interface LeadConferir {
  id: string; nome: string | null; equipe_em: string; etapa_na_entrada: string; sinais: string[];
  conferido: boolean | null; pelo_card?: boolean; escritorio?: string | null; produto?: string | null;
}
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
}
interface BlocoInterrupcao { leads: number; pct: number | null; minutos_mediana: number | null; ate_5_min: number; contratos: number; conversao: number | null }
interface Mensagem { autor: string; tipo: string; texto: string | null; url_midia: string | null; enviada_em: string | null }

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
  if (tipo === "audio") return <audio controls preload="none" src={url} className="lc-equipe-chat__audio" />;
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

function Balao({ m }: { m: Mensagem }) {
  const texto = (m.texto || "").trim();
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
        {corpo && (descricao ? <div className="lc-equipe-chat__desc">📝 {corpo}</div> : <Texto texto={corpo} />)}
      </div>
    </div>
  );
}

type Marca = boolean | null | "pular";

function Conversa({ lead, aoFechar, aoMarcar }: { lead: LeadConferir; aoFechar: () => void; aoMarcar: (v: Marca) => Promise<void> }) {
  const { dados, erro } = useCarregar<{ mensagens: Mensagem[] }>(`/equipe-ia/conversa/${lead.id}`, [lead.id], { guardar: false });
  const [salvando, setSalvando] = useState(false);
  const caixa = useRef<HTMLDivElement>(null);
  const mensagens = useMemo(() => dados?.mensagens ?? [], [dados]);
  const idxContrato = useMemo(() => {
    let k = -1;
    mensagens.forEach((m, i) => { if (/zapsign/i.test(m.texto || "")) k = i; });
    return k;
  }, [mensagens]);
  useEffect(() => {
    // Abre no último link do contrato (o que importa é o que veio depois dele); sem link, no fim da conversa.
    const el = caixa.current;
    if (!el || !mensagens.length) return;
    const alvo = idxContrato >= 0 ? el.querySelector<HTMLElement>(`[data-i="${idxContrato}"]`) : null;
    el.scrollTop = alvo ? Math.max(0, alvo.offsetTop - 80) : el.scrollHeight;
  }, [mensagens.length, idxContrato]);
  const marcar = async (v: Marca) => { setSalvando(true); try { await aoMarcar(v); } finally { setSalvando(false); } };
  return (
    <Dialog open onOpenChange={(aberto) => { if (!aberto) aoFechar(); }}>
      <DialogContent className="max-w-2xl">
        <DialogTitle>{lead.nome || "Lead sem nome"} · equipe entrou na etapa {lead.etapa_na_entrada}</DialogTitle>
        <p className="lc-ini-cartao__sub" style={{ margin: 0 }}>{[lead.escritorio, lead.produto].filter(Boolean).join(" · ")}{lead.escritorio ? " · " : ""}{lead.sinais.join(" · ")}</p>
        <div className="lc-equipe-chat" role="log" aria-label="Conversa do lead" ref={caixa}>
          {erro && <p>{erro}</p>}
          {!dados && !erro && <p>Carregando a conversa…</p>}
          {mensagens.map((m, i) => (
            <div key={i} data-i={i}>
              {i === idxContrato && <div className="lc-equipe-chat__marco">— último link do contrato —</div>}
              <Balao m={m} />
            </div>
          ))}
        </div>
        {lead.pelo_card ? (
          <div className="lc-equipe-chat__acoes"><span>✅ Já conta como contrato: o card está na etapa de contrato.</span></div>
        ) : (
          <div className="lc-equipe-chat__acoes">
            <span>Pelo que aconteceu depois do link do contrato, o lead assinou?</span>
            <button type="button" className="btn" disabled={salvando} onClick={() => marcar(true)}><Check size={15} /> Assinou</button>
            <button type="button" className="btn" disabled={salvando} onClick={() => marcar(false)}><X size={15} /> Não assinou</button>
            <button type="button" className="btn" disabled={salvando} onClick={() => marcar("pular")}><HelpCircle size={15} /> Não dá para saber</button>
            {lead.conferido != null && <button type="button" className="lc-ini-link" disabled={salvando} onClick={() => marcar(null)}>Desfazer</button>}
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}

/** `admin`: usa a rota do Placar (todos os escritórios ou o escolhido); traz os filtros de escritório e produto. */
export function CartaoEquipeIA({ admin = false, escritorio }: { admin?: boolean; escritorio?: string | null }) {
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
  const { dados, recarregar, setDados } = useCarregar<EquipeIA>(caminho, [escritorioFinal, dias, admin, produto]);
  // As opções dos filtros ficam guardadas para não sumirem ao filtrar.
  const [opcoesEsc, setOpcoesEsc] = useState<{ id: string; nome: string }[]>([]);
  const [opcoesProd, setOpcoesProd] = useState<string[]>([]);
  useEffect(() => {
    if (dados?.opcoes_escritorios?.length && !escritorioFinal) setOpcoesEsc(dados.opcoes_escritorios);
    if (dados?.opcoes_produtos?.length) setOpcoesProd((p) => [...new Set([...p, ...(dados.opcoes_produtos ?? [])])].sort());
  }, [dados, escritorioFinal]);
  if (!dados) return null;
  const aConferir = (l: LeadConferir) => l.conferido == null && !l.pelo_card && !pulados.has(l.id);
  const pendentes = dados.leads_para_conferir.filter(aConferir);
  const feitos = dados.leads_para_conferir.filter((l) => !aConferir(l));
  const lista = aba === "abertos" ? pendentes : feitos;
  const marcar = async (v: Marca) => {
    if (!aberto) return;
    const lead = aberto;
    const proximo = pendentes.find((l) => l.id !== lead.id) ?? null;
    if (v === "pular") {                       // fica fora da conta e sai da lista nesta abertura
      setPulados((p) => new Set(p).add(lead.id));
      setAberto(proximo);
      return;
    }
    try {
      await api("/equipe-ia/conferir", { metodo: "POST", corpo: { id_lead: lead.id, assinou: v } });
    } catch (e) {
      toast.error(`Não deu para salvar: ${(e as Error).message}`);
      return;
    }
    // Sai da lista "a conferir" na hora e abre o próximo; os números vêm do servidor em seguida.
    setDados((d) => (d ? { ...d, leads_para_conferir: d.leads_para_conferir.map((l) => (l.id === lead.id ? { ...l, conferido: v } : l)) } : d));
    toast.success(v === true ? "Marcado: assinou." : v === false ? "Marcado: não assinou." : "Marcação desfeita.");
    setAberto(v === null ? null : proximo);
    void recarregar();
  };
  return (
    <section className="lc-ini-cartao lc-interacao" aria-label="Equipe e IA">
      <header className="lc-ini-cartao__cab">
        <h3><Users aria-hidden /> Equipe × IA</h3>
        <div className="lc-interacao__dias" role="group" aria-label="Filtros">
          {admin && (
            <>
              <select className="lc-interacao__sel" value={esc} onChange={(e) => setEsc(e.target.value)} aria-label="Escritório">
                <option value="">{escritorio ? "Escritório do Placar" : "Todos os escritórios"}</option>
                {opcoesEsc.map((o) => <option key={o.id} value={o.id}>{o.nome}</option>)}
              </select>
              <select className="lc-interacao__sel" value={produto} onChange={(e) => setProduto(e.target.value)} aria-label="Produto">
                <option value="">Todos os produtos</option>
                {opcoesProd.map((p) => <option key={p} value={p}>{p}</option>)}
              </select>
            </>
          )}
          {[7, 30, 90].map((d) => (
            <button key={d} type="button" className={d === dias ? "is-ativo" : ""} aria-pressed={d === dias} onClick={() => setDias(d)}>{d} dias</button>
          ))}
        </div>
      </header>
      <p className="lc-ini-cartao__sub">
        O que a equipe faz com os <b>{n(dados.leads_ia)}</b> leads que a IA atendeu: onde entra na conversa, em que etapa converte mais e os contratos fechados juntos.
      </p>
      <dl className="lc-interacao__rodape" style={{ borderTop: 0, paddingTop: 0, marginTop: 8 }}>
        <div><dt>A equipe entrou na conversa</dt><dd>{pct(dados.equipe_entrou_pct)} <small>({n(dados.equipe_entrou)})</small></dd></div>
        <div><dt>Contratos IA + equipe</dt><dd>{n(dados.contratos_ia_mais_equipe)} <small>({n(pendentes.length)} a conferir)</small></dd></div>
        <div><dt>Contratos só da IA</dt><dd>{n(dados.contratos_so_ia)}</dd></div>
        {dados.contratos_assinados != null && (
          <div><dt>Contratos fora do horário comercial</dt><dd>{n(dados.contratos_fora_do_horario ?? 0)} <small>({pct(dados.contratos_fora_do_horario_pct)} de {n(dados.contratos_assinados)} · fora de seg a sex, 8h às 18h)</small></dd></div>
        )}
        <div><dt>Link de contrato pela equipe</dt><dd>{n(dados.link_contrato_equipe)}</dd></div>
        <div><dt>Equipe pediu documentos</dt><dd>{n(dados.pediu_documentos)}</dd></div>
        <div><dt>Cards movidos pela equipe</dt><dd>{n(dados.card_movido_pela_equipe)}</dd></div>
      </dl>
      {dados.interrupcao && dados.equipe_entrou > 0 && (
        <div className="lc-interrupcao">
          <p className="lc-ini-cartao__sub" style={{ marginTop: 14 }}><b>Interrupção da IA</b>: quando a equipe entra na conversa.</p>
          <div className="lc-interrupcao__par">
            <div className="is-interrompeu">
              <strong>{pct(dados.interrupcao.interrompeu.pct)}</strong>
              <span>entrou com a IA <b>esperando o lead</b> responder ({n(dados.interrupcao.interrompeu.leads)})</span>
              <small>
                {dados.interrupcao.interrompeu.minutos_mediana != null ? `${n(dados.interrupcao.interrompeu.minutos_mediana)} min depois da IA (mediana) · ` : ""}
                {n(dados.interrupcao.interrompeu.ate_5_min)} em até 5 min · viraram contrato: {n(dados.interrupcao.interrompeu.contratos)} ({pct(dados.interrupcao.interrompeu.conversao)})
              </small>
            </div>
            <div className="is-ajudou">
              <strong>{pct(dados.interrupcao.ajudou.pct)}</strong>
              <span>entrou para <b>responder o lead</b> ({n(dados.interrupcao.ajudou.leads)})</span>
              <small>
                {dados.interrupcao.ajudou.minutos_mediana != null ? `${n(dados.interrupcao.ajudou.minutos_mediana)} min depois do lead (mediana) · ` : ""}
                viraram contrato: {n(dados.interrupcao.ajudou.contratos)} ({pct(dados.interrupcao.ajudou.conversao)})
              </small>
            </div>
          </div>
          {dados.interrupcao.interrompeu_por_etapa.length > 0 && (
            <p className="lc-ini-cartao__sub" style={{ margin: "6px 0 0" }}>
              Onde interrompe: {dados.interrupcao.interrompeu_por_etapa.map((e) => `${e.etapa} ${n(e.leads)}`).join(" · ")}
            </p>
          )}
        </div>
      )}
      {dados.conversao_por_etapa.length > 0 && (
        <>
          <p className="lc-ini-cartao__sub" style={{ marginTop: 14 }}>Onde a equipe entrou e quanto virou contrato:</p>
          <ol className="lc-interacao__lista">
            {dados.conversao_por_etapa.map((e) => (
              <li key={e.etapa}>
                <span className="lc-interacao__rotulo">{e.etapa} · {n(e.leads)} {e.leads === 1 ? "lead" : "leads"}</span>
                <span className="lc-interacao__barra" aria-hidden><i style={{ width: `${Math.min(100, e.pct ?? 0)}%` }} /></span>
                <span className="lc-interacao__valor">{pct(e.pct)}</span>
                <span className="lc-interacao__qtd">{n(e.contratos)}</span>
                <span />
              </li>
            ))}
          </ol>
        </>
      )}
      {dados.leads_para_conferir.length > 0 && (
        <div style={{ marginTop: 14 }}>
          <button type="button" className="lc-ini-link" onClick={() => setVerLista((v) => !v)} aria-expanded={verLista}>
            {verLista ? "Esconder" : "Ver"} os contratos da equipe ({n(pendentes.length)} a conferir)
          </button>
          {verLista && (
            <>
              <div className="lc-interacao__dias" role="tablist" style={{ marginTop: 10 }}>
                <button type="button" role="tab" className={aba === "abertos" ? "is-ativo" : ""} aria-selected={aba === "abertos"} onClick={() => setAba("abertos")}>A conferir ({n(pendentes.length)})</button>
                <button type="button" role="tab" className={aba === "feitos" ? "is-ativo" : ""} aria-selected={aba === "feitos"} onClick={() => setAba("feitos")}>Contados e conferidos ({n(feitos.length)})</button>
              </div>
              {lista.length === 0 ? <p className="lc-ini-cartao__sub">{aba === "abertos" ? "Nada para conferir agora. 🎉" : "Nenhum ainda."}</p> : (
                <ul className="lc-interacao__conferir">
                  {lista.map((l) => (
                    <li key={l.id}>
                      <button type="button" className="lc-ini-link" onClick={() => setAberto(l)}><MessagesSquare size={13} /> {l.nome || "Lead sem nome"}</button>
                      <span> · {l.pelo_card ? "✅ contrato (pelo card)" : l.conferido === true ? "✅ assinou" : l.conferido === false ? "❌ não assinou" : pulados.has(l.id) ? "⏭️ não deu para saber" : "⏳ a conferir"}</span>
                      {(l.escritorio || l.produto) && <span> · {[l.escritorio, l.produto].filter(Boolean).join(" / ")}</span>}
                      <span> · equipe entrou em {data(l.equipe_em)}, na etapa {l.etapa_na_entrada}</span>
                      <small> · {l.sinais.join(" · ")}</small>
                    </li>
                  ))}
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
