// Superadmin > Configurações (dono, 13/12): ajustes da plataforma LawChat, no mesmo desenho das Configurações da conta
// (menu à esquerda com título e resumo de cada item, a tela escolhida à direita). Primeiro item: o Relatório diário no
// grupo de WhatsApp de cada cliente com plano ativo (app/gestao/relatorio_diario.py).
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link, Navigate, useParams } from "react-router-dom";
import { CalendarClock, Check, CheckCircle2, ListTodo, ChevronDown, Clock, FileText, History, Megaphone, MessageSquareText, PlugZap, RefreshCw, Search, Send, Users, type LucideIcon } from "lucide-react";
import { api, enviar } from "../api";
import { Alerta, Interruptor, Modal, useAcao, useCarregar, useConfirmar } from "../componentes/ui";
import { SecaoRelatoriosPdf } from "./AdminRelatoriosPdf";
import { ResumoDaFila } from "./AdminResumoFila";
import { RelatoriosPdf as RelatoriosDeAtendimento } from "./relatorios/RelatoriosPdf";
import { Folha } from "../componentes/celular/Folha";
import { useCelular } from "@/lib/celular";
import "./adminRelatorioDiario.css";

type Grupo = { id: string; nome: string };
type Ultimo = { situacao: string; erro: string | null; criado_em: string; dia: string; automatico: boolean } | null;
type Escritorio = { id: string; nome: string; plano: string | null; id_grupo: string | null; nome_grupo: string | null; ativo: boolean; hora: number; ultimo: Ultimo };
type TipoDia = { nome: string; quando: string; mostra: string };
type Tela = {
  id_instancia: string | null; final_token: string | null; tem_client_token: boolean; situacao: "pendente" | "ok" | "erro";
  erro: string | null; testado_em: string | null; grupos: Grupo[]; grupos_em: string | null;
  tipos_de_dia: Record<string, TipoDia>; pular_sem_movimento: boolean; escritorios: Escritorio[];
  provedor?: "zapi" | "evolution"; evolution_url?: string | null; evolution_instancia?: string | null; final_evolution?: string | null;
  evolution_situacao?: "pendente" | "ok" | "erro"; evolution_erro?: string | null; evolution_testado_em?: string | null;
};
type Envio = { id: string; escritorio: string; dia: string; automatico: boolean; situacao: string; erro: string | null; texto: string | null; criado_em: string };
type Previa = { texto: string; tipo: string; tipo_nome: string; dia: string; periodo: string; sem_movimento: boolean; fim_de_semana_hoje?: boolean };
type Secao = { codigo: string; rotulo: string; resumo: string; icone: LucideIcon; pdf?: string };      // pdf: tipo do relatório em PDF (app/relatorio_pdf/tipos.py)

const SECOES: Secao[] = [
  { codigo: "relatorio", rotulo: "Relatório diário", resumo: "Grupo, hora e envio de cada cliente, e as mensagens de cada tipo de dia.", icone: CalendarClock },
  { codigo: "fila", rotulo: "Resumo da fila", resumo: "Leads sem ação da equipe, todo dia, no grupo de alerta de cada conta.", icone: ListTodo },
  { codigo: "trafego", rotulo: "Relatório de tráfego pago", resumo: "PDF da semana por cliente: criativos, contratos e ajustes nos anúncios.", icone: Megaphone, pdf: "trafego" },
  { codigo: "atendimento", rotulo: "Relatório de atendimento", resumo: "PDF por conta e período: o que funcionou, o que melhorar e quem chamar.", icone: FileText },
];

const quando = (iso: string | null) => (iso ? new Date(iso).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "—");
const diaBr = (d: string) => new Date(`${d}T12:00:00`).toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit" });
const ROTULO_ENVIO: Record<string, string> = { enviado: "Enviado", erro: "Erro", pulado: "Dia calmo (não enviou)", enviando: "Enviando" };
const ICONE_TIPO: Record<string, string> = { fechou: "✍️", avancou: "🚀", atendeu: "💬", calmo: "☕" };
const classeSituacao = (s: string) => (s === "enviado" ? "ok" : s === "erro" ? "erro" : "");

export function Balao({ texto }: { texto: string }) {
  const html = texto
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/\*([^*\n]+)\*/g, "<b>$1</b>").replace(/_([^_\n]+)_/g, "<i>$1</i>");
  return <div className="rd-balao" dangerouslySetInnerHTML={{ __html: html }} />;
}

export function Bloco({ titulo, texto, children }: { titulo: string; texto?: ReactNode; children: ReactNode }) {
  return (
    <section className="cfg-bloco">
      <h2 className="cfg-bloco-tit">{titulo}</h2>
      {texto && <p className="cfg-bloco-txt">{texto}</p>}
      {children}
    </section>
  );
}

// --------------------------------------------------------------------------------------------- seletores (13/12)
/** Fecha o painel ao clicar fora ou apertar Esc. */
function useFecharFora(aberto: boolean, fechar: () => void) {
  const caixa = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!aberto) return;
    const clique = (ev: MouseEvent) => { if (caixa.current && !caixa.current.contains(ev.target as Node)) fechar(); };
    const tecla = (ev: KeyboardEvent) => { if (ev.key === "Escape") fechar(); };
    document.addEventListener("mousedown", clique);
    document.addEventListener("keydown", tecla);
    return () => { document.removeEventListener("mousedown", clique); document.removeEventListener("keydown", tecla); };
  }, [aberto, fechar]);
  return caixa;
}

const normal = (t: string) => t.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
const PALAVRAS_FRACAS = new Set(["advocacia", "advogados", "advogado", "associados", "sociedade", "individual", "de", "da", "do", "dos", "das", "e", "lawchat"]);

/** Grupo do WhatsApp com busca pelo nome. Os grupos com o nome do cliente aparecem primeiro, como sugestão. */
function SeletorGrupo({ grupos, cliente, valor, nome, aoEscolher }: {
  grupos: Grupo[]; cliente: string; valor: string | null; nome: string | null; aoEscolher: (g: Grupo | null) => void;
}) {
  const [aberto, setAberto] = useState(false);
  const [busca, setBusca] = useState("");
  const fechar = () => { setAberto(false); setBusca(""); };
  const caixa = useFecharFora(aberto, fechar);
  const campo = useRef<HTMLInputElement>(null);
  useEffect(() => { if (aberto) campo.current?.focus(); }, [aberto]);
  const palavras = useMemo(() => normal(cliente).split(/[^a-z0-9]+/).filter((p) => p.length > 2 && !PALAVRAS_FRACAS.has(p)), [cliente]);
  const { sugeridos, outros } = useMemo(() => {
    const q = normal(busca.trim());
    const lista = grupos.filter((g) => !q || normal(g.nome).includes(q));
    const combina = (g: Grupo) => palavras.some((p) => normal(g.nome).includes(p));
    return { sugeridos: q ? [] : lista.filter(combina), outros: q ? lista : lista.filter((g) => !combina(g)) };
  }, [grupos, busca, palavras]);
  const atual = grupos.find((g) => g.id === valor) ?? (valor ? { id: valor, nome: nome ?? valor } : null);
  const item = (g: Grupo) => (
    <button key={g.id} type="button" role="option" aria-selected={g.id === valor} className={`cfg-op ${g.id === valor ? "on" : ""}`}
      onClick={() => { aoEscolher(g); fechar(); }}>
      <span className="cfg-op-av">{(g.nome.trim()[0] ?? "?").toUpperCase()}</span>
      <span className="cfg-op-nome">{g.nome}</span>
      {g.id === valor && <Check size={15} className="cfg-op-ok" />}
    </button>
  );
  if (!grupos.length && !valor) return <div className="cfg-gatilho vazio"><Users size={15} />Sincronize os grupos em "Conexão e grupos"</div>;
  return (
    <div className="cfg-sel" ref={caixa}>
      <button type="button" className={`cfg-gatilho ${aberto ? "aberto" : ""}`} aria-haspopup="listbox" aria-expanded={aberto} onClick={() => setAberto((v) => !v)}>
        <Users size={15} className="cfg-gatilho-ic" />
        <span className={atual ? "cfg-gatilho-txt" : "cfg-gatilho-txt vazio"}>{atual ? atual.nome : "Escolha o grupo do cliente"}</span>
        <ChevronDown size={16} className="cfg-gatilho-seta" />
      </button>
      {aberto && (
        <div className="cfg-painel" role="listbox">
          <div className="cfg-busca"><Search size={15} />
            <input ref={campo} value={busca} onChange={(ev) => setBusca(ev.target.value)} placeholder={`Buscar entre ${grupos.length} grupos…`} /></div>
          <div className="cfg-lista-op">
            {sugeridos.length > 0 && <><div className="cfg-op-tit">Sugeridos para {cliente}</div>{sugeridos.map(item)}
              <div className="cfg-op-tit">Todos os grupos</div></>}
            {outros.map(item)}
            {!sugeridos.length && !outros.length && <div className="cfg-op-vazio">Nenhum grupo com "{busca}".</div>}
          </div>
          {valor && <button type="button" className="cfg-op-limpar" onClick={() => { aoEscolher(null); fechar(); }}>Tirar o grupo</button>}
        </div>
      )}
    </div>
  );
}

const TURNOS: [string, number[]][] = [["Madrugada", [0, 1, 2, 3, 4, 5]], ["Manhã", [6, 7, 8, 9, 10, 11]], ["Tarde", [12, 13, 14, 15, 16, 17]], ["Noite", [18, 19, 20, 21, 22, 23]]];
const hh = (h: number) => `${String(h).padStart(2, "0")}h`;

/** Hora do envio em grade (por turno). O relatório cobre do envio anterior até a hora escolhida (segunda: o fim de semana). */
function SeletorHora({ valor, aoEscolher }: { valor: number; aoEscolher: (h: number) => void }) {
  const [aberto, setAberto] = useState(false);
  const caixa = useFecharFora(aberto, () => setAberto(false));
  return (
    <div className="cfg-sel" ref={caixa}>
      <button type="button" className={`cfg-gatilho ${aberto ? "aberto" : ""}`} aria-haspopup="dialog" aria-expanded={aberto} onClick={() => setAberto((v) => !v)}>
        <Clock size={15} className="cfg-gatilho-ic" /><span className="cfg-gatilho-txt">{hh(valor)}</span><ChevronDown size={16} className="cfg-gatilho-seta" />
      </button>
      {aberto && (
        <div className="cfg-painel cfg-painel-hora">
          {TURNOS.map(([turno, horas]) => (
            <div key={turno} className="cfg-turno"><small>{turno}</small>
              <div className="cfg-horas">{horas.map((h) => (
                <button key={h} type="button" className={`cfg-h ${h === valor ? "on" : ""}`} onClick={() => { aoEscolher(h); setAberto(false); }}>{hh(h)}</button>
              ))}</div>
            </div>
          ))}
          <p className="cfg-h-nota">De segunda a sexta às {hh(valor)}, com o que aconteceu desde as {hh(valor)} do dia útil anterior. Sábado e domingo não envia: a segunda traz o fim de semana junto.</p>
        </div>
      )}
    </div>
  );
}

export function TelaAdminConfiguracoes() {
  const { secao } = useParams();
  const atual = SECOES.find((s) => s.codigo === secao);
  // celular: as seções viram uma faixa que corre de lado; a aberta fica à vista
  const menu = useRef<HTMLElement>(null);
  useEffect(() => {
    const m = menu.current, item = m?.querySelector<HTMLElement>(".ativo");
    if (m && item && document.documentElement.classList.contains("celular")) m.scrollLeft = item.offsetLeft - m.offsetLeft - (m.clientWidth - item.offsetWidth) / 2;
  }, [secao]);
  if (!atual) return <Navigate to="/admin/configuracoes/relatorio" replace />;
  return (
    <div className="cfg">
      <aside ref={menu} className="lc-conta-menu cfg-menu" aria-label="Configurações">
        <div className="lc-conta-menu-tit">Configurações</div>
        {SECOES.map((s) => (
          <Link key={s.codigo} to={`/admin/configuracoes/${s.codigo}`} aria-current={s.codigo === atual.codigo ? "page" : undefined}
            className={`lc-conta-item${s.codigo === atual.codigo ? " ativo" : ""}`}>
            <s.icone size={18} className="lc-conta-ico" />
            <span className="min-w-0"><span className="lc-conta-tit">{s.rotulo}</span><span className="lc-conta-res">{s.resumo}</span></span>
          </Link>
        ))}
      </aside>
      <main className="cfg-corpo">
        {atual.pdf ? <><div className="cfg-cabeca"><h1 className="cfg-tit">{atual.rotulo}</h1></div><SecaoRelatoriosPdf key={atual.pdf} tipo={atual.pdf} /></>
          : atual.codigo === "atendimento" ? <RelatoriosDeAtendimento titulo={atual.rotulo} />
          : atual.codigo === "fila" ? <ResumoDaFila titulo={atual.rotulo} />
          : <RelatorioDiario titulo={atual.rotulo} />}
      </main>
    </div>
  );
}

function RelatorioDiario({ titulo }: { titulo: string }) {
  const { dados, erro, setDados, recarregar } = useCarregar<Tela>("/admin/relatorio-diario");
  const envios = useCarregar<Envio[]>("/admin/relatorio-diario/envios");
  const { ocupado, executar } = useAcao();
  const [confirmar, janela] = useConfirmar();
  const [popup, setPopup] = useState<"modelos" | "conexao" | "historico" | null>(null);

  const ctx = { dados, setDados, recarregar, envios, ocupado, executar, confirmar };
  const fechar = () => setPopup(null);
  return (
    <>
      {janela}
      <div className="cfg-cabeca">
        <h1 className="cfg-tit">{titulo}</h1>
        {dados && <div className="cfg-botoes">
          <button className="btn" onClick={() => setPopup("modelos")}><MessageSquareText size={15} />Modelos de mensagem</button>
          <button className="btn" onClick={() => setPopup("conexao")}><PlugZap size={15} />Conexão e grupos
            <span className={`rd-pill ${dados.situacao === "ok" ? "ok" : dados.situacao === "erro" ? "erro" : ""}`}>{dados.situacao === "ok" ? `${dados.grupos.length} grupos` : "desconectada"}</span></button>
          <button className="btn" onClick={() => setPopup("historico")}><History size={15} />Histórico de envios</button>
        </div>}
      </div>
      {!dados ? <div className="cfg-carregando">{erro ?? "Carregando…"}</div> : <SecaoRelatorio {...ctx} dados={dados} abrirConexao={() => setPopup("conexao")} />}
      {dados && popup === "modelos" && <Modal titulo="Modelos de mensagem" largura={980} aoFechar={fechar}
        texto="A mensagem é montada com os números reais do cliente e muda conforme o que aconteceu no dia. A abertura e o fecho mudam de um dia para o outro."
        rodape={<button className="btn pri" onClick={fechar}>Fechar</button>}><SecaoMensagens {...ctx} dados={dados} /></Modal>}
      {dados && popup === "conexao" && <Modal titulo="Conexão e grupos" largura={760} aoFechar={fechar}
        rodape={<button className="btn pri" onClick={fechar}>Fechar</button>}><SecaoZapi {...ctx} dados={dados} /></Modal>}
      {dados && popup === "historico" && <Modal titulo="Histórico de envios" largura={860} aoFechar={fechar}
        rodape={<button className="btn pri" onClick={fechar}>Fechar</button>}><SecaoHistorico envios={envios.dados} erro={envios.erro} /></Modal>}
    </>
  );
}

type Ctx = {
  dados: Tela; setDados: (t: Tela) => void; recarregar: () => void; envios: { recarregar: () => void };
  ocupado: boolean; executar: ReturnType<typeof useAcao>["executar"]; confirmar: ReturnType<typeof useConfirmar>[0];
};

// --------------------------------------------------------------------------------------------- Relatório diário
function SecaoRelatorio({ dados, recarregar, envios, ocupado, executar, confirmar, abrirConexao }: Ctx & { abrirConexao: () => void }) {
  const [linhas, setLinhas] = useState<Record<string, Escritorio>>({});
  const [sel, setSel] = useState<string | null>(null);
  const [previa, setPrevia] = useState<Previa | null>(null);
  const [carregando, setCarregando] = useState(false);
  const celular = useCelular();
  const [verPrevia, setVerPrevia] = useState(false);          // celular: a mensagem abre por cima, e não depois da lista inteira
  // Salvar um cliente relê a lista toda: o grupo e a hora já escolhidos nos outros, e ainda não salvos, ficam.
  const lidas = useRef<Record<string, Escritorio>>({});
  useEffect(() => {
    const antes = lidas.current;
    lidas.current = Object.fromEntries(dados.escritorios.map((e) => [e.id, e]));
    setLinhas((l) => Object.fromEntries(dados.escritorios.map((e) => {
      const x = l[e.id], o = antes[e.id];
      const naoSalvo = x && o && (x.id_grupo !== o.id_grupo || x.hora !== o.hora);
      return [e.id, naoSalvo ? { ...e, id_grupo: x.id_grupo, nome_grupo: x.nome_grupo, hora: x.hora } : e];
    })));
    setSel((s) => s ?? dados.escritorios[0]?.id ?? null);
  }, [dados]);
  // A hora salva muda o período do relatório: salvou outra, a prévia é refeita.
  const horaSalva = dados.escritorios.find((e) => e.id === sel)?.hora;
  useEffect(() => {
    if (!sel) return;
    let vivo = true;
    setCarregando(true);
    api<Previa>(`/admin/relatorio-diario/escritorios/${sel}/previa`)
      .then((p) => { if (vivo) setPrevia(p); }).catch(() => { if (vivo) setPrevia(null); })
      .finally(() => { if (vivo) setCarregando(false); });
    return () => { vivo = false; };
  }, [sel, horaSalva]);

  const conectado = dados.situacao === "ok";
  const ligados = dados.escritorios.filter((e) => e.ativo).length;
  const atual = sel ? linhas[sel] ?? null : null;
  const mudar = (id: string, campos: Partial<Escritorio>) => setLinhas((l) => ({ ...l, [id]: { ...l[id], ...campos } }));
  const salvar = async (e: Escritorio, campos: Partial<Escritorio> = {}) => {
    const x = { ...e, ...campos };
    if (campos.ativo && !e.ativo) {
      const ok = await confirmar({
        titulo: `Ligar o relatório diário de ${e.nome}?`, confirmar: "Ligar",
        texto: <>Todo dia às <b>{x.hora}h</b> o relatório vai para o grupo <b>{x.nome_grupo ?? x.id_grupo}</b>.
          {dados.pular_sem_movimento ? " Dia calmo (sem lead nem conversa) não manda nada." : ""}</>,
      });
      if (!ok) return;
    }
    const r = await executar(() => enviar(`/admin/relatorio-diario/escritorios/${e.id}`, {
      id_grupo: x.id_grupo, nome_grupo: x.nome_grupo, ativo: x.ativo, hora: x.hora,
    }, "PUT"), campos.ativo === undefined ? "Salvo." : x.ativo ? "Relatório diário ligado." : "Relatório diário desligado.");
    if (r !== undefined) { mudar(e.id, campos); recarregar(); }
  };
  const enviarTeste = async (e: Escritorio) => {
    const ok = await confirmar({
      titulo: `Enviar agora para o grupo de ${e.nome}?`, confirmar: "Enviar agora",
      texto: <>Esta mensagem vai <b>agora</b> para o grupo <b>{e.nome_grupo ?? e.id_grupo}</b>, que o cliente vê. Fica no histórico como teste.</>,
    });
    if (!ok) return;
    const r = await executar(() => enviar(`/admin/relatorio-diario/escritorios/${e.id}/enviar`, {}), "Mensagem enviada para o grupo.");
    if (r) { envios.recarregar(); recarregar(); }
  };

  const etiquetaDoTipo = previa && <span className="rd-pill tipo">{ICONE_TIPO[previa.tipo]} {previa.tipo_nome}</span>;
  const mensagem = atual && (
    <>
      <div className="rd-celular">
        <div className="rd-celular-topo"><span className="rd-av">{(atual.nome_grupo ?? atual.nome)[0]?.toUpperCase()}</span>
          <div><b>{atual.nome_grupo ?? "Grupo do cliente"}</b><small>{atual.nome}</small></div></div>
        <div className="rd-celular-chat">
          {carregando ? <div className="rd-carregando">Montando a mensagem…</div>
            : previa ? <Balao texto={previa.texto} /> : <div className="rd-carregando">Não deu para montar a prévia.</div>}
        </div>
      </div>
      {previa && <p className="cfg-bloco-txt" style={{ marginTop: 10 }}>Relatório de {diaBr(previa.dia)}: <b>{previa.periodo}</b>.
        {previa.fim_de_semana_hoje ? <> Hoje é fim de semana: não sai relatório; o de segunda traz tudo.</>
          : previa.sem_movimento && dados.pular_sem_movimento && <> Dia calmo: o automático <b>não mandaria</b>.</>}</p>}
    </>
  );
  const botaoEnviar = atual && (
    <button className="btn pri rd-enviar" disabled={ocupado || !conectado || !atual.id_grupo || !previa}
      title={!conectado ? "Conecte a Z-API" : !atual.id_grupo ? "Escolha e salve o grupo deste cliente" : undefined}
      onClick={() => void enviarTeste(atual)}><Send size={14} />Enviar agora para o grupo</button>
  );

  return (
    <>
      {celular && atual && (
        <Folha aberta={verPrevia} aoFechar={() => setVerPrevia(false)} titulo="Mensagem de hoje" acao={etiquetaDoTipo} rodape={botaoEnviar}>{mensagem}</Folha>
      )}
      {!conectado && <Alerta tipo="warn" titulo="A Z-API ainda não está conectada">
        Abra <button type="button" className="underline" onClick={abrirConexao}>Conexão e grupos</button>, conecte e sincronize os grupos para vincular cada cliente.</Alerta>}
      <Bloco titulo="Clientes" texto={<>Clientes com plano ativo: <b>{ligados} de {dados.escritorios.length}</b> recebendo o relatório. Escolha o grupo
        e a hora, e ligue o envio. Clique num cliente para ver a mensagem de hoje.</>}>
        <div className="cfg-dupla">
          <div className="cfg-lista">
            {dados.escritorios.map((orig) => {
              const e = linhas[orig.id] ?? orig;
              const mudou = e.id_grupo !== orig.id_grupo || e.hora !== orig.hora;
              return (
                <div key={e.id} className={`cfg-cliente ${sel === e.id ? "on" : ""}`} onClick={() => setSel(e.id)}>
                  <div className="cfg-cliente-topo">
                    <div className="min-w-0"><b>{e.nome}</b>
                      <span className="cfg-cliente-sub">{e.plano ? `Plano ${e.plano}` : ""}{orig.ativo ? ` · todo dia às ${String(orig.hora).padStart(2, "0")}h` : " · desligado"}</span></div>
                    <div onClick={(ev) => ev.stopPropagation()}>
                      <Interruptor ligado={orig.ativo} rotulo={`Relatório diário de ${e.nome}`} desligado={ocupado || (!orig.ativo && !orig.id_grupo)}
                        aoMudar={(v) => void salvar(e, { ativo: v })} />
                    </div>
                  </div>
                  <div className="cfg-cliente-campos" onClick={(ev) => ev.stopPropagation()}>
                    <div className="cfg-campo"><span>Grupo do WhatsApp</span>
                      <SeletorGrupo grupos={dados.grupos} cliente={e.nome} valor={e.id_grupo} nome={e.nome_grupo}
                        aoEscolher={(g) => mudar(e.id, { id_grupo: g?.id ?? null, nome_grupo: g?.nome ?? null })} /></div>
                    <div className="cfg-campo cfg-hora"><span>Hora do envio</span>
                      <SeletorHora valor={e.hora} aoEscolher={(h) => mudar(e.id, { hora: h })} /></div>
                    {mudou && <button className="btn sm pri cfg-salvar" disabled={ocupado} onClick={() => void salvar(e)}>Salvar</button>}
                  </div>
                  {celular && sel === e.id && <button type="button" className="btn cfg-ver-previa" onClick={() => setVerPrevia(true)}><MessageSquareText size={15} />Ver a mensagem de hoje</button>}
                  {orig.ultimo && <div className="cfg-cliente-pe">Último: <span className={`rd-pill ${classeSituacao(orig.ultimo.situacao)}`}
                    title={orig.ultimo.erro ?? undefined}>{ROTULO_ENVIO[orig.ultimo.situacao] ?? orig.ultimo.situacao}</span> {quando(orig.ultimo.criado_em)}</div>}
                </div>
              );
            })}
          </div>

          {!celular && <div className="cfg-previa">
            <div className="cfg-previa-topo"><b>Mensagem de hoje</b>{etiquetaDoTipo}</div>
            {atual && <>{mensagem}{botaoEnviar}</>}
          </div>}
        </div>
      </Bloco>
    </>
  );
}

// --------------------------------------------------------------------------------------------- Mensagens
type Modelo = { tipo: string; nome: string; quando: string; mostra: string; variacoes: string[] };

function SecaoMensagens({ dados, setDados, ocupado, executar }: Ctx) {
  const modelos = useCarregar<Modelo[]>("/admin/relatorio-diario/modelos");
  const [tipo, setTipo] = useState("fechou");
  const atual = modelos.dados?.find((m) => m.tipo === tipo) ?? modelos.dados?.[0];
  const mudarPular = async (pular: boolean) => {
    const r = await executar(() => enviar<Tela>("/admin/relatorio-diario/modelo", { pular_sem_movimento: pular }, "PUT"));
    if (r) setDados({ ...dados, ...r });
  };
  return (
    <div className="cfg-modelos">
      <div className="cfg-abas" role="tablist">
        {(modelos.dados ?? []).map((m) => (
          <button key={m.tipo} type="button" role="tab" aria-selected={m.tipo === atual?.tipo} className={`cfg-aba t-${m.tipo} ${m.tipo === atual?.tipo ? "on" : ""}`}
            onClick={() => setTipo(m.tipo)}><span>{ICONE_TIPO[m.tipo]}</span><b>{m.nome}</b><small>{m.quando}</small></button>
        ))}
      </div>
      {!atual ? <p className="cfg-bloco-txt">{modelos.erro ?? "Carregando os modelos…"}</p> : (
        <>
          <p className="cfg-bloco-txt"><b>Mostra:</b> {atual.mostra}. Números de exemplo; linha com zero não aparece.</p>
          <div className="cfg-variacoes">
            {atual.variacoes.map((v, i) => (
              <div key={i} className="cfg-variacao"><small>Variação {i + 1}</small><div className="cfg-envio-texto"><Balao texto={v} /></div></div>
            ))}
          </div>
        </>
      )}
      <div className="cfg-modelos-pe">
        <p className="cfg-bloco-txt"><b>De onde vêm os números:</b> contratos pela regra do Placar (equipe + IA); honorários = contratos × ticket do produto
          (Admin › Produtos ou o ajuste do escritório); leads contam só os atendidos; avanço = lead que passou para proposta ou contrato e conversou no dia;
          criativo = o link do anúncio que mais fechou (ou trouxe lead). Sai de <b>segunda a sexta</b>, na hora escolhida, com o que aconteceu desde o
          envio anterior; sábado e domingo não envia, e o de <b>segunda</b> traz o fim de semana junto (de sexta na hora do envio até segunda).</p>
        <label className="cfg-check"><input type="checkbox" checked={dados.pular_sem_movimento} disabled={ocupado} onChange={(e) => void mudarPular(e.target.checked)} />
          <span><b>Não mandar no dia calmo</b><small>Sem nenhum lead nem conversa no dia, o relatório não é enviado.</small></span></label>
      </div>
    </div>
  );
}

// --------------------------------------------------------------------------------------------- Z-API
function SecaoZapi({ dados, setDados, ocupado, executar }: Ctx) {
  const [instancia, setInstancia] = useState(dados.id_instancia ?? "");
  const [token, setToken] = useState("");
  const [clientToken, setClientToken] = useState("");
  const conectado = dados.situacao === "ok";
  const conectar = async () => {
    const r = await executar(() => enviar<Tela>("/admin/relatorio-diario/zapi", {
      id_instancia: instancia.trim(), token: token.trim() || null, ...(clientToken.trim() ? { client_token: clientToken.trim() } : {}),
    }, "PUT"));
    if (!r) return;
    setToken(""); setClientToken("");
    setDados({ ...dados, ...r });
  };
  const sincronizar = async () => {
    const r = await executar(() => enviar<Tela>("/admin/relatorio-diario/zapi/sincronizar", {}), "Grupos sincronizados.");
    if (r) setDados({ ...dados, ...r });
  };
  // Evolution API (22/12): o mesmo número da LawChat num servidor nosso. A chave vai para o cofre e não volta.
  const [evoUrl, setEvoUrl] = useState(dados.evolution_url ?? "https://porteiro-evolution-api.n8x2wc.easypanel.host");
  const [evoInstancia, setEvoInstancia] = useState(dados.evolution_instancia ?? "Lawchat");
  const [evoChave, setEvoChave] = useState("");
  const evoConectada = dados.evolution_situacao === "ok";
  const provedor = dados.provedor ?? "zapi";
  const salvarEvolution = async () => {
    const r = await executar(() => enviar<Tela>("/admin/relatorio-diario/evolution", {
      url: evoUrl.trim(), instancia: evoInstancia.trim(), chave: evoChave.trim() || null }, "PUT"));
    if (!r) return;
    setEvoChave("");
    setDados({ ...dados, ...r });
  };
  const trocar = async (p: "zapi" | "evolution") => {
    const r = await executar(() => enviar<Tela>("/admin/relatorio-diario/provedor", { provedor: p }, "PUT"),
      p === "evolution" ? "Agora tudo sai pela Evolution." : "Voltou para a Z-API.");
    if (r) setDados({ ...dados, ...r });
  };
  return (
    <>
      <Bloco titulo="Por onde sai o WhatsApp da LawChat" texto="Relatório diário, grupos de alerta e avisos ao dono saem pelo mesmo número. Os grupos são os mesmos nos dois: dá para trocar e voltar na hora.">
        <div className="seg" role="group" aria-label="Provedor do WhatsApp da LawChat">
          <button className={provedor === "zapi" ? "on" : ""} disabled={ocupado || provedor === "zapi" || !conectado} onClick={() => void trocar("zapi")}>Z-API</button>
          <button className={provedor === "evolution" ? "on" : ""} disabled={ocupado || provedor === "evolution" || !evoConectada} onClick={() => void trocar("evolution")}>Evolution</button>
        </div>
        <p className="cfg-bloco-txt">Saindo agora pela <b>{provedor === "evolution" ? "Evolution" : "Z-API"}</b>. Só troca para uma que esteja conectada.</p>
      </Bloco>
      <Bloco titulo="Evolution API" texto="O servidor da Evolution e a instância com o número da LawChat. A chave (apikey) fica guardada no cofre do servidor e não volta para a tela.">
        <div className="cfg-situacao">
          {evoConectada ? <span className="rd-pill ok"><CheckCircle2 size={12} />Conectada · chave final {dados.final_evolution}</span>
            : <span className={`rd-pill ${dados.evolution_situacao === "erro" ? "erro" : ""}`}>{dados.evolution_situacao === "erro" ? "Com erro" : "Não conectada"}</span>}
          {dados.evolution_testado_em && <span className="cfg-bloco-txt">testada em {quando(dados.evolution_testado_em)}</span>}
        </div>
        {dados.evolution_erro && <Alerta tipo="bad">{dados.evolution_erro}</Alerta>}
        <div className="cfg-grade">
          <label><span>Endereço do servidor *</span><input className="inp" value={evoUrl} onChange={(e) => setEvoUrl(e.target.value)} placeholder="https://..." autoComplete="off" /></label>
          <label><span>Instância *</span><input className="inp" value={evoInstancia} onChange={(e) => setEvoInstancia(e.target.value)} placeholder="Lawchat" autoComplete="off" /></label>
          <label><span>Chave (apikey) *</span><input className="inp" type="password" value={evoChave} onChange={(e) => setEvoChave(e.target.value)} autoComplete="new-password"
            placeholder={dados.final_evolution ? `salva · termina em ${dados.final_evolution}` : "cole a chave"} /></label>
        </div>
        <button className="btn pri" disabled={ocupado || !evoUrl.trim().startsWith("https://") || !evoInstancia.trim() || (!evoChave.trim() && !dados.final_evolution)} onClick={() => void salvarEvolution()}>
          <PlugZap size={15} />{dados.final_evolution ? "Salvar e testar" : "Conectar"}</button>
      </Bloco>
      <Bloco titulo="Instância Z-API" texto="O WhatsApp da LawChat que manda os relatórios nos grupos. O token fica guardado no cofre do servidor e não volta para a tela.">
        <div className="cfg-situacao">
          {conectado ? <span className="rd-pill ok"><CheckCircle2 size={12} />Conectada · token final {dados.final_token}</span>
            : <span className={`rd-pill ${dados.situacao === "erro" ? "erro" : ""}`}>{dados.situacao === "erro" ? "Com erro" : "Não conectada"}</span>}
          {dados.testado_em && <span className="cfg-bloco-txt">testada em {quando(dados.testado_em)}</span>}
        </div>
        {dados.erro && <Alerta tipo="bad">{dados.erro}</Alerta>}
        <div className="cfg-grade">
          <label><span>ID da instância *</span><input className="inp" value={instancia} onChange={(e) => setInstancia(e.target.value)} placeholder="o ID que aparece na Z-API" autoComplete="off" /></label>
          <label><span>Token da instância *</span><input className="inp" type="password" value={token} onChange={(e) => setToken(e.target.value)} autoComplete="new-password"
            placeholder={dados.final_token ? `salvo · termina em ${dados.final_token}` : "cole o token"} /></label>
          <label><span>Client-Token</span><input className="inp" type="password" value={clientToken} onChange={(e) => setClientToken(e.target.value)} autoComplete="new-password"
            placeholder={dados.tem_client_token ? "salvo" : "só se a conta tiver token de segurança"} /></label>
        </div>
        <button className="btn pri" disabled={ocupado || instancia.trim().length < 8 || (!token.trim() && !dados.final_token)} onClick={() => void conectar()}>
          <PlugZap size={15} />{dados.final_token ? "Salvar e testar" : "Conectar"}</button>
      </Bloco>
      <Bloco titulo="Grupos" texto={<>{dados.grupos.length} grupo{dados.grupos.length === 1 ? "" : "s"} encontrados · lidos {quando(dados.grupos_em)}.
        Crie o grupo com o cliente no WhatsApp da instância e sincronize para ele aparecer na lista.</>}>
        <button className="btn" disabled={ocupado || !conectado} onClick={() => void sincronizar()}><RefreshCw size={15} />Sincronizar grupos</button>
        {dados.grupos.length > 0 && <div className="cfg-grupos">{dados.grupos.map((g) => <span key={g.id} className="rd-pill">{g.nome}</span>)}</div>}
      </Bloco>
    </>
  );
}

// --------------------------------------------------------------------------------------------- Histórico
function SecaoHistorico({ envios, erro }: { envios: Envio[] | null; erro: string | null }) {
  const [aberto, setAberto] = useState<string | null>(null);
  const lista = useMemo(() => envios ?? [], [envios]);
  return (
    <Bloco titulo="Últimos envios" texto="Os automáticos e os testes. Clique para ver a mensagem que saiu.">
      {!envios ? <p className="cfg-bloco-txt">{erro ? `Não deu para ler os envios: ${erro}` : "Carregando os envios…"}</p>
        : !lista.length ? <p className="cfg-bloco-txt">Nenhum envio ainda.</p> : (
        <div className="cfg-historico">
          {lista.map((v) => (
            <div key={v.id} className="cfg-envio" onClick={() => setAberto(aberto === v.id ? null : v.id)}>
              <div className="cfg-envio-linha">
                <span className={`rd-pill ${classeSituacao(v.situacao)}`}>{ROTULO_ENVIO[v.situacao] ?? v.situacao}</span>
                <b>{v.escritorio}</b>
                <span className="cfg-bloco-txt">relatório de {diaBr(v.dia)} · {v.automatico ? "automático" : "teste"} · {quando(v.criado_em)}</span>
              </div>
              {v.erro && v.situacao === "erro" && <div className="cfg-envio-erro">{v.erro}</div>}
              {aberto === v.id && v.texto && <div className="cfg-envio-texto"><Balao texto={v.texto} /></div>}
            </div>
          ))}
        </div>
      )}
    </Bloco>
  );
}
