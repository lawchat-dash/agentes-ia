import { useMemo, useState, type ReactNode } from "react";
import { Link, Navigate } from "react-router-dom";
import { CheckCircle2, ChevronDown, Search } from "lucide-react";
import { api, quando } from "../api";
import { Cabecalho, Carregando, Modal, Situacao, Vazio, useAcao, useCarregar } from "../componentes/ui";
import { useSessao } from "../sessao";
import { NOME_TIPO, ResumoErros } from "./ErrosResumo";
import "./erros.css";

interface Evento {
  id: string; id_escritorio?: string | null; escritorio: string | null; id_lead: string | null; tipo: string; gravidade: string;
  responsavel: string | null; descricao: string; criado_em: string; resolvido_em: string | null; repeticoes?: number;
  detalhe?: Record<string, unknown> | null;
  lead_nome?: string | null; ultima_fala_autor?: string | null; ultima_fala_em?: string | null;
}

interface Mensagem { autor: string; tipo: string; texto: string | null; texto_extraido: string | null; situacao_envio: string | null; registrada_em: string }
interface Detalhe extends Evento {
  id_turno: string | null; lead_nome: string | null; agente: string | null; etapa: string | null; lead_estado: string | null;
  ocorrencias: { id: string; descricao: string; detalhe: Record<string, unknown> | null; criado_em: string; resolvido_em: string | null }[];
  mensagens: Mensagem[];
}

const RESPONSAVEIS: Record<string, [string, string]> = {
  cliente: ["warn", "Do escritório: em geral um token ou cadastro a corrigir em Integrações."],
  cadastro: ["warn", "Cadastro incompleto: número, etapa ou atendimento faltando."],
  provedor: ["info", "LawChat ou provedor de IA fora do ar ou recusando: o sistema tenta de novo sozinho."],
  lead: ["", "Pedido do lead (humano, parar, sinal). Só acompanhar."],
  lawchat: ["bad", "Falha do sistema: a equipe LawChat é avisada."],
};

const ROTULOS: Record<string, string> = { cliente: "Cliente", cadastro: "Cadastro", provedor: "Provedor", lead: "Lead", lawchat: "LawChat" };

/** Impacto (pedido do dono, 09/12: "nem todo aviso é erro"): o que pede ação, o que é aviso para a equipe olhar e o que
 *  o motor já corrigiu sozinho antes de enviar (só para medir). */
type Impacto = "acao" | "equipe" | "motor";
const MOTOR = new Set(["fato_sem_prova", "midia_desconhecida", "midia_repetida", "desqualificacao_recusada",
  "contratos_sem_honorarios", "balao_repetido_retirado", "frase_repetida_retirada"]);
export function impacto(e: Pick<Evento, "tipo" | "gravidade">): Impacto {
  if (e.gravidade === "erro" || e.gravidade === "critico") return "acao";
  if (e.tipo.startsWith("trava_") || MOTOR.has(e.tipo)) return "motor";
  return "equipe";
}
const IMPACTOS: Record<Impacto, { rotulo: string; chip: string; texto: string }> = {
  acao: { rotulo: "Precisa de ação", chip: "bad", texto: "Erro de verdade: mensagem que não chegou, servidor que caiu no meio da resposta, lead sem resposta, ação que falhou ou risco de vida. Alguém precisa olhar." },
  equipe: { rotulo: "Aviso para a equipe", chip: "warn", texto: "Algo que a equipe deve acompanhar no caso (mais de um beneficiário, outro benefício, dificuldade de assinar, mensagem que chegou atrasada). A IA seguiu ou pausou, conforme a regra." },
  motor: { rotulo: "Motor corrigiu sozinho", chip: "ok", texto: "A IA ia errar e o motor barrou antes de enviar (pergunta repetida, duas perguntas, link inventado) ou recusou um dado anotado errado. O lead não viu o erro: serve para medir." },
};

/** O que cada tipo quer dizer, em palavras simples (os mais comuns). */
const EXPLICA: Record<string, string> = {
  fato_sem_prova: "O leitor de dados anotou algo que não bate com o que o lead disse (ex.: \"Ola\" como nome, um ano como idade). O motor recusou e a IA pergunta de novo se precisar.",
  midia_desconhecida: "A IA escreveu um link de áudio ou vídeo que não está no roteiro. O link não foi enviado (desde 09/12, se o nome bate com um áudio do roteiro, vai o áudio certo).",
  envio_falhou: "O WhatsApp não entregou a mensagem. Em geral o número do lead não recebe mensagens (bloqueou, não tem WhatsApp ou trocou de número).",
  turno_interrompido: "O servidor reiniciou (deploy ou queda) enquanto a IA respondia. Confira se a resposta saiu pela metade.",
  lead_sem_resposta: "A IA tentou responder 3 vezes e não conseguiu. Veja a conversa e, se preciso, responda à mão.",
  mensagem_atrasada: "O WhatsApp entregou a mensagem do lead muito depois de ele mandar. A IA não respondeu para não falar fora de hora: veja se precisa responder à mão.",
  risco_a_vida: "O lead falou em tirar a própria vida. A IA mandou o CVV (188) e pausou. Alguém da equipe precisa falar com ele.",
  sinal_mais_de_um_beneficiario: "Apareceu mais de uma pessoa que pode receber. A IA segue com uma; a outra fica para a equipe.",
  sinal_analise_humana: "A IA pediu para alguém da equipe olhar o caso.",
  sinal_outro_beneficio: "O lead pode ter direito a outro benefício. A equipe decide se oferece.",
  sinal_dificuldade_assinatura: "O lead abriu o contrato e não conseguiu assinar.",
  fora_do_tema_repetido: "O lead insistiu em assunto fora do tema e a conversa foi para a equipe.",
  midia_grande_demais: "O arquivo que o lead mandou é grande demais para ler. A IA pediu de novo.",
};

const AUTORES: Record<string, string> = { lead: "Lead", ia: "IA", humano: "Equipe", automacao: "Automação" };

/** A tela de Erros é só da equipe LawChat (superadmin): o cliente não tem essa aba. */
export function TelaErros({ todos = false }: { todos?: boolean }) {
  const { lawchat } = useSessao();
  return lawchat ? <ListaDeErros todos={todos} /> : <Navigate to="/" replace />;
}

/** Grupo da tela (dono, 13/12: "essa aba de erros é muito estranha, eu nunca entendo"): em vez de códigos e três
 *  filtros, a pergunta "o que eu faço com isso?". Esperando resposta e risco à vida pedem alguém agora; erro em que a
 *  conversa já seguiu (a IA ou a equipe respondeu depois) é só confirmar; avisos são para acompanhar; o que o motor
 *  barrou sozinho só conta. */
type Grupo = "agora" | "atendido" | "aviso" | "motor";
function grupoDe(e: Evento): Grupo {
  const imp = impacto(e);
  if (imp === "motor") return "motor";
  if (imp === "equipe") return "aviso";
  if (e.tipo === "risco_a_vida") return "agora";
  return e.id_lead && e.ultima_fala_autor === "lead" ? "agora" : "atendido";
}
const GRUPOS: Record<Grupo, { titulo: string; texto: string; cor: string }> = {
  agora: { titulo: "Precisa de alguém agora", cor: "#dc2626",
    texto: "O lead mandou a última mensagem e ficou sem resposta, ou falou em tirar a própria vida. Abra a conversa e responda." },
  atendido: { titulo: "Erro técnico, mas a conversa já seguiu", cor: "#d97706",
    texto: "Deu erro (queda do servidor, deploy, falha ao pausar), mas depois a IA ou a equipe respondeu o lead. É só confirmar." },
  aviso: { titulo: "Avisos para acompanhar", cor: "#2563eb",
    texto: "A IA seguiu ou pausou conforme a regra. Vale a equipe dar uma olhada no caso (outro benefício, mais de um beneficiário...)." },
  motor: { titulo: "O motor corrigiu sozinho", cor: "#16a34a",
    texto: "A IA ia errar (repetir pergunta, inventar link) e o motor barrou antes de enviar. O lead não viu nada. Serve só para medir." },
};

function haQuanto(iso?: string | null): string {
  if (!iso) return "";
  const min = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
  if (min < 60) return `há ${min} min`;
  const h = Math.round(min / 60);
  return h < 48 ? `há ${h}h` : `há ${Math.round(h / 24)} dias`;
}

function ListaDeErros({ todos }: { todos: boolean }) {
  const { escritorio, trocarEscritorio } = useSessao();
  // A lista mostra erros de todas as contas: a conversa abre na Central da conta DO LEAD (na conta aberta antes, a Central
  // não achava o lead e ficava na lista).
  const irParaConta = (e: Pick<Evento, "id_escritorio">) => { if (e.id_escritorio && e.id_escritorio !== escritorio) trocarEscritorio(e.id_escritorio); };
  const [abertos, setAbertos] = useState(true);
  const { dados, erro, recarregar } = useCarregar<Evento[]>(`/eventos?abertos=${abertos}&todos_escritorios=${todos}`, [escritorio, abertos, todos]);
  const { ocupado, executar } = useAcao();
  const [aberto, setAberto] = useState<string | null>(null);
  const [busca, setBusca] = useState("");
  const [esc, setEsc] = useState("");
  const [mostrar, setMostrar] = useState<Record<Grupo, boolean>>({ agora: true, atendido: false, aviso: false, motor: false });
  const [metricas, setMetricas] = useState(false);
  const resolver = (id: string) => executar(async () => { await api(`/eventos/${id}/resolver`, { metodo: "POST" }); setAberto(null); await recarregar(); }, "Marcado como resolvido.");
  const resolverVarios = (ids: string[]) => executar(async () => {
    for (const id of ids) await api(`/eventos/${id}/resolver`, { metodo: "POST" });
    await recarregar();
  }, `${ids.length} marcado(s) como resolvido(s).`);

  const escritorios = useMemo(() => [...new Set((dados ?? []).map((e) => e.escritorio).filter(Boolean) as string[])].sort(), [dados]);
  const lista = useMemo(() => {
    const termo = busca.trim().toLowerCase();
    return (dados ?? []).filter((e) => (!esc || e.escritorio === esc)
      && (!termo || `${e.lead_nome ?? ""} ${e.escritorio ?? ""} ${NOME_TIPO[e.tipo] ?? e.tipo} ${e.descricao}`.toLowerCase().includes(termo)));
  }, [dados, busca, esc]);
  const por: Record<Grupo, Evento[]> = { agora: [], atendido: [], aviso: [], motor: [] };
  for (const e of lista) por[grupoDe(e)].push(e);
  // "Precisa de alguém agora": um cartão por lead (risco à vida primeiro), com tudo o que aconteceu com ele.
  const porLead = new Map<string, Evento[]>();
  for (const e of por.agora) { const k = e.id_lead ?? e.id; porLead.set(k, [...(porLead.get(k) ?? []), e]); }
  const cartoes = [...porLead.values()].sort((a, b) => Number(b.some((e) => e.tipo === "risco_a_vida")) - Number(a.some((e) => e.tipo === "risco_a_vida"))
    || new Date(b[0].ultima_fala_em ?? b[0].criado_em).getTime() - new Date(a[0].ultima_fala_em ?? a[0].criado_em).getTime());
  const motorPorTipo = Object.entries(por.motor.reduce<Record<string, number>>((t, e) => ({ ...t, [e.tipo]: (t[e.tipo] ?? 0) + (e.repeticoes ?? 1) }), {}))
    .sort((a, b) => b[1] - a[1]);

  const cabeca = (g: Grupo, n: number, extra?: ReactNode) => (
    <div className="er-sec-cab">
      <button className="er-sec-tit" onClick={() => setMostrar({ ...mostrar, [g]: !mostrar[g] })} aria-expanded={mostrar[g]}>
        <i style={{ background: GRUPOS[g].cor }} />{GRUPOS[g].titulo}<span className="er-n">{n}</span>
        <ChevronDown size={16} className={mostrar[g] ? "er-gira" : ""} />
      </button>
      {extra}
    </div>
  );

  return (
    <>
      <Cabecalho eyebrow="Monitoramento" titulo={todos ? "Erros da IA" : "Erros"}
        texto="O que precisa da sua atenção, em ordem: primeiro quem está esperando resposta. Clique para ver a conversa e o que aconteceu." />
      {!dados ? <Carregando erro={erro} /> : (
        <>
          <div className="er-cards">
            {(Object.keys(GRUPOS) as Grupo[]).map((g) => (
              <button key={g} className={`er-card${g === "agora" && por.agora.length ? " urgente" : ""}`} style={{ ["--cor" as string]: GRUPOS[g].cor }}
                onClick={() => { setMostrar({ ...mostrar, [g]: true }); document.getElementById(`er-${g}`)?.scrollIntoView({ behavior: "smooth", block: "start" }); }}>
                <b>{g === "agora" ? porLead.size : g === "motor" ? por.motor.reduce((t, e) => t + (e.repeticoes ?? 1), 0) : por[g].length}</b>
                <span>{g === "agora" ? (porLead.size === 1 ? "lead precisa de alguém" : "leads precisam de alguém") : GRUPOS[g].titulo}</span>
              </button>
            ))}
          </div>

          <div className="er-filtros">
            <div className="seg" role="radiogroup" aria-label="Situação">
              <button type="button" role="radio" aria-checked={abertos} className={abertos ? "on" : ""} onClick={() => setAbertos(true)}>Abertos</button>
              <button type="button" role="radio" aria-checked={!abertos} className={!abertos ? "on" : ""} onClick={() => setAbertos(false)}>Todos (com resolvidos)</button>
            </div>
            <label className="er-busca"><Search size={15} /><input value={busca} onChange={(e) => setBusca(e.target.value)} placeholder="Buscar lead, escritório ou erro..." /></label>
            {todos && <select value={esc} onChange={(e) => setEsc(e.target.value)} aria-label="Escritório">
              <option value="">Todos os escritórios</option>{escritorios.map((n) => <option key={n} value={n}>{n}</option>)}
            </select>}
          </div>

          <section id="er-agora" className="er-sec">
            {cabeca("agora", porLead.size)}
            {mostrar.agora && <>
              <p className="er-ajuda">{GRUPOS.agora.texto}</p>
              {cartoes.length === 0 ? <div className="er-vazio"><CheckCircle2 size={18} /> Ninguém esperando. Tudo certo por aqui.</div> : (
                <div className="er-leads">
                  {cartoes.map((evs) => {
                    const e = evs[0];
                    const risco = evs.some((x) => x.tipo === "risco_a_vida");
                    return (
                      <div key={e.id_lead ?? e.id} className={`er-lead${risco ? " risco" : ""}`}>
                        <div className="er-lead-topo">
                          <div>
                            <b>{e.lead_nome || "Lead sem nome"}</b>
                            <span>{e.escritorio ?? ""}{e.ultima_fala_em ? ` · última mensagem do lead ${haQuanto(e.ultima_fala_em)}` : ""}</span>
                          </div>
                          {risco ? <span className="chip bad">Risco à vida</span> : <span className="chip warn">Esperando resposta</span>}
                        </div>
                        <ul>{evs.map((x) => <li key={x.id}>{NOME_TIPO[x.tipo] ?? x.descricao} <span className="s">· {quando(x.criado_em)}</span></li>)}</ul>
                        <p className="er-lead-explica">{EXPLICA[risco ? "risco_a_vida" : e.tipo] ?? "Veja a conversa e responda o lead, se precisar."}</p>
                        <div className="er-lead-acoes">
                          {e.id_lead && <Link className="btn sm pri" to={`/conversas/${e.id_lead}`} onClick={() => irParaConta(e)}>Abrir a conversa</Link>}
                          <button className="btn sm" onClick={() => setAberto(e.id)}>Ver o que aconteceu</button>
                          {abertos && <button className="btn sm ghost" disabled={ocupado} onClick={() => resolverVarios(evs.map((x) => x.id))}>Já resolvi</button>}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </>}
          </section>

          {(["atendido", "aviso"] as Grupo[]).map((g) => (
            <section key={g} id={`er-${g}`} className="er-sec">
              {cabeca(g, por[g].length, abertos && g === "atendido" && por.atendido.length > 0
                ? <button className="btn sm" disabled={ocupado} onClick={() => resolverVarios(por.atendido.map((e) => e.id))}><CheckCircle2 size={14} /> Confirmar todos</button> : undefined)}
              {mostrar[g] && <>
                <p className="er-ajuda">{GRUPOS[g].texto}</p>
                {por[g].length === 0 ? <div className="er-vazio"><CheckCircle2 size={18} /> Nada aqui.</div> : (
                  <div className="lst"><table>
                    <thead><tr><th>Quando</th>{todos && <th>Escritório</th>}<th>Lead</th><th>O que aconteceu</th><th /></tr></thead>
                    <tbody>{por[g].map((e) => (
                      <tr key={e.id} onClick={() => setAberto(e.id)} style={{ cursor: "pointer" }}>
                        <td className="s num">{quando(e.criado_em)}</td>
                        {todos && <td>{e.escritorio ?? "—"}</td>}
                        <td>{e.lead_nome ?? "—"}</td>
                        <td><b>{NOME_TIPO[e.tipo] ?? e.descricao}</b>{(e.repeticoes ?? 1) > 1 && <span className="s"> · {e.repeticoes}×</span>}
                          {NOME_TIPO[e.tipo] && <div className="s">{e.descricao}</div>}</td>
                        <td onClick={(ev) => ev.stopPropagation()}>
                          {!e.resolvido_em ? <button className="btn sm" disabled={ocupado} onClick={() => resolver(e.id)}>Resolvido</button> : <span className="chip ok">resolvido</span>}
                        </td>
                      </tr>
                    ))}</tbody>
                  </table></div>
                )}
              </>}
            </section>
          ))}

          <section id="er-motor" className="er-sec">
            {cabeca("motor", por.motor.reduce((t, e) => t + (e.repeticoes ?? 1), 0), abertos && por.motor.length > 0
              ? <button className="btn sm ghost" disabled={ocupado} onClick={() => resolverVarios(por.motor.map((e) => e.id))}>Arquivar</button> : undefined)}
            {mostrar.motor && <>
              <p className="er-ajuda">{GRUPOS.motor.texto}</p>
              <div className="er-motor">
                {motorPorTipo.map(([t, n]) => <div key={t}><span>{NOME_TIPO[t] ?? t}</span><b>{n}</b></div>)}
              </div>
            </>}
          </section>

          <section className="er-sec">
            <div className="er-sec-cab">
              <button className="er-sec-tit" onClick={() => setMetricas(!metricas)} aria-expanded={metricas}>
                <i style={{ background: "#94a3b8" }} />Tendência e incidentes (para medir)<ChevronDown size={16} className={metricas ? "er-gira" : ""} />
              </button>
            </div>
            {metricas && <ResumoErros todos={todos} aoMudar={() => void recarregar()} />}
          </section>
        </>
      )}
      {aberto && <DetalheDoErro id={aberto} ocupado={ocupado} aoResolver={resolver} aoFechar={() => setAberto(null)} aoAbrirConversa={irParaConta} />}
    </>
  );
}

function Campos({ dados }: { dados: Record<string, unknown> | null | undefined }) {
  const linhas = Object.entries(dados ?? {}).filter(([, v]) => v !== null && v !== undefined && v !== "");
  if (!linhas.length) return null;
  return (
    <dl style={{ display: "grid", gridTemplateColumns: "max-content 1fr", gap: "4px 12px", margin: 0 }}>
      {linhas.map(([k, v]) => (
        <div key={k} style={{ display: "contents" }}>
          <dt className="s mono">{k}</dt>
          <dd style={{ margin: 0, wordBreak: "break-word" }}>
            {typeof v === "object" && !Array.isArray(v) ? <Campos dados={v as Record<string, unknown>} />
              : Array.isArray(v) ? v.map((x, i) => <div key={i}>{typeof x === "object" ? JSON.stringify(x) : String(x)}</div>)
              : String(v)}
          </dd>
        </div>
      ))}
    </dl>
  );
}

function DetalheDoErro({ id, ocupado, aoResolver, aoFechar, aoAbrirConversa }: { id: string; ocupado: boolean; aoResolver: (id: string) => void; aoFechar: () => void; aoAbrirConversa: (e: Evento) => void }) {
  const { dados, erro } = useCarregar<Detalhe>(`/eventos/${id}`, [id]);
  const imp = dados ? IMPACTOS[impacto(dados)] : null;
  const momento = dados ? new Date(dados.criado_em).getTime() : 0;
  return (
    <Modal titulo="Detalhe do erro" largura={760} aoFechar={aoFechar}
      rodape={<>
        {dados?.id_lead && <Link className="btn" to={`/conversas/${dados.id_lead}`} onClick={() => aoAbrirConversa(dados)}>Abrir a conversa</Link>}
        {dados && !dados.resolvido_em && <button className="btn pri" disabled={ocupado} onClick={() => aoResolver(dados.id)}>Marcar como resolvido</button>}
        <button className="btn" onClick={aoFechar}>Fechar</button>
      </>}>
      {!dados ? <Carregando erro={erro} /> : (
        <div style={{ display: "grid", gap: 16 }}>
          <div>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center", marginBottom: 6 }}>
              {imp && <span className={`chip ${imp.chip}`}>{imp.rotulo}</span>}
              <Situacao valor={dados.gravidade} />
              <span className="s mono">{dados.tipo}</span>
            </div>
            <p style={{ margin: "4px 0" }}><b>{dados.descricao}</b></p>
            <p className="sec" style={{ margin: 0 }}>{EXPLICA[dados.tipo] ?? imp?.texto}</p>
          </div>
          <div className="s" style={{ display: "flex", gap: 16, flexWrap: "wrap" }}>
            <span>Quando: <b>{new Date(dados.criado_em).toLocaleString("pt-BR")}</b></span>
            {dados.escritorio && <span>Escritório: <b>{dados.escritorio}</b></span>}
            {dados.agente && <span>Agente: <b>{dados.agente}</b></span>}
            {dados.lead_nome && <span>Lead: <b>{dados.lead_nome}</b></span>}
            {dados.etapa && <span>Etapa: <b>{dados.etapa}</b></span>}
            {dados.lead_estado && <span>Situação: <b>{dados.lead_estado}</b></span>}
            {dados.resolvido_em && <span>Resolvido em: <b>{new Date(dados.resolvido_em).toLocaleString("pt-BR")}</b></span>}
          </div>
          {dados.detalhe && Object.keys(dados.detalhe).length > 0 && (
            <div className="panel" style={{ padding: 12 }}>
              <div className="s" style={{ marginBottom: 6 }}>O que o sistema registrou</div>
              <Campos dados={dados.detalhe} />
            </div>
          )}
          {dados.mensagens.length > 0 && (
            <div>
              <div className="s" style={{ marginBottom: 6 }}>A conversa nesse momento</div>
              <div style={{ display: "grid", gap: 6, maxHeight: 320, overflow: "auto" }}>
                {dados.mensagens.map((m, i) => {
                  const depois = new Date(m.registrada_em).getTime() > momento;
                  return (
                    <div key={i} style={{ opacity: depois ? 0.6 : 1, borderLeft: `3px solid ${m.autor === "lead" ? "var(--line, #ccc)" : "var(--accent, #6b5cff)"}`, paddingLeft: 8 }}>
                      <div className="s">{AUTORES[m.autor] ?? m.autor} · {quando(m.registrada_em)}{m.tipo !== "texto" ? ` · ${m.tipo}` : ""}
                        {m.situacao_envio === "falhou" ? " · não entregue" : ""}{depois ? " · depois do erro" : ""}</div>
                      <div style={{ whiteSpace: "pre-wrap", wordBreak: "break-word" }}>{m.texto || m.texto_extraido || "—"}</div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
          {dados.ocorrencias.length > 0 && (
            <div>
              <div className="s" style={{ marginBottom: 6 }}>Outras vezes neste lead ({dados.ocorrencias.length})</div>
              <div style={{ display: "grid", gap: 6 }}>
                {dados.ocorrencias.map((o) => (
                  <div key={o.id} className="s">{quando(o.criado_em)} · {o.descricao}{o.resolvido_em ? " · resolvido" : ""}
                    {o.detalhe && Object.keys(o.detalhe).length > 0 && <div style={{ marginTop: 4 }}><Campos dados={o.detalhe} /></div>}
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </Modal>
  );
}
