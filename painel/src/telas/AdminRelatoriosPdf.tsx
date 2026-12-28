// Superadmin > Configurações > Relatório de tráfego pago (dono, 28/12): escolher a conta e o período, gerar, copiar o comando,
// colar no Claude Code e baixar o PDF quando ele terminar. Tudo na lista, sem tela de edição: quem escreve é o Claude.
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { CalendarClock, Check, ChevronDown, Copy, Download, FileText, RefreshCw, Search, Send, Trash2 } from "lucide-react";
import { api, enviar, quando } from "../api";
import { Alerta, Interruptor, Modal, useAcao, useAvisar, useCarregar, useConfirmar } from "../componentes/ui";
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
type Aberto = Item & { id_grupo: string | null; nome_grupo: string | null; analise: { mensagem?: string } | null; envios: Envio[] };

const BASE = "/admin/relatorios-pdf";
const COR_ESPERA = "tipo";
const POUCOS_LEADS = 15;

const diaBr = (d: string) => `${d.slice(8, 10)}/${d.slice(5, 7)}`;
const periodo = (r: { de: string; ate: string }) => `${diaBr(r.de)} a ${diaBr(r.ate)}`;
const andar = (dia: string, n: number) => { const d = new Date(`${dia}T12:00:00Z`); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
const dias = (de: string, ate: string) => Math.round((Date.parse(`${ate}T12:00:00Z`) - Date.parse(`${de}T12:00:00Z`)) / 86_400_000) + 1;
const pct = (v: number | null) => (v == null ? "—" : `${String(v).replace(".", ",")}%`);
const contratos = (n: number) => `${n} contrato${n === 1 ? "" : "s"}`;
const normal = (t: string) => t.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
const calculando = (r: Item) => r.situacao === "na_fila" || r.situacao === "gerando";
const analisado = (r: Item) => r.situacao === "para_revisar" || r.situacao === "pronto";
const esperaClaude = (r: Item) => calculando(r) || r.situacao === "aguardando_analise";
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

/** O comando que a equipe cola no Claude Code (conta interna). A skill mora no projeto, então ele diz onde ela está. */
const comando = (r?: Item) => "No projeto \"IA de atendimento\", rode git fetch e siga a skill relatorio-trafego do origin/main (.claude/skills/relatorio-trafego/SKILL.md) para analisar "
  + (r ? `o relatório ${r.id} (${r.escritorio}, ${periodo(r)}).` : "todos os relatórios de tráfego que estão aguardando o Claude, um cliente por vez.")
  + " Grave a análise sem me perguntar nada; não envie ao cliente.";

function useRepetir(ligado: boolean, ms: number, fn: () => void) {
  const atual = useRef(fn);
  atual.current = fn;
  useEffect(() => {
    if (!ligado) return;
    const t = window.setInterval(() => { if (!document.hidden) atual.current(); }, ms);
    return () => window.clearInterval(t);
  }, [ligado, ms]);
}

function useCopiar() {
  const avisar = useAvisar();
  return (texto: string) => navigator.clipboard.writeText(texto).then(() => avisar("Comando copiado. Cole no Claude Code e envie."), () => avisar("Não deu para copiar. Selecione o texto do comando.", "bad"));
}

const ETAPAS = ["Puxando os dados", "Mandar ao Claude", "Baixar o PDF"];

/** O caminho do pedido (dono, 28/12): carrega os dados, mostra o comando, espera o Claude e entrega o PDF. Um cliente ou vários. */
function Caminho({ alvo, esperando, aoVerTodos }: { alvo: Item[]; esperando: number; aoVerTodos: () => void }) {
  const copiar = useCopiar();
  const validos = alvo.filter((r) => r.situacao !== "erro");
  if (!validos.length) return null;
  const um = validos.length === 1 ? validos[0] : undefined;
  const gerando = validos.filter(calculando);
  const faltam = validos.filter((r) => r.situacao === "aguardando_analise");
  const etapa = gerando.length ? 0 : faltam.length ? 1 : 2;
  const texto = comando(um);
  const agora = gerando.find((r) => r.situacao === "gerando");
  const parte = um ? (um.total ? (um.feito ?? 0) / um.total : null) : (validos.length - gerando.length) / validos.length;
  return (
    <div className="rp-claude" aria-live="polite">
      <div className="rp-claude-topo">
        <b>{um ? um.escritorio : `${validos.length} clientes`}<small>{periodo(validos[0])}</small></b>
        {um && esperando > 1 && <button type="button" className="btn" onClick={aoVerTodos}>Ver os {esperando} que esperam</button>}
      </div>
      <ol className="rp-etapas">{ETAPAS.map((nome, i) => <li key={nome} className={i < etapa ? "feita" : i === etapa ? "agora" : ""} aria-current={i === etapa ? "step" : undefined}><i>{i < etapa ? <Check size={13} /> : i + 1}</i>{nome}</li>)}</ol>
      {etapa === 0 && <>
        <p><RefreshCw size={14} className="rp-gira" /> {um ? (um.situacao === "na_fila" ? "Na fila, começa em instantes." : andamento(um))
          : `${validos.length - gerando.length} de ${validos.length} prontos${agora ? `. Agora: ${agora.escritorio}` : ""}.`} O comando aparece aqui quando terminar.</p>
        <div className={`rp-barra ${parte === null ? "solta" : ""}`}><i style={parte === null ? undefined : { width: `${Math.round(100 * parte)}%` }} /></div></>}
      {etapa === 1 && <>
        <p>Copie, cole no Claude Code e envie. {um ? "" : faltam.length < validos.length ? `Já analisados: ${validos.length - faltam.length} de ${validos.length}. ` : ""}Quando ele terminar, esta tela mostra o PDF sozinha.</p>
        <code className="rp-comando">{texto}</code>
        <button type="button" className="btn pri" onClick={() => void copiar(texto)}><Copy size={15} />Copiar comando</button></>}
      {etapa === 2 && (um ? um.pdf_em_dia ? <><p>Análise pronta.</p><a className="btn pri" href={`/api${BASE}/${um.id}/pdf`}><Download size={15} />Baixar PDF</a></>
        : um.pdf_erro ? <p>{um.pdf_erro}</p> : <p><RefreshCw size={14} className="rp-gira" /> Análise pronta. Preparando o PDF…</p>
        : <p>Análises prontas. Baixe o PDF de cada cliente na lista abaixo.</p>)}
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ a seção
export function SecaoRelatoriosPdf({ tipo }: { tipo: string }) {
  const { dados, erro, setDados } = useCarregar<Tela>(BASE, [], { guardar: false });
  const { ocupado, executar } = useAcao();
  const [confirmar, janela] = useConfirmar();
  const [sabado, setSabado] = useState(false);
  const [pedidos, setPedidos] = useState<string[] | null>(null);              // o que a pessoa acabou de pedir; sem pedido, os que esperam
  const [aEnviar, setAEnviar] = useState<Aberto | null>(null);
  const copiar = useCopiar();
  const itens = useMemo(() => (dados?.relatorios ?? []).filter((r) => r.tipo === tipo), [dados, tipo]);
  const esperando = itens.filter(esperaClaude);
  const reler = useCallback(async () => {
    const r = await api<{ relatorios: Item[] }>(`${BASE}?leve=true`).catch(() => null);
    if (r) setDados((d) => d && { ...d, relatorios: r.relatorios });
    return r?.relatorios ?? [];
  }, [setDados]);
  const andando = itens.some((r) => calculando(r) || imprimindo(r));
  useRepetir(andando || esperando.length > 0, andando ? 3500 : 15000, () => void reler());      // o Claude termina fora daqui: a lista percebe sozinha

  if (!dados) return <div className="cfg-carregando">{erro ? <Alerta tipo="bad" titulo="Não deu para abrir os relatórios">{erro}</Alerta> : "Carregando…"}</div>;
  const gerarTodos = async () => {
    const r = await executar(() => enviar<{ criados: number }>(`${BASE}/semana`, { tipo }));
    if (!r) return;
    await executar(async () => r, r.criados ? `${r.criados} relatório${r.criados === 1 ? "" : "s"} na fila.` : esperando.length ? "Todos já foram pedidos: é só mandar o comando." : "Todas as contas com anúncio já têm o relatório dessa semana.");
    setPedidos((await reler()).filter((x) => x.tipo === tipo && esperaClaude(x)).map((x) => x.id));
  };
  const fazer: Fazer = {
    comando: (r) => { setPedidos([r.id]); void copiar(comando(r)); },
    enviar: async (r) => { const a = await executar(() => api<Aberto>(`${BASE}/${r.id}`)); if (a) setAEnviar(a); },
    imprimir: async (r) => { await executar(() => enviar(`${BASE}/${r.id}/imprimir`, {}), "Preparando o PDF."); void reler(); },
    refazer: async (r) => {
      if (r.situacao !== "erro" && !await confirmar({ titulo: "Gerar de novo?", confirmar: "Gerar de novo", texto: "Os números são lidos outra vez e a análise atual se perde. Depois, mande o comando ao Claude de novo." })) return;
      const ok = await executar(async () => {
        if (r.situacao === "pronto") await enviar(`${BASE}/${r.id}/reabrir`, {});
        return enviar(`${BASE}/${r.id}/refazer`, { investimento: r.investimento });
      }, "Gerando de novo.");
      if (ok) setPedidos([r.id]);
      void reler();
    },
    excluir: async (r) => {
      if (!await confirmar({ titulo: `Excluir o relatório de ${r.escritorio}?`, confirmar: "Excluir", perigo: true, texto: "A análise e o PDF saem do sistema. Não dá para desfazer." })) return;
      await executar(() => enviar(`${BASE}/${r.id}`, undefined, "DELETE"), "Relatório excluído."); void reler();
    },
  };

  return (
    <>
      {janela}
      {!dados.gera_pdf && <Alerta tipo="warn" titulo="Este servidor ainda não gera o arquivo PDF">Avise o suporte: sem isso, não há o que baixar.</Alerta>}
      <Gerar tela={dados} tipo={tipo} ocupado={ocupado} aoGerar={(r) => { setDados((d) => d && { ...d, relatorios: [r, ...d.relatorios] }); setPedidos([r.id]); }} aoGerarTodos={() => void gerarTodos()}>
        <Caminho alvo={pedidos?.length ? itens.filter((r) => pedidos.includes(r.id)) : esperando} esperando={esperando.length} aoVerTodos={() => setPedidos(null)} />
      </Gerar>

      <section className="cfg-bloco">
        <div className="rp-lista-topo">
          <h2 className="cfg-bloco-tit">Relatórios</h2>
          <span className="cfg-botoes">
            <button className="btn" onClick={() => setSabado(true)}><CalendarClock size={15} />Sábado
              <span className={`rd-pill ${dados.config.gerar_sabado ? "ok" : ""}`}>{dados.config.gerar_sabado ? "gera" : "desligado"}</span></button>
          </span>
        </div>
        {itens.length ? <Lista itens={itens} ocupado={ocupado} fazer={fazer} />
          : <p className="cfg-bloco-txt">Nenhum relatório ainda. Escolha a conta e o período acima.</p>}
      </section>

      {sabado && <JanelaSabado config={dados.config} aoFechar={() => setSabado(false)} aoSalvar={(config) => { setDados((d) => d && { ...d, config }); setSabado(false); }} />}
      {aEnviar && <JanelaEnviar r={aEnviar} aoFechar={() => setAEnviar(null)} aoEnviar={() => { setAEnviar(null); void reler(); }} />}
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

function Gerar({ tela, tipo, ocupado: ocupadoFora, aoGerar, aoGerarTodos, children }: { tela: Tela; tipo: string; ocupado: boolean; aoGerar: (r: Item) => void; aoGerarTodos: () => void; children: ReactNode }) {
  const { ocupado, executar } = useAcao();
  const [todos, setTodos] = useState(false);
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
      <h2 className="cfg-bloco-tit">Novo relatório</h2>
      <p className="cfg-bloco-txt">Os dados carregam, o comando aparece para você mandar ao Claude e o PDF fica pronto para baixar. Nada vai para o cliente.</p>
      <div className="seg rp-quem" role="group" aria-label="Para quem">
        <button type="button" className={todos ? "" : "on"} aria-pressed={!todos} onClick={() => setTodos(false)}>Um cliente</button>
        <button type="button" className={todos ? "on" : ""} aria-pressed={todos} onClick={() => setTodos(true)}>Todos os clientes</button>
      </div>
      {todos ? <p className="rp-todos">Semana de <b>{periodo(tela.semana)}</b>, de sábado a sexta. Entram as contas que receberam lead de anúncio e ainda não têm o relatório dela.</p> : <div className="rp-form">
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
      </div>}
      {!todos && escolhida && escolhida.leads_7_dias < POUCOS_LEADS && total <= 7 && <p className="rp-aviso">Esta conta recebeu {escolhida.leads_7_dias} lead{escolhida.leads_7_dias === 1 ? "" : "s"} de anúncio
        nos últimos 7 dias. Com tão pouco, quase tudo sai como “Cedo para dizer”: prefira 15 ou 30 dias.</p>}
      <button className="btn pri" disabled={ocupado || ocupadoFora || (!todos && (!conta || Boolean(motivo)))} onClick={() => (todos ? aoGerarTodos() : void gerar())}><FileText size={15} />Gerar relatório</button>
      {!todos && motivo && <span className="rp-motivo">{motivo}</span>}
      {children}
    </section>
  );
}

// ------------------------------------------------------------------------------------------------ a lista, por período
function andamento(r: Item): string {
  if (r.situacao === "na_fila") return "Na fila";
  return `${r.etapa ?? "Começando"}${r.total ? ` ${r.feito ?? 0} de ${r.total}` : "…"}`;
}

type Fazer = Record<"comando" | "enviar" | "imprimir" | "refazer" | "excluir", (r: Item) => void | Promise<void>>;

function Acao({ r, ocupado, fazer }: { r: Item; ocupado: boolean; fazer: Fazer }) {
  if (r.situacao === "erro") return <button className="btn" disabled={ocupado} onClick={() => void fazer.refazer(r)}><RefreshCw size={14} />Tentar de novo</button>;
  if (calculando(r)) return null;
  if (!analisado(r)) return <button className="btn" onClick={() => void fazer.comando(r)}><Copy size={14} />Copiar comando</button>;
  if (r.pdf_em_dia) return <>
    <button className="btn" disabled={ocupado} onClick={() => void fazer.enviar(r)}><Send size={14} />Enviar</button>
    <a className="btn pri" href={`/api${BASE}/${r.id}/pdf`}><Download size={15} />Baixar PDF</a></>;
  if (r.pdf_arquivado || r.pdf_erro) return <button className="btn" disabled={ocupado} onClick={() => void fazer.imprimir(r)}><FileText size={14} />Preparar o PDF</button>;
  return <button className="btn" disabled><RefreshCw size={14} className="rp-gira" />Preparando o PDF</button>;
}

function Lista({ itens, ocupado, fazer }: { itens: Item[]; ocupado: boolean; fazer: Fazer }) {
  const grupos = useMemo(() => {
    const m = new Map<string, Item[]>();
    for (const r of itens) m.set(`${r.ate}|${r.de}`, [...(m.get(`${r.ate}|${r.de}`) ?? []), r]);
    return [...m.values()].sort((a, b) => b[0].ate.localeCompare(a[0].ate) || b[0].de.localeCompare(a[0].de));
  }, [itens]);
  const estado = (r: Item) => calculando(r) ? andamento(r) : r.situacao === "erro" ? "Não deu para gerar" : analisado(r) ? "Pronto" : "Esperando o Claude";
  return (
    <div className="rp-grupos">
      {grupos.map((g) => (
        <div key={g[0].id}>
          <div className="rp-grupo-tit">{periodo(g[0])}<small>{dias(g[0].de, g[0].ate)} dias · {g.length} relatório{g.length === 1 ? "" : "s"}</small></div>
          <div className="rp-linhas">
            {g.map((r) => (
              <div key={r.id} className="rp-linha">
                <span className="rp-linha-nome"><b>{r.escritorio}</b><small>{r.automatico ? "Gerado no sábado" : r.quem ?? "Equipe"} · {quando(r.criado_em)}</small></span>
                <span className="rp-linha-num">{r.situacao === "erro" ? <small className="erro">{r.erro}</small>
                  : r.resumo && !calculando(r) ? <><b>{r.resumo.leads}</b> leads · <b>{contratos(r.resumo.contratos)}</b> · {pct(r.resumo.conversao)}</> : ""}
                  {analisado(r) && r.pdf_erro && <small className="erro">{r.pdf_erro}</small>}
                  {r.ultimo_envio && <small className={r.ultimo_envio.situacao === "erro" ? "erro" : ""}>{r.ultimo_envio.situacao === "erro" ? "O envio falhou" : `Enviado ${quando(r.ultimo_envio.criado_em)}`}</small>}</span>
                <span className="rp-linha-pe">
                  <span className={`rd-pill ${r.situacao === "erro" ? "erro" : analisado(r) ? "ok" : COR_ESPERA}`}>{estado(r)}</span>
                  <Acao r={r} ocupado={ocupado} fazer={fazer} />
                  <span className="rp-icones">
                    <button type="button" title="Gerar de novo" aria-label={`Gerar de novo o de ${r.escritorio}`} disabled={ocupado || calculando(r)} onClick={() => void fazer.refazer(r)}><RefreshCw size={15} /></button>
                    <button type="button" title="Excluir" aria-label={`Excluir o de ${r.escritorio}`} disabled={ocupado} onClick={() => void fazer.excluir(r)}><Trash2 size={15} /></button>
                  </span>
                </span>
              </div>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ o sábado
function JanelaSabado({ config, aoFechar, aoSalvar }: { config: Sabado; aoFechar: () => void; aoSalvar: (c: Sabado) => void }) {
  const [c, setC] = useState(config);
  const { ocupado, executar } = useAcao();
  const salvar = async () => {
    const r = await executar(() => enviar<Sabado>(`${BASE}/config`, c, "PUT"), "Sábado salvo.");
    if (r) aoSalvar(r);
  };
  return (
    <Modal titulo="Relatórios no sábado" largura={560} aoFechar={aoFechar} texto="A semana vai de sábado a sexta. O relatório sai no sábado seguinte."
      rodape={<><button className="btn" onClick={aoFechar}>Cancelar</button><button className="btn pri" disabled={ocupado} onClick={() => void salvar()}>Salvar</button></>}>
      <div className="rp-sabado">
        <div><span><b>Gerar sozinho</b><small>De madrugada, o relatório da semana de cada conta com lead de anúncio. Depois é só mandar o comando ao Claude.</small></span>
          <Interruptor ligado={c.gerar_sabado} rotulo="Gerar os relatórios no sábado" aoMudar={(v) => setC({ ...c, gerar_sabado: v })} /></div>
      </div>
    </Modal>
  );
}

// ------------------------------------------------------------------------------------------------ enviar
function JanelaEnviar({ r, aoFechar, aoEnviar }: { r: Aberto; aoFechar: () => void; aoEnviar: () => void }) {
  const [mensagem, setMensagem] = useState<string>(r.analise?.mensagem ?? "");
  const { ocupado, executar } = useAcao();
  const ja = r.envios.find((v) => v.situacao !== "erro" || v.incerto);
  const mandar = async () => {
    if (await executar(async () => {
      if (r.situacao !== "pronto") await enviar(`${BASE}/${r.id}/fechar`, { versao: r.versao });
      return enviar(`${BASE}/${r.id}/enviar`, { id_grupo: r.id_grupo, mensagem: mensagem.trim(), reenviar: Boolean(ja) });
    }, "Relatório enviado no grupo.")) aoEnviar();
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
