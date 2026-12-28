import { useCallback, useContext, useEffect, useState, type CSSProperties, type ReactNode } from "react";
import { entrarNaCentral, semLoginIntegrado } from "@/lib/central";
import { useNavigate } from "react-router-dom";
import { ArrowLeft, ExternalLink, Headset, RefreshCw } from "lucide-react";
import { enviar } from "../api";
import { Alerta, Carregando } from "../componentes/ui";
import { useSessao } from "../sessao";
import iconeLawChat from "../assets/lawchat-icone.svg";
import { NomeDoEscritorio, telaDoPainel } from "../componentes/nomeEscritorio";

/** Pede ao servidor o link de uso único do Login integrado da LawChat (o token da conta nunca vem ao navegador). */
export async function linkDaHelena(idLead?: string, pagina?: string, deNovo = false): Promise<string> {
  // deNovo: clique em "Tentar de novo" (o servidor pergunta à plataforma mesmo com uma recusa guardada).
  const r = await enviar<{ url: string }>("/atendimento/entrar", { ...(idLead ? { id_lead: idLead } : {}), ...(pagina ? { pagina } : {}), ...(deNovo ? { de_novo: true } : {}) });
  return r.url;
}

/**
 * Abre a LawChat já logada numa janela separada. A janela é aberta NO CLIQUE (antes da resposta do servidor),
 * senão o navegador a bloqueia como popup; depois recebe o endereço.
 */
export async function abrirHelenaEmJanela(idLead?: string): Promise<void> {
  const janela = window.open("about:blank", idLead ? `helena-${idLead}` : "helena-atendimento", "width=1280,height=860");
  try {
    const url = await linkDaHelena(idLead);
    if (janela) { janela.opener = null; janela.location.href = url; } else window.location.href = url;
  } catch (e) {
    janela?.close();
    throw e;
  }
}

/**
 * Atendimento: a tela da LawChat ocupando toda a área do painel, já logada como o usuário (Login integrado).
 * Só uma barrinha discreta no canto (recarregar / abrir em janela separada). Se a LawChat não deixar ser
 * mostrada aqui dentro, "Abrir em janela separada" sempre funciona.
 */
export function TelaAtendimento({ acoes }: { acoes?: ReactNode }) {
  const { escritorio } = useSessao();
  const nomeEscritorio = useContext(NomeDoEscritorio);
  const navegar = useNavigate();
  // Volta para onde a pessoa estava no painel; aberto direto pelo link, vai para o Início.
  // Vai direto para a última tela do painel (o histórico do navegador inclui os cliques dentro da Central).
  const voltar = () => navegar(telaDoPainel());
  const [url, setUrl] = useState<string | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [carregando, setCarregando] = useState(true);
  // A tela da LawChat ainda está entrando (login + primeira carga): mostra a tela de carregamento por cima.
  const [entrando, setEntrando] = useState(true);

  const carregar = useCallback(async (deNovo = false) => {
    setCarregando(true); setEntrando(true); setErro(null); setUrl(null);
    try { setUrl(await linkDaHelena(undefined, undefined, deNovo)); } catch (e) { setErro((e as Error).message); } finally { setCarregando(false); }
  }, []);

  useEffect(() => { void carregar(); }, [carregar, escritorio]);

  const abrirFora = () => { abrirHelenaEmJanela().catch((e) => setErro((e as Error).message)); };

  return (
    <div className="flex-1 min-h-0 flex flex-col bg-white h-full">
      <div className="flex items-center justify-between gap-3 px-3 h-14 shrink-0 border-b border-[#eef1f5] bg-[#fafbfc]">
        <div className="flex items-center gap-3 min-w-0">
          <button type="button" className="lc-btn-voltar" onClick={voltar}><ArrowLeft size={15} /> Voltar ao painel</button>
          <span className="inline-flex items-center gap-1.5 text-[13px] font-semibold text-[#101828] truncate">
            <Headset size={15} className="text-[#00bc33] shrink-0" /> Central de Atendimento
            {nomeEscritorio && <span className="font-normal text-[#667085] truncate">· {nomeEscritorio}</span>}
          </span>
        </div>
        <span className="flex items-center gap-1 shrink-0">
          {acoes && <span className="lc-acoes-central">{acoes}</span>}
          <button type="button" className="btn ghost sm" onClick={() => void carregar()} title="Recarregar o atendimento" disabled={carregando}><RefreshCw size={14} /></button>
          <button type="button" className="btn ghost sm" onClick={abrirFora} title="Use se a tela ficar em branco ou pedir login"><ExternalLink size={14} /> Janela separada</button>
        </span>
      </div>
      {url && (
        // Ficam de fora, cortados: o cabeçalho e a faixa de notificações da LawChat (topo) e o chat interno (direita).
        <div className="flex-1 min-h-0 overflow-hidden relative">
          {entrando && <TelaEntrando />}
          {/* A faixa verde "Ative as notificações na web" fica no topo da lista de conversas (400px): dentro do painel o
              navegador não deixa ativar notificação, então ela nunca sairia. Fica coberta. */}
          <div aria-hidden className="absolute left-0 top-0 z-[5] bg-white" style={{ width: 400, height: 34 }} />
          <iframe title="Atendimento na LawChat" src={url} className="border-0" style={estiloDaCentral}
            // O "load" chega antes de a tela de dentro terminar de montar: segura mais um pouco para não piscar branco.
            onLoad={() => window.setTimeout(() => setEntrando(false), 1800)}
            allow="clipboard-read; clipboard-write; microphone; camera" referrerPolicy="no-referrer" />
        </div>
      )}
      {carregando && <div className="flex-1 relative"><TelaEntrando /></div>}
      {erro && (
        <div className="flex-1 grid place-items-center p-6">
          <div style={{ maxWidth: 520 }}>
            <Alerta tipo="bad" titulo="Não deu para abrir o atendimento">{erro}</Alerta>
            <div style={{ display: "flex", gap: 8, marginTop: 12 }}>
              <button type="button" className="btn" onClick={() => void carregar(true)}><RefreshCw size={15} /> Tentar de novo</button>
              {semLoginIntegrado(erro)
                ? <button type="button" className="btn pri" onClick={entrarNaCentral}><ExternalLink size={15} /> Entrar na Central de Atendimento</button>
                : <button type="button" className="btn pri" onClick={abrirFora}><ExternalLink size={15} /> Abrir em janela separada</button>}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

/** Cortes da tela da LawChat dentro do painel, em todas as telas: o cabeçalho dela no topo (64px: Atendimentos/CRM/
 *  Apps/Relatórios/Ajustes; o menu do painel faz esse papel) e a barra de chat interno da equipe (64px) na direita. */
export const CORTE_DIREITA = 64;
const quadro = (topo: number) => ({ width: `calc(100% + ${CORTE_DIREITA}px)`, height: `calc(100% + ${topo}px)`, marginTop: -topo });
// Na Central o cabeçalho da LawChat é um pouco mais baixo: 64px cortava o topo da conversa aberta.
export const estiloDaCentral = quadro(58);
// 72 e não 64: a sombra do cabeçalho da LawChat escorria uns pixels abaixo dele (faixa degradê no topo do CRM).
export const estiloDoQuadro = quadro(72);
/** Telas de "Configurações" da conta (Conta, Horário, Canais, Consumo): a LawChat põe um menu próprio de ~384px na
 *  esquerda. Aqui ele sai (as abas do painel fazem esse papel). */
export const CORTE_ESQUERDA_CONFIG = 384;
export const estiloDoQuadroConfig = { ...quadro(72), width: `calc(100% + ${CORTE_DIREITA + CORTE_ESQUERDA_CONFIG}px)`, marginLeft: -CORTE_ESQUERDA_CONFIG };

/** A LawChat põe uma faixa "Utilize o Google Chrome" em cima das conversas em todo navegador que não é o Chrome (a mesma
 *  conta que ela faz). No iPhone, sempre: lá até o Chrome é Safari por dentro. */
function temFaixaDoNavegador(): boolean {
  const ua = navigator.userAgent.toLowerCase();
  return /edg|firefox/.test(ua) || !(ua.includes("chrome") && "chrome" in window);
}

/** Cortes no celular (27/12): abaixo de 960 px a LawChat já é outra tela. A lista ocupa tudo, a conversa abre no lugar
 *  dela com a própria seta de voltar, e a barra do chat interno e o menu de 384 px não existem (cortá-los esconderia a
 *  tela). Sobra o cabeçalho: 64 px, ou 58 quando o quadro tem até 900 px de altura (ela encolhe tudo para 90%). */
export function estiloNoCelular(codigo: string, caixa: { width: number; height: number }): CSSProperties {
  const encolhida = caixa.height + 58 <= 900;
  const faixa = codigo === "atendimento" && temFaixaDoNavegador() ? (encolhida ? 26 : 29) : 0;
  const topo = (encolhida ? 58 : 64) + faixa;
  const direita = caixa.width + CORTE_DIREITA >= 960 ? CORTE_DIREITA : 0;
  return { width: `calc(100% + ${direita}px)`, height: `calc(100% + ${topo}px)`, marginTop: -topo, marginLeft: 0 };
}

/** Tela de carregamento enquanto o login e a primeira carga acontecem (evita a tela branca). */
export function TelaEntrando({ titulo = "Abrindo a Central de Atendimento", texto = "Entrando na sua conta, só um instante…" }: { titulo?: string; texto?: string }) {
  return (
    <div className="absolute inset-0 z-10 grid place-items-center bg-white">
      <div className="flex flex-col items-center gap-4 text-center px-6">
        <img src={iconeLawChat} alt="" className="size-14" />
        <span className="lc-carregando-barra" aria-hidden><i /></span>
        <div>
          <div className="text-[15px] font-semibold text-[#101828]">{titulo}</div>
          <div className="text-[13px] text-[#667085] mt-1">{texto}</div>
        </div>
      </div>
    </div>
  );
}
