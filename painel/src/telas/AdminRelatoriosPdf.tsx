// Superadmin > Configurações > Relatório de tráfego pago (dono, 27/12): escolher a conta e o período, gerar o PDF, revisar os
// textos com a prévia ao lado, fechar e mandar no grupo do cliente. A moldura serve para todo tipo de app/relatorio_pdf/tipos.py;
// cada tipo traz só o editor dos textos dele (EDITORES). Nada vai para o cliente sem alguém da equipe fechar o relatório.
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Link, useSearchParams } from "react-router-dom";
import { ArrowLeft, CalendarClock, Check, ChevronDown, Copy, Download, ExternalLink, FileText, Lock, LockOpen, RefreshCw, Save, Search, Send, Sparkles, Trash2 } from "lucide-react";
import { api, enviar, ErroApi, quando } from "../api";
import { Alerta, Interruptor, Modal, useAcao, useAvisar, useCarregar, useConfirmar } from "../componentes/ui";
import { emTexto, ProvedorTextos, trocarCaminho, type Caminho } from "./relatorioPdfTextos";
import { TextosDoTrafego } from "./RelatorioTrafegoTextos";
import "./adminRelatorioDiario.css";
import "./adminRelatoriosPdf.css";

type Situacao = "na_fila" | "gerando" | "aguardando_analise" | "para_revisar" | "pronto" | "erro";
type Envio = { situacao: string; erro: string | null; incerto?: boolean; automatico: boolean; nome_grupo: string | null; criado_em: string; quem?: string | null };
type Item = {
  id: string; id_escritorio: string; escritorio: string; tipo: string; de: string; ate: string; investimento: number | null; situacao: Situacao;
  etapa: string | null; feito: number | null; total: number | null; erro: string | null; versao: number; pdf_em_dia: boolean; pdf_arquivado: boolean; pdf_erro: string | null; paginas: number | null;
  resumo: { leads: number; qualificados: number; contratos: number; conversao: number | null } | null;
  analise_por: "regras" | "claude" | "equipe" | null; automatico: boolean; criado_em: string; fechado_em: string | null; quem?: string | null; ultimo_envio?: Envio | null;
};
type Conta = { id: string; nome: string; id_grupo: string | null; nome_grupo: string | null; leads_7_dias: number };
type Sabado = { gerar_sabado: boolean; enviar_sabado: boolean; hora_envio: number };
type Tela = {
  relatorios: Item[]; contas: Conta[]; config: Sabado; situacoes: Record<Situacao, string>; max_dias: number; hoje: string;
  tipos: { codigo: string; nome: string }[]; semana: { de: string; ate: string }; gera_pdf: boolean;
};
type Conferencia = { problemas: string[]; avisos: string[]; numeros: string[] };
type Aberto = Item & { id_grupo: string | null; nome_grupo: string | null; analise: any; tela: any; conferencia: Conferencia | null; anterior: any; envios: Envio[] };

const BASE = "/admin/relatorios-pdf";
const EDITORES: Record<string, (p: { tela: any; anterior: any }) => ReactNode> = { trafego: TextosDoTrafego };
const COR: Record<Situacao, string> = { na_fila: "", gerando: "", aguardando_analise: "tipo", para_revisar: "tipo", pronto: "ok", erro: "erro" };
const QUEM_ESCREVEU = { regras: "Textos automáticos", claude: "Análise do Claude", equipe: "Editado pela equipe" };
const POUCOS_LEADS = 15;

const diaBr = (d: string) => `${d.slice(8, 10)}/${d.slice(5, 7)}`;
const periodo = (r: { de: string; ate: string }) => `${diaBr(r.de)} a ${diaBr(r.ate)}`;
const andar = (dia: string, n: number) => { const d = new Date(`${dia}T12:00:00Z`); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
const dias = (de: string, ate: string) => Math.round((Date.parse(`${ate}T12:00:00Z`) - Date.parse(`${de}T12:00:00Z`)) / 86_400_000) + 1;
const pct = (v: number | null) => (v == null ? "—" : `${String(v).replace(".", ",")}%`);
const contratos = (n: number) => `${n} contrato${n === 1 ? "" : "s"}`;
const normal = (t: string) => t.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
const calculando = (r: Item) => r.situacao === "na_fila" || r.situacao === "gerando";
const imprimindo = (r: Item) => !calculando(r) && r.situacao !== "erro" && !r.pdf_em_dia && !r.pdf_arquivado && !r.pdf_erro;

/** "1.500,50", "1500.50" e "R$ 1500" viram número. Um ponto só, com um ou dois algarismos no fim, é centavo. */
const lerReais = (texto: string): number | null => {
  const limpo = texto.replace(/[^\d,.]/g, "");
  if (!texto.trim()) return null;
  const centavos = limpo.match(/[.,](\d{1,2})$/)?.[1];
  const inteiro = (centavos === undefined ? limpo : limpo.slice(0, -centavos.length - 1)).replace(/[.,]/g, "");
  return inteiro || centavos ? Number(`${inteiro || 0}.${centavos ?? 0}`) : NaN;
};
const emReais = (v: number) => v.toLocaleString("pt-BR", { style: "currency", currency: "BRL" });

/** O pedido que a equipe leva para o Claude Code (conta interna). A skill mora no projeto, então o pedido diz onde ela está. */
const pedidoAoClaude = (r?: Item) => "No projeto \"IA de atendimento\", rode git fetch e siga a skill relatorio-trafego do origin/main (.claude/skills/relatorio-trafego/SKILL.md) para analisar "
  + (r ? `o relatório ${r.id} (${r.escritorio}, ${periodo(r)}).` : "todos os relatórios de tráfego que estão aguardando o Claude.");

function useRepetir(ligado: boolean, ms: number, fn: () => void) {
  const atual = useRef(fn);
  atual.current = fn;
  useEffect(() => {
    if (!ligado) return;
    const t = window.setInterval(() => { if (!document.hidden) atual.current(); }, ms);
    return () => window.clearInterval(t);
  }, [ligado, ms]);
}

function BotoesDoClaude({ relatorio }: { relatorio?: Item }) {
  const avisar = useAvisar();
  const pedido = pedidoAoClaude(relatorio);
  const copiar = () => navigator.clipboard.writeText(pedido).then(() => avisar("Pedido copiado. Cole no Claude Code."), () => avisar(pedido, "bad"));
  return (
    <span className="rp-claude-botoes">
      <a className="btn pri" href={`claude://code/new?q=${encodeURIComponent(pedido)}`}><Sparkles size={15} />Analisar com o Claude</a>
      <button type="button" className="btn" onClick={copiar} title="Copiar o pedido para colar no Claude Code"><Copy size={14} />Copiar pedido</button>
    </span>
  );
}

// ------------------------------------------------------------------------------------------------ a seção
export function SecaoRelatoriosPdf({ tipo }: { tipo: string }) {
  const [busca, setBusca] = useSearchParams();
  const aberto = busca.get("abrir");
  const { dados, erro, recarregar, setDados } = useCarregar<Tela>(BASE, [], { guardar: false });
  const { ocupado, executar } = useAcao();
  const [confirmar, janela] = useConfirmar();
  const [sabado, setSabado] = useState(false);
  const itens = useMemo(() => (dados?.relatorios ?? []).filter((r) => r.tipo === tipo), [dados, tipo]);
  const abrir = useCallback((id: string | null) => setBusca((b) => { const n = new URLSearchParams(b); if (id) n.set("abrir", id); else n.delete("abrir"); return n; }, { replace: !id }), [setBusca]);
  const reler = useCallback(async () => {
    const r = await api<{ relatorios: Item[] }>(`${BASE}?leve=true`).catch(() => null);
    if (r) setDados((d) => d && { ...d, relatorios: r.relatorios });
  }, [setDados]);
  useRepetir(!aberto && itens.some((r) => calculando(r) || imprimindo(r)), 3500, () => void reler());

  if (!dados) return <div className="cfg-carregando">{erro ? <Alerta tipo="bad" titulo="Não deu para abrir os relatórios">{erro}</Alerta> : "Carregando…"}</div>;
  const esperando = itens.filter((r) => r.situacao === "aguardando_analise");
  const gerarSemana = async () => {
    if (!await confirmar({ titulo: `Gerar o relatório de ${periodo(dados.semana)} de todas as contas?`, confirmar: "Gerar todos",
      texto: "Entra na fila uma conta por vez: as ativas que receberam lead de anúncio nessa semana e ainda não têm o relatório dela. Nada é enviado ao cliente." })) return;
    const r = await executar(() => enviar<{ criados: number }>(`${BASE}/semana`, { tipo }));
    if (r) { await executar(async () => r, r.criados ? `${r.criados} relatório${r.criados === 1 ? "" : "s"} na fila.` : "Todas as contas com anúncio já têm o relatório dessa semana."); void reler(); }
  };

  return (
    <>
      {janela}
      {!dados.gera_pdf && <Alerta tipo="warn" titulo="Este servidor ainda não gera o arquivo PDF">
        O relatório abre na prévia. Para ter o PDF, abra a prévia em outra aba e use Imprimir, Salvar como PDF.</Alerta>}
      <Gerar tela={dados} tipo={tipo} aoGerar={(r) => { setDados((d) => d && { ...d, relatorios: [r, ...d.relatorios] }); abrir(r.id); }} />

      <section className="cfg-bloco">
        <div className="rp-lista-topo">
          <h2 className="cfg-bloco-tit">Relatórios</h2>
          <span className="cfg-botoes">
            <button className="btn" disabled={ocupado} onClick={() => void gerarSemana()}><FileText size={15} />Gerar os da semana</button>
            <button className="btn" onClick={() => setSabado(true)}><CalendarClock size={15} />Sábado
              <span className={`rd-pill ${dados.config.gerar_sabado ? "ok" : ""}`}>{dados.config.enviar_sabado ? "gera e envia" : dados.config.gerar_sabado ? "gera" : "desligado"}</span></button>
          </span>
        </div>
        {esperando.length > 0 && (
          <div className="rp-claude">
            <div><b>{esperando.length === 1 ? "1 relatório espera" : `${esperando.length} relatórios esperam`} a análise do Claude</b>
              <p>O PDF já sai com textos automáticos. O Claude vê os anúncios e lê as conversas para escrever a análise de cada cliente.</p></div>
            <BotoesDoClaude />
          </div>
        )}
        {itens.length ? <Lista itens={itens} situacoes={dados.situacoes} aoAbrir={abrir} />
          : <p className="cfg-bloco-txt">Nenhum relatório ainda. Escolha a conta e o período acima.</p>}
      </section>

      {sabado && <JanelaSabado config={dados.config} confirmar={confirmar} aoFechar={() => setSabado(false)} aoSalvar={(config) => { setDados((d) => d && { ...d, config }); setSabado(false); }} />}
      {aberto && <Mesa key={aberto} id={aberto} situacoes={dados.situacoes} confirmar={confirmar} aoFechar={() => { abrir(null); void recarregar(); }} />}
    </>
  );
}

// ------------------------------------------------------------------------------------------------ gerar
function EscolherConta({ contas, valor, aoEscolher }: { contas: Conta[]; valor: string | null; aoEscolher: (id: string) => void }) {
  const [aberto, setAberto] = useState(false);
  const [texto, setTexto] = useState("");
  const caixa = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!aberto) return;
    const fora = (e: MouseEvent) => { if (!caixa.current?.contains(e.target as Node)) setAberto(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setAberto(false); };
    document.addEventListener("mousedown", fora);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", fora); document.removeEventListener("keydown", esc); };
  }, [aberto]);
  const atual = contas.find((c) => c.id === valor);
  const lista = contas.filter((c) => normal(c.nome).includes(normal(texto.trim())));
  const escolher = (id: string) => { aoEscolher(id); setAberto(false); setTexto(""); };
  return (
    <div className="cfg-sel" ref={caixa}>
      <button type="button" className={`cfg-gatilho ${aberto ? "aberto" : ""}`} aria-haspopup="listbox" aria-expanded={aberto} onClick={() => setAberto((v) => !v)}>
        <span className={atual ? "cfg-gatilho-txt" : "cfg-gatilho-txt vazio"}>{atual?.nome ?? "Escolha a conta"}</span><ChevronDown size={16} className="cfg-gatilho-seta" />
      </button>
      {aberto && (
        <div className="cfg-painel" role="listbox">
          <div className="cfg-busca"><Search size={15} /><input autoFocus value={texto} onChange={(e) => setTexto(e.target.value)} placeholder={`Buscar entre ${contas.length} contas…`}
            onKeyDown={(e) => { if (e.key === "Enter" && lista[0]) escolher(lista[0].id); }} /></div>
          <div className="cfg-lista-op">
            {lista.map((c) => (
              <button key={c.id} type="button" role="option" aria-selected={c.id === valor} className={`cfg-op ${c.id === valor ? "on" : ""}`} onClick={() => escolher(c.id)}>
                <span className="cfg-op-nome">{c.nome}</span><small className="rp-op-leads">{c.leads_7_dias ? `${c.leads_7_dias} leads em 7 dias` : "sem anúncio em 7 dias"}</small>
                {c.id === valor && <Check size={15} className="cfg-op-ok" />}
              </button>
            ))}
            {!lista.length && <div className="cfg-op-vazio">Nenhuma conta com "{texto}".</div>}
          </div>
        </div>
      )}
    </div>
  );
}

function Gerar({ tela, tipo, aoGerar }: { tela: Tela; tipo: string; aoGerar: (r: Item) => void }) {
  const { ocupado, executar } = useAcao();
  const [conta, setConta] = useState<string | null>(null);
  const [modo, setModo] = useState<"semana" | "7" | "15" | "30" | "datas">("semana");
  const ontem = andar(tela.hoje, -1);
  const [datas, setDatas] = useState(tela.semana);
  const p = modo === "semana" ? tela.semana : modo === "datas" ? datas : { de: andar(ontem, 1 - Number(modo)), ate: ontem };
  const [gasto, setGasto] = useState("");
  const investimento = lerReais(gasto);
  const total = p.de && p.ate ? dias(p.de, p.ate) : 0;
  const motivo = !p.de || !p.ate ? "Escolha as duas datas." : total < 1 ? "O último dia vem antes do primeiro." : p.ate > tela.hoje ? "O período não pode passar de hoje."
    : total > tela.max_dias ? `Escolha no máximo ${tela.max_dias} dias.` : investimento !== null && !(investimento > 0) ? "Confira o valor investido." : null;
  const escolhida = tela.contas.find((c) => c.id === conta);
  const gerar = async () => {
    const r = await executar(() => enviar<Item>(BASE, { id_escritorio: conta, tipo, de: p.de, ate: p.ate, investimento }));
    if (r) { setGasto(""); aoGerar(r); }
  };
  return (
    <section className="cfg-bloco">
      <h2 className="cfg-bloco-tit">Gerar relatório</h2>
      <p className="cfg-bloco-txt">Escolha a conta e os dias. O PDF fica pronto em um ou dois minutos e nada vai para o cliente.</p>
      <div className="rp-form">
        <div className="cfg-campo"><span>Conta</span><EscolherConta contas={tela.contas} valor={conta} aoEscolher={setConta} /></div>
        <div className="cfg-campo rp-periodo"><span>Período</span>
          <div className="seg" role="group" aria-label="Período">
            {([["semana", "Última semana"], ["7", "7 dias"], ["15", "15 dias"], ["30", "30 dias"], ["datas", "Escolher"]] as const).map(([codigo, nome]) => (
              <button key={codigo} type="button" className={modo === codigo ? "on" : ""} aria-pressed={modo === codigo} onClick={() => { if (codigo === "datas") setDatas(p); setModo(codigo); }}>{nome}</button>))}
          </div>
          {modo === "datas" ? (
            <div className="rp-datas">
              <input type="date" className="inp" aria-label="Primeiro dia" max={tela.hoje} value={datas.de} onChange={(e) => setDatas({ ...datas, de: e.target.value })} />
              <span>até</span>
              <input type="date" className="inp" aria-label="Último dia" max={tela.hoje} value={datas.ate} onChange={(e) => setDatas({ ...datas, ate: e.target.value })} />
            </div>
          ) : <small className="rp-nota">{diaBr(p.de)} a {diaBr(p.ate)}{modo === "semana" ? ", de sábado a sexta" : ""}</small>}
        </div>
        <label className="cfg-campo rp-gasto"><span>Investido no Meta (opcional)</span>
          <input className="inp" inputMode="decimal" placeholder="R$ no período" value={gasto} onChange={(e) => setGasto(e.target.value)} />
          <small className="rp-nota">{investimento ? `Vai entrar ${emReais(investimento)}.` : "Com o valor, sai o custo por lead e por contrato."}</small></label>
      </div>
      {escolhida && escolhida.leads_7_dias < POUCOS_LEADS && total <= 7 && <p className="rp-aviso">Esta conta recebeu {escolhida.leads_7_dias} lead{escolhida.leads_7_dias === 1 ? "" : "s"} de anúncio
        nos últimos 7 dias. Com tão pouco, quase tudo sai como “Cedo para dizer”: prefira 15 ou 30 dias.</p>}
      <button className="btn pri" disabled={ocupado || !conta || Boolean(motivo)} onClick={() => void gerar()}><FileText size={15} />Gerar relatório</button>
      {motivo && <span className="rp-motivo">{motivo}</span>}
    </section>
  );
}

// ------------------------------------------------------------------------------------------------ a lista, por período
function andamento(r: Item): string {
  if (r.situacao === "na_fila") return "Na fila";
  return `${r.etapa ?? "Começando"}${r.total ? ` ${r.feito ?? 0} de ${r.total}` : "…"}`;
}

function Lista({ itens, situacoes, aoAbrir }: { itens: Item[]; situacoes: Record<Situacao, string>; aoAbrir: (id: string) => void }) {
  const grupos = useMemo(() => {
    const m = new Map<string, Item[]>();
    for (const r of itens) m.set(`${r.ate}|${r.de}`, [...(m.get(`${r.ate}|${r.de}`) ?? []), r]);
    return [...m.values()].sort((a, b) => b[0].ate.localeCompare(a[0].ate) || b[0].de.localeCompare(a[0].de));
  }, [itens]);
  return (
    <div className="rp-grupos">
      {grupos.map((g) => (
        <div key={g[0].id}>
          <div className="rp-grupo-tit">{periodo(g[0])}<small>{dias(g[0].de, g[0].ate)} dias · {g.length} relatório{g.length === 1 ? "" : "s"}</small></div>
          <div className="rp-linhas">
            {g.map((r) => (
              <button key={r.id} type="button" className="rp-linha" onClick={() => aoAbrir(r.id)}>
                <span className="rp-linha-nome"><b>{r.escritorio}</b><small>{r.automatico ? "Gerado no sábado" : r.quem ?? "Equipe"} · {quando(r.criado_em)}</small></span>
                <span className="rp-linha-num">{r.resumo ? <><b>{r.resumo.leads}</b> leads · <b>{contratos(r.resumo.contratos)}</b> · {pct(r.resumo.conversao)}</>
                  : calculando(r) ? andamento(r) : r.erro ?? ""}</span>
                <span className="rp-linha-pe">
                  {r.analise_por && !calculando(r) && <small>{QUEM_ESCREVEU[r.analise_por]}</small>}
                  {r.ultimo_envio && <small className={r.ultimo_envio.situacao === "erro" ? "erro" : ""}>{r.ultimo_envio.situacao === "erro" ? "O envio falhou" : `Enviado ${quando(r.ultimo_envio.criado_em)}`}</small>}
                  <span className={`rd-pill ${COR[r.situacao]}`}>{imprimindo(r) ? "Imprimindo" : situacoes[r.situacao]}</span>
                </span>
              </button>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ o sábado
function JanelaSabado({ config, confirmar, aoFechar, aoSalvar }: { config: Sabado; confirmar: ReturnType<typeof useConfirmar>[0]; aoFechar: () => void; aoSalvar: (c: Sabado) => void }) {
  const [c, setC] = useState(config);
  const { ocupado, executar } = useAcao();
  const salvar = async () => {
    if (c.enviar_sabado && !config.enviar_sabado && !await confirmar({ titulo: "Ligar o envio de sábado?", confirmar: "Ligar o envio",
      texto: <>Todo sábado, a partir das <b>{c.hora_envio}h</b>, cada relatório <b>fechado pela equipe</b> vai para o grupo do cliente, um por vez. O que não estiver fechado não sai.</> })) return;
    const r = await executar(() => enviar<Sabado>(`${BASE}/config`, c, "PUT"), "Sábado salvo.");
    if (r) aoSalvar(r);
  };
  return (
    <Modal titulo="Relatórios no sábado" largura={560} aoFechar={aoFechar} texto="A semana vai de sábado a sexta. O relatório sai no sábado seguinte."
      rodape={<><button className="btn" onClick={aoFechar}>Cancelar</button><button className="btn pri" disabled={ocupado} onClick={() => void salvar()}>Salvar</button></>}>
      <div className="rp-sabado">
        <div><span><b>Gerar sozinho</b><small>De madrugada, o relatório da semana de cada conta com lead de anúncio. Fica esperando a revisão.</small></span>
          <Interruptor ligado={c.gerar_sabado} rotulo="Gerar os relatórios no sábado" aoMudar={(v) => setC({ ...c, gerar_sabado: v })} /></div>
        <div><span><b>Enviar sozinho no grupo do cliente</b><small>Só os que a equipe já fechou, um por vez, e uma vez cada.</small></span>
          <Interruptor ligado={c.enviar_sabado} rotulo="Enviar os relatórios fechados no sábado" aoMudar={(v) => setC({ ...c, enviar_sabado: v })} /></div>
        <label className="cfg-campo"><span>Enviar a partir das</span>
          <select className="inp" value={c.hora_envio} onChange={(e) => setC({ ...c, hora_envio: Number(e.target.value) })}>
            {Array.from({ length: 14 }, (_, i) => i + 7).map((h) => <option key={h} value={h}>{String(h).padStart(2, "0")}h</option>)}</select></label>
      </div>
    </Modal>
  );
}

// ------------------------------------------------------------------------------------------------ o relatório aberto
const LARGURA_DA_PAGINA = 842;

/** A página do relatório, com animação, reduzida para caber na coluna. Ao salvar um texto ela recarrega e volta para o mesmo ponto. */
function Previa({ id, versao }: { id: string; versao: number }) {
  const caixa = useRef<HTMLDivElement>(null);
  const quadro = useRef<HTMLIFrameElement>(null);
  const y = useRef(0);
  const [medida, setMedida] = useState({ l: 0, a: 0 });
  const [aberta, setAberta] = useState(0);              // a versão que já apareceu
  useEffect(() => {
    if (!caixa.current) return;
    const o = new ResizeObserver(([x]) => setMedida({ l: x.contentRect.width, a: x.contentRect.height }));
    o.observe(caixa.current);
    const ouvir = (e: MessageEvent) => { if (e.source !== quadro.current?.contentWindow) return;
      if (typeof e.data?.relatorioY === "number") y.current = e.data.relatorioY;
      if (e.data?.relatorioPronto) setAberta(Number(quadro.current?.dataset.versao)); };
    window.addEventListener("message", ouvir);
    return () => { o.disconnect(); window.removeEventListener("message", ouvir); };
  }, []);
  const escala = Math.min(1, medida.l / LARGURA_DA_PAGINA) || 1;
  const endereco = useMemo(() => `/api${BASE}/${id}/previa?v=${versao}#y=${y.current}`, [id, versao]);
  return (
    <div className="rp-previa" ref={caixa}>
      {aberta !== versao && <p className="rp-previa-espera"><RefreshCw size={14} className="rp-gira" /> Abrindo a prévia</p>}
      {medida.l > 0 && <iframe ref={quadro} key={versao} data-versao={versao} title="Prévia do relatório" src={endereco} sandbox="allow-scripts" onLoad={() => window.setTimeout(() => setAberta((v) => Math.max(v, versao)), 5000)}
        style={{ width: Math.max(LARGURA_DA_PAGINA, medida.l), height: medida.a / escala, transform: `scale(${escala})` }} />}
    </div>
  );
}

function Mesa({ id, situacoes, confirmar, aoFechar }: { id: string; situacoes: Record<Situacao, string>; confirmar: ReturnType<typeof useConfirmar>[0]; aoFechar: () => void }) {
  const { dados: r, erro, recarregar } = useCarregar<Aberto>(`${BASE}/${id}`, [], { guardar: false });
  const { ocupado, executar } = useAcao();
  const avisar = useAvisar();
  const [texto, setTexto] = useState<any>(null);
  const [salvo, setSalvo] = useState<any>(null);
  const [conferido, setConferido] = useState<Conferencia>({ problemas: [], avisos: [], numeros: [] });
  const [outra, setOutra] = useState(false);              // chegou outra versão enquanto havia texto não salvo aqui
  const [popup, setPopup] = useState<"enviar" | "refazer" | null>(null);
  const [lado, setLado] = useState<"previa" | "textos">("previa");
  const versao = useRef(0);
  const painel = useRef<HTMLDivElement>(null);
  const sujo = texto !== null && texto !== salvo;
  const travado = r?.situacao === "pronto";
  useRepetir(Boolean(r && (calculando(r) || imprimindo(r))), 2500, () => void recarregar());

  const carregar = useCallback((novo: Aberto) => {
    versao.current = novo.versao;
    setTexto(novo.analise); setSalvo(novo.analise); setOutra(false);
    setConferido(novo.conferencia ?? { problemas: [], avisos: [], numeros: [] });
  }, []);
  useEffect(() => {
    if (!r?.analise || r.versao <= versao.current) return;      // logo depois de salvar, "r" ainda é a versão de antes
    if (sujo) setOutra(true); else carregar(r);
  }, [r, sujo, carregar]);
  useEffect(() => {
    const sair = (e: BeforeUnloadEvent) => { if (sujo) e.preventDefault(); };
    window.addEventListener("beforeunload", sair);
    return () => window.removeEventListener("beforeunload", sair);
  }, [sujo]);

  const mudar = useCallback((caminho: Caminho, valor: unknown) => {
    setTexto((t: any) => trocarCaminho(t, caminho, valor));
    const onde = emTexto(caminho);
    setConferido((c) => ({ ...c, problemas: c.problemas.filter((p) => !p.startsWith(`${onde}:`)) }));      // corrigiu: o aviso sai até conferir de novo
  }, []);
  const mostrarErro = (e: unknown) => {
    const corpo = e instanceof ErroApi && e.status === 422 ? (e.corpo as Partial<Conferencia> | undefined) : undefined;
    if (corpo?.problemas) {
      setConferido({ problemas: corpo.problemas, avisos: corpo.avisos ?? [], numeros: corpo.numeros ?? [] });
      setLado("textos");
      window.setTimeout(() => painel.current?.querySelector(".rp-campo-erro")?.scrollIntoView({ block: "center", behavior: "smooth" }), 60);
    }
    avisar((e as Error).message, "bad");
  };
  const gravar = async (novo: any): Promise<boolean> => {
    try {
      const x = await enviar<{ versao: number } & Conferencia>(`${BASE}/${id}/analise`, { versao: versao.current, analise: novo }, "PUT");
      versao.current = x.versao;
      setTexto(novo); setSalvo(novo); setConferido({ problemas: [], avisos: x.avisos, numeros: x.numeros });
      await recarregar();
      return true;
    } catch (e) {
      mostrarErro(e);
      if (e instanceof ErroApi && e.status === 409) await recarregar();      // alguém mudou antes: o aviso com o texto novo aparece e o seu continua na tela
      return false;
    }
  };
  const [salvando, setSalvando] = useState(false);
  const salvar = async (novo = texto) => { setSalvando(true); try { return await gravar(novo); } finally { setSalvando(false); } };
  const confirmarNumero = (problema: string) => {
    const novo = trocarCaminho(texto, ["confirmado"], [...(texto.confirmado ?? []), problema]);
    setTexto(novo);
    setConferido((c) => ({ ...c, problemas: c.problemas.filter((p) => p !== problema) }));
  };
  const fechar = async () => {
    if (sujo && !await salvar()) return;
    if (!await confirmar({ titulo: "Fechar o relatório?", confirmar: "Fechar relatório",
      texto: "Fechado, ele fica pronto para ir ao grupo do cliente, pelo botão Enviar ou no sábado, se o envio estiver ligado. Para mudar algo, é só reabrir." })) return;
    setSalvando(true);
    try { await enviar(`${BASE}/${id}/fechar`, { versao: versao.current }); avisar("Relatório fechado."); await recarregar(); } catch (e) { mostrarErro(e); await recarregar(); } finally { setSalvando(false); }
  };
  const acao = async (caminho: string, corpo: unknown, sucesso: string) => { if (await executar(() => enviar(`${BASE}/${id}/${caminho}`, corpo), sucesso)) await recarregar(); };
  const excluir = async () => {
    if (!await confirmar({ titulo: "Excluir este relatório?", confirmar: "Excluir", perigo: true, texto: "Os textos e o PDF saem do sistema. Não dá para desfazer." })) return;
    if (await executar(() => enviar(`${BASE}/${id}`, undefined, "DELETE"), "Relatório excluído.")) aoFechar();
  };
  const voltar = async () => {
    if (sujo && !await confirmar({ titulo: "Sair sem salvar?", confirmar: "Sair sem salvar", perigo: true, texto: "Os textos que você mudou ainda não foram salvos." })) return;
    aoFechar();
  };

  const Editor = r ? EDITORES[r.tipo] : null;
  const trabalho = ocupado || salvando;
  const pdf = `/api${BASE}/${id}/pdf`;
  return createPortal(
    <div className="rp-mesa" role="dialog" aria-label="Relatório">
      <header className="rp-topo">
        <button type="button" className="btn ghost" onClick={() => void voltar()}><ArrowLeft size={16} />Voltar</button>
        {r && <div className="rp-topo-tit"><b>{r.escritorio}</b><small>{periodo(r)}{r.resumo ? ` · ${r.resumo.leads} leads · ${contratos(r.resumo.contratos)}` : ""}</small></div>}
        {r && <span className={`rd-pill ${COR[r.situacao]}`}>{situacoes[r.situacao]}</span>}
        <span className="rp-topo-acoes">
          {r?.analise && <>
            {r.pdf_em_dia ? <a className="btn" href={pdf}><Download size={15} />Baixar PDF</a> : <button className="btn" disabled><RefreshCw size={15} className={imprimindo(r) ? "rp-gira" : ""} />{r.pdf_erro ? "Sem PDF" : "Imprimindo…"}</button>}
            {travado ? <><button className="btn" disabled={trabalho} onClick={() => void acao("reabrir", {}, "Relatório reaberto.")}><LockOpen size={15} />Reabrir</button>
              <button className="btn pri" disabled={trabalho || !r.pdf_em_dia} onClick={() => setPopup("enviar")}><Send size={15} />Enviar no grupo</button></>
              : <button className="btn pri" disabled={trabalho || calculando(r)} onClick={() => void fechar()}><Lock size={15} />Fechar relatório</button>}
          </>}
        </span>
      </header>

      {!r ? <div className="rp-meio">{erro ? <Alerta tipo="bad" titulo="Não deu para abrir">{erro}</Alerta> : "Abrindo…"}</div>
        : !r.analise || !texto ? <div className="rp-meio"><Progresso r={r} ocupado={trabalho} aoRefazer={() => void acao("refazer", { investimento: r.investimento }, "Gerando de novo.")} aoExcluir={() => void excluir()} /></div>
          : (
            <div className={`rp-corpo ver-${lado}`}>
              <div className="rp-abas seg" role="group" aria-label="O que ver">
                <button className={lado === "previa" ? "on" : ""} onClick={() => setLado("previa")}>Prévia</button><button className={lado === "textos" ? "on" : ""} onClick={() => setLado("textos")}>Textos</button></div>
              <div className="rp-esq">
                <Previa id={id} versao={r.versao} />
                <div className="rp-esq-pe">{r.pdf_em_dia && r.paginas ? `${r.paginas} páginas no PDF` : ""}
                  <span>{r.pdf_em_dia && <a href={`${pdf}?ver_na_tela=true`} target="_blank" rel="noopener noreferrer"><FileText size={14} />Ver o PDF</a>}
                    <a href={`/api${BASE}/${id}/previa`} target="_blank" rel="noopener noreferrer"><ExternalLink size={14} />Prévia em outra aba</a></span></div>
              </div>
              <div className="rp-dir">
                <div className="rp-dir-rola" ref={painel}>
                  {calculando(r) && <Alerta tipo="info" titulo="Gerando de novo">{andamento(r)}. Os números e os textos novos entram no lugar destes.</Alerta>}
                  {r.situacao === "erro" && <Alerta tipo="bad" titulo="Não deu para gerar de novo">{r.erro}</Alerta>}
                  {r.pdf_erro && <Alerta tipo="warn" titulo={r.pdf_em_dia ? "Confira o PDF" : "O PDF não saiu"}>{r.pdf_erro}{" "}
                    {!r.pdf_em_dia && <button type="button" className="underline" onClick={() => void acao("imprimir", {}, "Imprimindo de novo.")}>Imprimir de novo</button>}</Alerta>}
                  {outra && <Alerta tipo="warn" titulo="Chegou um texto novo para este relatório">O que você mudou aqui ainda não foi salvo e não entra mais.{" "}
                    <button type="button" className="underline" onClick={() => carregar(r)}>Trocar pelo texto novo</button></Alerta>}
                  {r.situacao === "aguardando_analise" && <div className="rp-claude em-pe"><div><b>Estes textos são automáticos</b>
                    <p>O Claude vê os anúncios, lê as conversas e escreve a análise deste cliente. Também dá para editar e fechar assim mesmo.</p></div><BotoesDoClaude relatorio={r} /></div>}
                  {r.situacao === "para_revisar" && <p className="rp-aviso ok">{r.analise_por === "claude" ? "Análise do Claude pronta." : "Textos salvos pela equipe."} Leia a prévia, ajuste o que quiser e feche.</p>}
                  {travado && <p className="rp-aviso ok">Fechado {quando(r.fechado_em)}. Para editar, reabra.</p>}
                  {Editor && <ProvedorTextos value={{ texto, mudar, travado: travado || calculando(r), ...conferido, confirmar: confirmarNumero }}><Editor tela={r.tela} anterior={r.anterior} /></ProvedorTextos>}
                  {r.envios.length > 0 && <div className="rp-envios"><b>Envios ao cliente</b>{r.envios.map((v, i) => (
                    <div key={i}><span className={`rd-pill ${v.situacao === "enviado" ? "ok" : v.situacao === "erro" ? "erro" : ""}`}>{v.situacao === "enviado" ? "Enviado" : v.situacao === "erro" ? "Erro" : "Enviando"}</span>
                      {quando(v.criado_em)} · {v.automatico ? "sábado" : v.quem ?? "equipe"} · {v.nome_grupo}{v.erro && <small>{v.erro}</small>}</div>))}</div>}
                  <div className="rp-fim">
                    <button className="btn sm" disabled={trabalho || calculando(r) || travado} title={travado ? "Reabra o relatório para gerar de novo" : undefined} onClick={() => setPopup("refazer")}><RefreshCw size={13} />Gerar de novo</button>
                    <button className="btn sm bad" disabled={trabalho} onClick={() => void excluir()}><Trash2 size={13} />Excluir</button>
                  </div>
                </div>
                {!travado && (sujo || conferido.problemas.length > 0) && <div className="rp-salvar">
                  <span>{conferido.problemas.length ? `${conferido.problemas.length} para ajustar` : "Textos não salvos"}</span>
                  {sujo && <button className="btn" disabled={trabalho} onClick={() => carregar(r)}>Desfazer</button>}
                  <button className="btn pri" disabled={trabalho || outra || !sujo} onClick={() => void salvar()}><Save size={15} />{salvando ? "Salvando…" : "Salvar textos"}</button></div>}
              </div>
            </div>
          )}
      {r && popup === "enviar" && <JanelaEnviar r={r} aoFechar={() => setPopup(null)} aoEnviar={() => { setPopup(null); void recarregar(); }} />}
      {r && popup === "refazer" && <JanelaRefazer r={r} aoFechar={() => setPopup(null)} aoRefazer={(investimento) => { setPopup(null); void acao("refazer", { investimento }, "Gerando de novo."); }} />}
    </div>,
    document.body,
  );
}

function Progresso({ r, ocupado, aoRefazer, aoExcluir }: { r: Aberto; ocupado: boolean; aoRefazer: () => void; aoExcluir: () => void }) {
  if (r.situacao === "erro") return (
    <div className="rp-progresso"><b>Não deu para gerar</b><p>{r.erro}</p>
      <span className="cfg-botoes"><button className="btn pri" disabled={ocupado} onClick={aoRefazer}><RefreshCw size={15} />Tentar de novo</button>
        <button className="btn bad" disabled={ocupado} onClick={aoExcluir}><Trash2 size={15} />Excluir</button></span></div>
  );
  const parte = r.total ? Math.round((100 * (r.feito ?? 0)) / r.total) : null;
  return (
    <div className="rp-progresso" role="status" aria-live="polite">
      <RefreshCw size={26} className="rp-gira" /><b>{r.situacao === "na_fila" ? "Na fila" : "Gerando o relatório"}</b><p>{r.situacao === "na_fila" ? "Começa em instantes." : andamento(r)}</p>
      <div className={`rp-barra ${parte === null ? "solta" : ""}`}><i style={parte === null ? undefined : { width: `${parte}%` }} /></div>
      <small>Leva um ou dois minutos. Pode sair desta tela: ele continua.</small>
    </div>
  );
}

function JanelaRefazer({ r, aoFechar, aoRefazer }: { r: Aberto; aoFechar: () => void; aoRefazer: (investimento: number | null) => void }) {
  const [gasto, setGasto] = useState(r.investimento ? String(r.investimento).replace(".", ",") : "");
  const valor = lerReais(gasto);
  const errado = valor !== null && !(valor > 0);
  return (
    <Modal titulo="Gerar de novo?" largura={480} aoFechar={aoFechar} texto="Os números são lidos outra vez e os textos voltam para os automáticos. O que foi escrito neste relatório se perde."
      rodape={<><button className="btn" onClick={aoFechar}>Cancelar</button><button className="btn pri" disabled={errado} onClick={() => aoRefazer(valor)}>Gerar de novo</button></>}>
      <label className="cfg-campo"><span>Investido no Meta de {periodo(r)} (opcional)</span><input className="inp" inputMode="decimal" placeholder="R$ no período" value={gasto} onChange={(e) => setGasto(e.target.value)} />
        <small className="rp-nota">{errado ? "Confira o valor." : valor ? `Vai entrar ${emReais(valor)}.` : "Com o valor, sai o custo por lead e por contrato."}</small></label>
    </Modal>
  );
}

function JanelaEnviar({ r, aoFechar, aoEnviar }: { r: Aberto; aoFechar: () => void; aoEnviar: () => void }) {
  const [mensagem, setMensagem] = useState<string>(r.analise?.mensagem ?? "");
  const { ocupado, executar } = useAcao();
  const ja = r.envios.find((v) => v.situacao !== "erro" || v.incerto);
  const mandar = async () => {
    if (await executar(() => enviar(`${BASE}/${r.id}/enviar`, { id_grupo: r.id_grupo, mensagem: mensagem.trim(), reenviar: Boolean(ja) }), "Relatório enviado no grupo.")) aoEnviar();
  };
  if (!r.id_grupo) return (
    <Modal titulo="Esta conta ainda não tem grupo" largura={460} aoFechar={aoFechar} rodape={<button className="btn pri" onClick={aoFechar}>Entendi</button>}>
      <p className="cfg-bloco-txt">Vincule o grupo do cliente em <Link className="underline" to="/admin/configuracoes/relatorio">Relatório diário</Link> e volte aqui. Enquanto isso, dá para baixar o PDF e mandar à mão.</p>
    </Modal>
  );
  return (
    <Modal titulo="Enviar no grupo do cliente" largura={560} aoFechar={aoFechar} texto={<>O PDF sai <b>agora</b> no grupo <b>{r.nome_grupo ?? r.id_grupo}</b>, que o cliente vê.</>}
      rodape={<><button className="btn" onClick={aoFechar}>Cancelar</button><button className="btn pri" disabled={ocupado} onClick={() => void mandar()}><Send size={14} />{ocupado ? "Enviando…" : "Enviar agora"}</button></>}>
      {ja && <Alerta tipo="warn">{ja.incerto ? "O envio pode ter chegado" : "Este relatório já foi enviado"} {quando(ja.criado_em)}. Enviar de novo manda o PDF outra vez: confira o grupo antes.</Alerta>}
      <label className="cfg-campo"><span>Mensagem que vai com o PDF</span><textarea className="inp" rows={6} maxLength={900} value={mensagem} onChange={(e) => setMensagem(e.target.value)} /></label>
    </Modal>
  );
}
