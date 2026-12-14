// Superadmin > Configurações (dono, 13/12): ajustes da plataforma LawChat, no mesmo desenho das Configurações da conta
// (menu à esquerda com título e resumo de cada item, a tela escolhida à direita). Primeiro item: o Relatório diário no
// grupo de WhatsApp de cada cliente com plano ativo (app/gestao/relatorio_diario.py).
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { Link, Navigate, useParams } from "react-router-dom";
import { CalendarClock, CheckCircle2, History, MessageSquareText, PlugZap, RefreshCw, Send, type LucideIcon } from "lucide-react";
import { api, enviar } from "../api";
import { Alerta, Interruptor, useAcao, useCarregar, useConfirmar } from "../componentes/ui";
import "./adminRelatorioDiario.css";

type Grupo = { id: string; nome: string };
type Ultimo = { situacao: string; erro: string | null; criado_em: string; dia: string; automatico: boolean } | null;
type Escritorio = { id: string; nome: string; plano: string | null; id_grupo: string | null; nome_grupo: string | null; ativo: boolean; hora: number; ultimo: Ultimo };
type TipoDia = { nome: string; quando: string; mostra: string };
type Tela = {
  id_instancia: string | null; final_token: string | null; tem_client_token: boolean; situacao: "pendente" | "ok" | "erro";
  erro: string | null; testado_em: string | null; grupos: Grupo[]; grupos_em: string | null;
  tipos_de_dia: Record<string, TipoDia>; pular_sem_movimento: boolean; escritorios: Escritorio[];
};
type Envio = { id: string; escritorio: string; dia: string; automatico: boolean; situacao: string; erro: string | null; texto: string | null; criado_em: string };
type Previa = { texto: string; tipo: string; tipo_nome: string; dia: string; periodo: string; sem_movimento: boolean };
type Secao = { codigo: string; rotulo: string; resumo: string; icone: LucideIcon };

const SECOES: Secao[] = [
  { codigo: "relatorio", rotulo: "Relatório diário", resumo: "Grupo, hora e envio do resumo de cada cliente.", icone: CalendarClock },
  { codigo: "mensagens", rotulo: "Mensagens do relatório", resumo: "O que a mensagem mostra em cada tipo de dia.", icone: MessageSquareText },
  { codigo: "zapi", rotulo: "Conexão Z-API", resumo: "O WhatsApp que envia os relatórios e os grupos.", icone: PlugZap },
  { codigo: "historico", rotulo: "Histórico de envios", resumo: "O que foi enviado, quando e para quem.", icone: History },
];

const quando = (iso: string | null) => (iso ? new Date(iso).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "—");
const diaBr = (d: string) => new Date(`${d}T12:00:00`).toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit" });
const ROTULO_ENVIO: Record<string, string> = { enviado: "Enviado", erro: "Erro", pulado: "Dia calmo (não enviou)", enviando: "Enviando" };
const ICONE_TIPO: Record<string, string> = { fechou: "✍️", avancou: "🚀", atendeu: "💬", calmo: "☕" };
const classeSituacao = (s: string) => (s === "enviado" ? "ok" : s === "erro" ? "erro" : "");

function Balao({ texto }: { texto: string }) {
  const html = texto
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/\*([^*\n]+)\*/g, "<b>$1</b>").replace(/_([^_\n]+)_/g, "<i>$1</i>");
  return <div className="rd-balao" dangerouslySetInnerHTML={{ __html: html }} />;
}

function Bloco({ titulo, texto, children }: { titulo: string; texto?: ReactNode; children: ReactNode }) {
  return (
    <section className="cfg-bloco">
      <h2 className="cfg-bloco-tit">{titulo}</h2>
      {texto && <p className="cfg-bloco-txt">{texto}</p>}
      {children}
    </section>
  );
}

export function TelaAdminConfiguracoes() {
  const { secao } = useParams();
  const atual = SECOES.find((s) => s.codigo === secao);
  const { dados, erro, setDados, recarregar } = useCarregar<Tela>("/admin/relatorio-diario");
  const envios = useCarregar<Envio[]>("/admin/relatorio-diario/envios");
  const { ocupado, executar } = useAcao();
  const [confirmar, janela] = useConfirmar();
  if (!atual) return <Navigate to="/admin/configuracoes/relatorio" replace />;

  const ctx = { dados, setDados, recarregar, envios, ocupado, executar, confirmar };
  return (
    <div className="cfg">
      {janela}
      <aside className="lc-conta-menu cfg-menu" aria-label="Configurações">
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
        <h1 className="cfg-tit">{atual.rotulo}</h1>
        {!dados ? <div className="cfg-carregando">{erro ?? "Carregando…"}</div>
          : atual.codigo === "relatorio" ? <SecaoRelatorio {...ctx} dados={dados} />
          : atual.codigo === "mensagens" ? <SecaoMensagens {...ctx} dados={dados} />
          : atual.codigo === "zapi" ? <SecaoZapi {...ctx} dados={dados} />
          : <SecaoHistorico envios={envios.dados} />}
      </main>
    </div>
  );
}

type Ctx = {
  dados: Tela; setDados: (t: Tela) => void; recarregar: () => void; envios: { recarregar: () => void };
  ocupado: boolean; executar: ReturnType<typeof useAcao>["executar"]; confirmar: ReturnType<typeof useConfirmar>[0];
};

// --------------------------------------------------------------------------------------------- Relatório diário
function SecaoRelatorio({ dados, recarregar, envios, ocupado, executar, confirmar }: Ctx) {
  const [linhas, setLinhas] = useState<Record<string, Escritorio>>({});
  const [sel, setSel] = useState<string | null>(null);
  const [previa, setPrevia] = useState<Previa | null>(null);
  const [carregando, setCarregando] = useState(false);
  useEffect(() => {
    setLinhas(Object.fromEntries(dados.escritorios.map((e) => [e.id, e])));
    setSel((s) => s ?? dados.escritorios[0]?.id ?? null);
  }, [dados]);
  useEffect(() => {
    if (!sel) return;
    let vivo = true;
    setCarregando(true);
    api<Previa>(`/admin/relatorio-diario/escritorios/${sel}/previa`)
      .then((p) => { if (vivo) setPrevia(p); }).catch(() => { if (vivo) setPrevia(null); })
      .finally(() => { if (vivo) setCarregando(false); });
    return () => { vivo = false; };
  }, [sel]);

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

  return (
    <>
      {!conectado && <Alerta tipo="warn" titulo="A Z-API ainda não está conectada">
        Conecte em <Link to="/admin/configuracoes/zapi" className="underline">Conexão Z-API</Link> e sincronize os grupos para vincular cada cliente.</Alerta>}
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
                    <label><span>Grupo do WhatsApp</span>
                      <select className="inp" value={e.id_grupo ?? ""} disabled={!dados.grupos.length}
                        onChange={(ev) => { const g = dados.grupos.find((x) => x.id === ev.target.value); mudar(e.id, { id_grupo: g?.id ?? null, nome_grupo: g?.nome ?? null }); }}>
                        <option value="">{dados.grupos.length ? "Escolha o grupo…" : "Sincronize os grupos"}</option>
                        {e.id_grupo && !dados.grupos.some((g) => g.id === e.id_grupo) && <option value={e.id_grupo}>{e.nome_grupo ?? e.id_grupo}</option>}
                        {dados.grupos.map((g) => <option key={g.id} value={g.id}>{g.nome}</option>)}
                      </select></label>
                    <label className="cfg-hora"><span>Hora</span>
                      <select className="inp" value={e.hora} onChange={(ev) => mudar(e.id, { hora: Number(ev.target.value) })}>
                        {Array.from({ length: 24 }, (_, h) => <option key={h} value={h}>{String(h).padStart(2, "0")}h</option>)}</select></label>
                    {mudou && <button className="btn sm pri cfg-salvar" disabled={ocupado} onClick={() => void salvar(e)}>Salvar</button>}
                  </div>
                  {orig.ultimo && <div className="cfg-cliente-pe">Último: <span className={`rd-pill ${classeSituacao(orig.ultimo.situacao)}`}
                    title={orig.ultimo.erro ?? undefined}>{ROTULO_ENVIO[orig.ultimo.situacao] ?? orig.ultimo.situacao}</span> {quando(orig.ultimo.criado_em)}</div>}
                </div>
              );
            })}
          </div>

          <div className="cfg-previa">
            <div className="cfg-previa-topo"><b>Mensagem de hoje</b>{previa && <span className="rd-pill tipo">{ICONE_TIPO[previa.tipo]} {previa.tipo_nome}</span>}</div>
            {atual && (
              <>
                <div className="rd-celular">
                  <div className="rd-celular-topo"><span className="rd-av">{(atual.nome_grupo ?? atual.nome)[0]?.toUpperCase()}</span>
                    <div><b>{atual.nome_grupo ?? "Grupo do cliente"}</b><small>{atual.nome}</small></div></div>
                  <div className="rd-celular-chat">
                    {carregando ? <div className="rd-carregando">Montando a mensagem…</div>
                      : previa ? <Balao texto={previa.texto} /> : <div className="rd-carregando">Não deu para montar a prévia.</div>}
                  </div>
                </div>
                {previa && <p className="cfg-bloco-txt" style={{ marginTop: 10 }}>Relatório de <b>{previa.periodo}</b> ({diaBr(previa.dia)}).
                  {previa.sem_movimento && dados.pular_sem_movimento && <> Dia calmo: o automático <b>não mandaria</b>.</>}</p>}
                <button className="btn pri rd-enviar" disabled={ocupado || !conectado || !atual.id_grupo || !previa}
                  title={!conectado ? "Conecte a Z-API" : !atual.id_grupo ? "Escolha e salve o grupo deste cliente" : undefined}
                  onClick={() => void enviarTeste(atual)}><Send size={14} />Enviar agora para o grupo</button>
              </>
            )}
          </div>
        </div>
      </Bloco>
    </>
  );
}

// --------------------------------------------------------------------------------------------- Mensagens
function SecaoMensagens({ dados, setDados, ocupado, executar }: Ctx) {
  const mudarPular = async (pular: boolean) => {
    const r = await executar(() => enviar<Tela>("/admin/relatorio-diario/modelo", { pular_sem_movimento: pular }, "PUT"));
    if (r) setDados({ ...dados, ...r });
  };
  return (
    <>
      <Bloco titulo="Uma mensagem para cada tipo de dia" texto="A mensagem é montada com os números reais do cliente e muda conforme o que aconteceu. A redação também varia de um dia para o outro, para não ficar repetida.">
        <div className="rd-tipos">
          {Object.entries(dados.tipos_de_dia).map(([id, t]) => (
            <div key={id} className={`rd-tipo t-${id}`}>
              <span className="rd-tipo-ic">{ICONE_TIPO[id]}</span>
              <b>{t.nome}</b><small>{t.quando}</small><p>{t.mostra}</p>
            </div>
          ))}
        </div>
      </Bloco>
      <Bloco titulo="De onde vêm os números" texto={<>Contratos pela regra do Placar (fechados pela equipe + IA). Honorários projetados = contratos × ticket do produto.
        Leads contam só os que a IA atendeu. Avanço = lead que passou para proposta ou contrato e conversou no dia. Antes do meio-dia o relatório é de <b>ontem</b>; depois, de <b>hoje</b>.</>}>
        <label className="cfg-check"><input type="checkbox" checked={dados.pular_sem_movimento} disabled={ocupado} onChange={(e) => void mudarPular(e.target.checked)} />
          <span><b>Não mandar no dia calmo</b><small>Sem nenhum lead nem conversa no dia, o relatório não é enviado.</small></span></label>
      </Bloco>
    </>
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
  return (
    <>
      <Bloco titulo="Instância" texto="O WhatsApp da LawChat que manda os relatórios nos grupos. O token fica guardado no cofre do servidor e não volta para a tela.">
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
function SecaoHistorico({ envios }: { envios: Envio[] | null }) {
  const [aberto, setAberto] = useState<string | null>(null);
  const lista = useMemo(() => envios ?? [], [envios]);
  return (
    <Bloco titulo="Últimos envios" texto="Os automáticos e os testes. Clique para ver a mensagem que saiu.">
      {!lista.length ? <p className="cfg-bloco-txt">Nenhum envio ainda.</p> : (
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
