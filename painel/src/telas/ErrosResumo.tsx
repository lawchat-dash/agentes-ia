// Resumo da tela de Erros (dono, 11/12: "melhore esse dado para termos métricas melhores"). Em cima da lista:
// números do período com a semana anterior, incidentes (hora com 5+ erros de verdade: queda do banco, deploy), a série
// por dia separada por impacto com a taxa de correções do motor por 100 respostas da IA, e a tabela por tipo com
// tendência e "Resolver todos". Backend: GET /api/eventos/resumo e POST /api/eventos/resolver-tipo (app/gestao/rotas.py).
import { useState } from "react";
import { AlertOctagon, ArrowDownRight, ArrowUpRight, CheckCheck, Minus, ShieldCheck, Users, Zap } from "lucide-react";
import { api } from "../api";
import { Carregando, useAcao, useCarregar, useConfirmar } from "../componentes/ui";
import "../estilo-erros-resumo.css";

type Impacto = "acao" | "equipe" | "motor";
interface Tipo {
  tipo: string; impacto: Impacto; gravidade: string; n: number; leads: number; escritorios: number; abertos: number;
  ultimo: string; n_anterior: number;
}
interface Resumo {
  dias: number; tipos: Tipo[]; respostas: number;
  por_dia: { dia: string; acao: number; equipe: number; motor: number; respostas: number }[];
  incidentes: { hora: string; n: number; tipos: string[]; escritorios: number; abertos: number }[];
}

const ROTULO_IMPACTO: Record<Impacto, string> = { acao: "Precisa de ação", equipe: "Aviso para a equipe", motor: "Motor corrigiu" };
const CHIP: Record<Impacto, string> = { acao: "bad", equipe: "warn", motor: "ok" };

/** Nome simples de cada tipo (os que mais aparecem). O resto mostra o código. */
export const NOME_TIPO: Record<string, string> = {
  fato_sem_prova: "Dado anotado errado e recusado",
  erro_no_turno: "Erro no turno da IA",
  turno_interrompido: "Servidor reiniciou no meio da resposta",
  lead_sem_resposta: "Lead sem resposta após 3 tentativas",
  pausa_falhou: "Pausa da IA falhou quando a equipe falou",
  mensagem_atrasada: "Mensagem do lead chegou atrasada",
  envio_falhou: "WhatsApp não entregou",
  canal_sem_agente: "Número sem agente",
  trava_pergunta_pela_terceira_vez: "Ia perguntar pela 3ª vez",
  trava_pergunta_de_dado_informado: "Ia perguntar dado já informado",
  trava_pergunta_igual_seguida: "Ia repetir a pergunta seguida",
  trava_duas_perguntas: "Resposta com 2 perguntas",
  trava_midia_do_roteiro_faltando: "Faltou a mídia do roteiro",
  trava_balao_ja_enviado: "Ia mandar balão repetido",
  trava_sem_pergunta_no_fim: "Resposta sem pergunta no fim",
  trava_recebeu_sem_arquivo: "Disse que recebeu sem arquivo",
  trava_pergunta_respondida_de_novo: "Ia refazer pergunta respondida",
  trava_apresentacao_faltando: "Faltou a apresentação",
  trava_crianca_dito_a_adulto: "Chamou adulto de criança",
  trava_fato_sem_fonte: "Ia inventar valor ou prazo",
  trava_emocao_ignorada: "Ignorou a emoção do lead",
  trava_disse_que_enviou: "Disse que enviou sem enviar",
  trava_palavra_sem_letra: "Palavra com letra faltando",
  desqualificacao_recusada: "Desqualificação sem motivo barrada",
  sinal_mais_de_um_beneficiario: "Mais de um beneficiário",
  sinal_analise_humana: "IA pediu análise humana",
  sinal_cliente_antigo: "Cliente antigo",
  sinal_outro_beneficio: "Outro benefício",
  sinal_assunto_trabalhista: "Assunto trabalhista",
  midia_transcricao: "Não deu para ouvir o áudio",
  midia_grande_demais: "Arquivo grande demais",
  risco_a_vida: "Risco à vida (CVV)",
  webhook_refeito: "Webhook refeito pelo vigia",
};

const dataCurta = (iso: string) => new Date(iso).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
const diaCurto = (d: string) => { const [, m, dd] = d.split("-"); return `${dd}/${m}`; };

function Tendencia({ agora, antes }: { agora: number; antes: number }) {
  if (!antes && !agora) return null;
  if (!antes) return <span className="er-tend novo">novo</span>;
  const pct = Math.round(((agora - antes) / antes) * 100);
  if (Math.abs(pct) < 10) return <span className="er-tend igual"><Minus size={12} /> igual</span>;
  return pct > 0
    ? <span className="er-tend sobe"><ArrowUpRight size={12} /> {pct}%</span>
    : <span className="er-tend desce"><ArrowDownRight size={12} /> {Math.abs(pct)}%</span>;
}

export function ResumoErros({ todos, aoMudar }: { todos: boolean; aoMudar: () => void }) {
  const [dias, setDias] = useState(7);
  const [impacto, setImpacto] = useState<Impacto | "">("");
  const { dados, erro, carregando, recarregar } = useCarregar<Resumo>(`/eventos/resumo?dias=${dias}&todos_escritorios=${todos}`, [dias, todos]);
  const { ocupado, executar } = useAcao();
  const [confirmar, janela] = useConfirmar();

  const periodos = (
    <div className="seg" role="radiogroup" aria-label="Período do resumo">
      {[1, 7, 30].map((d) => (
        <button key={d} type="button" role="radio" aria-checked={dias === d} className={dias === d ? "on" : ""} onClick={() => setDias(d)}>
          {d === 1 ? "24 h" : `${d} dias`}
        </button>
      ))}
    </div>
  );
  // Falhou: os períodos e o "Tentar de novo" continuam à mão (a tela não se atualiza sozinha).
  if (!dados && erro) return (
    <section className="er-resumo">
      <div className="er-topo">
        <b>Resumo</b>
        {periodos}
        <button type="button" className="btn sm" disabled={carregando} onClick={() => void recarregar()}>Tentar de novo</button>
      </div>
      <Carregando erro={erro} />
    </section>
  );
  if (!dados) return <div className="er-resumo"><div className="carregando-brilho" style={{ height: 180, borderRadius: 16 }} /></div>;

  const soma = (i: Impacto, campo: "n" | "n_anterior" | "abertos") => dados.tipos.filter((t) => t.impacto === i).reduce((s, t) => s + t[campo], 0);
  const motor = soma("motor", "n");
  const taxa = dados.respostas ? (motor / dados.respostas) * 100 : null;
  const foraDeIncidente = soma("acao", "n") - dados.incidentes.reduce((s, x) => s + x.n, 0);
  const max = Math.max(1, ...dados.por_dia.map((d) => d.acao + d.equipe + d.motor));
  const lista = dados.tipos.filter((t) => !impacto || t.impacto === impacto);

  const resolverTipo = async (t: Tipo) => {
    const ok = await confirmar({
      titulo: `Marcar ${t.abertos} como resolvidos?`,
      texto: `Todos os abertos de "${NOME_TIPO[t.tipo] ?? t.tipo}"${todos ? " em todos os escritórios" : " deste escritório"}.`,
      confirmar: "Marcar como resolvidos",
    });
    if (!ok) return;
    await executar(async () => {
      await api("/eventos/resolver-tipo", { metodo: "POST", corpo: { tipo: t.tipo, todos_escritorios: todos } });
      await recarregar(); aoMudar();
    }, "Marcados como resolvidos.");
  };
  const resolverIncidente = async (inc: Resumo["incidentes"][number]) => {
    const ok = await confirmar({
      titulo: `Resolver o incidente das ${new Date(inc.hora).getHours()}h?`,
      texto: `Marca como resolvidos os ${inc.abertos} erros abertos dessa hora (${inc.tipos.join(", ")}).`, confirmar: "Resolver incidente",
    });
    if (!ok) return;
    const ate = new Date(new Date(inc.hora).getTime() + 3600_000).toISOString();
    await executar(async () => {
      for (const tipo of inc.tipos) {
        await api("/eventos/resolver-tipo", { metodo: "POST", corpo: { tipo, todos_escritorios: todos, desde: inc.hora, ate } });
      }
      await recarregar(); aoMudar();
    }, "Incidente resolvido.");
  };

  return (
    <section className="er-resumo">
      <div className="er-topo">
        <b>Resumo</b>
        {periodos}
        <span className="s">comparado com os {dias === 1 ? "24 h" : `${dias} dias`} anteriores</span>
      </div>

      <div className="er-kpis">
        <button type="button" className={`er-kpi bad${impacto === "acao" ? " on" : ""}`} onClick={() => setImpacto((x) => (x === "acao" ? "" : "acao"))}>
          <span className="er-kpi-ic"><AlertOctagon size={17} /></span>
          <span className="er-kpi-txt"><small>Erros de verdade</small><b>{soma("acao", "n")}</b>
            <em>{dados.incidentes.length ? `${dados.incidentes.length} incidente${dados.incidentes.length > 1 ? "s" : ""} + ${Math.max(0, foraDeIncidente)} soltos` : "nenhum incidente"}</em></span>
          <Tendencia agora={soma("acao", "n")} antes={soma("acao", "n_anterior")} />
        </button>
        <button type="button" className={`er-kpi warn${impacto === "equipe" ? " on" : ""}`} onClick={() => setImpacto((x) => (x === "equipe" ? "" : "equipe"))}>
          <span className="er-kpi-ic"><Users size={17} /></span>
          <span className="er-kpi-txt"><small>Avisos para a equipe</small><b>{soma("equipe", "n")}</b><em>{soma("equipe", "abertos")} abertos</em></span>
          <Tendencia agora={soma("equipe", "n")} antes={soma("equipe", "n_anterior")} />
        </button>
        <button type="button" className={`er-kpi ok${impacto === "motor" ? " on" : ""}`} onClick={() => setImpacto((x) => (x === "motor" ? "" : "motor"))}>
          <span className="er-kpi-ic"><ShieldCheck size={17} /></span>
          <span className="er-kpi-txt"><small>Motor corrigiu sozinho</small><b>{motor}</b>
            <em>{taxa !== null ? `${taxa.toFixed(1).replace(".", ",")} a cada 100 respostas` : "sem respostas no período"}</em></span>
          <Tendencia agora={motor} antes={soma("motor", "n_anterior")} />
        </button>
        <div className="er-kpi neutro">
          <span className="er-kpi-ic"><Zap size={17} /></span>
          <span className="er-kpi-txt"><small>Respostas da IA</small><b>{dados.respostas.toLocaleString("pt-BR")}</b><em>turnos no período</em></span>
        </div>
      </div>

      {dados.por_dia.length > 1 && (
        <div className="er-serie" role="img" aria-label="Eventos por dia">
          {dados.por_dia.map((d) => {
            const t = d.acao + d.equipe + d.motor;
            return (
              <div key={d.dia} className="er-dia" title={`${diaCurto(d.dia)}: ${d.acao} de ação, ${d.equipe} para a equipe, ${d.motor} do motor · ${d.respostas} respostas`}>
                <span className="er-pilha" style={{ height: `${(t / max) * 100}%` }}>
                  <span className="motor" style={{ flex: d.motor }} /><span className="equipe" style={{ flex: d.equipe }} /><span className="acao" style={{ flex: d.acao }} />
                </span>
                <small>{dados.por_dia.length > 10 ? diaCurto(d.dia).slice(0, 2) : diaCurto(d.dia)}</small>
              </div>
            );
          })}
        </div>
      )}

      {dados.incidentes.length > 0 && (
        <div className="er-incidentes">
          {dados.incidentes.map((inc) => (
            <div key={inc.hora} className="er-incidente">
              <AlertOctagon size={16} />
              <span><b>Incidente {dataCurta(inc.hora)}</b> · {inc.n} erros em {inc.escritorios} escritório{inc.escritorios > 1 ? "s" : ""}
                <small> ({inc.tipos.map((t) => NOME_TIPO[t] ?? t).join(", ")}) · queda do banco ou deploy: um problema só</small></span>
              {inc.abertos > 0
                ? <button type="button" className="btn sm" disabled={ocupado} onClick={() => void resolverIncidente(inc)}>Resolver ({inc.abertos})</button>
                : <span className="chip ok">resolvido</span>}
            </div>
          ))}
        </div>
      )}

      <div className="lst er-tabela"><table>
        <thead><tr><th>Tipo</th><th>Impacto</th><th className="num">Vezes</th><th>Tendência</th><th className="num">Leads</th><th>Última</th><th /></tr></thead>
        <tbody>
          {lista.map((t) => (
            <tr key={t.tipo}>
              <td><b>{NOME_TIPO[t.tipo] ?? t.tipo}</b><div className="s mono">{t.tipo}{todos && t.escritorios > 1 ? ` · ${t.escritorios} escritórios` : ""}</div></td>
              <td><span className={`chip ${CHIP[t.impacto]}`}>{ROTULO_IMPACTO[t.impacto]}</span></td>
              <td className="num"><b>{t.n}</b></td>
              <td><Tendencia agora={t.n} antes={t.n_anterior} /></td>
              <td className="num">{t.leads}</td>
              <td className="s num">{dataCurta(t.ultimo)}</td>
              <td>{t.abertos > 0
                ? <button type="button" className="btn sm" disabled={ocupado} onClick={() => void resolverTipo(t)}><CheckCheck size={13} /> Resolver {t.abertos}</button>
                : <span className="chip ok">tudo resolvido</span>}</td>
            </tr>
          ))}
          {!lista.length && <tr><td colSpan={7} className="s">Nada no período.</td></tr>}
        </tbody>
      </table></div>
      {janela}
    </section>
  );
}
