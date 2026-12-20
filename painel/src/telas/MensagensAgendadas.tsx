import { useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, CalendarClock, Check, ChevronLeft, ChevronRight, Clock, FileText, Image as ImageIcon, Library, ListOrdered, Mic, Paperclip, Pause, Play, Plus, RefreshCw, Search, Send, ShieldCheck, Trash2, Type, Video, X } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { api, enviar, escritorioEscolhido, formatarTelefone } from "../api";
import { Alerta, Cabecalho, Carregando, Interruptor, Modal, Vazio, useAcao, useCarregar, useConfirmar } from "../componentes/ui";
import "./mensagensAgendadas.css";

// ------------------------------------------------------------------------------------------------ tipos
type Tipo = "texto" | "audio" | "imagem" | "video" | "documento" | "modelo_oficial";
interface CanalAg { id: string; numero: string; tipo: "oficial" | "nao_oficial"; ativo: boolean; nome: string | null; tem_ia: boolean }
interface Metricas {
  mensagens: Record<string, number>; sequencias: Record<string, number>;
  por_dia: { dia: string; enviadas: number; responderam: number }[]; resposta_por_passo: { passo: number; responderam: number }[];
}
interface Visao { liberado: boolean; aviso?: string; canais: CanalAg[]; metricas: Metricas; janela_padrao: Janela; parar_ao_responder_ligado: boolean }
interface Item {
  id: string; id_execucao: string | null; passo: number | null; total_passos: number | null; tipo: Tipo; texto: string | null;
  midia_nome: string | null; telefone: string; nome_contato: string | null; numero_canal: string | null; tipo_canal: string;
  agendada_para: string; situacao: string; motivo: string | null; motivo_legivel: string | null; resumo: string;
  criado_por: string | null; origem: string; nome_sequencia: string | null; enviada_em: string | null; respondeu_em: string | null;
  cancelada_por: string | null; id_sequencia: string | null;
}
interface Janela { dias?: number[]; inicio?: string; fim?: string }
interface Passo { qtd: number; unidade: string; tipo: Tipo; texto?: string | null; midia_url?: string | null; midia_nome?: string | null;
  id_modelo_oficial?: string | null; nome_modelo_oficial?: string | null; parametros?: Record<string, string> }
interface Sequencia {
  id: string; nome: string; descricao: string | null; tipo_canal: "oficial" | "nao_oficial"; passos: Passo[]; janela: Janela;
  etiqueta: string | null; parar_ao_responder: boolean; ativa: boolean; ativas: number; concluidas: number; responderam: number; total: number;
  id_canal_helena: string | null;
}
interface Execucao { id: string; nome_sequencia: string; telefone: string; nome_contato: string | null; situacao: string; total: number;
  enviadas: number; proxima: string | null; iniciada_em: string; criado_por: string | null; motivo: string | null;
  faltam?: number; pausada_em?: string | null }
interface ModeloProprio { id: string; nome: string; texto: string | null; midia_tipo: Tipo | null; midia_url: string | null; midia_nome: string | null }
interface ModeloOficial { id: string; nome: string; texto: string; parametros: string[] }

const NOME_TIPO: Record<Tipo, string> = { texto: "Texto", audio: "Áudio", imagem: "Imagem", video: "Vídeo", documento: "Documento", modelo_oficial: "Modelo aprovado" };
const ICONE_TIPO: Record<Tipo, JSX.Element> = { texto: <Type />, audio: <Mic />, imagem: <ImageIcon />, video: <Video />, documento: <FileText />, modelo_oficial: <ShieldCheck /> };
const SITUACAO: Record<string, [string, string]> = {
  pendente: ["Agendada", "info"], aguardando: ["Tentando de novo", "warn"], enviando: ["Enviando", "info"], conferir: ["Conferir", "bad"],
  enviada: ["Enviada", "ok"], entregue: ["Entregue", "ok"], lida: ["Lida", "ok"], falhou: ["Não saiu", "bad"], cancelada: ["Cancelada", ""],
};
const SITUACAO_EXEC: Record<string, [string, string]> = {
  ativa: ["Em andamento", "info"], pausada: ["Pausada", "warn"], concluida: ["Concluída", "ok"], respondeu: ["Respondeu", "ok"], cancelada: ["Cancelada", ""], com_falha: ["Com falha", "bad"],
};
const UNIDADES: [string, string, string][] = [["minuto", "minuto", "minutos"], ["hora", "hora", "horas"], ["dia", "dia", "dias"], ["semana", "semana", "semanas"], ["mes", "mês", "meses"]];
const DIAS = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"];

const dataHora = (iso: string | null) => iso ? new Date(iso).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "—";
const tempoLegivel = (p: { qtd: number; unidade: string }) => {
  if (!p.qtd) return "Na hora";
  const u = UNIDADES.find((x) => x[0] === p.unidade);
  return `${p.qtd} ${p.qtd === 1 ? u?.[1] : u?.[2]} depois`;
};
const janelaLegivel = (j: Janela) => j?.dias?.length ? `${j.dias.map((d) => DIAS[d]).join(", ")} · ${j.inicio}–${j.fim}` : "Qualquer horário";
const pct = (a: number, b: number) => (b ? Math.round((a / b) * 100) : 0);

/** Sobe o anexo cru (sem base64) para o storage; devolve a URL pública que vai na fila. */
async function subirArquivo(arquivo: File | Blob, nome: string): Promise<{ midia_url: string; midia_nome: string; tipo: Tipo; tamanho: number }> {
  const cab: Record<string, string> = { "content-type": arquivo.type || "application/octet-stream", "x-nome": encodeURIComponent(nome) };
  const esc = escritorioEscolhido();
  if (esc) cab["X-Escritorio"] = esc;
  const r = await fetch("/api/agendador/arquivo", { method: "POST", body: arquivo, headers: cab, credentials: "same-origin" });
  const dados = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof dados?.detail === "string" ? dados.detail : `Erro ${r.status}`);
  return dados;
}

// ================================================================================================ tela
type Aba = "agendadas" | "sequencias" | "modelos" | "metricas";

/** Duas portas para o mesmo recurso (dono, 16/12):
 *  - Ferramentas › Mensagens agendadas: a ferramenta completa (criar sequências e modelos, ver a fila, resultados);
 *  - Relatórios › Mensagens agendadas: só o acompanhamento (fila de envio e resultados), com atalho para configurar. */
export function TelaMensagensAgendadas({ modo = "ferramenta" }: { modo?: "ferramenta" | "relatorio" }) {
  const { dados, erro, recarregar } = useCarregar<Visao>("/agendador", []);
  const navegar = useNavigate();
  const relatorio = modo === "relatorio";
  const [aba, setAba] = useState<Aba>(relatorio ? "agendadas" : "sequencias");
  const [novo, setNovo] = useState(false);
  const [versao, setVersao] = useState(0);
  if (!dados) return <Carregando erro={erro} />;
  if (!dados.liberado) return (<><Cabecalho titulo="Mensagens agendadas" /><Alerta tipo="warn">{dados.aviso}</Alerta></>);
  const m = dados.metricas.mensagens;
  const s = dados.metricas.sequencias;
  const mudou = () => { recarregar(); setVersao((v) => v + 1); };
  const abas: [Aba, string, JSX.Element][] = relatorio
    ? [["agendadas", "Fila de envio", <CalendarClock key="a" />], ["metricas", "Resultados", <Send key="r" />]]
    : [["sequencias", `Sequências${s.ativas ? ` · ${s.ativas} rodando` : ""}`, <ListOrdered key="s" />],
       ["modelos", "Modelos de mensagem", <FileText key="m" />], ["agendadas", "Fila de envio", <CalendarClock key="a" />],
       ["metricas", "Resultados", <Send key="r" />]];
  return (
    <div className="mag">
      <Cabecalho eyebrow={relatorio ? "Relatórios" : "Ferramentas"} titulo="Mensagens agendadas"
        texto={relatorio ? "O que saiu, o que está na fila e quem respondeu. Para criar sequências e modelos, abra a ferramenta."
          : "Crie sequências e modelos, agende para um contato e acompanhe tudo que sai sozinho. Vale para qualquer número, com ou sem IA."}
        acoes={<>
          {relatorio && <button className="btn" onClick={() => navegar("/ferramentas/mensagens-agendadas")}><ListOrdered />Configurar sequências</button>}
          <button className="btn pri" onClick={() => setNovo(true)}><Plus />Agendar mensagem</button>
        </>} />
      <div className="kpis mag-kpis">
        <div className="kpi"><span>Na fila</span><b>{m.na_fila}</b><small>{m.proximas_24h} nas próximas 24 h</small></div>
        <div className="kpi ok"><span>Enviadas (30 dias)</span><b>{m.enviadas}</b><small>{pct(m.entregues, m.enviadas)}% entregues · {pct(m.lidas, m.enviadas)}% lidas</small></div>
        <div className="kpi"><span>Responderam</span><b>{pct(m.responderam, m.enviadas)}%</b><small>{m.responderam === 1 ? "1 mensagem teve resposta" : `${m.responderam} mensagens tiveram resposta`}</small></div>
        <button type="button" className={`kpi mag-kpi-botao ${m.problemas ? "bad" : ""}`} onClick={() => setAba("agendadas")}>
          <span>Precisam de atenção</span><b>{m.problemas}</b><small>não saíram ou para conferir (7 dias)</small></button>
      </div>
      {!dados.parar_ao_responder_ligado && <Alerta tipo="warn" titulo="Parar ao responder ainda não está ligado">
        O endereço do app de mensagens agendadas (AGENTESIA_AGENDADOR_URL_PUBLICA) não foi configurado: as sequências não param quando o contato responde.</Alerta>}
      <div className="tabs" role="tablist">
        {abas.map(([k, r, i]) => (
          <button key={k} role="tab" aria-selected={aba === k} className={aba === k ? "on" : ""} onClick={() => setAba(k)}>{i}{r}</button>))}
      </div>
      {aba === "agendadas" && <AbaAgendadas canais={dados.canais} versao={versao} aoMudar={mudou} />}
      {aba === "sequencias" && <AbaSequencias canais={dados.canais} janelaPadrao={dados.janela_padrao} aoMudar={mudou} />}
      {aba === "modelos" && <AbaModelos />}
      {aba === "metricas" && <AbaResultados metricas={dados.metricas} />}
      {novo && <ModalAgendar canais={dados.canais} aoFechar={() => setNovo(false)} aoAgendar={() => { setNovo(false); mudou(); }} />}
    </div>
  );
}

// ================================================================================================ agendadas (índice)
function AbaAgendadas({ canais, versao, aoMudar }: { canais: CanalAg[]; versao: number; aoMudar: () => void }) {
  const [filtro, setFiltro] = useState("abertas");
  const [busca, setBusca] = useState("");
  const [canal, setCanal] = useState("");
  const [pagina, setPagina] = useState(1);
  const [buscaFinal, setBuscaFinal] = useState("");
  useEffect(() => { const t = setTimeout(() => setBuscaFinal(busca), 350); return () => clearTimeout(t); }, [busca]);
  useEffect(() => setPagina(1), [filtro, buscaFinal, canal]);
  const qs = new URLSearchParams({ pagina: String(pagina), por_pagina: "40" });
  if (filtro !== "todas") qs.set("situacao", filtro);
  if (buscaFinal) qs.set("busca", buscaFinal);
  if (canal) qs.set("canal", canal);
  const { dados, erro, recarregar } = useCarregar<{ itens: Item[]; total: number; por_pagina: number }>(`/agendador/itens?${qs}`, [qs.toString(), versao]);
  const { ocupado, executar } = useAcao();
  const [confirmar, janela] = useConfirmar();
  const cancelar = async (i: Item) => {
    if (!await confirmar({ titulo: "Cancelar esta mensagem?", texto: "Ela não será enviada e fica uma nota no atendimento.", confirmar: "Cancelar mensagem", perigo: true })) return;
    await executar(async () => {
      const r = await enviar(`/agendador/itens/${i.id}/cancelar`, {});
      if (r.ok === false) throw new Error(r.erro);
      recarregar(); aoMudar();
    }, "Mensagem cancelada.");
  };
  const conferido = (i: Item, saiu: boolean) => executar(async () => {
    await enviar(`/agendador/itens/${i.id}/conferido`, { saiu }); recarregar(); aoMudar();
  }, "Anotado.");
  const paginas = dados ? Math.max(1, Math.ceil(dados.total / dados.por_pagina)) : 1;
  return (
    <section className="panel">
      <div className="panel-h mag-filtros">
        <div className="seg" role="radiogroup" aria-label="Situação">
          {[["abertas", "Na fila"], ["problemas", "⚠ Atenção"], ["saiu", "Saíram"], ["cancelada", "Canceladas"], ["todas", "Todas"]].map(([k, r]) => (
            <button key={k} role="radio" aria-checked={filtro === k} className={filtro === k ? "on" : ""} onClick={() => setFiltro(k)}>{r}</button>))}
        </div>
        <div className="mag-busca"><Search /><input className="inp" placeholder="Contato, telefone, texto ou sequência" value={busca} onChange={(e) => setBusca(e.target.value)} /></div>
        {canais.length > 1 && <select className="inp mag-canal" value={canal} onChange={(e) => setCanal(e.target.value)}>
          <option value="">Todos os números</option>
          {canais.map((c) => <option key={c.id} value={c.id}>{formatarTelefone(c.numero)}{c.nome ? ` · ${c.nome}` : ""}</option>)}
        </select>}
      </div>
      <div className="panel-b">
        {!dados ? <Carregando erro={erro} /> : !dados.itens.length ? (
          <Vazio icone={<CalendarClock />}>{filtro === "abertas" ? "Nada na fila agora. Agende pelo botão acima ou pelo botão da conversa na LawChat." : "Nada por aqui."}</Vazio>
        ) : (
          <div className="mag-lista">
            {dados.itens.map((i) => {
              const [rot, cor] = SITUACAO[i.situacao] ?? [i.situacao, ""];
              const problema = i.situacao === "conferir" || i.situacao === "falhou";
              const d = new Date(i.agendada_para);
              return (
                <div key={i.id} className={`mag-item${problema ? " problema" : ""}`}>
                  <div className="mag-data"><b>{d.getDate().toString().padStart(2, "0")}/{(d.getMonth() + 1).toString().padStart(2, "0")}</b>
                    <span>{d.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" })}</span></div>
                  <div className="mag-corpo">
                    <div className="mag-linha">
                      <b>{i.nome_contato || formatarTelefone(i.telefone)}</b>
                      {i.nome_contato && <span className="mag-tel">{formatarTelefone(i.telefone)}</span>}
                      <span className={`chip ${cor}`}><span className="d" />{rot}</span>
                      {i.respondeu_em && <span className="chip ok">respondeu</span>}
                    </div>
                    <div className="mag-texto"><span className="mag-tipo">{ICONE_TIPO[i.tipo]}</span>{i.resumo}</div>
                    <div className="mag-meta">
                      {i.nome_sequencia ? <span className="mag-seq-tag" style={{ ["--cor" as any]: corDaSequencia(i.id_sequencia) }}><i />{i.nome_sequencia} · {i.passo}/{i.total_passos}</span> : <span className="mag-seq-tag avulsa"><i />Avulsa</span>}
                      {i.criado_por && <span>por {i.criado_por}</span>}
                      <span>{i.tipo_canal === "oficial" ? "API oficial" : "Número comum"} {formatarTelefone(i.numero_canal)}</span>
                      {i.enviada_em && <span>saiu {dataHora(i.enviada_em)}</span>}
                    </div>
                    {i.motivo_legivel && <div className="mag-motivo"><AlertTriangle size={13} />{i.motivo_legivel}</div>}
                    {problema && i.motivo && <details className="mag-tec"><summary>detalhe técnico</summary><code>{i.motivo}</code></details>}
                  </div>
                  <div className="mag-acoes">
                    {(i.situacao === "pendente" || i.situacao === "aguardando") && <button className="btn sm bad" disabled={ocupado} onClick={() => cancelar(i)}><X />Cancelar</button>}
                    {i.situacao === "conferir" && <>
                      <button className="btn sm" disabled={ocupado} onClick={() => conferido(i, true)}><Check />Saiu</button>
                      <button className="btn sm bad" disabled={ocupado} onClick={() => conferido(i, false)}>Não saiu</button>
                    </>}
                  </div>
                </div>
              );
            })}
          </div>
        )}
        {dados && paginas > 1 && (
          <div className="mag-paginas">
            <button className="btn sm" disabled={pagina <= 1} onClick={() => setPagina(pagina - 1)}>Anterior</button>
            <span>Página {pagina} de {paginas} · {dados.total} mensagens</span>
            <button className="btn sm" disabled={pagina >= paginas} onClick={() => setPagina(pagina + 1)}>Próxima</button>
          </div>
        )}
      </div>
      {janela}
    </section>
  );
}

// ================================================================================================ conteúdo (avulsa e passo)
function EditorConteudo({ valor, aoMudar, tipoCanal, modelosOficiais, modelosProprios }: {
  valor: Passo; aoMudar: (p: Passo) => void; tipoCanal: "oficial" | "nao_oficial";
  modelosOficiais: ModeloOficial[]; modelosProprios: ModeloProprio[];
}) {
  const [subindo, setSubindo] = useState(false);
  const { executar } = useAcao();
  const agora = useRef(valor);          // o valor de quando o envio termina: a legenda digitada enquanto subia se perdia
  agora.current = valor;
  // No painel não há atendimento aberto (nem janela de 24 h): no número oficial só modelo aprovado (dono, 16/12).
  const tipos: Tipo[] = tipoCanal === "oficial" ? ["modelo_oficial"] : ["texto", "audio", "imagem", "video", "documento"];
  const [biblioteca, setBiblioteca] = useState(false);
  const subir = (f: File) => executar(async () => {
    setSubindo(true);
    try {
      const r = await subirArquivo(f, f.name);
      aoMudar({ ...agora.current, tipo: tipos.includes(r.tipo) ? r.tipo : agora.current.tipo, midia_url: r.midia_url, midia_nome: r.midia_nome });
    } finally { setSubindo(false); }
  });
  const modelo = modelosOficiais.find((m) => m.id === valor.id_modelo_oficial);
  return (
    <div className="mag-conteudo">
      <div className="seg">{tipos.map((t) => (
        <button key={t} type="button" className={valor.tipo === t ? "on" : ""} onClick={() => aoMudar({ ...valor, tipo: t, midia_url: null, midia_nome: null })}>
          {NOME_TIPO[t]}</button>))}
      </div>
      {valor.tipo === "modelo_oficial" ? (
        <div className="field">
          <select value={valor.id_modelo_oficial ?? ""} onChange={(e) => {
            const m = modelosOficiais.find((x) => x.id === e.target.value);
            aoMudar({ ...valor, id_modelo_oficial: m?.id ?? null, nome_modelo_oficial: m?.nome ?? null, texto: m?.texto ?? null,
              // O "{nome}" que aparece no campo vai junto: só mostrado, a mensagem saía sem a variável e a Meta recusava.
              parametros: Object.fromEntries((m?.parametros ?? []).map((p) => [p, /nome/i.test(p) ? "{nome}" : ""])) });
          }}>
            <option value="">{modelosOficiais.length ? "Escolha o modelo aprovado…" : "Nenhum modelo aprovado neste número"}</option>
            {modelosOficiais.map((m) => <option key={m.id} value={m.id}>{m.nome}</option>)}
          </select>
          {modelo && <div className="mag-modelo-texto">{modelo.texto}</div>}
          {modelo?.parametros.map((p) => (
            <label key={p} className="mag-param">Variável <code>{`{{${p}}}`}</code>
              <input className="inp" placeholder={/nome/i.test(p) ? "{nome}" : ""} value={valor.parametros?.[p] ?? (/nome/i.test(p) ? "{nome}" : "")}
                onChange={(e) => aoMudar({ ...valor, parametros: { ...(valor.parametros || {}), [p]: e.target.value } })} />
            </label>))}
          {!!modelo?.parametros.length && <span className="ajuda">Use <code>{"{nome}"}</code> para o primeiro nome de cada contato: a sequência serve para todos.</span>}
        </div>
      ) : (
        <>
          {valor.tipo !== "texto" && (
            <div className={`mag-anexo${valor.midia_url ? " cheio" : ""}`}>
              {subindo ? <><RefreshCw className="gira" />Enviando o arquivo…</> : valor.midia_url ? <><Paperclip />{valor.midia_nome}</> : <><Paperclip />Escolha o arquivo (até 16 MB)</>}
              <button type="button" className="btn sm" style={{ marginLeft: "auto" }} onClick={() => setBiblioteca(true)}><Library />Biblioteca</button>
              <label className="btn sm">{valor.midia_url ? "Trocar" : "Enviar novo"}
                <input type="file" hidden accept={valor.tipo === "audio" ? "audio/*" : valor.tipo === "imagem" ? "image/*" : valor.tipo === "video" ? "video/*" : undefined}
                  onChange={(e) => e.target.files?.[0] && subir(e.target.files[0])} />
              </label>
            </div>
          )}
          {valor.tipo !== "audio" && (
            <div className="field">
              <textarea rows={valor.tipo === "texto" ? 4 : 2} placeholder={valor.tipo === "texto" ? "Escreva a mensagem…" : "Legenda (opcional): vai logo depois do arquivo"}
                value={valor.texto ?? ""} onChange={(e) => aoMudar({ ...valor, texto: e.target.value })} />
            </div>
          )}
          {modelosProprios.length > 0 && (
            <select className="inp mag-usar" value="" onChange={(e) => {
              const m = modelosProprios.find((x) => x.id === e.target.value);
              if (m) aoMudar({ ...valor, tipo: m.midia_tipo || "texto", texto: m.texto, midia_url: m.midia_url, midia_nome: m.midia_nome });
            }}>
              <option value="">Usar um modelo…</option>
              {modelosProprios.map((m) => <option key={m.id} value={m.id}>{m.nome}</option>)}
            </select>
          )}
          {biblioteca && <EscolherDaBiblioteca tipo={valor.tipo} aoFechar={() => setBiblioteca(false)}
            aoEscolher={(m) => { aoMudar({ ...valor, midia_url: m.url, midia_nome: m.nome }); setBiblioteca(false); }} />}
        </>
      )}
    </div>
  );
}

function useModelos(canalId: string | null, tipoCanal: string | undefined) {
  const { dados: proprios } = useCarregar<{ modelos: ModeloProprio[] }>("/agendador/modelos", []);
  const { dados: oficiais } = useCarregar<{ modelos: ModeloOficial[] }>(tipoCanal === "oficial" && canalId ? `/agendador/canais/${canalId}/modelos-oficiais` : null, [canalId, tipoCanal]);
  return { proprios: proprios?.modelos ?? [], oficiais: oficiais?.modelos ?? [] };
}

// ================================================================================================ agendar pelo painel
function ModalAgendar({ canais, aoFechar, aoAgendar, sequenciaInicial }: { canais: CanalAg[]; aoFechar: () => void; aoAgendar: () => void; sequenciaInicial?: string }) {
  const ativos = canais.filter((c) => c.ativo);
  const [idCanal, setIdCanal] = useState(ativos[0]?.id ?? "");
  const canal = ativos.find((c) => c.id === idCanal);
  const [telefone, setTelefone] = useState("");
  const [nome, setNome] = useState("");
  const [modo, setModo] = useState<"mensagem" | "sequencia">(sequenciaInicial ? "sequencia" : "mensagem");
  const [conteudo, setConteudo] = useState<Passo>({ qtd: 0, unidade: "dia", tipo: canal?.tipo === "oficial" ? "modelo_oficial" : "texto", texto: "" });
  const amanha9 = useMemo(() => { const d = new Date(); d.setDate(d.getDate() + 1); d.setHours(9, 0, 0, 0); return d; }, []);
  const [quando, setQuando] = useState<Date>(amanha9);
  const [idSeq, setIdSeq] = useState(sequenciaInicial ?? "");
  const { proprios, oficiais } = useModelos(idCanal, canal?.tipo);
  const { dados: seqs } = useCarregar<{ sequencias: Sequencia[] }>("/agendador/sequencias", []);
  const seqsDoCanal = (seqs?.sequencias ?? []).filter((s) => s.ativa && s.tipo_canal === canal?.tipo
    && (!s.id_canal_helena || s.id_canal_helena === idCanal));
  const { ocupado, executar } = useAcao();
  useEffect(() => { setConteudo((c) => ({ ...c, tipo: canal?.tipo === "oficial" ? "modelo_oficial" : "texto", id_modelo_oficial: null })); }, [canal?.tipo]);
  useEffect(() => {
    const alvo = (seqs?.sequencias ?? []).find((x) => x.id === sequenciaInicial);
    if (alvo && canal?.tipo !== alvo.tipo_canal) { const c = ativos.find((x) => x.tipo === alvo.tipo_canal); if (c) setIdCanal(c.id); }
  }, [seqs, sequenciaInicial]);
  const agendar = () => executar(async () => {
    const corpo: Record<string, unknown> = { id_canal: idCanal, telefone, nome: nome || null };
    if (modo === "sequencia") corpo.id_sequencia = idSeq;
    else { corpo.quando = quando.toISOString(); corpo.conteudo = conteudo; }
    await enviar("/agendador/agendar", corpo);
    aoAgendar();
  }, modo === "sequencia" ? "Sequência iniciada." : "Mensagem agendada.");
  return (
    <Modal titulo="Agendar mensagem" largura={620} aoFechar={aoFechar}
      texto="Para um contato pelo telefone. Dentro de uma conversa, use o botão Mensagem Agendada da LawChat (fica a nota no atendimento)."
      rodape={<><span className="sp" /><button className="btn ghost" onClick={aoFechar}>Cancelar</button>
        <button className="btn pri" disabled={ocupado || !telefone || !idCanal || (modo === "sequencia" && !idSeq)} onClick={agendar}><CalendarClock />Agendar</button></>}>
      {!ativos.length ? <Alerta tipo="warn">Nenhum número ativo. Sincronize os números em Sequências › Números.</Alerta> : (
        <div className="mag-form">
          <div className="grid2">
            <div className="field"><label>Por qual número</label>
              <select value={idCanal} onChange={(e) => setIdCanal(e.target.value)}>
                {ativos.map((c) => <option key={c.id} value={c.id}>{formatarTelefone(c.numero)}{c.nome ? ` · ${c.nome}` : ""} ({c.tipo === "oficial" ? "oficial" : "comum"})</option>)}
              </select></div>
            <div className="field"><label>Telefone do contato</label><input placeholder="(11) 99999-9999" value={telefone} onChange={(e) => setTelefone(e.target.value)} /></div>
          </div>
          <div className="field"><label>Nome (opcional)</label><input value={nome} onChange={(e) => setNome(e.target.value)} /></div>
          <div className="seg"><button className={modo === "mensagem" ? "on" : ""} onClick={() => setModo("mensagem")}>Uma mensagem</button>
            <button className={modo === "sequencia" ? "on" : ""} onClick={() => setModo("sequencia")}>Sequência</button></div>
          {modo === "mensagem" ? (<>
            {canal?.tipo === "oficial" && <Alerta tipo="info">Pelo painel não há atendimento aberto: no número oficial só sai modelo aprovado. Mensagem comum dentro da janela de 24 h se agenda pelo botão da conversa.</Alerta>}
            <EditorConteudo valor={conteudo} aoMudar={setConteudo} tipoCanal={canal?.tipo ?? "nao_oficial"} modelosOficiais={oficiais} modelosProprios={proprios} />
            <div className="field"><label>Quando</label><SeletorDataHora valor={quando} aoMudar={setQuando} /></div>
          </>) : (
            <div className="field"><label>Sequência</label>
              <select value={idSeq} onChange={(e) => setIdSeq(e.target.value)}>
                <option value="">{seqsDoCanal.length ? "Escolha…" : "Nenhuma sequência para este tipo de número"}</option>
                {seqsDoCanal.map((s) => <option key={s.id} value={s.id}>{s.nome} ({s.passos.length} mensagens)</option>)}
              </select></div>
          )}
        </div>
      )}
    </Modal>
  );
}

// ================================================================================================ sequências (lista + detalhe)
/** Cor fixa de cada sequência (a mesma na lista, no detalhe e na fila de Agendadas): separa uma da outra de longe. */
const CORES_SEQ = ["#16A34A", "#2563EB", "#9333EA", "#EA580C", "#0891B2", "#DB2777", "#CA8A04", "#4F46E5"];
export function corDaSequencia(chave: string | null | undefined): string {
  let h = 0;
  for (const c of String(chave || "")) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return CORES_SEQ[h % CORES_SEQ.length];
}
interface ResultadoPasso { passo: number; na_fila: number; enviadas: number; lidas: number; responderam: number; problemas: number; canceladas: number }
interface Resultados { execucoes: Record<string, number>; passos: ResultadoPasso[] }

function AbaSequencias({ canais, janelaPadrao, aoMudar }: { canais: CanalAg[]; janelaPadrao: Janela; aoMudar: () => void }) {
  const { dados, erro, recarregar } = useCarregar<{ sequencias: Sequencia[] }>("/agendador/sequencias", []);
  const [editando, setEditando] = useState<Sequencia | "nova" | null>(null);
  const [idAberta, setIdAberta] = useState<string | null>(null);
  const [verArquivadas, setVerArquivadas] = useState(false);
  const [filtroNumero, setFiltroNumero] = useState("");          // dono, 17/12: ver as sequências de cada número
  const { ocupado, executar } = useAcao();
  const sincronizar = () => executar(async () => { await api("/agendador/canais?sincronizar=1"); aoMudar(); }, "Números sincronizados com a LawChat.");
  if (!dados) return <Carregando erro={erro} />;
  const doNumero = (s: Sequencia) => !filtroNumero || (filtroNumero === "sem" ? !s.id_canal_helena : s.id_canal_helena === filtroNumero);
  const ativas = dados.sequencias.filter((s) => s.ativa && doNumero(s));
  const arquivadas = dados.sequencias.filter((s) => !s.ativa && doNumero(s));
  const aberta = [...ativas, ...arquivadas].find((s) => s.id === idAberta) ?? ativas[0] ?? arquivadas[0] ?? null;
  // só os números que têm sequência, com quantas
  const porNumero = new Map<string, number>();
  dados.sequencias.forEach((s) => porNumero.set(s.id_canal_helena || "sem", (porNumero.get(s.id_canal_helena || "sem") ?? 0) + 1));
  const opcoesNumero = [...porNumero.entries()].map(([id, n]) => {
    const c = canais.find((x) => x.id === id);
    const rot = id === "sem" ? "Qualquer número" : c ? `${formatarTelefone(c.numero)}${c.nome ? ` · ${c.nome}` : ""}${c.tipo === "oficial" ? " · API oficial" : ""}` : "Número removido";
    return { id, rot, n };
  }).sort((a, b) => a.rot.localeCompare(b.rot));
  const mudou = () => { recarregar(); aoMudar(); };
  const numeroDe = (id: string) => { const c = canais.find((x) => x.id === id); return c ? formatarTelefone(c.numero).slice(-10) : "número removido"; };
  return (
    <>
      {!dados.sequencias.length ? (
        <section className="panel"><div className="panel-b mag-vazio-seq">
          <ListOrdered />
          <b>Crie a primeira sequência</b>
          <p>Uma sequência é uma série de mensagens que sai sozinha depois que você coloca o contato nela: por exemplo, 3 lembretes
            de documentos em 7 dias. Enquanto roda, o contato fica com uma etiqueta e, se responder, ela pausa e você continua de onde parou.</p>
          <div className="mag-vazio-acoes"><button className="btn pri" onClick={() => setEditando("nova")}><Plus />Nova sequência</button>
            <button className="btn" disabled={ocupado} onClick={sincronizar}><RefreshCw />Sincronizar números</button></div>
        </div></section>
      ) : (
        <div className="mag-md">
          <aside className="mag-md-lista">
            <div className="mag-md-topo">
              <b>{ativas.length} sequência{ativas.length === 1 ? "" : "s"}</b>
              <button className="btn sm pri" onClick={() => setEditando("nova")}><Plus />Nova</button>
            </div>
            {opcoesNumero.length > 1 && (
              <select className="mag-md-filtro" value={filtroNumero} aria-label="Filtrar por número"
                onChange={(e) => { setFiltroNumero(e.target.value); setIdAberta(null); }}>
                <option value="">Todos os números ({dados.sequencias.length})</option>
                {opcoesNumero.map((o) => <option key={o.id} value={o.id}>{o.rot} ({o.n})</option>)}
              </select>)}
            {!ativas.length && !arquivadas.length && <small className="mag-md-nada">Nenhuma sequência neste número.</small>}
            {ativas.map((s) => <ItemSequencia key={s.id} s={s} ativa={aberta?.id === s.id} aoAbrir={() => setIdAberta(s.id)} numeroDe={numeroDe} />)}
            {arquivadas.length > 0 && <>
              <button className="mag-md-arq" onClick={() => setVerArquivadas(!verArquivadas)}>{verArquivadas ? "Esconder" : "Ver"} arquivadas ({arquivadas.length})</button>
              {verArquivadas && arquivadas.map((s) => <ItemSequencia key={s.id} s={s} ativa={aberta?.id === s.id} aoAbrir={() => setIdAberta(s.id)} numeroDe={numeroDe} />)}
            </>}
            <button className="btn sm ghost mag-md-sinc" disabled={ocupado} onClick={sincronizar}><RefreshCw />Sincronizar números da LawChat</button>
          </aside>
          {aberta && <DetalheSequencia key={aberta.id} s={aberta} canais={canais} aoEditar={() => setEditando(aberta)} aoMudar={mudou} />}
        </div>
      )}
      {editando && <EditorSequencia sequencia={editando === "nova" ? null : editando} canais={canais} janelaPadrao={janelaPadrao}
        aoFechar={() => setEditando(null)} aoSalvar={() => { setEditando(null); mudou(); }} />}
    </>
  );
}

function ItemSequencia({ s, ativa, aoAbrir, numeroDe }: { s: Sequencia; ativa: boolean; aoAbrir: () => void; numeroDe?: (id: string) => string }) {
  const terminadas = s.total - s.ativas;
  return (
    <button type="button" className={`mag-md-item${ativa ? " on" : ""}${s.ativa ? "" : " arquivada"}`} onClick={aoAbrir}
      style={{ ["--cor" as any]: corDaSequencia(s.id) }}>
      <span className="mag-md-cor" />
      <span className="mag-md-txt">
        <b>{s.nome}</b>
        <small>{s.passos.length} mensage{s.passos.length === 1 ? "m" : "ns"} · {s.tipo_canal === "oficial" ? "API oficial" : "número comum"}
          {numeroDe && s.id_canal_helena ? ` · ${numeroDe(s.id_canal_helena)}` : ""}</small>
      </span>
      <span className="mag-md-num">
        <b>{s.ativas}</b><small>rodando</small>
      </span>
      {terminadas > 0 && <span className="mag-md-taxa" title="Contatos que responderam, entre os que já terminaram">{pct(s.responderam, terminadas)}%</span>}
    </button>
  );
}

function DetalheSequencia({ s, canais, aoEditar, aoMudar }: { s: Sequencia; canais: CanalAg[]; aoEditar: () => void; aoMudar: () => void }) {
  const { dados: res, recarregar: recarregarRes } = useCarregar<Resultados>(`/agendador/sequencias/${s.id}/resultados`, [s.id]);
  const [aba, setAba] = useState<"mensagens" | "contatos">("mensagens");
  const [colocar, setColocar] = useState(false);
  const { ocupado, executar } = useAcao();
  const [confirmar, janela] = useConfirmar();
  const cor = corDaSequencia(s.id);
  const ex = res?.execucoes ?? {};
  const terminadas = (ex.concluida ?? 0) + (ex.respondeu ?? 0) + (ex.cancelada ?? 0) + (ex.com_falha ?? 0);
  const arquivar = () => executar(async () => { await enviar(`/agendador/sequencias/${s.id}`, { ...s, ativa: !s.ativa }, "PATCH"); aoMudar(); },
    s.ativa ? "Sequência arquivada: some da lista de iniciar, as que estão rodando continuam." : "Sequência reativada.");
  const apagar = async () => {
    if (!await confirmar({ titulo: `Apagar “${s.nome}”?`, texto: "Só dá para apagar sem contatos rodando. O histórico das mensagens que já saíram fica.", confirmar: "Apagar", perigo: true })) return;
    await executar(async () => { await api(`/agendador/sequencias/${s.id}`, { metodo: "DELETE" }); aoMudar(); }, "Sequência apagada.");
  };
  return (
    <section className="panel mag-det" style={{ ["--cor" as any]: cor }}>
      <div className="mag-det-cab">
        <div className="mag-det-titulo">
          <span className="mag-det-cor" />
          <div>
            <h2>{s.nome}{!s.ativa && <span className="chip">Arquivada</span>}</h2>
            {s.descricao && <p>{s.descricao}</p>}
            <div className="mag-chips">
              <span className={`chip ${s.tipo_canal === "oficial" ? "info" : ""}`}>{s.tipo_canal === "oficial" ? "API oficial" : "Número comum"}
                {" · "}{s.id_canal_helena ? formatarTelefone(canais.find((c) => c.id === s.id_canal_helena)?.numero) || "número removido" : "qualquer número comum"}</span>
              <span className="chip"><Clock size={11} />{janelaLegivel(s.janela)}</span>
              {s.etiqueta && <span className="chip ok">🏷️ {s.etiqueta}</span>}
              <span className={`chip ${s.parar_ao_responder ? "info" : "warn"}`}>{s.parar_ao_responder ? "pausa se o contato responder" : "continua mesmo se responder"}</span>
            </div>
          </div>
        </div>
        <div className="mag-det-acoes">
          {s.ativa && <button className="btn sm pri" onClick={() => setColocar(true)}><Send />Colocar contato</button>}
          <button className="btn sm" onClick={aoEditar}>Editar</button>
          <button className="btn sm ghost" disabled={ocupado} onClick={arquivar}>{s.ativa ? "Arquivar" : "Reativar"}</button>
          <button className="btn sm ghost bad" disabled={ocupado} onClick={apagar} aria-label="Apagar"><Trash2 /></button>
        </div>
      </div>
      <div className="mag-det-kpis">
        <div><span>Rodando agora</span><b>{ex.ativa ?? 0}</b></div>
        <div className="ok"><span>Responderam</span><b>{pct(ex.respondeu ?? 0, terminadas)}%</b><small>{ex.respondeu ?? 0} de {terminadas} que terminaram</small></div>
        <div><span>Até o fim sem resposta</span><b>{ex.concluida ?? 0}</b></div>
        <div><span>Canceladas</span><b>{ex.cancelada ?? 0}</b>{(ex.com_falha ?? 0) > 0 && <small className="bad">{ex.com_falha} com falha</small>}</div>
      </div>
      <div className="tabs mag-det-abas">
        <button className={aba === "mensagens" ? "on" : ""} onClick={() => setAba("mensagens")}><ListOrdered />Mensagens e resultado</button>
        <button className={aba === "contatos" ? "on" : ""} onClick={() => setAba("contatos")}><Search />Contatos ({s.total})</button>
      </div>
      {aba === "mensagens" ? (
        <ol className="mag-trilha">
          <li className="inicio"><span className="mag-trilha-ponto" /><div><b>Contato entra na sequência</b>
            <small>{s.etiqueta ? `ganha a etiqueta “${s.etiqueta}”` : "sem etiqueta"} · as mensagens contam a partir daqui</small></div></li>
          {s.passos.map((p, i) => {
            const r = res?.passos.find((x) => x.passo === i + 1);
            return (
              <li key={i}>
                <span className="mag-trilha-ponto">{i + 1}</span>
                <div className="mag-trilha-corpo">
                  <div className="mag-trilha-quando"><b>{tempoLegivel(p)}</b><span className="mag-tipo">{ICONE_TIPO[p.tipo]}</span>{NOME_TIPO[p.tipo]}</div>
                  <div className="mag-trilha-texto">{p.tipo === "modelo_oficial" ? `Modelo “${p.nome_modelo_oficial}”` : p.tipo === "texto" ? p.texto
                    : `${p.midia_nome || NOME_TIPO[p.tipo]}${p.texto ? ` — ${p.texto}` : ""}`}</div>
                  {r && (r.enviadas + r.na_fila + r.problemas) > 0 && (
                    <div className="mag-trilha-num">
                      <span><b>{r.enviadas}</b> enviadas</span>
                      <span><b>{pct(r.lidas, r.enviadas)}%</b> lidas</span>
                      <span className="ok"><b>{r.responderam}</b> responderam aqui</span>
                      {r.na_fila > 0 && <span><b>{r.na_fila}</b> na fila</span>}
                      {r.problemas > 0 && <span className="bad"><b>{r.problemas}</b> não saíram</span>}
                    </div>
                  )}
                </div>
              </li>
            );
          })}
          <li className="fim"><span className="mag-trilha-ponto" /><div><b>Fim</b>
            <small>{s.parar_ao_responder ? "ou antes, se o contato responder" : "mesmo que o contato responda"} · a etiqueta sai</small></div></li>
        </ol>
      ) : <ContatosDaSequencia sequencia={s} aoMudar={() => { recarregarRes(); aoMudar(); }} />}
      {colocar && <ModalAgendar canais={canais} sequenciaInicial={s.id} aoFechar={() => setColocar(false)}
        aoAgendar={() => { setColocar(false); recarregarRes(); aoMudar(); }} />}
      {janela}
    </section>
  );
}

function ContatosDaSequencia({ sequencia, aoMudar }: { sequencia: Sequencia; aoMudar: () => void }) {
  const [filtro, setFiltro] = useState("ativa");
  const { dados, erro, recarregar } = useCarregar<{ execucoes: Execucao[] }>(
    `/agendador/execucoes?sequencia=${sequencia.id}${filtro ? `&situacao=${filtro}` : ""}`, [sequencia.id, filtro]);
  const { ocupado, executar } = useAcao();
  const [confirmar, janela] = useConfirmar();
  const cancelar = async (e: Execucao) => {
    if (!await confirmar({ titulo: "Tirar o contato da sequência?", texto: "O que ainda não saiu é cancelado e a etiqueta sai do contato.", confirmar: "Tirar da sequência", perigo: true })) return;
    await executar(async () => { await enviar(`/agendador/execucoes/${e.id}/cancelar`, {}); recarregar(); aoMudar(); }, "Contato tirado da sequência.");
  };
  // dono, 17/12: pausar guarda o que falta; continuar retoma de onde parou, com os mesmos intervalos
  const pausar = (e: Execucao) => executar(async () => { await enviar(`/agendador/execucoes/${e.id}/pausar`, {}); recarregar(); aoMudar(); },
    "Sequência pausada: o que falta ficou guardado.");
  const continuar = (e: Execucao) => executar(async () => { await enviar(`/agendador/execucoes/${e.id}/continuar`, {}); recarregar(); aoMudar(); },
    "Sequência reativada de onde parou.");
  return (
    <div className="mag-det-contatos">
      <div className="seg">{[["ativa", "Rodando"], ["pausada", "Pausadas"], ["respondeu", "Responderam"], ["concluida", "Terminaram"], ["cancelada", "Canceladas"], ["", "Todos"]].map(([k, r]) => (
        <button key={k} className={filtro === k ? "on" : ""} onClick={() => setFiltro(k)}>{r}</button>))}</div>
      {!dados ? <Carregando erro={erro} /> : !dados.execucoes.length ? <Vazio>Ninguém aqui.</Vazio> : (
        <div className="mag-execs">{dados.execucoes.map((e) => {
          const [rot, cor] = SITUACAO_EXEC[e.situacao] ?? [e.situacao, ""];
          return (
            <div key={e.id} className="mag-exec">
              <div><b>{e.nome_contato || formatarTelefone(e.telefone)}</b>
                <small>{formatarTelefone(e.telefone)} · entrou {dataHora(e.iniciada_em)}{e.criado_por ? ` por ${e.criado_por}` : ""}</small></div>
              <div className="mag-exec-prog" title={`${e.enviadas} de ${e.total} enviadas`}>
                <i style={{ width: `${pct(e.enviadas, e.total)}%` }} /></div>
              <span className="mag-prog">{e.enviadas}/{e.total}{e.situacao === "pausada"
                ? ` · ${e.faltam ?? 0} guardada${e.faltam === 1 ? "" : "s"}${e.motivo === "o contato respondeu" ? " · respondeu" : ""}`
                : e.proxima ? ` · próxima ${dataHora(e.proxima)}` : ""}</span>
              <span className={`chip ${cor}`}>{rot}</span>
              {e.situacao === "ativa" && <button className="btn sm" disabled={ocupado} onClick={() => pausar(e)}><Pause />Pausar</button>}
              {e.situacao === "pausada" && <button className="btn sm pri" disabled={ocupado} onClick={() => continuar(e)}><Play />Reativar sequência</button>}
              {(e.situacao === "ativa" || e.situacao === "pausada") && <button className="btn sm bad" disabled={ocupado} onClick={() => cancelar(e)}>Tirar</button>}
            </div>);
        })}</div>
      )}
      {janela}
    </div>
  );
}

function EditorSequencia({ sequencia, canais, janelaPadrao, aoFechar, aoSalvar }: {
  sequencia: Sequencia | null; canais: CanalAg[]; janelaPadrao: Janela; aoFechar: () => void; aoSalvar: () => void;
}) {
  const [nome, setNome] = useState(sequencia?.nome ?? "");
  const [descricao, setDescricao] = useState(sequencia?.descricao ?? "");
  const [tipoCanal, setTipoCanal] = useState<"oficial" | "nao_oficial">(sequencia?.tipo_canal ?? (canais.some((c) => c.tipo === "nao_oficial") || !canais.length ? "nao_oficial" : "oficial"));
  const [etiqueta, setEtiqueta] = useState(sequencia?.etiqueta ?? (sequencia ? "" : "📅 Sequência ativa"));
  const [parar, setParar] = useState(sequencia?.parar_ao_responder ?? true);
  const [comJanela, setComJanela] = useState(sequencia ? !!sequencia.janela?.dias?.length : true);
  const [janela, setJanela] = useState<Janela>(sequencia?.janela?.dias?.length ? sequencia.janela : janelaPadrao);
  const [passos, setPassos] = useState<Passo[]>(sequencia?.passos ?? [{ qtd: 0, unidade: "hora", tipo: tipoCanal === "oficial" ? "modelo_oficial" : "texto", texto: "" }]);
  // A sequência fica presa ao número: os modelos aprovados são de cada número oficial (dono, 16/12).
  const doTipo = (t: string) => canais.filter((c) => c.ativo && c.tipo === t);
  const [idCanal, setIdCanal] = useState<string>(sequencia?.id_canal_helena ?? (tipoCanal === "oficial" ? doTipo("oficial")[0]?.id ?? "" : ""));
  const { proprios, oficiais } = useModelos(tipoCanal === "oficial" ? idCanal || null : null, tipoCanal);
  const { ocupado, executar } = useAcao();
  const mudarPasso = (i: number, p: Passo) => setPassos((ps) => ps.map((x, j) => (j === i ? p : x)));
  const mover = (i: number, d: number) => { const n = [...passos]; const [x] = n.splice(i, 1); n.splice(i + d, 0, x); setPassos(n); };
  const salvar = () => executar(async () => {
    const corpo = { nome, descricao: descricao || null, tipo_canal: tipoCanal, id_canal_helena: idCanal || null, passos, janela: comJanela ? janela : {}, etiqueta: etiqueta || null,
      parar_ao_responder: parar, ativa: sequencia?.ativa ?? true };
    if (sequencia) await enviar(`/agendador/sequencias/${sequencia.id}`, corpo, "PATCH");
    else await enviar("/agendador/sequencias", corpo);
    aoSalvar();
  }, "Sequência salva.");
  return (
    <Modal titulo={sequencia ? "Editar sequência" : "Nova sequência"} largura={760} aoFechar={aoFechar}
      texto="Cada mensagem conta a partir do momento em que a sequência começa, não da mensagem anterior. Editar não muda o que já foi agendado."
      rodape={<><span className="sp" /><button className="btn ghost" onClick={aoFechar}>Cancelar</button>
        <button className="btn pri" disabled={ocupado || !nome.trim() || !passos.length} onClick={salvar}>Salvar sequência</button></>}>
      <div className="mag-form">
        <div className="grid2">
          <div className="field"><label>Nome</label><input value={nome} maxLength={80} placeholder="Ex.: Follow-up de documentos" onChange={(e) => setNome(e.target.value)} /></div>
          <div className="field"><label>Tipo de número</label>
            <select value={tipoCanal} disabled={!!sequencia} onChange={(e) => { const t = e.target.value as "oficial" | "nao_oficial"; setTipoCanal(t);
              setIdCanal(t === "oficial" ? doTipo("oficial")[0]?.id ?? "" : "");
              setPassos(passos.map((p) => ({ ...p, tipo: t === "oficial" ? "modelo_oficial" : p.tipo === "modelo_oficial" ? "texto" : p.tipo }))); }}>
              <option value="nao_oficial">Número comum (texto, áudio, imagem, documento)</option>
              <option value="oficial">API oficial (só modelos aprovados)</option>
            </select></div>
        </div>
        <div className="grid2">
          <div className="field"><label>Número</label>
            <select value={idCanal} onChange={(e) => { setIdCanal(e.target.value);
              if (tipoCanal === "oficial") setPassos(passos.map((p) => ({ ...p, id_modelo_oficial: null, nome_modelo_oficial: null, texto: null, parametros: {} }))); }}>
              {tipoCanal === "nao_oficial" && <option value="">Qualquer número comum do escritório</option>}
              {tipoCanal === "oficial" && !doTipo("oficial").length && <option value="">Nenhum número oficial ativo</option>}
              {doTipo(tipoCanal).map((c) => <option key={c.id} value={c.id}>{formatarTelefone(c.numero)}{c.nome ? ` · ${c.nome}` : ""}</option>)}
            </select>
            <span className="ajuda">{tipoCanal === "oficial" ? "Os modelos aprovados são deste número: a sequência só roda nele." : "Prenda a um número ou deixe para qualquer número comum."}</span></div>
          <div className="field"><label>Descrição (opcional)</label><input value={descricao} maxLength={300} onChange={(e) => setDescricao(e.target.value)} /></div>
        </div>
        <div className="grid2">
          <div className="field"><label>Etiqueta enquanto roda</label><input value={etiqueta} maxLength={60} onChange={(e) => setEtiqueta(e.target.value)} />
            <span className="ajuda">Posta no contato ao começar; sai quando a sequência termina ou é cancelada (pausada, fica).</span></div>
          <div className="field"><label>Se o contato responder</label>
            <div className="mag-interruptor"><Interruptor ligado={parar} aoMudar={setParar} rotulo="Pausar ao responder" />
              <span>{parar ? "Pausa a sequência (o resto fica guardado para continuar)" : "Continua mandando"}</span></div></div>
        </div>
        <div className="field"><label>Horário de envio</label>
          <div className="mag-interruptor"><Interruptor ligado={comJanela} aoMudar={setComJanela} rotulo="Só no horário" />
            <span>{comJanela ? "Só nos dias e horas abaixo (fora disso, vai para o próximo horário)" : "Qualquer dia e hora"}</span></div>
          {comJanela && <div className="mag-janela">
            <div className="seg">{DIAS.map((d, i) => (
              <button key={d} type="button" className={janela.dias?.includes(i) ? "on" : ""} onClick={() => {
                const dias = new Set(janela.dias || []); dias.has(i) ? dias.delete(i) : dias.add(i); setJanela({ ...janela, dias: [...dias].sort() });
              }}>{d}</button>))}</div>
            <input className="inp" type="time" value={janela.inicio} onChange={(e) => setJanela({ ...janela, inicio: e.target.value })} />
            <span>às</span>
            <input className="inp" type="time" value={janela.fim} onChange={(e) => setJanela({ ...janela, fim: e.target.value })} />
          </div>}
        </div>
        <label className="lbl">Mensagens</label>
        <div className="mag-editor-passos">
          {passos.map((p, i) => (
            <div key={i} className="mag-passo-ed">
              <div className="mag-passo-cab">
                <span className="mag-num">{i + 1}</span>
                <input className="inp mag-qtd" type="number" min={0} max={1000} value={p.qtd} onChange={(e) => mudarPasso(i, { ...p, qtd: Number(e.target.value) })} />
                <select className="inp mag-uni" value={p.unidade} onChange={(e) => mudarPasso(i, { ...p, unidade: e.target.value })}>
                  {UNIDADES.map(([v, , pl]) => <option key={v} value={v}>{pl}</option>)}
                </select>
                <span className="mag-depois">depois de começar</span>
                <div className="mag-passo-acoes">
                  <button className="btn sm ghost" disabled={i === 0} onClick={() => mover(i, -1)} aria-label="Subir">↑</button>
                  <button className="btn sm ghost" disabled={i === passos.length - 1} onClick={() => mover(i, 1)} aria-label="Descer">↓</button>
                  <button className="btn sm ghost bad" disabled={passos.length === 1} onClick={() => setPassos(passos.filter((_, j) => j !== i))} aria-label="Tirar"><Trash2 /></button>
                </div>
              </div>
              <EditorConteudo valor={p} aoMudar={(n) => mudarPasso(i, n)} tipoCanal={tipoCanal} modelosOficiais={oficiais} modelosProprios={proprios} />
            </div>
          ))}
          <button className="btn" onClick={() => { const u = passos[passos.length - 1];
            setPassos([...passos, { qtd: (u?.qtd ?? 0) + 1, unidade: u?.unidade === "hora" || u?.unidade === "minuto" ? "dia" : u?.unidade ?? "dia",
              tipo: tipoCanal === "oficial" ? "modelo_oficial" : "texto", texto: "" }]); }}><Plus />Adicionar mensagem</button>
        </div>
      </div>
    </Modal>
  );
}

// ================================================================================================ modelos
function AbaModelos() {
  const { dados, erro, recarregar } = useCarregar<{ modelos: ModeloProprio[] }>("/agendador/modelos", []);
  const [editando, setEditando] = useState<ModeloProprio | "novo" | null>(null);
  const { executar } = useAcao();
  const [confirmar, janela] = useConfirmar();
  const apagar = async (m: ModeloProprio) => {
    if (!await confirmar({ titulo: `Apagar “${m.nome}”?`, texto: "O que já foi agendado com ele continua igual.", confirmar: "Apagar", perigo: true })) return;
    await executar(async () => { await api(`/agendador/modelos/${m.id}`, { metodo: "DELETE" }); recarregar(); }, "Modelo apagado.");
  };
  if (!dados) return <Carregando erro={erro} />;
  return (
    <>
      <div className="mag-barra"><p>Mensagens prontas para o número comum (texto e anexo). No número oficial, os modelos são os aprovados pela Meta na LawChat.</p>
        <button className="btn pri" onClick={() => setEditando("novo")}><Plus />Novo modelo</button></div>
      <section className="panel"><div className="panel-b">
        {!dados.modelos.length ? <Vazio icone={<FileText />}>Nenhum modelo ainda.</Vazio> : (
          <div className="mag-modelos">{dados.modelos.map((m) => (
            <div key={m.id} className="mag-modelo">
              <span className="mag-tipo">{ICONE_TIPO[m.midia_tipo || "texto"]}</span>
              <div><b>{m.nome}</b><p>{m.midia_nome ? `📎 ${m.midia_nome}${m.texto ? " · " : ""}` : ""}{m.texto}</p></div>
              <button className="btn sm" onClick={() => setEditando(m)}>Editar</button>
              <button className="btn sm ghost bad" onClick={() => apagar(m)}><Trash2 /></button>
            </div>))}
          </div>)}
      </div></section>
      {editando && <EditorModelo modelo={editando === "novo" ? null : editando} aoFechar={() => setEditando(null)} aoSalvar={() => { setEditando(null); recarregar(); }} />}
      {janela}
    </>
  );
}

function EditorModelo({ modelo, aoFechar, aoSalvar }: { modelo: ModeloProprio | null; aoFechar: () => void; aoSalvar: () => void }) {
  const [nome, setNome] = useState(modelo?.nome ?? "");
  const [passo, setPasso] = useState<Passo>({ qtd: 0, unidade: "dia", tipo: modelo?.midia_tipo || "texto", texto: modelo?.texto ?? "",
    midia_url: modelo?.midia_url, midia_nome: modelo?.midia_nome });
  const { ocupado, executar } = useAcao();
  const salvar = () => executar(async () => {
    const corpo = { nome, texto: passo.texto || null, midia_tipo: passo.tipo === "texto" ? null : passo.tipo, midia_url: passo.tipo === "texto" ? null : passo.midia_url,
      midia_nome: passo.tipo === "texto" ? null : passo.midia_nome };
    if (modelo) await enviar(`/agendador/modelos/${modelo.id}`, corpo, "PATCH"); else await enviar("/agendador/modelos", corpo);
    aoSalvar();
  }, "Modelo salvo.");
  return (
    <Modal titulo={modelo ? "Editar modelo" : "Novo modelo"} largura={600} aoFechar={aoFechar}
      rodape={<><span className="sp" /><button className="btn ghost" onClick={aoFechar}>Cancelar</button><button className="btn pri" disabled={ocupado || !nome.trim()} onClick={salvar}>Salvar</button></>}>
      <div className="mag-form">
        <div className="field"><label>Nome</label><input value={nome} maxLength={80} onChange={(e) => setNome(e.target.value)} /></div>
        <EditorConteudo valor={passo} aoMudar={setPasso} tipoCanal="nao_oficial" modelosOficiais={[]} modelosProprios={[]} />
      </div>
    </Modal>
  );
}

// ================================================================================================ resultados
function AbaResultados({ metricas }: { metricas: Metricas }) {
  const m = metricas.mensagens, s = metricas.sequencias;
  const maior = Math.max(1, ...metricas.por_dia.map((d) => d.enviadas));
  const terminadas = s.concluidas + s.responderam + s.canceladas;
  return (
    <div className="grid2">
      <section className="panel"><div className="panel-h"><h3>Envios por dia (30 dias)</h3></div><div className="panel-b">
        {!metricas.por_dia.length ? <Vazio>Nenhum envio ainda.</Vazio> : (
          <div className="mag-barras">{metricas.por_dia.map((d) => (
            <div key={d.dia} className="mag-barra-col" title={`${d.dia}: ${d.enviadas} enviadas, ${d.responderam} responderam`}>
              <div className="mag-barra-t" style={{ height: `${(d.enviadas / maior) * 100}%` }}>
                <div className="mag-barra-r" style={{ height: `${pct(d.responderam, d.enviadas)}%` }} /></div>
              <span>{d.dia.slice(8, 10)}</span>
            </div>))}
          </div>)}
        <div className="mag-legenda"><span><i className="t" />enviadas</span><span><i className="r" />o contato respondeu</span></div>
      </div></section>
      <section className="panel"><div className="panel-h"><h3>Funil das mensagens</h3></div><div className="panel-b">
        {[["Agendadas", m.agendadas], ["Enviadas", m.enviadas], ["Entregues", m.entregues], ["Lidas", m.lidas], ["Responderam", m.responderam]].map(([r, v]) => (
          <div key={r as string} className="mag-funil"><span>{r}</span><div><i style={{ width: `${pct(v as number, Math.max(1, m.agendadas))}%` }} /></div><b>{v}</b></div>))}
        <div className="mag-rodape-n"><span>{m.falharam} não saíram</span><span>{m.canceladas} canceladas</span>
          <span>atraso médio {m.atraso_medio_s ? `${Math.round(m.atraso_medio_s)} s` : "—"}</span></div>
      </div></section>
      <section className="panel"><div className="panel-h"><h3>Sequências (30 dias)</h3></div><div className="panel-b">
        <div className="kpis mag-kpis-seq">
          <div className="kpi"><span>Iniciadas</span><b>{s.iniciadas}</b></div>
          <div className="kpi"><span>Em andamento</span><b>{s.ativas}</b></div>
          <div className="kpi ok"><span>Respondeu</span><b>{pct(s.responderam, terminadas)}%</b><small>{s.responderam} pararam porque o contato respondeu</small></div>
          <div className="kpi"><span>Até o fim sem resposta</span><b>{s.concluidas}</b></div>
        </div>
      </div></section>
      <section className="panel"><div className="panel-h"><h3>Em qual mensagem o contato responde</h3></div><div className="panel-b">
        {!metricas.resposta_por_passo.length ? <Vazio>Ainda sem respostas a sequências.</Vazio> : (
          metricas.resposta_por_passo.map((p) => {
            const total = metricas.resposta_por_passo.reduce((a, x) => a + x.responderam, 0);
            return <div key={p.passo} className="mag-funil"><span>{p.passo}ª mensagem</span><div><i style={{ width: `${pct(p.responderam, total)}%` }} /></div><b>{p.responderam}</b></div>;
          }))}
      </div></section>
    </div>
  );
}

// ================================================================================================ calendário próprio
/** Substitui o <input type="datetime-local"> (o calendário cinza do sistema): abre suave, desliza ao trocar de mês,
 *  o dia escolhido "pula", e a hora vai por botões (horários comuns) + ajuste fino de hora e de 5 em 5 minutos. */
const MESES_LONGOS = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"];
const HORAS_RAPIDAS = [8, 9, 10, 11, 14, 15, 16, 18];
const mesmoDia = (a: Date | null, b: Date | null) => !!a && !!b && a.toDateString() === b.toDateString();
function quandoLegivel(d: Date) {
  const hoje = new Date(), amanha = new Date(); amanha.setDate(hoje.getDate() + 1);
  const dia = mesmoDia(d, hoje) ? "hoje" : mesmoDia(d, amanha) ? "amanhã"
    : d.toLocaleDateString("pt-BR", { weekday: "short", day: "numeric", month: "short" }).replace(".", "");
  return `${dia} às ${d.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" })}`;
}
function faltaLegivel(d: Date) {
  const m = Math.round((d.getTime() - Date.now()) / 60000);
  if (m < 2) return "agora"; if (m < 60) return `em ${m} min`;
  const h = Math.round(m / 60); if (h < 24) return `em ${h} h`;
  const dd = Math.round(h / 24); return `em ${dd} dia${dd > 1 ? "s" : ""}`;
}

export function SeletorDataHora({ valor, aoMudar }: { valor: Date; aoMudar: (d: Date) => void }) {
  const [aberto, setAberto] = useState(false);
  const [mes, setMes] = useState(() => new Date(valor.getFullYear(), valor.getMonth(), 1));
  const [anim, setAnim] = useState<"prox" | "ant" | "">("");
  const [pulo, setPulo] = useState(0);
  const hoje = new Date(); hoje.setHours(0, 0, 0, 0);
  const ini = new Date(mes.getFullYear(), mes.getMonth(), 1 - mes.getDay());
  const dias = Array.from({ length: 42 }, (_, i) => new Date(ini.getFullYear(), ini.getMonth(), ini.getDate() + i));
  const mudar = (d: Date) => {
    d.setSeconds(0, 0);
    if (d.getTime() < Date.now() - 60000) return;
    aoMudar(d);
  };
  const trocarMes = (passo: number) => { setAnim(passo > 0 ? "prox" : "ant"); setMes(new Date(mes.getFullYear(), mes.getMonth() + passo, 1)); };
  const voltaBloq = mes.getFullYear() === hoje.getFullYear() && mes.getMonth() <= hoje.getMonth();
  const ajustar = (u: "h" | "m", n: number) => {
    const d = new Date(valor);
    if (u === "h") d.setHours(d.getHours() + n); else d.setMinutes(Math.round((d.getMinutes() + n) / 5) * 5);
    mudar(d);
  };
  return (
    <div className="mag-cal">
      <button type="button" className={`mag-cal-campo${aberto ? " aberto" : ""}`} onClick={() => setAberto(!aberto)}>
        <span className="mag-cal-ic"><CalendarClock /></span>
        <span className="mag-cal-tx"><b key={valor.getTime()}>{quandoLegivel(valor)}</b><small>{faltaLegivel(valor)}</small></span>
        <ChevronRight className="mag-cal-seta" />
      </button>
      <div className={`mag-cal-pop${aberto ? " aberto" : ""}`}><div><div className="mag-cal-corpo">
        <div>
          <div className="mag-cal-cab">
            <button type="button" className="mag-cal-nav" disabled={voltaBloq} onClick={() => trocarMes(-1)} aria-label="Mês anterior"><ChevronLeft /></button>
            <b key={`${mes.getTime()}t`} className={anim ? `mag-cal-${anim}` : ""}>{MESES_LONGOS[mes.getMonth()]} <span>{mes.getFullYear()}</span></b>
            <button type="button" className="mag-cal-nav" onClick={() => trocarMes(1)} aria-label="Próximo mês"><ChevronRight /></button>
          </div>
          <div className="mag-cal-sem">{["D", "S", "T", "Q", "Q", "S", "S"].map((d, i) => <span key={i}>{d}</span>)}</div>
          <div key={mes.getTime()} className={`mag-cal-grade${anim ? ` mag-cal-${anim}` : ""}`}>
            {dias.map((d, i) => {
              const sel = mesmoDia(d, valor);
              return (
                <button type="button" key={i} disabled={d < hoje} style={{ ["--i" as any]: i }}
                  className={`mag-cal-dia${d.getMonth() !== mes.getMonth() ? " fora" : ""}${mesmoDia(d, new Date()) ? " hoje" : ""}${sel ? " sel" : ""}${sel && pulo ? " pulo" : ""}`}
                  onClick={() => { const n = new Date(valor); n.setFullYear(d.getFullYear(), d.getMonth(), d.getDate());
                    if (n.getTime() < Date.now()) n.setHours(new Date().getHours() + 1, 0, 0, 0);
                    setPulo((p) => p + 1); mudar(n); }}>
                  <span key={sel ? pulo : 0}>{d.getDate()}</span>
                </button>);
            })}
          </div>
        </div>
        <div className="mag-cal-hora">
          <small>Horário</small>
          <div className="mag-cal-hs">{HORAS_RAPIDAS.map((h) => {
            const x = new Date(valor); x.setHours(h, 0, 0, 0);
            return <button type="button" key={h} disabled={x.getTime() < Date.now()}
              className={`mag-cal-h${valor.getHours() === h && valor.getMinutes() === 0 ? " on" : ""}`} onClick={() => mudar(x)}>{String(h).padStart(2, "0")}:00</button>;
          })}</div>
          <div className="mag-cal-fino">
            <div><button type="button" onClick={() => ajustar("h", -1)} aria-label="Menos uma hora">−</button>
              <CampoHora valor={valor.getHours()} maximo={23} rotulo="Hora" aoMudar={(n) => { const d = new Date(valor); d.setHours(n); mudar(d); }} />
              <button type="button" onClick={() => ajustar("h", 1)} aria-label="Mais uma hora">+</button></div>
            <span>:</span>
            <div><button type="button" onClick={() => ajustar("m", -5)} aria-label="Menos 5 minutos">−</button>
              <CampoHora valor={valor.getMinutes()} maximo={59} rotulo="Minutos" aoMudar={(n) => { const d = new Date(valor); d.setMinutes(n); mudar(d); }} />
              <button type="button" onClick={() => ajustar("m", 5)} aria-label="Mais 5 minutos">+</button></div>
          </div>
          <button type="button" className="btn sm" onClick={() => setAberto(false)}><Check />Pronto</button>
        </div>
      </div></div></div>
    </div>
  );
}

// ================================================================================================ biblioteca de mídia
interface MidiaBib { id: string; nome: string; tipo: string; url: string; tamanho_bytes: number | null; pasta: string | null; criado_em: string }
/** O que o escritório já subiu (Ferramentas › Biblioteca de Mídia) para usar de novo numa mensagem, modelo ou sequência. */
function EscolherDaBiblioteca({ tipo, aoFechar, aoEscolher }: { tipo: Tipo; aoFechar: () => void; aoEscolher: (m: MidiaBib) => void }) {
  const { dados, erro } = useCarregar<{ itens: MidiaBib[]; usado_bytes: number; limite_bytes: number }>(`/agendador/midias?tipo=${tipo}`, [tipo]);
  const mb = (b: number) => (b >= 1048576 ? `${(b / 1048576).toFixed(1).replace(".", ",")} MB` : `${Math.max(1, Math.round(b / 1024))} KB`);
  return (
    <Modal titulo={`Biblioteca de Mídia · ${NOME_TIPO[tipo].toLowerCase()}s`} largura={560} aoFechar={aoFechar}
      texto={dados ? `${mb(dados.usado_bytes)} de ${mb(dados.limite_bytes)} usados. O que você envia pelas Mensagens agendadas também fica aqui.` : undefined}
      rodape={<><span className="sp" /><button className="btn ghost" onClick={aoFechar}>Fechar</button></>}>
      {!dados ? <Carregando erro={erro} /> : !dados.itens.length ? <Vazio icone={<Library />}>Nenhum {NOME_TIPO[tipo].toLowerCase()} na biblioteca ainda.</Vazio> : (
        <div className="mag-bib">{dados.itens.map((m, i) => (
          <button type="button" key={m.id} className="mag-bib-item" style={{ animationDelay: `${Math.min(i, 8) * 30}ms` }} onClick={() => aoEscolher(m)}>
            {m.tipo === "imagem" ? <img src={m.url} alt="" loading="lazy" /> : <span className="mag-bib-ic">{ICONE_TIPO[m.tipo as Tipo] ?? <FileText />}</span>}
            <span className="mag-bib-tx"><b>{m.nome}</b><small>{mb(m.tamanho_bytes ?? 0)}{m.pasta ? ` · ${m.pasta}` : ""} · {new Date(m.criado_em).toLocaleDateString("pt-BR")}</small></span>
            <span className="mag-bib-usar">Usar</span>
          </button>))}
        </div>
      )}
    </Modal>
  );
}

/** Hora ou minutos digitados (dono, 17/12), além do − e +: só números; vale ao sair do campo ou no Enter (Esc desfaz). */
function CampoHora({ valor, maximo, rotulo, aoMudar }: { valor: number; maximo: number; rotulo: string; aoMudar: (n: number) => void }) {
  const [texto, setTexto] = useState(String(valor).padStart(2, "0"));
  useEffect(() => setTexto(String(valor).padStart(2, "0")), [valor]);
  const confirmar = () => {
    const n = Number(texto);
    if (texto === "" || !Number.isInteger(n) || n > maximo) { setTexto(String(valor).padStart(2, "0")); return; }
    if (n !== valor) aoMudar(n); else setTexto(String(valor).padStart(2, "0"));
  };
  return (
    <input className="mag-cal-dig" inputMode="numeric" maxLength={2} aria-label={rotulo} value={texto}
      onFocus={(e) => e.currentTarget.select()} onChange={(e) => setTexto(e.target.value.replace(/\D/g, "").slice(0, 2))}
      onBlur={confirmar}
      onKeyDown={(e) => {
        if (e.key === "Enter") { e.preventDefault(); e.currentTarget.blur(); }
        if (e.key === "Escape") { e.stopPropagation(); setTexto(String(valor).padStart(2, "0")); }
      }} />
  );
}
