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
      <DialogContent className="pl-jan max-w-4xl w-[calc(100vw-24px)] max-h-[88vh] overflow-y-auto">
        <DialogTitle>{titulo}</DialogTitle>
        <div className="pl-jan-filtros">
          <FiltroPeriodo valor={f.periodo} aoMudar={(periodo) => setF({ ...f, periodo })} />
          {f.escritorio && (
            <button type="button" className="btn sm" onClick={() => setF({ ...f, escritorio: "" })}><ArrowLeft size={14} /> {nomeEscritorio(f.escritorio)}: ver todos</button>
          )}
        </div>
        {erro && !buscando ? <p className="pl-jan-erro">Não deu para buscar: {erro} <button type="button" className="btn sm" onClick={() => void recarregar()}>Tentar de novo</button></p> : null}
        {!dados || dados.preparando ? (!erro && <Buscando texto={dados?.preparando ? "O servidor acabou de subir e está lendo a base. Abre sozinho em instantes…" : "Buscando os dados…"} />) : (
          <div className={buscando || erro ? "pl-velho" : ""} aria-busy={buscando}>
            {buscando && <Buscando texto="Buscando os dados deste filtro…" />}
            {children(dados, (id) => setF({ ...f, escritorio: id }), f.escritorio, recarregar)}
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}

function Faixa({ itens }: { itens: { rotulo: string; n: number; pct?: number | null; cor: string; dica?: string }[] }) {
  return (
    <div className="pl-jan-nums">
      {itens.map((i) => (
        <div key={i.rotulo} title={i.dica}><span><i style={{ background: i.cor }} />{i.rotulo}</span><b>{num(i.n)}</b><small>{i.pct === undefined ? "" : pct(i.pct)}</small></div>
      ))}
    </div>
  );
}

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
  const [faixa, setFaixa] = useState<"so_primeira" | "ate_tres">("so_primeira");
  const [leads, mais] = useVerMais(useMemo(() => d.lista.filter((l) => l.faixa === faixa), [d.lista, faixa]));
  const [escs, maisEscs] = useVerMais(d.escritorios);
  const copiar = async (e: EscPrimeira) => {
    try { await navigator.clipboard.writeText(recado(e, d.periodo)); toast.success("Resumo copiado. É só colar na conversa com o escritório."); }
    catch { toast.error("O navegador não deixou copiar."); }
  };
  if (!d.leads) return <p className="pl-vazio">Nenhum lead novo atendido pela IA neste filtro.</p>;
  return (
    <>
      <p className="pl-jan-frase">De <b>{num(d.leads)}</b> leads novos que a IA atendeu, <b className="ruim">{num(d.so_primeira)} ({pct(d.so_primeira_pct)})</b> mandaram
        só a primeira mensagem e não escreveram mais nada.{d.no_prazo > 0 && ` ${num(d.no_prazo)} deles chegaram há menos de 24 h e ainda podem responder.`}</p>
      <Faixa itens={[
        { rotulo: "Só a 1ª mensagem", n: d.so_primeira, pct: d.so_primeira_pct, cor: "#e5484d", dica: "Nada depois da primeira resposta da IA" },
        { rotulo: "Pararam em até 3", n: d.ate_tres, pct: d.ate_tres_pct, cor: "#f59e0b", dica: "Responderam a IA uma ou duas vezes e pararam" },
        { rotulo: "Seguiram conversando", n: d.seguiram, pct: (100 * d.seguiram) / d.leads, cor: "#16a34a", dica: "Responderam a IA três vezes ou mais" },
        { rotulo: "Ainda no SDR", n: d.sdr, pct: d.sdr_pct, cor: "#3b82f6", dica: "Estão na etapa inicial agora" }]} />
      {!escritorio && (
        <section><h4>Em qual escritório</h4>
          <div className="pl-tabela-wrap"><table className="pl-tabela">
            <thead><tr><th>Escritório</th><th>Leads</th><th>Só a 1ª mensagem</th><th>Até 3</th><th>Seguiram</th><th>Ainda no SDR</th><th aria-label="Copiar" /></tr></thead>
            <tbody>{escs.map((e) => (
              <tr key={e.id}>
                <td><button type="button" className="pl-link" onClick={() => escolher(e.id)}>{e.nome}</button></td><td>{num(e.leads)}</td>
                <td><span className={`pl-nota ${(e.so_primeira_pct ?? 0) >= 50 ? "ruim" : (e.so_primeira_pct ?? 0) >= 35 ? "medio" : "bom"}`}>{num(e.so_primeira)} · {pct(e.so_primeira_pct)}</span></td>
                <td>{num(e.ate_tres)}</td><td>{num(e.seguiram)}</td><td>{num(e.sdr)} · {pct(e.sdr_pct)}</td>
                <td><button type="button" className="btn sm ghost" onClick={() => void copiar(e)} title="Copiar o resumo para mandar ao escritório" aria-label={`Copiar o resumo de ${e.nome}`}><Copy size={14} /></button></td>
              </tr>))}</tbody>
          </table></div>{maisEscs}
        </section>
      )}
      {escritorio && d.escritorios[0] && <button type="button" className="btn sm" onClick={() => void copiar(d.escritorios[0])}><Copy size={14} /> Copiar resumo para o escritório</button>}
      <div className="pl-jan-duas">
        {d.chegadas.length > 0 && (
          <section><h4>Com que mensagem eles chegam</h4>
            <ul className="pl-jan-lista">{d.chegadas.map((c) => <li key={c.texto}><span title={c.texto}>“{c.texto}”</span><b>{num(c.leads)}</b><small>{pct(c.pct)} não respondeu</small></li>)}</ul>
          </section>)}
        {d.por_origem.length > 0 && (
          <section><h4>De onde vieram</h4>
            <ul className="pl-jan-lista">{d.por_origem.map((o) => <li key={o.nome}><span>{o.nome}</span><b>{num(o.leads)}</b><small>{pct(o.pct)} não respondeu</small></li>)}</ul>
          </section>)}
      </div>
      <section>
        <div className="pl-jan-cab"><h4>Os leads</h4>
          <div className="pl-seg pl-seg-p" role="tablist">
            {([["so_primeira", "Só a 1ª mensagem"], ["ate_tres", "Até 3"]] as const).map(([v, r]) => (
              <button key={v} role="tab" aria-selected={faixa === v} className={faixa === v ? "on" : ""} onClick={() => setFaixa(v)}>{r}</button>))}
          </div></div>
        <ul className="pl-jan-leads">{leads.map((l) => (
          <li key={l.id}>
            <div><b>{l.nome || "Lead sem nome"}</b><small>{l.escritorio} · chegou {quando(l.chegou_em)} · {l.etapa}{l.no_prazo ? " · ainda no prazo" : ""}</small>
              {l.abertura && <q>{l.abertura}</q>}</div>
            <button type="button" className="lc-conf-abrir" onClick={() => abrir({ id_lead: l.id, escritorio: l.escritorio, trecho: "" })}><MessagesSquare size={14} />Ver conversa</button>
          </li>))}</ul>
        {!leads.length && <p className="pl-vazio">Nenhum lead aqui.</p>}{mais}
        {d.lista_total > d.lista.length && <p className="pl-sub">A lista mostra os {num(d.lista.length)} mais recentes. Escolha um escritório para ver o resto.</p>}
      </section>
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
  const [leads, mais] = useVerMais(d.lista);
  const [escs, maisEscs] = useVerMais(d.escritorios);
  if (!d.gerados) return <p className="pl-vazio">Nenhum contrato gerado neste filtro.</p>;
  return (
    <>
      <p className="pl-jan-frase">Dos <b>{num(d.gerados)}</b> contratos gerados no período, <b>{num(d.assinados)} ({pct(d.taxa)})</b> já foram assinados e <b className="ruim">{num(d.esperando)}</b> esperam a assinatura.</p>
      <Faixa itens={[{ rotulo: "Gerados", n: d.gerados, cor: "#8b5cf6" }, { rotulo: "Assinados", n: d.assinados, pct: d.taxa, cor: "#16a34a" },
        { rotulo: "Esperando", n: d.esperando, pct: (100 * d.esperando) / d.gerados, cor: "#f59e0b" }, { rotulo: "Saíram depois", n: d.desistiram, pct: (100 * d.desistiram) / d.gerados, cor: "#e5484d" }]} />
      {!escritorio && (
        <section><h4>Por escritório</h4>
          <div className="pl-tabela-wrap"><table className="pl-tabela">
            <thead><tr><th>Escritório</th><th>Gerados</th><th>Assinados</th><th>Assinatura</th><th>Esperando</th><th>Mais antigo</th></tr></thead>
            <tbody>{escs.map((e) => (
              <tr key={e.id}><td><button type="button" className="pl-link" onClick={() => escolher(e.id)}>{e.nome}</button></td><td>{num(e.gerados)}</td><td className="verde">{num(e.assinados)}</td>
                <td><span className={`pl-nota ${(e.taxa ?? 0) >= 60 ? "bom" : (e.taxa ?? 0) >= 35 ? "medio" : "ruim"}`}>{pct(e.taxa)}</span></td><td>{num(e.esperando)}</td>
                <td>{e.esperando ? (e.mais_antigo ? `há ${e.mais_antigo} ${e.mais_antigo === 1 ? "dia" : "dias"}` : "hoje") : "–"}</td></tr>))}</tbody>
          </table></div>{maisEscs}
        </section>)}
      <section><h4>Quem falta assinar</h4>
        <ul className="pl-jan-leads">{leads.map((l) => (
          <li key={l.id}><div><b>{l.nome || "Lead sem nome"}</b><small>{l.escritorio} · {l.produto} · contrato de {quando(l.gerado_em)}{l.dias ? ` (há ${l.dias} ${l.dias === 1 ? "dia" : "dias"})` : ""}</small></div>
            <button type="button" className="lc-conf-abrir" onClick={() => abrir({ id_lead: l.id, escritorio: l.escritorio, trecho: "" })}><MessagesSquare size={14} />Ver conversa</button></li>))}</ul>
        {!leads.length && <p className="pl-vazio">Ninguém esperando. Todos assinaram ou saíram.</p>}{mais}
        {d.lista_total > d.lista.length && <p className="pl-sub">A lista mostra os {num(d.lista.length)} mais recentes de {num(d.lista_total)}. Escolha um escritório para ver os mais antigos.</p>}
      </section>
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
