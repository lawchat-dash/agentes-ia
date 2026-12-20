// Janelas que abrem dos cartões do Placar (dono, 20/12: "apertar um botão, um pop-up abre e eu sei o que está acontecendo
// e com qual escritório"). Três: só a 1ª mensagem, contratos gerados x assinados e os erros da IA achados na auditoria.
// Seguem os filtros da tela, mas o período e o escritório trocam dentro da janela, sem mexer no Placar atrás.
// Backend: GET /api/admin/placar/janela/{primeira-mensagem|assinaturas|erros} (app/gestao/rotas_placar.py).
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { ArrowLeft, Check, Copy, MessagesSquare, RotateCcw } from "lucide-react";
import { toast } from "sonner";
import { api, temResposta } from "../../api";
import { useCarregar } from "../../componentes/ui";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { ConversaDoDefeito, type ExemploDefeito } from "./ConversaDoDefeito";
import { FiltroPeriodo, Buscando } from "./FiltroPeriodo";
import "@/components/dashboard/inicioNovo.css";

export type QualJanela = "primeira-mensagem" | "assinaturas" | "erros";
export interface FiltrosDaJanela { periodo: string; escritorio: string; produto: string; origem: string; sistema: string; atendimento: string; visao: string }

const num = (v: number) => v.toLocaleString("pt-BR");
const pct = (v: number | null | undefined) => (v == null ? "–" : `${v.toLocaleString("pt-BR", { maximumFractionDigits: 0 })}%`);
const quando = (iso: string) => new Date(iso).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });

function consulta(f: FiltrosDaJanela): string {
  const q = new URLSearchParams({ periodo: f.periodo });
  if (f.escritorio) q.set("escritorio", f.escritorio);
  if (f.produto) q.set("produto", f.produto);
  if (f.origem) q.set("origem", f.origem);
  if (f.sistema && f.sistema !== "todos") q.set("sistema", f.sistema);
  if (f.atendimento) q.set("atendimento", f.atendimento);
  if (f.visao && f.visao !== "tudo") q.set("visao", f.visao);
  return q.toString();
}

interface ComPreparo { preparando?: boolean; periodo?: string }

/** A moldura das três janelas: título, período, escritório aberto e o aviso de que está buscando. */
function Moldura<T extends ComPreparo>({ qual, titulo, filtros, aoFechar, nomeEscritorio, children }: {
  qual: QualJanela; titulo: string; filtros: FiltrosDaJanela; aoFechar: () => void; nomeEscritorio: (id: string) => string;
  children: (d: T, escolher: (id: string) => void, escritorio: string, recarregar: () => Promise<void>) => ReactNode;
}) {
  const [f, setF] = useState(filtros);
  const caminho = `/admin/placar/janela/${qual}?${consulta(f)}`;
  const { dados, erro, carregando, recarregar } = useCarregar<T>(caminho);
  const buscando = carregando && !temResposta(caminho);
  useEffect(() => {                                        // servidor acabou de subir: pergunta de novo sozinho
    if (!dados?.preparando) return;
    const t = window.setTimeout(() => void recarregar(), 4000);
    return () => window.clearTimeout(t);
  }, [dados, recarregar]);
  return (
    <Dialog open onOpenChange={(a) => { if (!a) aoFechar(); }}>
      <DialogContent className="pl-jan max-w-5xl w-[calc(100vw-24px)] p-0 gap-0">
        <header className="pl-jan-topo">
        <DialogTitle className="pl-jan-titulo">{titulo}</DialogTitle>
        <div className="pl-jan-filtros">
          <FiltroPeriodo valor={f.periodo} aoMudar={(periodo) => setF({ ...f, periodo })} />
          {f.escritorio && (
            <button type="button" className="btn sm" onClick={() => setF({ ...f, escritorio: "" })}><ArrowLeft size={14} /> {nomeEscritorio(f.escritorio)}: ver todos</button>
          )}
        </div>
        </header>
        <div className="pl-jan-miolo">
        {erro && !buscando ? <p className="pl-jan-erro">Não deu para buscar: {erro} <button type="button" className="btn sm" onClick={() => void recarregar()}>Tentar de novo</button></p> : null}
        {!dados || dados.preparando ? (!erro && <Buscando texto={dados?.preparando ? "O servidor acabou de subir e está lendo a base. Abre sozinho em instantes…" : "Buscando os dados…"} />) : (
          <div className={buscando || erro ? "pl-velho" : ""} aria-busy={buscando}>
            {buscando && <Buscando texto="Buscando os dados deste filtro…" />}
            {children(dados, (id) => setF({ ...f, escritorio: id }), f.escritorio, recarregar)}
          </div>
        )}
        </div>
      </DialogContent>
    </Dialog>
  );
}

interface Parte { rotulo: string; n: number; cor: string; dica?: string }
/** O total dividido em partes: uma barra e a legenda com número e %. */
function Divisao({ total, partes }: { total: number; partes: Parte[] }) {
  return (
    <div className="pl-div">
      <div className="pl-div-barra" aria-hidden>{partes.filter((p) => p.n > 0).map((p) => <i key={p.rotulo} style={{ flex: p.n, background: p.cor }} />)}</div>
      <ul>{partes.map((p) => <li key={p.rotulo} title={p.dica}><span><i style={{ background: p.cor }} />{p.rotulo}</span><b>{num(p.n)}</b><small>{pct(total ? (100 * p.n) / total : null)}</small></li>)}</ul>
    </div>
  );
}

function Abas<T extends string>({ abas, aba, aoMudar }: { abas: [T, string, number?][]; aba: T; aoMudar: (a: T) => void }) {
  return (
    <div className="pl-jan-abas" role="tablist">{abas.map(([v, r, n]) => (
      <button key={v} type="button" role="tab" aria-selected={aba === v} className={aba === v ? "on" : ""} onClick={() => aoMudar(v)}>{r}{n != null && <span>{num(n)}</span>}</button>))}</div>
  );
}

const ha = (dias: number) => (dias ? `há ${dias} ${dias === 1 ? "dia" : "dias"}` : "hoje");
const inicial = (nome: string | null) => (nome || "?").replace(/[^\p{L}\p{N}]/gu, "").charAt(0).toUpperCase() || "?";

const VER = 12;
function useVerMais<T>(lista: T[]): [T[], ReactNode] {
  const [quantos, setQuantos] = useState(VER);
  return [lista.slice(0, quantos), lista.length > quantos
    ? <button type="button" className="pl-ver-todos" onClick={() => setQuantos(quantos + 50)}>Ver mais ({num(lista.length - quantos)})</button> : null];
}

// ------------------------------------------------------------------------------------------------ só a 1ª mensagem
interface EscPrimeira { id: string; nome: string; leads: number; so_primeira: number; so_primeira_pct: number | null; ate_tres: number; ate_tres_pct: number | null; seguiram: number; no_prazo: number; sdr: number; sdr_pct: number | null }
interface LeadPrimeira { id: string; nome: string | null; escritorio: string; produto: string; chegou_em: string; faixa: "so_primeira" | "ate_tres"; no_prazo: boolean; abertura: string; etapa: string }
interface DadosPrimeira extends ComPreparo, Omit<EscPrimeira, "id" | "nome"> {
  periodo: string; escritorios: EscPrimeira[]; por_origem: { nome: string; leads: number; so_primeira: number; pct: number | null }[];
  chegadas: { texto: string; leads: number; so_primeira: number; pct: number | null }[]; lista: LeadPrimeira[]; lista_total: number;
}

const recado = (e: EscPrimeira, periodo: string) =>
  `${e.nome} (${periodo}): chegaram ${num(e.leads)} leads. ${num(e.so_primeira)} (${pct(e.so_primeira_pct)}) mandaram só a primeira mensagem e não responderam mais. ${num(e.ate_tres)} pararam em até 3 mensagens e ${num(e.seguiram)} seguiram a conversa. ${num(e.sdr)} (${pct(e.sdr_pct)}) ainda estão na etapa inicial.`;

function CorpoPrimeira({ d, escolher, escritorio, abrir }: { d: DadosPrimeira; escolher: (id: string) => void; escritorio: string; abrir: (x: ExemploDefeito) => void }) {
  const [aba, setAba] = useState<"escritorios" | "leads" | "chegadas">(escritorio ? "leads" : "escritorios");
  const [faixa, setFaixa] = useState<"so_primeira" | "ate_tres">("so_primeira");
  const [leads, mais] = useVerMais(useMemo(() => d.lista.filter((l) => l.faixa === faixa), [d.lista, faixa]));
  const [escs, maisEscs] = useVerMais(d.escritorios);
  const copiar = async (e: EscPrimeira) => {
    try { await navigator.clipboard.writeText(recado(e, d.periodo)); toast.success("Resumo copiado. É só colar na conversa com o escritório."); }
    catch { toast.error("O navegador não deixou copiar."); }
  };
  if (!d.leads) return <p className="pl-vazio">Nenhum lead novo atendido pela IA neste filtro.</p>;
  const atual = escritorio && aba === "escritorios" ? "leads" : aba;
  return (
    <>
      <p className="pl-jan-lead"><b>{num(d.leads)}</b> leads novos atendidos pela IA{d.no_prazo > 0 && <>. {num(d.no_prazo)} chegaram há menos de 24 h e ainda podem responder</>}.
        {escritorio && d.escritorios[0] && <button type="button" className="btn sm" onClick={() => void copiar(d.escritorios[0])}><Copy size={14} /> Copiar resumo para o escritório</button>}</p>
      <Divisao total={d.leads} partes={[
        { rotulo: "Só a 1ª mensagem", n: d.so_primeira, cor: "#e5484d", dica: "Nada depois da primeira resposta da IA" },
        { rotulo: "Pararam em até 3", n: d.ate_tres, cor: "#f0a23a", dica: "Responderam a IA uma ou duas vezes e pararam" },
        { rotulo: "Seguiram conversando", n: d.seguiram, cor: "#34b36b", dica: "Responderam a IA três vezes ou mais" }]} />
      <Abas<"escritorios" | "leads" | "chegadas"> aba={atual} aoMudar={setAba} abas={[...(escritorio ? [] : [["escritorios", "Por escritório", d.escritorios.length] as ["escritorios", string, number]]),
        ["leads", "Os leads"], ["chegadas", "Com que mensagem chegam"]]} />
      {atual === "escritorios" && (
        <>
          <ul className="pl-jan-escs">{escs.map((e) => (
            <li key={e.id}>
              <button type="button" className="pl-jan-esc" onClick={() => escolher(e.id)} title={`Ver os leads de ${e.nome}`}>
                <span className="pl-jan-nome">{e.nome}<small>{num(e.leads)} {e.leads === 1 ? "lead" : "leads"} · {pct(e.sdr_pct)} ainda no SDR</small></span>
                <span className="pl-div-barra" aria-hidden>{[[e.so_primeira, "#e5484d"], [e.ate_tres, "#f0a23a"], [e.seguiram, "#34b36b"]].map(([n, c]) => Number(n) > 0 && <i key={c} style={{ flex: Number(n), background: String(c) }} />)}</span>
                <span className="pl-jan-valor"><b className={(e.so_primeira_pct ?? 0) >= 50 ? "ruim" : ""}>{pct(e.so_primeira_pct)}</b><small>{num(e.so_primeira)} só a 1ª</small></span>
              </button>
              <button type="button" className="btn sm ghost" onClick={() => void copiar(e)} title="Copiar o resumo para mandar ao escritório" aria-label={`Copiar o resumo de ${e.nome}`}><Copy size={15} /></button>
            </li>))}</ul>{maisEscs}
        </>)}
      {atual === "leads" && (
        <>
          <div className="pl-seg pl-seg-p" role="group" aria-label="Quais leads">
            {([["so_primeira", "Só a 1ª mensagem"], ["ate_tres", "Pararam em até 3"]] as const).map(([v, r]) => <button key={v} type="button" aria-pressed={faixa === v} className={faixa === v ? "on" : ""} onClick={() => setFaixa(v)}>{r}</button>)}
          </div>
          <ul className="pl-jan-leads">{leads.map((l) => (
            <li key={l.id}><span className="pl-jan-av" aria-hidden>{inicial(l.nome)}</span>
              <div><b>{l.nome || "Lead sem nome"}</b><small>{l.escritorio} · chegou {quando(l.chegou_em)} · {l.etapa}{l.no_prazo ? " · ainda no prazo" : ""}</small>{l.abertura && <q>{l.abertura}</q>}</div>
              <button type="button" className="lc-conf-abrir" onClick={() => abrir({ id_lead: l.id, escritorio: l.escritorio, trecho: "" })}><MessagesSquare size={14} />Ver conversa</button></li>))}</ul>
          {!leads.length && <p className="pl-vazio">Nenhum lead aqui.</p>}{mais}
          {d.lista_total > d.lista.length && <p className="pl-sub">A lista mostra os {num(d.lista.length)} mais recentes. Escolha um escritório para ver o resto.</p>}
        </>)}
      {atual === "chegadas" && (
        <ul className="pl-jan-escs">{d.chegadas.map((c) => (
          <li key={c.texto}><div className="pl-jan-esc"><span className="pl-jan-nome">“{c.texto}”<small>{num(c.leads)} leads chegaram com esta mensagem</small></span>
            <span className="pl-div-barra" aria-hidden><i style={{ flex: c.so_primeira, background: "#e5484d" }} /><i style={{ flex: c.leads - c.so_primeira, background: "#d5dfd9" }} /></span>
            <span className="pl-jan-valor"><b className={(c.pct ?? 0) >= 50 ? "ruim" : ""}>{pct(c.pct)}</b><small>não responderam</small></span></div></li>))}
          {!d.chegadas.length && <p className="pl-vazio">Nenhuma mensagem se repetiu neste filtro.</p>}</ul>)}
    </>
  );
}

// ------------------------------------------------------------------------------------------------ gerados x assinados
interface EscAssina { id: string; nome: string; gerados: number; assinados: number; esperando: number; desistiram: number; taxa: number | null; mais_antigo: number }
interface DadosAssina extends ComPreparo {
  periodo: string; gerados: number; assinados: number; esperando: number; desistiram: number; taxa: number | null; escritorios: EscAssina[];
  lista: { id: string; nome: string | null; escritorio: string; produto: string; gerado_em: string; dias: number }[]; lista_total: number;
}

function CorpoAssinaturas({ d, escolher, escritorio, abrir }: { d: DadosAssina; escolher: (id: string) => void; escritorio: string; abrir: (x: ExemploDefeito) => void }) {
  const [aba, setAba] = useState<"escritorios" | "leads">("escritorios");
  const [leads, mais] = useVerMais(d.lista);
  const [escs, maisEscs] = useVerMais(d.escritorios);
  if (!d.gerados) return <p className="pl-vazio">Nenhum contrato gerado neste filtro.</p>;
  const atual = escritorio ? "leads" : aba;
  return (
    <>
      <p className="pl-jan-lead"><b>{num(d.gerados)}</b> contratos gerados no período.</p>
      <Divisao total={d.gerados} partes={[{ rotulo: "Assinados", n: d.assinados, cor: "#34b36b" }, { rotulo: "Esperando assinatura", n: d.esperando, cor: "#f0a23a" },
        { rotulo: "Saíram sem assinar", n: d.desistiram, cor: "#e5484d" }]} />
      <Abas<"escritorios" | "leads"> aba={atual} aoMudar={setAba} abas={[...(escritorio ? [] : [["escritorios", "Por escritório", d.escritorios.length] as ["escritorios", string, number]]), ["leads", "Quem falta assinar", d.esperando]]} />
      {atual === "escritorios" && (
        <><ul className="pl-jan-escs">{escs.map((e) => (
          <li key={e.id}><button type="button" className="pl-jan-esc" onClick={() => escolher(e.id)} title={`Ver quem falta assinar em ${e.nome}`}>
            <span className="pl-jan-nome">{e.nome}<small>{e.esperando ? `${num(e.esperando)} esperando, o mais antigo ${e.mais_antigo ? ha(e.mais_antigo) : "é de hoje"}` : "ninguém esperando"}</small></span>
            <span className="pl-div-barra" aria-hidden>{[[e.assinados, "#34b36b"], [e.esperando, "#f0a23a"], [e.desistiram, "#e5484d"]].map(([n, c]) => Number(n) > 0 && <i key={c} style={{ flex: Number(n), background: String(c) }} />)}</span>
            <span className="pl-jan-valor"><b className={(e.taxa ?? 0) < 35 ? "ruim" : ""}>{pct(e.taxa)}</b><small>{num(e.assinados)} de {num(e.gerados)} assinados</small></span>
          </button></li>))}</ul>{maisEscs}</>)}
      {atual === "leads" && (
        <>
          <ul className="pl-jan-leads">{leads.map((l) => (
            <li key={l.id}><span className="pl-jan-av" aria-hidden>{inicial(l.nome)}</span>
              <div><b>{l.nome || "Lead sem nome"}</b><small>{l.escritorio} · {l.produto} · contrato de {quando(l.gerado_em)}</small></div>
              <span className={`pl-nota ${l.dias >= 3 ? "ruim" : l.dias ? "medio" : ""}`}>esperando {l.dias ? ha(l.dias) : "desde hoje"}</span>
              <button type="button" className="lc-conf-abrir" onClick={() => abrir({ id_lead: l.id, escritorio: l.escritorio, trecho: "" })}><MessagesSquare size={14} />Ver conversa</button></li>))}</ul>
          {!leads.length && <p className="pl-vazio">Ninguém esperando. Todos assinaram ou saíram.</p>}{mais}
          {d.lista_total > d.lista.length && <p className="pl-sub">A lista mostra os {num(d.lista.length)} mais recentes de {num(d.lista_total)}. Escolha um escritório para ver os mais antigos.</p>}
        </>)}
    </>
  );
}

// ------------------------------------------------------------------------------------------------ erros da IA
interface Erro { id: string; lead: string; nome: string | null; escritorio: string; produto: string; em: string; causa: string; gravidade: string; lead_disse: string; ia_disse: string; por_que: string; como_corrigir: string; perdeu_lead: boolean; resolvido: boolean }
export interface ResumoErros {
  lidas: number; com_erro: number; erros: number; graves: number; perdeu: number; sem_erro_pct: number | null;
  causas: { causa: string; erros: number; leads: number; graves: number; perdeu: number; abertos: number }[];
  por_que_parou: { motivo: string; nome: string; n: number; pct: number | null }[];
}
interface DadosErros extends ComPreparo, ResumoErros { periodo: string; lista: Erro[]; lista_total: number }
const GRAV: Record<string, [string, string]> = { grave: ["Grave", "ruim"], media: ["Médio", "medio"], leve: ["Leve", ""] };

function CorpoErros({ d, abrir, recarregar, causaInicial }: { d: DadosErros; abrir: (x: ExemploDefeito, titulo: string) => void; recarregar: () => Promise<void>; causaInicial?: string }) {
  const [escolhida, setCausa] = useState(causaInicial ?? "");
  const causa = d.causas.some((c) => c.causa === escolhida) ? escolhida : "";      // trocou o período e a causa não existe nele
  const [grav, setGrav] = useState("");
  const [abertos, setAbertos] = useState(false);
  const [ocupado, setOcupado] = useState(false);
  const [lista, mais] = useVerMais(useMemo(() => d.lista.filter((e) => (!causa || e.causa === causa) && (!grav || e.gravidade === grav) && (!abertos || !e.resolvido)), [d.lista, causa, grav, abertos]));
  const marcar = async (e: Erro) => {
    setOcupado(true);
    try {
      await api("/admin/placar/erros/resolver", { metodo: "POST", corpo: { ids: [e.id], resolvido: !e.resolvido } });
      toast.success(e.resolvido ? "Reaberto." : "Marcado como corrigido.");
      await recarregar();
    } catch (x) { toast.error(`Não deu para salvar: ${(x as Error).message}`); } finally { setOcupado(false); }
  };
  if (!d.lidas && !d.erros) return <p className="pl-vazio">Nenhuma conversa deste filtro foi auditada ainda. O número aparece depois da próxima auditoria.</p>;
  return (
    <>
      <p className="pl-jan-frase">Das <b>{num(d.lidas)}</b> conversas lidas na auditoria, <b className="ruim">{num(d.com_erro)}</b> tiveram erro da IA que o lead viu. {pct(d.sem_erro_pct)} sem erro. {d.perdeu > 0 && <>Em <b>{num(d.perdeu)}</b> o erro pode ter feito perder o lead.</>}</p>
      <div className="pl-jan-causas">
        {d.causas.map((c) => (
          <button key={c.causa} type="button" aria-pressed={causa === c.causa} className={causa === c.causa ? "on" : ""} onClick={() => setCausa(causa === c.causa ? "" : c.causa)}>
            <span>{c.causa}</span><b>{num(c.erros)}</b>{c.graves > 0 && <small>{num(c.graves)} {c.graves === 1 ? "grave" : "graves"}</small>}</button>))}
      </div>
      <div className="pl-jan-cab"><h4>{causa || "Todos os erros"}</h4>
        <div className="pl-jan-filtros">
          <div className="pl-seg pl-seg-p">{[["", "Todos"], ["grave", "Graves"], ["media", "Médios"], ["leve", "Leves"]].map(([v, r]) => <button key={v} aria-pressed={grav === v} className={grav === v ? "on" : ""} onClick={() => setGrav(v)}>{r}</button>)}</div>
          <label className="pl-jan-marca"><input type="checkbox" checked={abertos} onChange={(e) => setAbertos(e.target.checked)} /> Só os não corrigidos</label>
        </div></div>
      <ul className="pl-jan-erros">{lista.map((e) => (
        <li key={e.id} className={e.resolvido ? "ok" : ""}>
          <div className="pl-jan-erro-topo"><span className={`pl-nota ${GRAV[e.gravidade]?.[1] ?? ""}`}>{GRAV[e.gravidade]?.[0] ?? e.gravidade}</span>{e.perdeu_lead && <span className="pl-nota ruim">Pode ter perdido o lead</span>}
            <b>{e.causa}</b><small>{e.nome || "Lead sem nome"} · {e.escritorio} · {quando(e.em)}</small></div>
          <dl>{e.lead_disse && <><dt>O lead</dt><dd>{e.lead_disse}</dd></>}{e.ia_disse && <><dt>A IA</dt><dd>{e.ia_disse}</dd></>}<dt>Por que é erro</dt><dd>{e.por_que}</dd>{e.como_corrigir && <><dt>Como corrigir</dt><dd>{e.como_corrigir}</dd></>}</dl>
          <div className="pl-jan-erro-pe">
            <button type="button" className="lc-conf-abrir" onClick={() => abrir({ id_lead: e.lead, escritorio: e.escritorio, trecho: e.ia_disse, enviada_em: e.em }, e.causa)}><MessagesSquare size={14} />Ver na conversa</button>
            <button type="button" className="btn sm ghost" disabled={ocupado} onClick={() => void marcar(e)}>{e.resolvido ? <><RotateCcw size={14} /> Reabrir</> : <><Check size={14} /> Corrigido</>}</button>
          </div>
        </li>))}</ul>
      {!lista.length && <p className="pl-vazio">Nenhum erro com esses filtros.</p>}{mais}
    </>
  );
}

export function JanelaDoPlacar({ qual, filtros, aoFechar, nomeEscritorio, causa }: {
  qual: QualJanela; filtros: FiltrosDaJanela; aoFechar: () => void; nomeEscritorio: (id: string) => string; causa?: string;
}) {
  const [conversa, setConversa] = useState<{ exemplo: ExemploDefeito; titulo: string } | null>(null);
  const abrir = (exemplo: ExemploDefeito, titulo = "Conversa do lead") => setConversa({ exemplo, titulo });
  const comum = { filtros, aoFechar, nomeEscritorio };
  return (
    <>
      {qual === "primeira-mensagem" && <Moldura<DadosPrimeira> qual={qual} titulo="Leads que mandaram só a 1ª mensagem" {...comum}>
        {(d, escolher, escritorio) => <CorpoPrimeira d={d} escolher={escolher} escritorio={escritorio} abrir={abrir} />}</Moldura>}
      {qual === "assinaturas" && <Moldura<DadosAssina> qual={qual} titulo="Contratos gerados e assinados" {...comum}>
        {(d, escolher, escritorio) => <CorpoAssinaturas d={d} escolher={escolher} escritorio={escritorio} abrir={abrir} />}</Moldura>}
      {qual === "erros" && <Moldura<DadosErros> qual={qual} titulo="Erros da IA (auditoria das conversas)" {...comum}>
        {(d, _escolher, _esc, recarregar) => <CorpoErros d={d} abrir={abrir} recarregar={recarregar} causaInicial={causa} />}</Moldura>}
      {conversa && <ConversaDoDefeito exemplo={conversa.exemplo} defeito={conversa.titulo} ocupado={false} aoFechar={() => setConversa(null)} />}
    </>
  );
}
