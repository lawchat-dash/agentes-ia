import { useState } from "react";
import { Link, Navigate } from "react-router-dom";
import { CheckCircle2 } from "lucide-react";
import { api, quando } from "../api";
import { Cabecalho, Carregando, Modal, Situacao, Vazio, useAcao, useCarregar } from "../componentes/ui";
import { useSessao } from "../sessao";
import { NOME_TIPO, ResumoErros } from "./ErrosResumo";

interface Evento {
  id: string; escritorio: string | null; id_lead: string | null; tipo: string; gravidade: string;
  responsavel: string | null; descricao: string; criado_em: string; resolvido_em: string | null; repeticoes?: number;
  detalhe?: Record<string, unknown> | null;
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

function ListaDeErros({ todos }: { todos: boolean }) {
  const { escritorio } = useSessao();
  const [abertos, setAbertos] = useState(true);
  const { dados, erro, recarregar } = useCarregar<Evento[]>(`/eventos?abertos=${abertos}&todos_escritorios=${todos}`, [escritorio, abertos, todos]);
  const { ocupado, executar } = useAcao();
  const [filtro, setFiltro] = useState("");
  const [nivel, setNivel] = useState<Impacto | "">("");
  const [aberto, setAberto] = useState<string | null>(null);
  const porResponsavel = (dados ?? []).filter((e) => !filtro || e.responsavel === filtro);
  const contagem = (i: Impacto) => porResponsavel.filter((e) => impacto(e) === i).length;
  const lista = porResponsavel.filter((e) => !nivel || impacto(e) === nivel);
  const resolver = (id: string) => executar(async () => { await api(`/eventos/${id}/resolver`, { metodo: "POST" }); setAberto(null); await recarregar(); }, "Marcado como resolvido.");

  return (
    <>
      <Cabecalho eyebrow="Acompanhar" titulo={todos ? "Erros de todos os escritórios" : "Erros"}
        texto="Tudo o que o sistema registrou, separado pelo impacto. Clique numa linha para ver o detalhe e a conversa. Marque como resolvido quando tratar." />
      <ResumoErros todos={todos} aoMudar={() => void recarregar()} />
      <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "flex-start", marginBottom: 14 }}>
        <div className="seg" role="radiogroup" aria-label="Situação dos erros">
          <button type="button" role="radio" aria-checked={abertos} className={abertos ? "on" : ""} onClick={() => setAbertos(true)}>Abertos</button>
          <button type="button" role="radio" aria-checked={!abertos} className={!abertos ? "on" : ""} onClick={() => setAbertos(false)}>Todos</button>
        </div>
        <div className="seg" role="radiogroup" aria-label="Filtrar por impacto">
          <button type="button" role="radio" aria-checked={!nivel} className={!nivel ? "on" : ""} onClick={() => setNivel("")}>Qualquer impacto</button>
          {(Object.keys(IMPACTOS) as Impacto[]).map((i) => (
            <button key={i} type="button" role="radio" aria-checked={nivel === i} className={nivel === i ? "on" : ""} onClick={() => setNivel(i)}>
              {IMPACTOS[i].rotulo} <span className="s num">({contagem(i)})</span>
            </button>
          ))}
        </div>
        <div className="seg" role="radiogroup" aria-label="Filtrar por responsável">
          <button type="button" role="radio" aria-checked={!filtro} className={!filtro ? "on" : ""} onClick={() => setFiltro("")}>Qualquer responsável</button>
          {Object.keys(RESPONSAVEIS).map((r) => (
            <button key={r} type="button" role="radio" aria-checked={filtro === r} className={filtro === r ? "on" : ""} onClick={() => setFiltro(r)}>{ROTULOS[r] ?? r}</button>
          ))}
        </div>
      </div>
      {nivel && <p className="sec" style={{ marginTop: -4 }}>{IMPACTOS[nivel].texto}</p>}
      {filtro && <p className="sec" style={{ marginTop: -4 }}>{RESPONSAVEIS[filtro][1]}</p>}
      {!dados ? <Carregando erro={erro} /> : lista.length === 0 ? <div className="panel"><Vazio icone={<CheckCircle2 />}>Nada por aqui.</Vazio></div> : (
        <div className="lst"><table>
          <thead><tr><th>Quando</th>{todos && <th>Escritório</th>}<th>Impacto</th><th>Gravidade</th><th>O que aconteceu</th><th /></tr></thead>
          <tbody>{lista.map((e) => (
            <tr key={e.id} onClick={() => setAberto(e.id)} style={{ cursor: "pointer" }} title="Ver o detalhe">
              <td className="s num">{quando(e.criado_em)}</td>
              {todos && <td>{e.escritorio ?? "—"}</td>}
              <td><span className={`chip ${IMPACTOS[impacto(e)].chip}`}>{IMPACTOS[impacto(e)].rotulo}</span></td>
              <td><Situacao valor={e.gravidade} /></td>
              <td>{NOME_TIPO[e.tipo] && <b style={{ display: "block", marginBottom: 2 }}>{NOME_TIPO[e.tipo]}</b>}{e.descricao}<div className="s mono">{e.tipo}{(e.repeticoes ?? 1) > 1 ? ` · repetiu ${e.repeticoes}×` : ""}</div></td>
              <td onClick={(ev) => ev.stopPropagation()}>
                {!e.resolvido_em ? <button className="btn sm" disabled={ocupado} onClick={() => resolver(e.id)}>Resolvido</button>
                  : <span className="chip ok">resolvido</span>}
              </td>
            </tr>
          ))}</tbody>
        </table></div>
      )}
      {aberto && <DetalheDoErro id={aberto} ocupado={ocupado} aoResolver={resolver} aoFechar={() => setAberto(null)} />}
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

function DetalheDoErro({ id, ocupado, aoResolver, aoFechar }: { id: string; ocupado: boolean; aoResolver: (id: string) => void; aoFechar: () => void }) {
  const { dados, erro } = useCarregar<Detalhe>(`/eventos/${id}`, [id]);
  const imp = dados ? IMPACTOS[impacto(dados)] : null;
  const momento = dados ? new Date(dados.criado_em).getTime() : 0;
  return (
    <Modal titulo="Detalhe do erro" largura={760} aoFechar={aoFechar}
      rodape={<>
        {dados?.id_lead && <Link className="btn" to={`/conversas/${dados.id_lead}`}>Abrir a conversa</Link>}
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
