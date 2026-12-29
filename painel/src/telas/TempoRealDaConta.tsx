// Atendimento > Tempo real (dono, 19/12): o mapa ao vivo só da conta. O agente no centro e os leads com quem a IA está falando
// agora; o clique no lead abre um mini cartão, o espelho da IA (o que ela está fazendo e por quê, a etapa, o que falta e "Abrir chat", que leva à
// conversa na Central). Dados: GET /api/ao-vivo/tempo-real a cada 2 s e GET /api/ao-vivo/{id} para o cartão.
import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Bell, ChevronDown, Lock, MessageCircle, X } from "lucide-react";
import { api } from "../api";
import { AbrindoTempoReal, Campo, aquecerMapa, segundosAgora, textoDaFase, useTempoReal, type Ponto } from "../componentes/CampoTempoReal";
import { CartaoLead, EMOJI_GRUPO, useAvisos } from "../componentes/MonitorDaCentral";
import { LateralDoAtendimento } from "../componentes/Supervisao";
import { pedirConversaNaCentral } from "../componentes/camadaLawChat";
import { ETAPAS, haQuanto, type Fase, type Lead } from "./AoVivo";
import "./aoVivo.css";
import "./tempoReal.css";

type Detalhe = Omit<Lead, "fase"> & { fase: Fase | "assinado" | "desqualificado" };
const QUEM: Record<string, string> = { lead: "Lead", ia: "IA", humano: "Equipe" };
const CHAVE_AVISOS = "lc-tempo-real:avisos-fechados";

/** Espelho da IA (dono, 19/12): o que ela está fazendo, em palavras, para o comercial acompanhar e pensar junto. */
function fazendoAgora(p: Ponto): string {
  if (p.fase === "esperando") return "O lead escreveu. A IA espera um pouco para ler tudo junto antes de responder.";
  if (p.fase === "pensando") return "A IA está lendo o que o lead disse e montando a resposta.";
  if (p.fase === "enviando") return "A resposta está pronta e saindo, como quem digita.";
  if (p.fase === "equipe") return "A IA passou este lead para a equipe. Agora é com vocês.";
  return "A IA já respondeu e espera o lead.";
}

function MiniCartao({ ponto, agora, aoFechar, aoAbrirChat }: { ponto: Ponto; agora: number; aoFechar: () => void; aoAbrirChat: () => void }) {
  const [d, setD] = useState<Detalhe | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  // Lê de novo quando a fase muda: depois de cada resposta a etapa e o que falta podem ter andado.
  useEffect(() => {
    let vivo = true;
    api<Detalhe>(`/ao-vivo/${ponto.id}`).then((r) => { if (vivo) { setD(r); setErro(null); } }).catch((e) => { if (vivo) setErro((e as Error).message); });
    return () => { vivo = false; };
  }, [ponto.id, ponto.fase]);
  useEffect(() => {
    const tecla = (e: KeyboardEvent) => { if (e.key === "Escape") aoFechar(); };
    window.addEventListener("keydown", tecla);
    return () => window.removeEventListener("keydown", tecla);
  }, [aoFechar]);
  const agoraNele = (
    <>
      <p className={`tr-mini-fase f-${ponto.fase}`}><i />{textoDaFase(ponto, segundosAgora(ponto, agora))}</p>
      <p className="tr-mini-espelho">{fazendoAgora(ponto)}{d && d.fase in ETAPAS && ponto.fase !== "equipe" && <> <b>Nesta etapa:</b> {ETAPAS[d.fase as Fase].texto}</>}</p>
      {ponto.ultimo_texto && <p className="tr-mini-fala"><b>{QUEM[ponto.ultimo_autor ?? ""] ?? "Última"}:</b> {ponto.ultimo_texto}</p>}
    </>
  );
  const emAndamento = d && d.fase in ETAPAS;
  return (
    <div role="dialog" aria-label={`Lead ${ponto.nome}`}>
      <button type="button" className="tr-mini-x" onClick={aoFechar} aria-label="Fechar"><X size={14} /></button>
      {emAndamento ? (
        <CartaoLead l={d as Lead} ordem={0} botao="Abrir chat" aoAbrir={aoAbrirChat} rodape={d.produto ?? d.agente ?? ""}>{agoraNele}</CartaoLead>
      ) : (
        <article className="aov-cartao">
          <div className="aov-cartao-quem"><b>{ponto.nome}</b>{d && <span className="aov-tags"><span className="aov-tag t-concluido">{d.nome_fase}</span></span>}</div>
          {agoraNele}
          {!d && <p className="tr-mini-fala">{erro ?? "Buscando a etapa e o que falta…"}</p>}
          <footer><small /><button type="button" onClick={aoAbrirChat}><MessageCircle size={14} /> Abrir chat</button></footer>
        </article>
      )}
    </div>
  );
}

/** O que a IA acabou de fazer na conta (qualificou, gerou contrato, passou para a equipe...): o feed da Central. */
function Acontecendo({ agora, abrir }: { agora: number; abrir: (id: string, nome: string) => void }) {
  const { avisos } = useAvisos();
  const [fechado, setFechado] = useState(() => localStorage.getItem(CHAVE_AVISOS) === "1");
  const alternar = () => setFechado((v) => { localStorage.setItem(CHAVE_AVISOS, v ? "0" : "1"); return !v; });
  if (!avisos?.length) return null;
  return (
    <section className={`tr-por-cima tr-feed${fechado ? " fechado" : ""}`} aria-label="O que a IA está fazendo">
      <button type="button" className="tr-feed-topo" onClick={alternar} aria-expanded={!fechado}><Bell size={14} /><b>O que a IA está fazendo</b><ChevronDown size={15} /></button>
      {!fechado && avisos.slice(0, 5).map((a) => (
        <button key={a.id} type="button" className="tr-feed-i" onClick={() => abrir(a.id_lead, a.nome)} title={`${a.nome} ${a.acao}`}>
          <span aria-hidden>{EMOJI_GRUPO[a.grupo]}</span><span><b>{a.nome}</b> {a.acao}</span><small>{haQuanto(a.momento, agora)}</small>
        </button>
      ))}
    </section>
  );
}

const CAMINHO = "/ao-vivo/tempo-real";
/** A lateral do Atendimento chama por trás: quando a pessoa clica, o mapa já está pronto. */
export const aquecerTempoReal = (escritorio: string | null) => aquecerMapa(CAMINHO, escritorio);

export function TelaTempoRealDaConta() {
  const navegar = useNavigate();
  const [aberto, setAberto] = useState<Ponto | null>(null);
  const fechar = useCallback(() => setAberto(null), []);
  const { dados, erro, agora, grupos, pontos, atualizando } = useTempoReal(CAMINHO, { ocupado: Boolean(aberto), comParados: true });
  // O cartão acompanha o lead ao vivo; se ele sair do mapa, fica com a última leitura até fechar.
  const vivo = aberto ? pontos.find((p) => p.id === aberto.id) ?? aberto : null;
  const abrirChat = (id: string, nome: string) => {
    pedirConversaNaCentral(id, nome);
    navegar(`/atendimento?lead=${encodeURIComponent(id)}`);
  };
  return (
    <div className="lc-tela-lawchat-cheia aov-central">
      <LateralDoAtendimento atual="tempo" />
      <div className="tr tr-conta">
        <h1 className="tr-so-leitor">Tempo real</h1>
        {dados && atualizando && !erro && <span className="sup-abrindo-barra" aria-hidden />}
        {!dados ? <AbrindoTempoReal erro={erro} /> : dados.liberado === false ? (
          <div className="panel aov-bloqueio"><Lock size={20} /><div><b>Disponível a partir do plano Ouro</b><p className="sec">{dados.aviso}</p></div></div>
        ) : (
          <Campo grupos={grupos} agora={agora} fica={dados.fica_s} caiu={Boolean(erro)} daConta
            aoAbrir={(id) => setAberto(pontos.find((p) => p.id === id) ?? null)}
            cartao={vivo && { id: vivo.id, fechar, conteudo: <MiniCartao key={vivo.id} ponto={vivo} agora={agora} aoFechar={fechar} aoAbrirChat={() => abrirChat(vivo.id, vivo.nome)} /> }}>
            {!vivo && <Acontecendo agora={agora} abrir={abrirChat} />}
          </Campo>
        )}
      </div>
    </div>
  );
}
