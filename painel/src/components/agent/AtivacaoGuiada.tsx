// Ativação guiada do agente (6 passos) — a casca e as telas próprias do guia, copiadas do desenho aprovado
// (design-novo/jornada/guia-ativacao.html, modo ativação). Quem guarda o estado é o ProductConfigurator (variante "guia"):
// estas telas só mostram e avisam. Passo 3 (Conteúdo) é a tela real do configurador, sem mudança.
import { DemoAnimada } from "@/components/common/DemoAnimada";
import { useEffect, useMemo, useState, type CSSProperties, type ReactNode } from "react";
import { ArrowLeft, ArrowRight, Bell, Check, Clock, Copy, Download, ExternalLink, FileText, Loader2, MessageCircle, RefreshCw, Send, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { api, enviar, formatarTelefone, rotaEmNovaAba } from "@/api";
import { AudiosDoBeneficioEmbutido, type SairDoRoteiro } from "@/components/roteiro/AudiosDoBeneficio";
import type { EscolhaDoProduto, ResultadoUsarVoz } from "@/components/roteiro/tipos";
import { campoDoServidor, conectarAvisoAssinatura, useProdutoContrato, useZapsign, useZapsignAccount,
  type ZapsignConfig, type ZapsignModel } from "@/hooks/useZapsign";
import { parseGradient, getCategoryGradient } from "@/data/categories";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import zapsignLogo from "@/assets/zapsign-logo.png";
import "./ativacaoGuiada.css";
import { ContratosPorCaso } from "./ContratosPorCaso";
import { useNumerosExtras } from "./NumerosExtrasAgente";

// "Testar" saiu da barra (pedido do dono, 09/12): o teste pelo celular virou opcional, aberto pela tela de Ligar
// (passo interno 5). Internamente os passos seguem 1 a 4, 5 (teste) e 6 (Follow-up e Ligar); a barra mostra 6 passos (Follow-up = 5, 10/12).
export const PASSOS_GUIA = ["Identidade", "Áudios", "Conteúdo", "Contrato", "Follow-up", "Ligar"] as const;
/** Passo interno (1-4, 5 teste, 6 Ligar, 7 comemoração) -> número na barra (1-5, 6 = tudo feito). */
/** A casca já recebe a posição na barra (1 a 6; 7 = comemoração). */
export const passoNaBarra = (p: number) => p;

// ------------------------------------------------------------------------------------------------ cor do produto
/** Cores do desenho por produto (COR9). Usadas quando o produto não tem a cor própria (capa_gradiente). */
const COR_DO_DESENHO: [RegExp, [string, string]][] = [
  [/autis|tdah|tod/i, ["#2563eb", "#1e3a8a"]],
  [/suspens|reativ|cortad/i, ["#f59e0b", "#b45309"]],
  [/idos/i, ["#22c55e", "#15803d"]],
  [/matern/i, ["#ec4899", "#9d174d"]],
  [/aux[ií]lio|acidente/i, ["#475569", "#1e293b"]],
  [/bpc|loas/i, ["#f43f5e", "#be123c"]],
];

export function coresDoGuia(t: { slug?: string | null; name?: string | null; cover_gradient?: string | null; category?: string | null } | null | undefined): [string, string] {
  const propria = parseGradient(t?.cover_gradient);
  if (propria) return propria;
  const texto = `${t?.slug ?? ""} ${t?.name ?? ""}`;
  const doDesenho = COR_DO_DESENHO.find(([re]) => re.test(texto));
  return doDesenho ? doDesenho[1] : getCategoryGradient(t?.category);
}

const misturar = (h: string, w: string, t: number) => {
  const a = (h.replace("#", "").match(/\w\w/g) ?? []).map((x) => parseInt(x, 16));
  const b = (w.replace("#", "").match(/\w\w/g) ?? []).map((x) => parseInt(x, 16));
  return "#" + a.map((v, i) => Math.round(v + ((b[i] ?? v) - v) * t).toString(16).padStart(2, "0")).join("");
};

/** Variáveis do tema do produto (o tema9 do desenho) para o style da raiz .ag-guia. */
export function temaDoGuia([c1, c2]: [string, string]): CSSProperties {
  return {
    ["--brand" as any]: c1, ["--brand-600" as any]: c1, ["--brand-700" as any]: c2,
    ["--brand-800" as any]: misturar(c2, "#000000", 0.25), ["--mint" as any]: misturar(c1, "#ffffff", 0.9),
    ["--t9a" as any]: c1, ["--t9b" as any]: c2,
  };
}

/** Antes do nome do agente: "o agente" (Teste o agente Beatriz). Adivinhar "a"/"o" pelo nome errava (Beatriz virava "o"). */
export const artigo = (_nome: string, maiusculo = false) => (maiusculo ? "O agente" : "o agente");

const digitos = (s: string | null | undefined) => String(s ?? "").replace(/\D/g, "");
/** Número para mostrar: (31) 98583-0725 (sem o 55). */
export function numeroBonito(n: string | null | undefined): string {
  const d = digitos(n);
  const local = d.length >= 12 && d.startsWith("55") ? d.slice(2) : d;
  if (local.length === 11) return `(${local.slice(0, 2)}) ${local.slice(2, 7)}-${local.slice(7)}`;
  if (local.length === 10) return `(${local.slice(0, 2)}) ${local.slice(2, 6)}-${local.slice(6)}`;
  return formatarTelefone(n) || String(n ?? "");
}

// ------------------------------------------------------------------------------------------------ casca
export function CascaGuia({ cores, produto, passo, aoSair, rodape, largo, aoPasso, children, passos = PASSOS_GUIA, rotulo = "Produto", livre = false, topo }: {
  cores: [string, string]; produto: string; passo: number; aoSair: () => void; rodape?: ReactNode; largo?: boolean;
  /** Clique num passo já feito (barra do topo): volta para ele. Sem isto, os passos ficam só para ver. */
  aoPasso?: (passo: number) => void; children: ReactNode;
  /** Edição (10/12): outros nomes de passo, qualquer passo clicável e um extra no topo (Editar/Versões). */
  passos?: readonly string[]; rotulo?: string; livre?: boolean; topo?: ReactNode;
}) {
  const atual = passoNaBarra(Math.min(Math.max(passo, 1), passos.length + 1));   // além do último = comemoração (tudo feito)
  return (
    <div className="ag-guia ag-casca" style={temaDoGuia(cores)}>
      <div className="ag-topo">
        <div className="ag-topo-in">
          <button type="button" className="ag-sair" onClick={aoSair}><ArrowLeft size={14} />Sair</button>
          <div className="ag-prod"><small>{rotulo}</small><b title={produto}>{produto}</b></div>
          {/* Barra dos 6 passos (como o assistente antigo, na cor do produto): feitos com ✓, o atual em destaque. */}
          <nav className="ag-passos" aria-label="Passos da ativação">
            {passos.map((nome, i) => {
              const n = i + 1;
              const feito = n < atual;
              const agora = n === atual;
              const clicavel = (livre ? n !== atual : feito) && !!aoPasso;
              return (
                <button key={nome} type="button" className={`ag-passo ${feito ? "feito" : agora ? "agora" : ""} ${clicavel ? "clica" : ""}`}
                  aria-current={agora ? "step" : undefined} disabled={!clicavel} onClick={() => clicavel && aoPasso?.(n)}
                  title={clicavel ? `Ir para ${nome}` : undefined}>
                  <span className="ag-passo-n">{feito ? <Check size={11} strokeWidth={3} /> : n}</span>{nome}
                </button>
              );
            })}
          </nav>
          <span className="ag-passo-mob">{Math.min(atual, passos.length)}/{passos.length} · {passos[Math.min(atual, passos.length) - 1]}</span>
          {topo ?? <span className="ag-topo-dir" aria-hidden />}
        </div>
      </div>
      <main className={`ag-main ${largo ? "largo" : ""}`}>{children}</main>
      {rodape && <div className="ag-rodape"><div className="ag-rodape-in">{rodape}</div></div>}
    </div>
  );
}

export function CabecaGuia({ passo, titulo, sub, tempo, passos = PASSOS_GUIA }: { passo: number; titulo: ReactNode; sub?: ReactNode; tempo?: string; passos?: readonly string[] }) {
  return (
    <div className="ag-cabeca">
      {tempo && <span className="ag-tempo"><Clock size={14} />{tempo}</span>}
      <div>
        <span className="ag-olho">Passo {passo} de {passos.length} · {passos[passo - 1]}</span>
        <h1>{titulo}</h1>
        {sub && <p>{sub}</p>}
      </div>
    </div>
  );
}

export const BotaoVoltar = ({ texto = "Voltar", aoClicar, desligado }: { texto?: string; aoClicar: () => void; desligado?: boolean }) => (
  <button type="button" className="ag-btn borda peq" onClick={aoClicar} disabled={desligado}><ArrowLeft size={14} />{texto}</button>
);
export const BotaoSeguir = ({ texto = "Continuar", aoClicar, desligado, ocupado }: { texto?: string; aoClicar: () => void; desligado?: boolean; ocupado?: boolean }) => (
  <button type="button" className="ag-btn verde" onClick={aoClicar} disabled={desligado || ocupado}>
    {ocupado ? <Loader2 size={15} className="animate-spin" /> : null}{texto}{ocupado ? null : <ArrowRight size={16} />}
  </button>
);

// ------------------------------------------------------------------------------------------------ passo 1 · parte 1
const SUGESTOES = ["Sofia", "Laura", "Alice", "Beatriz", "Valentina", "Lorena", "Júlia", "Marina", "Clara"];
export interface NumeroWa { id: string; label: string; tag: string; status: "ativo" | "inativo"; canalId?: string }

export function GuiaIdentidade({ nome, aoNome, numeros, numero, aoNumero, buscando, aoBuscar, erro, idAgente }: {
  idAgente?: string | null;   // agente já criado: dá para ligar outros números nele (um agente, vários números)
  nome: string; aoNome: (v: string) => void;
  numeros: NumeroWa[]; numero: string; aoNumero: (id: string) => void;
  buscando: boolean; aoBuscar: () => void; erro: { title: string; detail?: string } | null;
}) {
  const escolhido = numeros.find((n) => n.id === numero) ?? null;
  // Agente já criado com número principal: os cartões viram escolha de VÁRIOS números (031). O principal fica fixo e
  // cada clique noutro cartão liga/desliga aquele número como extra (salva na hora).
  const multi = Boolean(idAgente && numero);
  const extrasAg = useNumerosExtras(multi ? idAgente : null);
  const ehExtra = (n: NumeroWa) => Boolean(n.canalId && extrasAg.extras.has(String(n.canalId)));
  const qtdEscolhidos = escolhido ? 1 + numeros.filter((n) => n.id !== numero && ehExtra(n)).length : 0;
  const livres = numeros.filter((n) => n.status === "ativo" || ehExtra(n));
  return (
    <div className="id6 ag-cena">
      <section className="ag-cartao"><div className="ag-corpo">
        <div className="id6-l"><span className="ag-n">1</span><b>Nome do agente <span className="ob">*</span></b><span className="id6-tag">Uso interno</span></div>
        <input className="id6-inp" value={nome} onChange={(e) => aoNome(e.target.value)} placeholder="Ex.: Sofia, ou Auxílio-Acidente – número 2" aria-required="true" />
        <p className="id6-ajuda">É só uma etiqueta <b>interna</b> para você e a sua equipe acharem este agente no painel. <b>O lead não vê</b> esse nome.</p>
        <div className="id6-sug"><small>✨ Sugestões:</small>
          {SUGESTOES.map((n) => <button key={n} type="button" className={n === nome ? "on" : ""} onClick={() => aoNome(n)}>{n}</button>)}
        </div>
      </div></section>

      <section className="ag-cartao"><div className="ag-corpo">
        <div className="id6-l"><span className="ag-n">2</span><b>Número onde a IA vai atender</b>
          {escolhido ? <span className="id6-tag ok"><Check size={12} />{qtdEscolhidos > 1 ? `${qtdEscolhidos} números escolhidos` : numeros.length > 1 ? "Escolhido" : "Conectado"}</span>
            : buscando && numeros.length === 0 ? <span className="id6-tag"><Loader2 size={12} className="animate-spin" />Buscando</span>
            : livres.length > 1 ? <span className="id6-tag aviso">Escolha um</span> : <span className="id6-tag aviso">Pode ser depois</span>}
        </div>
        <p className="id6-ajuda" style={{ marginTop: 6 }}>{multi && numeros.length > 1
          ? <>Marque <b>todos os números</b> em que esta IA vai atender. Cada lead continua no número em que escreveu (a resposta e o follow-up saem por ele).</>
          : <>A IA passa a <b>responder sozinha</b> as mensagens que chegarem neste número. Prefira um número novo ou só para a IA.</>}</p>
        {escolhido && numeros.length <= 1 ? (
          <div className="num6">
            <span className="num6-ic"><LogoWhatsApp size={22} /></span>
            <div className="num6-t"><small>WhatsApp do escritório</small><b>{numeroBonito(escolhido.label || escolhido.id)}</b></div>
            <span className="num6-ok"><i />Conectado</span>
          </div>
        ) : numeros.length > 1 ? null : buscando ? (
          <div className="num6-vazio"><span className="ag-ok"><span className="ag-giro mini" />Buscando os números do escritório…</span></div>
        ) : (
          <div className="num6-vazio">
            <b>{erro?.title ?? "Nenhum número escolhido"}</b><br />
            {/* 12/12 (dono): conectar o WhatsApp é do guia obrigatório da conta; a ativação só escolhe o número já conectado. */}
            O número aparece aqui depois de conectado no guia da conta (etapa WhatsApp). Dá para seguir sem número: o agente começa a atender quando o número entrar.
            <div>
              <button type="button" className="ag-btn borda peq" onClick={aoBuscar}><RefreshCw size={14} />Buscar de novo</button>
            </div>
          </div>
        )}
        {numeros.length > 1 && (
          <div className="num6-cards" role={multi ? "group" : "radiogroup"} aria-label={multi ? "Números onde a IA atende" : "Escolha o número"}>
            {numeros.map((n) => {
              const principal = n.id === numero, extra = !principal && ehExtra(n), on = principal || extra;
              const emUso = n.status === "inativo" && !extra;
              const clicar = () => {
                if (!multi) return aoNumero(n.id);
                if (principal || !n.canalId) return;
                void extrasAg.alternar(String(n.canalId));
              };
              const rotulo = emUso ? "Em uso por outro agente" : principal ? (multi ? "A IA vai atender aqui · número principal" : "A IA vai atender aqui")
                : extra ? "A IA também atende aqui" : "Disponível";
              return (
                <button key={n.id} type="button" role={multi ? "checkbox" : "radio"} aria-checked={on} className={`num6-card ${on ? "on" : ""}`}
                  disabled={emUso || (multi && !principal && extrasAg.ocupado)} onClick={clicar}
                  title={emUso ? "Este número já está com outro agente" : multi && extra ? "Clique para a IA parar de atender neste número" : undefined}>
                  <span className="num6-ic"><LogoWhatsApp size={20} /></span>
                  <span className="num6-t"><small>{rotulo}</small><b>{numeroBonito(n.label || n.id)}</b></span>
                  {on ? <span className="num6-ok"><Check size={13} />Escolhido</span> : !emUso && <span className="num6-esc">{multi ? "Adicionar" : "Escolher"}</span>}
                </button>
              );
            })}
          </div>
        )}
        {numeros.length > 0 && (
          <p className="id6-outro">Quer usar outro número? <button type="button" onClick={() => window.open(rotaEmNovaAba("/minha-conta/canais"), "_blank", "noopener")}>Conecte em Canais</button> e depois{" "}
            <button type="button" onClick={aoBuscar}>{buscando ? "buscando…" : "busque de novo"}</button>.{livres.length === 0 ? " Todos os números já estão com outro agente." : ""}</p>
        )}
      </div></section>
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ passo 1 · parte 2
export const COMPORTAMENTO_INDICADO = { espera: 50, tamanho: 0, pausa: 30, temperatura: 0.5 };

export function comportamentoNoIndicado(espera: number, tamanho: number, pausa: number, temperatura: number) {
  return espera === COMPORTAMENTO_INDICADO.espera && tamanho === COMPORTAMENTO_INDICADO.tamanho
    && pausa === COMPORTAMENTO_INDICADO.pausa && Math.abs(temperatura - COMPORTAMENTO_INDICADO.temperatura) < 0.05;
}

function Seg<T extends number>({ valor, opcoes, aoMudar }: { valor: T; opcoes: [T, string, boolean?][]; aoMudar: (v: T) => void }) {
  return (
    <div className="v6-seg">
      {opcoes.map(([v, t, ind]) => (
        <button key={String(v)} type="button" className={`${valor === v ? "on" : ""} ${ind ? "ind" : ""}`} onClick={() => aoMudar(v)}>
          {t}{ind ? <small>indicado</small> : null}
        </button>
      ))}
    </div>
  );
}

function CartaoV6({ ico, titulo, sub, ok, indicado, visual, controle }: {
  ico: string; titulo: string; sub: string; ok: boolean; indicado: string; visual: ReactNode; controle: ReactNode;
}) {
  return (
    <section className="v6">
      <div className="v6-cab"><span className="v6-ic">{ico}</span><div><b>{titulo}</b><small>{sub}</small></div>
        {ok ? <em className="v6-ok">✓ no indicado</em> : <em className="v6-mud">alterado · indicado {indicado}</em>}</div>
      <div className="v6-vis">{visual}</div>
      {controle}
    </section>
  );
}

const BALOES: Record<string, string[]> = {
  "160": ["Oi, Carlos! Entendi o seu caso.", "O acidente foi no trabalho?", "E ficou alguma sequela?"],
  "0": ["Oi, Carlos! Entendi o seu caso.", "O acidente foi no trabalho? E ficou alguma sequela?"],
  "600": ["Oi, Carlos! Entendi o seu caso. O acidente foi no trabalho? E ficou alguma sequela?"],
  "2000": ["Oi, Carlos! Entendi o seu caso. O acidente foi no trabalho? E ficou alguma sequela?"],
};

export function GuiaComportamento({ espera, aoEspera, tamanho, aoTamanho, pausa, aoPausa, temperatura, aoTemperatura }: {
  espera: number; aoEspera: (v: number) => void; tamanho: number; aoTamanho: (v: number) => void;
  pausa: number; aoPausa: (v: number) => void; temperatura: number; aoTemperatura: (v: number) => void;
}) {
  const padrao = comportamentoNoIndicado(espera, tamanho, pausa, temperatura);
  const voltarAoIndicado = () => {
    aoEspera(COMPORTAMENTO_INDICADO.espera); aoTamanho(COMPORTAMENTO_INDICADO.tamanho);
    aoPausa(COMPORTAMENTO_INDICADO.pausa); aoTemperatura(COMPORTAMENTO_INDICADO.temperatura);
  };
  // Linha do tempo da pausa: 150 = "não volta".
  const pm = pausa < 0 ? 150 : Math.min(pausa, 150);
  const hora = (m: number) => (m >= 150 ? "não volta" : `${14 + Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}`);
  const nomePausa: Record<number, string> = { 15: "15 min", 30: "30 min", 60: "1 hora", 120: "2 horas" };
  const T = Math.round(temperatura * 10) / 10;
  const niveis: Record<string, [number, number, string]> = {
    "0.1": [98, 10, "Bem direta e presa às regras. Pode soar repetitiva."],
    "0.3": [92, 25, "Direta e segue as regras, variando pouco."],
    "0.5": [85, 45, "Segue as regras e acerta a qualificação, soando natural."],
    "0.7": [60, 72, "Mais criativa. Já pode sair das instruções: confira no teste."],
    "0.9": [35, 95, "Muito criativa. Grande chance de sair das instruções e errar a qualificação."],
  };
  const [reg, cri, txt] = niveis[T.toFixed(1)] ?? [T <= 0.5 ? 90 : 50, T <= 0.5 ? 30 : 80, T > 0.6 ? "Mais criativa: confira no teste se segue as instruções." : "Segue bem as instruções."];
  const baloes = BALOES[String(tamanho)] ?? BALOES["0"];
  return (
    <div className="ag-cena">
      <div className="v6-topo">
        {padrao
          ? <span className="v6-tudo"><Check size={14} />Tudo no indicado. É só continuar.</span>
          : <><span className="v6-tudo mud">Você mudou alguma coisa.</span><button type="button" className="ag-btn borda peq" onClick={voltarAoIndicado}>↺ Voltar ao indicado</button></>}
      </div>
      <div className="v6-grade">
        <CartaoV6 ico="⏱️" titulo="Espera antes de responder" sub="Junta as mensagens e responde de uma vez. O 1º “oi” de um lead novo sai em 10 s." ok={espera === COMPORTAMENTO_INDICADO.espera} indicado={`${COMPORTAMENTO_INDICADO.espera}s`}
          visual={<div className="v6-esp">
            <div className="v6-col"><i className="l">Oi</i><i className="l">sofri um acidente</i><i className="l">fiquei com sequela</i></div>
            <div className="v6-rel" style={{ ["--p" as any]: Math.min(espera / 60, 1) }}><b>{espera}s</b></div>
            <div className="v6-col v6-resp"><i className="dig6"><b /><b /><b /></i><i className="ia">Oi! Sinto muito pelo acidente…</i></div>
          </div>}
          controle={<Seg valor={espera} aoMudar={aoEspera} opcoes={[[10, "10s"], [20, "20s"], [30, "30s"], [45, "45s"], [50, "50s", true], [60, "60s"]]} />} />
        <CartaoV6 ico="💬" titulo="Tamanho das mensagens" sub="Em quantos balões a resposta chega" ok={tamanho === 0} indicado="Médias"
          visual={<div className="v6-bal" key={tamanho}>{baloes.map((t, i) => <i key={i}>{t}</i>)}</div>}
          controle={<Seg valor={tamanho} aoMudar={aoTamanho} opcoes={[[160, "Curtas"], [0, "Médias", true], [600, "Longas"], [2000, "Um balão"]]} />} />
        <CartaoV6 ico="🙋" titulo="Quando a equipe entra" sub="A IA espera para não atravessar a equipe" ok={pausa === 30} indicado="30 min"
          visual={<div className="v6-lin">
            <div className="v6-up" style={{ left: `${(pm / 150) * 100}%` }}><b>{hora(pm)}</b>{pm >= 150 ? "" : "IA volta"}</div>
            <div className="v6-tl">
              <span className="v6-pt eq" style={{ left: 0 }} />
              <span className="v6-faixa" style={{ width: `${(pm / 150) * 100}%` }} />
              <span className="v6-pt ia" style={{ left: `${(pm / 150) * 100}%` }} />
            </div>
            <div className="v6-tl-l"><span><b>14:00</b>a equipe responde</span>
              <span className="v6-pausa">{pm >= 150 ? "A IA não volta: a equipe segue" : `IA pausada por ${nomePausa[pausa] ?? `${pausa} min`}`}</span></div>
          </div>}
          controle={<Seg valor={pausa} aoMudar={aoPausa} opcoes={[[15, "15 min"], [30, "30 min", true], [60, "1 h"], [120, "2 h"], [-1, "Não volta"]]} />} />
        <CartaoV6 ico="🎯" titulo="Regras ou criatividade" sub="Quanto a IA segue as instruções do agente" ok={Math.abs(T - 0.5) < 0.05} indicado="0.5"
          visual={<div className="v6-med" key={T}>
            <div className="v6-m"><span>Segue as regras e acerta a qualificação</span><div className="v6-barra"><i style={{ width: `${reg}%` }} /></div></div>
            <div className="v6-m cri"><span>Criatividade e chance de sair das instruções</span><div className="v6-barra"><i style={{ width: `${cri}%` }} /></div></div>
            <p className={`v6-tx ${T >= 0.7 ? "alerta" : ""}`}>{txt}</p>
          </div>}
          controle={<Seg valor={T} aoMudar={aoTemperatura} opcoes={[[0.1, "0.1"], [0.3, "0.3"], [0.5, "0.5", true], [0.7, "0.7"], [0.9, "0.9"]]} />} />
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ passo 2
export function GuiaAudios({ comAudio, carregando, idProduto, nomeProduto, aoAplicar, aoEscolha, aoVoltarDentro, sair }: {
  /** false = este produto/plano não manda áudio: o agente responde por texto. */
  comAudio: boolean; carregando: boolean; idProduto: string; nomeProduto: string;
  aoAplicar: (escolhida: EscolhaDoProduto, resultado?: ResultadoUsarVoz) => void;
  aoEscolha?: (e: { escolhendo: boolean; seguir: () => void; marcada: "pronta" | "gravar" } | null) => void;
  aoVoltarDentro?: (voltar: (() => void) | null) => void;
  sair?: SairDoRoteiro;
}) {
  if (carregando) return <div className="ag-carregando"><span className="ag-giro" />Preparando os áudios do agente…</div>;
  if (!comAudio) {
    return (
      <div className="au7 ag-cena">
        <section className="prata7"><span className="p7-ico">💬</span><div><span className="ic-olho">Só texto</span><b>O agente vai responder por texto</b>
          <p>O agente faz as mesmas perguntas, tira as mesmas dúvidas e manda o contrato, tudo por mensagem escrita. Nada para gravar nem escolher aqui.</p></div></section>
      </div>
    );
  }
  return (
    <div className="au7 ag-cena">
      <AudiosDoBeneficioEmbutido idProduto={idProduto} nome={nomeProduto} aoAplicar={aoAplicar} aoEscolha={aoEscolha} aoVoltarDentro={aoVoltarDentro} sair={sair} />
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ passo 4
const CHAVES_OBRIG: [string, string][] = [["NOME", "Nome completo"], ["CPF", "CPF"], ["Endereço", "Rua"], ["Número", "Número"], ["Bairro", "Bairro"],
  ["Cidade", "Cidade"], ["Estado", "Estado (UF)"], ["CEP", "CEP"]];
const CHAVES_OPC: [string, string][] = [["Estado Civil", "Estado civil"], ["Profissão", "Profissão"], ["RG", "RG"], ["Complemento", "Complemento"],
  ["Telefone", "Telefone"], ["Email", "E-mail"], ["DATA", "Data do contrato"]];

const copiar = (texto: string) => {
  void navigator.clipboard?.writeText(texto).then(
    () => toast.success(`${texto} copiado`, { id: "guia-copiar" }),
    () => toast.error("Não deu para copiar. Selecione e copie à mão.", { id: "guia-copiar" }),
  );
};

/** Logo do WhatsApp (o glifo oficial, cheio), no lugar do balão genérico. */
function LogoWhatsApp({ size = 22 }: { size?: number }) {
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} fill="currentColor" aria-hidden>
      <path d="M17.47 14.38c-.3-.15-1.76-.87-2.03-.97-.27-.1-.47-.15-.67.15-.2.3-.77.97-.94 1.16-.17.2-.35.22-.64.08-.3-.15-1.26-.46-2.39-1.48-.88-.79-1.48-1.76-1.65-2.06-.17-.3-.02-.46.13-.6.13-.14.3-.35.45-.52.15-.17.2-.3.3-.5.1-.2.05-.37-.03-.52-.07-.15-.67-1.61-.92-2.2-.24-.58-.49-.5-.67-.51h-.57c-.2 0-.52.07-.79.37-.27.3-1.04 1.02-1.04 2.48 0 1.46 1.07 2.88 1.21 3.07.15.2 2.1 3.2 5.08 4.49.71.31 1.26.49 1.7.63.71.23 1.36.2 1.87.12.57-.09 1.76-.72 2-1.41.25-.7.25-1.29.17-1.41-.07-.13-.27-.2-.57-.35zM12.05 21.8h-.01a9.8 9.8 0 0 1-5-1.37l-.36-.21-3.72.98 1-3.63-.24-.37a9.82 9.82 0 0 1-1.5-5.22c0-5.43 4.42-9.85 9.86-9.85 2.63 0 5.1 1.03 6.96 2.89a9.78 9.78 0 0 1 2.88 6.97c0 5.43-4.42 9.85-9.85 9.85zm8.38-18.23A11.77 11.77 0 0 0 12.05.1C5.5.1.17 5.43.17 11.97c0 2.1.55 4.14 1.59 5.94L.07 24l6.25-1.64a11.86 11.86 0 0 0 5.72 1.46h.01c6.55 0 11.88-5.33 11.88-11.88 0-3.17-1.24-6.16-3.48-8.4z" />
    </svg>
  );
}

function Gif({ arquivo, alt, legenda }: { arquivo: string; alt: string; legenda?: ReactNode }) {
  return (
    <>
      <DemoAnimada nome={arquivo.replace(/\.gif$/, "")} alt={alt} />
      {legenda && <p className="gif8-leg">{legenda}</p>}
    </>
  );
}

function ContratoParte1({ nomeProduto, menor }: { nomeProduto: string; menor: boolean }) {
  const suf = menor ? "-menor" : "";
  return (
    <div className="ct8 ag-cena">
      <div className="ct8-duas">
        <div className="ct8-col">
          <section className="ag-cartao">
            <header className="ag-cab"><div><h3>Prepare o contrato no Word</h3><p>Abra o contrato do seu escritório, troque cada dado do cliente pela chave certa e salve em .docx.</p></div></header>
            <div className="ag-corpo"><Gif arquivo="etapa-08-1-preparar-no-word.gif" alt="Trocando os dados do cliente pelas chaves no Word"
              legenda={<>1. Abra o seu contrato · 2. Ache um dado do cliente · 3. Troque pela chave · 4. Salve em <b>.docx</b>.</>} /></div>
          </section>
        </div>
        <div className="ct8-col">
          <section className="ag-cartao">
            <header className="ag-cab"><div><h3>Chaves para o seu contrato</h3><p>Clique para copiar e cole no lugar de cada dado do cliente</p></div></header>
            <div className="ag-corpo">
              <div className="alerta8"><span className="al-ic">!</span><div><b>Copie e cole exatamente igual</b>
                <span>Com as chaves duplas e do jeito que está escrito: maiúscula e acento contam. Assim a gente liga cada chave ao dado certo sozinho.</span></div></div>
              <small className="cp-sub">Obrigatórias</small>
              <div className="chaves8">{CHAVES_OBRIG.map(([k, l]) => <button key={k} type="button" className="ch8" onClick={() => copiar(`{{${k}}}`)}><code>{`{{${k}}}`}</code><span>{l}</span></button>)}</div>
              <small className="cp-sub">Se o seu contrato pedir</small>
              <div className="chaves8">{CHAVES_OPC.map(([k, l]) => <button key={k} type="button" className="ch8 op8" onClick={() => copiar(`{{${k}}}`)}><code>{`{{${k}}}`}</code><span>{l}</span></button>)}</div>
              <p className="gif8-leg"><Copy size={12} style={{ display: "inline", verticalAlign: -1 }} /> Um clique copia a chave.</p>
            </div>
          </section>
        </div>
      </div>
      <section className="ex8">
        <span className="ex8-ic"><FileText size={26} /></span>
        <div className="ex8-txt"><b>Veja um contrato de exemplo com as chaves{menor ? " (com menor de idade)" : ""}</b>
          <span>É só um exemplo, para ver onde cada chave entra. O agente {nomeProduto} manda sempre o contrato do <b>seu escritório</b>, nunca este.</span></div>
        <a className="ex8-bt" href={`/guia/modelo-contrato-lawchat${suf}.docx`} download><Download size={15} />Baixar exemplo (.docx)</a>
      </section>
    </div>
  );
}

function ContratoParte2() {
  const passos: [string, string, string, ReactNode][] = [
    ["p8-1", "Suba o modelo", "etapa-08-2-subir-modelo-zapsign.gif", <>Na ZapSign, clique em <b>Criar modelo</b>, escolha <b>Modelo Docx</b>, suba o arquivo que você preparou e confira as chaves que ela encontrou.</>],
    ["p8-2", "Configure quem assina", "etapa-08-3-configurar-signatarios.gif", <>Entre no modelo, em <b>Configurar modelo › Editar modelo</b>. O 1º signatário é o lead (a IA preenche). Clique em <b>+ Signatário(a)</b> e coloque o advogado, que assina todos os contratos.</>],
    ["p8-3", "Procuração e declaração", "etapa-08-4-documentos-complementares.gif", <>Ainda em <b>Configurar modelo</b>, abra <b>Documentos complementares</b> e suba a procuração e a declaração deste agente. O lead assina tudo no mesmo link.</>],
    ["p8-4", "Posicione e salve", "etapa-08-5-posicionar-assinaturas.gif", <>Em <b>Editar modelo</b>, clique em <b>Posicionar campos</b>, clique no lugar de cada assinatura, escolha quem assina e clique em <b>Salvar alterações</b>.</>],
  ];
  return (
    <div className="ct8 ag-cena">
      <nav className="rot8">
        {passos.map(([id, t], x) => (
          <span key={id} style={{ display: "contents" }}>
            {x > 0 && <i />}
            <a onClick={() => document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" })}><span className="ag-n">{x + 1}</span>{t}</a>
          </span>
        ))}
      </nav>
      {passos.map(([id, t, gif, texto], x) => (
        <section key={id} id={id} className="ag-cartao subir8">
          <header className="ag-cab"><div><h3><span className="ag-n">{x + 1}</span>{t}</h3><p>{texto}</p></div>
            {x === 0 && <a className="ag-btn verde peq" href="https://app.zapsign.com.br" target="_blank" rel="noreferrer"><ExternalLink size={13} />Abrir a ZapSign</a>}
          </header>
          <div className="ag-corpo"><Gif arquivo={gif} alt={t} /></div>
          {x === 2 && <div className="dica8">⚠️ Use nos complementares só chaves que também estão no contrato principal. Os exemplos para baixar (parte 1) já seguem essa regra.</div>}
        </section>
      ))}
    </div>
  );
}

interface LinhaConferida { variavel: string; campo: string | null; rotulo: string | null }

function ContratoParte3({ idAtivado, nomeProduto, integracao, aoSalvarIntegracao, aoSalvo, aoConcluir, aoToken }: {
  idAtivado: string | null; nomeProduto: string; integracao: ZapsignConfig | undefined;
  aoSalvarIntegracao: (z: ZapsignConfig) => Promise<void>; aoSalvo: (nomeModelo: string) => void; aoConcluir?: (nomeModelo: string) => void;
  /** Avisa quem abriu se a conta tem token conectado (o cartão da ZapSign muda o status na hora). */
  aoToken?: (ok: boolean) => void;
}) {
  const conta = useZapsignAccount();
  const { syncing, sincronizarModelos } = useZapsign();
  const contrato = useProdutoContrato(idAtivado ?? undefined);
  const [token, setToken] = useState("");
  const [modelos, setModelos] = useState<ZapsignModel[] | null>(integracao?.templates ?? null);
  const [erroToken, setErroToken] = useState<string | null>(null);
  const [modeloSel, setModeloSel] = useState<string | null>(null);
  const [linhas, setLinhas] = useState<LinhaConferida[] | null>(null);
  const [conferindo, setConferindo] = useState(false);
  const [salvando, setSalvando] = useState(false);
  const [salvo, setSalvo] = useState<string | null>(null);

  // Modelo já salvo para este produto: aparece como feito.
  useEffect(() => {
    if (contrato.row?.modelo_token) {
      setSalvo(contrato.row.modelo_nome ?? contrato.row.modelo_token);
      setModeloSel((s) => s ?? contrato.row!.modelo_token ?? null);
      aoSalvo(contrato.row.modelo_nome ?? contrato.row.modelo_token);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [contrato.row?.modelo_token]);

  // Token já salvo na conta: busca os modelos sozinho, uma vez.
  const [buscouSozinho, setBuscouSozinho] = useState(false);
  useEffect(() => {
    if (buscouSozinho || conta.loading || !conta.temToken) return;
    setBuscouSozinho(true);
    void buscarModelos("");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [conta.loading, conta.temToken]);

  const buscarModelos = async (tk: string) => {
    setErroToken(null);
    const { models, error } = await sincronizarModelos(tk);
    if (error) {
      // "Erro 502" cru não diz nada: a ZapSign recusou ou não respondeu.
      setErroToken(/^erro \d+$/i.test(error.trim()) ? "A ZapSign não respondeu agora. Confira se o token ainda vale (ZapSign › Integrações › API ZapSign) e tente de novo." : error);
      return;
    }
    if (tk) { setToken(""); await conta.reload(); }
    setModelos(models ?? []);
  };

  const conferir = async (id: string) => {
    setModeloSel(id);
    setLinhas(null);
    setConferindo(true);
    try {
      const r = await api<{ variaveis?: string[]; campos?: Record<string, string>; mapeamento_padrao?: { variavel: string; campo: string }[] }>(
        `/integracoes/zapsign/modelos?id_modelo=${encodeURIComponent(id)}`);
      const campos = r?.campos ?? {};
      const padrao = r?.mapeamento_padrao ?? [];
      setLinhas((r?.variaveis ?? []).map((v) => {
        const campo = campoDoServidor(v, padrao);
        return { variavel: v, campo, rotulo: campo ? (campos[campo] ?? campo) : null };
      }));
    } catch (e: any) {
      toast.error(e?.message ?? "Não deu para conferir o modelo.", { id: "guia-conferir" });
      setLinhas([]);
    } finally {
      setConferindo(false);
    }
  };

  const modelo = (modelos ?? []).find((m) => m.id === modeloSel) ?? null;
  const ligadas = (linhas ?? []).filter((l) => l.campo).length;
  const soltas = (linhas ?? []).filter((l) => !l.campo);

  const salvar = async () => {
    if (!modelo || !linhas) return;
    if (!idAtivado) { toast.error("O rascunho do produto ainda não foi criado. Volte ao Conteúdo e tente de novo."); return; }
    setSalvando(true);
    try {
      const variaveis = linhas.map((l) => ({ variable: `{{${l.variavel}}}`, label: l.variavel, type: "input", required: true }));
      const mapeamento = Object.fromEntries(linhas.map((l) => [`{{${l.variavel}}}`, l.campo ? { origem: "sistema", campo: l.campo } : { origem: "ia" }]));
      const { error } = await contrato.salvar({ modelo_token: modelo.id, modelo_nome: modelo.name, variaveis, mapeamento });
      if (error) { toast.error(error); return; }
      // Aviso de assinatura (webhook da conta): sem ele o lead não anda sozinho depois de assinar. Não trava o resto.
      const aviso = await conectarAvisoAssinatura();
      if (aviso.error) toast.warning(`Contrato salvo, mas o aviso de assinatura não foi conectado: ${aviso.error}`);
      await aoSalvarIntegracao({ enabled: true, template_id: modelo.id, templates: modelos ?? [], synced_at: new Date().toISOString(), pos_assinatura: { etapa: "concluido" } });
      setSalvo(modelo.name);
      aoSalvo(modelo.name);
      toast.success("Contrato salvo", { description: `O agente ${nomeProduto} vai mandar o "${modelo.name}".` });
      aoConcluir?.(modelo.name);
    } finally {
      setSalvando(false);
    }
  };

  /** BPC: a tela dos três campos já gravou os modelos; falta o aviso de assinatura e o resumo que o produto guarda. */
  const salvouPorCaso = async (nome: string, idPrincipal: string) => {
    const aviso = await conectarAvisoAssinatura();
    if (aviso.error) toast.warning(`Contrato salvo, mas o aviso de assinatura não foi conectado: ${aviso.error}`);
    await aoSalvarIntegracao({ enabled: true, template_id: idPrincipal, templates: modelos ?? [], synced_at: new Date().toISOString(), pos_assinatura: { etapa: "concluido" } });
    setSalvo(nome);
    aoSalvo(nome);
    aoConcluir?.(nome);
  };

  const temConta = conta.temToken || (modelos?.length ?? 0) > 0;
  // Conta que já tem token (ex.: ativando o segundo produto): não precisa do passo a passo nem do vídeo.
  const [trocando, setTrocando] = useState(false);
  const jaConectado = conta.temToken && !trocando;
  const passo1Feito = temConta && !!modelos;
  useEffect(() => { if (!conta.loading) aoToken?.(temConta); }, [temConta, conta.loading]); // eslint-disable-line react-hooks/exhaustive-deps

  // Remover o token encontrado: a conta fica sem ZapSign até colar outro.
  const [removendo, setRemovendo] = useState(false);
  const removerToken = async () => {
    if (!window.confirm("Remover o token da ZapSign? Os contratos param de sair até você colar um token de novo.")) return;
    setRemovendo(true);
    try {
      await enviar("/integracoes/zapsign/token", {}, "DELETE");
      setModelos(null); setModeloSel(null); setLinhas(null); setToken(""); setErroToken(null); setBuscouSozinho(true);
      await conta.reload();
      aoToken?.(false);
      toast.success("Token removido", { description: "Cole um token novo para conectar a ZapSign de novo." });
    } catch (e) {
      toast.error("Não deu para remover o token", { description: (e as Error).message });
    } finally {
      setRemovendo(false);
    }
  };
  return (
    <div className="ct8 ag-cena">
      <section className="ag-cartao zap8">
        <header className="ag-cab"><div>{jaConectado
          ? <><h3>A sua ZapSign já está conectada</h3><p>Escolha o modelo de contrato deste agente. Criou um modelo novo? Clique em Sincronizar modelos.</p></>
          : <><h3>Pegue o token e conecte aqui</h3><p>O token é a chave que deixa a LawChat usar o seu modelo. Veja onde ele fica e cole abaixo.</p></>}</div></header>
        <div className="ag-corpo">
          <div className={`tok8 ${jaConectado ? "so-fluxo" : ""}`}>
            {!jaConectado && <div><Gif arquivo="etapa-08-6-pegar-token-zapsign.gif" alt="Onde pegar o token na ZapSign"
              legenda={<>Na ZapSign: <b>Configurações › Integrações</b>, aba <b>API ZapSign</b>, ligue a API e clique em <b>Copiar</b>.</>} /></div>}
            <div className="fluxo8">
              <div className={`f8 ${passo1Feito ? "feito" : "agora"}`}><span className="ag-n">{passo1Feito ? "✓" : "1"}</span><div className="f8-c">
                {jaConectado ? <>
                  <b>Token da ZapSign já conectado</b><small>A sua conta já tem o token{conta.finalSegredo ? ` (final ${conta.finalSegredo})` : ""}: não precisa colar de novo.</small>
                  <div className="tok-ja">
                    <button type="button" className="ag-btn verde" disabled={syncing} onClick={() => void buscarModelos("")}>
                      {syncing ? <Loader2 size={15} className="animate-spin" /> : <RefreshCw size={15} />}Sincronizar modelos</button>
                    <button type="button" className="ag-btn" onClick={() => setTrocando(true)}>Trocar token</button>
                  </div>
                </> : <>
                <b>Cole o token da ZapSign</b><small>O que você copiou em Integrações › API ZapSign.</small>
                <div className="tokrow">
                  <input value={token} onChange={(e) => setToken(e.target.value)}
                    placeholder={conta.temToken ? `Token salvo (final ${conta.finalSegredo ?? "…"}). Cole outro para trocar` : "Cole aqui o token da sua conta"} />
                  <button type="button" className="ag-btn verde" disabled={syncing || (!token.trim() && !conta.temToken)}
                    onClick={() => void buscarModelos(token.trim())}>
                    {syncing ? <Loader2 size={15} className="animate-spin" /> : null}{token.trim() ? "Conectar" : "Buscar modelos"}
                  </button>
                </div>
                </>}
                {syncing && <span className="ag-ok"><span className="ag-giro mini" />Buscando os modelos da sua ZapSign…</span>}
                {erroToken && <div className="ag-erro">{erroToken}</div>}
                {!syncing && modelos && <div className="salvo8 tok-salvo"><Check size={15} /><span><b>Token salvo e conectado!</b> {modelos.length === 1 ? "Achamos 1 modelo" : `Achamos ${modelos.length} modelos`} na sua ZapSign. Agora escolha o modelo aqui embaixo.</span></div>}
                {!syncing && temConta && (
                  <button type="button" className="tok-remover" disabled={removendo} onClick={() => void removerToken()}>
                    {removendo ? <Loader2 size={13} className="animate-spin" /> : <Trash2 size={13} />}Remover token{conta.finalSegredo ? ` (final ${conta.finalSegredo})` : ""}
                  </button>
                )}
              </div></div>
            <ContratosPorCaso provedor="zapsign" idAtivado={conta.temToken ? idAtivado : null} aoSalvo={salvouPorCaso}>
            <div className={`f8 ${modeloSel && linhas ? "feito" : passo1Feito ? "agora" : "espera"}`}><span className="ag-n">{modeloSel && linhas ? "✓" : "2"}</span><div className="f8-c">
              <b>Escolha o modelo que você criou</b><small>Escolha o contrato deste agente ({nomeProduto}).</small>
              {modelos && modelos.length > 0 ? (
                <div className="mods8">{modelos.map((m) => (
                  <button key={m.id} type="button" className={`mod8 ${modeloSel === m.id ? "on" : ""}`} disabled={conferindo || salvando} onClick={() => void conferir(m.id)}>
                    <span className="radio" /><FileText size={16} /><div><b>{m.name}</b><small>{m.variables.length ? `${m.variables.length} chaves` : "Modelo da ZapSign"}</small></div>
                    {salvo && contrato.row?.modelo_token === m.id && <em className="teste" style={{ background: "var(--mint)", color: "var(--brand-800)" }}>Em uso</em>}
                  </button>
                ))}</div>
              ) : modelos ? <div className="vazio8">Nenhum modelo na sua ZapSign ainda. Faça a parte 2 e clique em Buscar modelos.</div>
                : <div className="vazio8">Aparece depois de conectar o token</div>}
              {conferindo && <span className="ag-ok"><span className="ag-giro mini" />Conferindo as chaves do modelo…</span>}
            </div></div>
            <div className={`f8 ${salvo && modeloSel === contrato.row?.modelo_token ? "feito" : linhas ? "agora" : "espera"}`}><span className="ag-n">{salvo && modeloSel === contrato.row?.modelo_token ? "✓" : "3"}</span><div className="f8-c">
              <b>Confira e salve</b><small>A gente confere chave por chave antes de salvar.</small>
              {linhas && (linhas.length === 0
                ? <div className="sinc-certo aviso">Não achamos chaves {"{{ }}"} neste modelo. Confira se ele é do tipo Docx e se as chaves estão escritas como na parte 1.</div>
                : <>
                  <div className={`sinc-certo ${soltas.length ? "aviso" : ""}`}><Check size={16} />
                    <b>{soltas.length
                      ? `${ligadas} de ${linhas.length} chaves ligadas aos dados do lead. ${soltas.length === 1 ? "1 chave a IA pergunta" : `${soltas.length} chaves a IA pergunta`} na conversa.`
                      : `Tudo certo! ${linhas.length} chaves encontradas e ligadas aos dados do lead.`}</b></div>
                  <div className="conf8g">{linhas.map((l) => (
                    <span key={l.variavel} className={l.campo ? "" : "falta"}><code>{`{{${l.variavel}}}`}</code><i>→</i>{l.rotulo ?? "a IA pergunta ao lead"}{l.campo ? <Check size={12} /> : <span style={{ marginLeft: "auto", border: 0 }}>?</span>}</span>
                  ))}</div>
                  {salvo && modeloSel === contrato.row?.modelo_token
                    ? <div className="salvo8"><Check size={15} /><b>Salvo!</b> O agente {nomeProduto} vai mandar o "{salvo}". Agora clique em <b>Continuar</b>.</div>
                    : <button type="button" className="ag-btn verde" style={{ marginTop: 12 }} disabled={salvando || !modelo} onClick={() => void salvar()}>
                        {salvando ? <Loader2 size={15} className="animate-spin" /> : <Check size={15} />}Salvar o contrato deste agente</button>}
                </>)}
              {!linhas && salvo && <div className="salvo8"><Check size={15} /><b>Salvo!</b> O agente {nomeProduto} manda o "{salvo}". Escolha outro modelo só se quiser trocar.</div>}
            </div></div>
            </ContratosPorCaso>
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}

export function GuiaContrato({ parte, idAtivado, nomeProduto, menor, integracao, aoSalvarIntegracao, aoSalvo, aoConcluir, aoToken }: {
  parte: 1 | 2 | 3; idAtivado: string | null; nomeProduto: string; menor: boolean; integracao: ZapsignConfig | undefined;
  aoSalvarIntegracao: (z: ZapsignConfig) => Promise<void>; aoSalvo: (nomeModelo: string) => void;
  /** Chamado só quando a pessoa SALVA o contrato agora (não quando o modelo já salvo é lido ao abrir). */
  aoConcluir?: (nomeModelo: string) => void;
  aoToken?: (ok: boolean) => void;
}) {
  if (parte === 1) return <ContratoParte1 nomeProduto={nomeProduto} menor={menor} />;
  if (parte === 2) return <ContratoParte2 />;
  return <ContratoParte3 idAtivado={idAtivado} nomeProduto={nomeProduto} integracao={integracao} aoSalvarIntegracao={aoSalvarIntegracao} aoSalvo={aoSalvo} aoConcluir={aoConcluir} aoToken={aoToken} />;
}

/** Cabeçalho de cada parte do contrato (o mesmo que o passo 4 do guia mostrava antes do popup). */
export const PARTES_CONTRATO: { nome: string; titulo: ReactNode; sub: string }[] = [
  { nome: "Preparar no Word", titulo: <>Prepare o <em>contrato no Word</em></>,
    sub: "Parte 1 de 3 · Use o contrato do seu escritório: troque os dados do cliente pelas chaves e salve em Word." },
  { nome: "Subir na ZapSign", titulo: <>Suba o contrato <em>na ZapSign</em></>,
    sub: "Parte 2 de 3 · Crie um modelo do tipo Docx e suba o arquivo que você preparou. A ZapSign mostra as chaves que achou." },
  { nome: "Token e conferir", titulo: <>Conecte a ZapSign e <em>confira o contrato</em></>,
    sub: "Parte 3 de 3 · Pegue o token, cole aqui e a gente confere o seu modelo chave por chave." },
];

/** Popup do passo 4 do guia: o passo a passo da ZapSign em 3 partes (Word, subir o modelo, token e conferência).
 *  Abre pelo "Conectar" do cartão da ZapSign na tela de Integrações; ao salvar o contrato na parte 3, fecha sozinho. */
export function GuiaContratoPopup({ aberto, aoFechar, cores, parte, aoParte, idAtivado, nomeProduto, menor, integracao, aoSalvarIntegracao, aoSalvo, aoConcluir, aoToken }: {
  aberto: boolean; aoFechar: () => void; cores: [string, string]; parte: 1 | 2 | 3; aoParte: (p: 1 | 2 | 3) => void;
  idAtivado: string | null; nomeProduto: string; menor: boolean; integracao: ZapsignConfig | undefined;
  aoSalvarIntegracao: (z: ZapsignConfig) => Promise<void>; aoSalvo: (nomeModelo: string) => void; aoConcluir: (nomeModelo: string) => void;
  aoToken?: (ok: boolean) => void;
}) {
  const info = PARTES_CONTRATO[parte - 1];
  return (
    <Dialog open={aberto} onOpenChange={(o) => { if (!o) aoFechar(); }}>
      <DialogContent className="flex max-h-[92vh] w-[calc(100vw-24px)] max-w-[1100px] flex-col gap-0 overflow-hidden p-0">
        <DialogTitle className="sr-only">Conectar a ZapSign</DialogTitle>
        <DialogDescription className="sr-only">Passo a passo do contrato em 3 partes: preparar no Word, subir na ZapSign, token e conferir.</DialogDescription>
        <div className="ag-guia ag-popup" style={temaDoGuia(cores)}>
          <nav className="ag-popup-nav" aria-label="Partes do contrato">
            <span className="ag-popup-marca"><img src={zapsignLogo} alt="" />ZapSign</span>
            {PARTES_CONTRATO.map((p, i) => {
              const n = (i + 1) as 1 | 2 | 3;
              return (
                <button key={p.nome} type="button" className={`ag-passo clica ${n === parte ? "agora" : n < parte ? "feito" : ""}`}
                  aria-current={n === parte ? "step" : undefined} onClick={() => aoParte(n)}>
                  <span className="ag-passo-n">{n < parte ? <Check size={11} strokeWidth={3} /> : n}</span>Parte {n} de 3 · {p.nome}
                </button>
              );
            })}
          </nav>
          <div className="ag-popup-corpo" key={parte}>
            <CabecaGuia passo={4} tempo="2 min" sub={info.sub}
              titulo={<span className="ag-popup-tit"><img src={zapsignLogo} alt="ZapSign" />{info.titulo}</span>} />
            <GuiaContrato parte={parte} idAtivado={idAtivado} nomeProduto={nomeProduto} menor={menor} integracao={integracao}
              aoSalvarIntegracao={aoSalvarIntegracao} aoSalvo={aoSalvo} aoConcluir={aoConcluir} aoToken={aoToken} />
          </div>
          <div className="ag-popup-rodape">
            {parte > 1
              ? <BotaoVoltar texto="Anterior" aoClicar={() => aoParte((parte - 1) as 1 | 2)} />
              : <button type="button" className="ag-btn borda peq" onClick={aoFechar}>Fechar</button>}
            <span className="dica">{parte === 1 ? "A seguir: subir o contrato na ZapSign." : parte === 2 ? "A seguir: pegar o token e conferir o contrato."
              : "Cole o token, escolha o modelo e salve. A janela fecha sozinha."}</span>
            <span className="sp" />
            {parte < 3
              ? <BotaoSeguir texto="Próximo" aoClicar={() => aoParte((parte + 1) as 2 | 3)} />
              : <button type="button" className="ag-btn borda peq" onClick={aoFechar}>Fechar</button>}
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}

// ------------------------------------------------------------------------------------------------ passo 5
export function GuiaTestar({ idAgente, nomeAgente, produto, numeroAgente, aoAjustar, observados, aoObservar }: {
  idAgente: string | null; nomeAgente: string; produto: string; numeroAgente: string;
  aoAjustar: (passo: 1 | 2 | 3 | 4) => void; observados: boolean[]; aoObservar: (i: number) => void;
}) {
  const [celular, setCelular] = useState("");
  const [salvos, setSalvos] = useState<string[]>([]);
  const [salvando, setSalvando] = useState(false);
  // Números de teste que o agente já tem (voltou a este passo): mostra.
  useEffect(() => {
    if (!idAgente) return;
    let vivo = true;
    api<{ numeros_teste?: string[] }>(`/agentes/${idAgente}`).then((a) => { if (vivo && a?.numeros_teste?.length) setSalvos(a.numeros_teste); }).catch(() => { /* sem leitura: segue vazio */ });
    return () => { vivo = false; };
  }, [idAgente]);

  const salvarNumero = async () => {
    const d = digitos(celular);
    if (d.length < 10) { toast.error("Confira o número", { description: "Coloque o DDD e o número do celular, como (31) 99876-5432." }); return; }
    if (!idAgente) { toast.error("O agente ainda não foi criado. Volte ao Contrato e clique em Continuar."); return; }
    setSalvando(true);
    try {
      const completo = d.length <= 11 ? `55${d}` : d;
      const r = await enviar<{ numeros_teste?: string[] }>(`/agentes/${idAgente}`, { numeros_teste: [completo] }, "PATCH");
      setSalvos(r?.numeros_teste?.length ? r.numeros_teste : [completo]);
      setCelular("");
      toast.success("Número de teste salvo", { description: `O agente responde só o ${numeroBonito(completo)}.` });
    } catch (e: any) {
      toast.error("Não deu para salvar o número", { description: e?.message });
    } finally {
      setSalvando(false);
    }
  };

  const numAg = digitos(numeroAgente);
  const link = numAg ? `https://wa.me/${numAg}?text=${encodeURIComponent("oi")}` : null;
  const k = observados.filter(Boolean).length;
  const obs = ["Se apresenta com o nome certo do escritório", `As perguntas fazem sentido para o ${produto}`, "Os áudios chegam e soam bem",
    "Responde uma dúvida sua do jeito certo", "O cartão aparece no CRM, na coluna SDR"];
  return (
    <div className="ag-cena">
      <section className="modo10">
        <span className="m10-ic">🧪</span>
        <div className="m10-txt"><b>Modo teste ligado</b><span>Responde só o seu número</span></div>
        <div className="m10-num"><small>Seu número de teste</small><b>{salvos.length ? salvos.map(numeroBonito).join(", ") : "Ainda não colocado"}</b></div>
        <div className="m10-num"><small>Leads que chegarem agora</small><b>Ainda não recebem resposta</b></div>
      </section>
      <div className="grade10">
        <section className="ag-cartao">
          <header className="ag-cab"><div><h3>Converse com o agente</h3><p>Use um caso inventado, como se fosse um cliente</p></div><span className="teste">Modo teste</span></header>
          <div className="ag-corpo">
            <ol className="pas10">
              <li><span className="ag-n">1</span><div><b>Coloque o seu celular de teste</b>
                <small>O agente só responde este número enquanto estiver em teste. Use o seu celular, não o do escritório.</small>
                <div className="tel10">
                  <input value={celular} onChange={(e) => setCelular(e.target.value)} placeholder="(31) 99876-5432" inputMode="tel"
                    onKeyDown={(e) => { if (e.key === "Enter") void salvarNumero(); }} />
                  <button type="button" className="ag-btn verde peq" disabled={salvando || !celular.trim()} onClick={() => void salvarNumero()}>
                    {salvando ? <Loader2 size={14} className="animate-spin" /> : <Check size={14} />}{salvos.length ? "Trocar" : "Salvar"}</button>
                </div>
                {salvos.length > 0 && <span className="ag-ok" style={{ marginTop: 6 }}><Check size={13} />O agente responde o {salvos.map(numeroBonito).join(", ")}.</span>}
              </div></li>
              <li><span className="ag-n">2</span><div><b>Do seu celular, mande um "oi" para o número do agente</b>
                {numAg ? (
                  <div className="wa10">
                    <span className="wa10-ic"><LogoWhatsApp size={28} /></span>
                    <div><small>Número do agente</small><b className="wa10-n">{numeroBonito(numAg)}</b>
                      <a className="ag-btn verde peq" href={link!} target="_blank" rel="noreferrer"><LogoWhatsApp size={13} />Abrir no WhatsApp</a></div>
                  </div>
                ) : <small>O agente ainda está sem número. Escolha o número no passo 1 (Identidade) para testar pelo WhatsApp.</small>}
              </div></li>
              <li><span className="ag-n">3</span><div><b>Responda como um cliente de verdade</b>
                <small>Conte um caso inventado. Teste também uma dúvida ("quanto custa?") e uma objeção ("vou pensar").</small></div></li>
              <li><span className="ag-n">4</span><div><b>Tente ir até o contrato</b>
                <small>Passe dados de teste. O link da ZapSign chega no seu WhatsApp e você confere se o contrato saiu preenchido certo.</small></div></li>
            </ol>
          </div>
        </section>
        <div className="ct8-col">
          <section className="ag-cartao">
            <header className="ag-cab"><div><h3>O que observar</h3><p>Clique para marcar enquanto conversa com {nomeAgente || "o agente"}</p></div><span className="tag">{k} de 5</span></header>
            <div className="ag-corpo"><ul className="observar">
              {obs.map((t, i) => (
                <li key={i} className={observados[i] ? "on" : ""} onClick={() => aoObservar(i)}><span className="caixa">{observados[i] ? <Check size={12} /> : null}</span>{t}</li>
              ))}
            </ul></div>
          </section>
          <section className="ag-cartao aj10"><div className="ag-corpo">
            <b>Algo estranho? Ajuste antes de ligar</b><small>Você volta, muda e o teste continua de onde parou.</small>
            <div className="aj10-b">
              {([[1, "Identidade"], [2, "Áudios"], [3, "Conteúdo"], [4, "Contrato"]] as const).map(([p, t]) => (
                <button key={p} type="button" onClick={() => aoAjustar(p)}><i>{p}</i>{t}</button>
              ))}
            </div>
          </div></section>
        </div>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ passo 6
export interface LinhaResumo { titulo: string; valor: string; pendente?: boolean; passo: 1 | 2 | 3 | 4 | 5 | 6 }

export function GuiaLigar({ nomeAgente, produto, escritorio, icone, resumo, aoAjustar, ligando, pendencias, aoLigar, aoDeixarEmTeste }: {
  nomeAgente: string; produto: string; escritorio: string; icone: ReactNode; resumo: LinhaResumo[];
  aoAjustar: (passo: 1 | 2 | 3 | 4 | 5 | 6) => void; ligando: boolean; pendencias: string[] | null; aoLigar: () => void; aoDeixarEmTeste: () => void;
}) {
  const art = artigo(nomeAgente);
  return (
    <div className="grade11 ag-cena">
      <section className="ag-cartao">
        <header className="ag-cab"><div><h3>Resumo do agente</h3><p>Clique em mudar para voltar ao passo. Dá para mudar tudo depois em Agentes.</p></div></header>
        <div className="ag-corpo">
          <div className="ag11"><span className="ag11-ic" style={{ background: "linear-gradient(160deg, var(--t9a), var(--t9b))" }}>{icone}</span>
            <div><b>{nomeAgente}</b><small>{produto}{escritorio ? ` · ${escritorio}` : ""}</small></div><span className="teste">Modo teste</span></div>
          <div className="resumo">
            {resumo.map((r) => (
              <div key={r.titulo}>{r.titulo}<span className={`v ${r.pendente ? "pend" : ""}`}>{r.valor}</span><button type="button" onClick={() => aoAjustar(r.passo)}>mudar</button></div>
            ))}
          </div>
        </div>
      </section>
      <div className="ct8-col">
        <section className="ag-cartao">
          <header className="ag-cab"><div><h3>O que muda ao ligar</h3><p>Você pode pausar a qualquer hora</p></div></header>
          <div className="ag-corpo">
            <div className="ad11">
              <div className="ad11-c"><small>Hoje · modo teste</small><b>Só o seu número</b><span>Os leads chegam e ninguém responde por ele.</span></div>
              <span className="ad11-s"><ArrowRight size={16} /></span>
              <div className="ad11-c on"><small>Depois de ligar</small><b>Todo lead novo</b><span>Resposta na hora, 24 horas por dia, até o contrato assinado.</span></div>
            </div>
            <ul className="li11">
              <li><Check size={13} />A sua equipe entra na conversa quando quiser: a IA pausa naquele lead.</li>
              <li><Check size={13} />Os follow-ups começam a sair sozinhos para quem parar de responder.</li>
              <li><Check size={13} />Para pausar o agente inteiro: Agentes › {nomeAgente} › Pausar.</li>
            </ul>
          </div>
        </section>
        <section className={`ag-cartao lig11 ${ligando ? "ligando" : ""}`}><div className="ag-corpo">
          <button type="button" className="lig11-bt" disabled={ligando} onClick={aoLigar}>
            <span className="lig11-sw"><i /></span>
            <div><b>{ligando ? "Ligando…" : `Ligar ${art} ${nomeAgente}`}</b><small>{ligando ? "Saindo do modo teste" : "Começa a atender os leads agora"}</small></div>
          </button>
          {pendencias && pendencias.length > 0 && (
            <div className="ag-erro" style={{ width: "100%" }}><b>Antes de ligar, falta resolver:</b>
              <ul>{pendencias.map((p, i) => <li key={i}>{p}</li>)}</ul></div>
          )}
          <button type="button" className="ag-link" onClick={aoDeixarEmTeste}>Deixar em modo teste por enquanto</button>
        </div></section>
      </div>
    </div>
  );
}

export function GuiaComemoracao({ nomeAgente, produto, escritorio, numero, aoInicio, aoConversas, aoAbrir, rotaFollowup }: {
  nomeAgente: string; produto: string; escritorio: string; numero: string; aoInicio: () => void; aoConversas: () => void;
  /** Abre uma tela do painel (os atalhos de "Mais coisas que você pode fazer"). */
  aoAbrir: (rota: string) => void;
  /** Edição do agente já no passo Follow-up (ex.: /meus-produtos/{id}?passo=5). */
  rotaFollowup: string;
}) {
  // Depois de ligar: o que mais dá para fazer no agente. O follow-up já vem ligado com a cadência padrão (pedido do dono,
  // 09/12: sai da ativação para ela ficar rápida e é ajustado na edição do agente, depois do contrato).
  const extras = [
    { I: Send, cor: "#DB2777", olho: "Já ligado", t: "Follow-up", d: "Quando o lead para de responder, a IA manda um lembrete na cadência padrão. Mude os tempos e o horário no agente.", rota: rotaFollowup, b: "Ajustar o follow-up" },
    { I: Bell, cor: "#2563EB", olho: "Recomendado", t: "Avisos no WhatsApp", d: "Receba no seu WhatsApp quando chegar lead novo, quando um contrato for assinado e mais.", rota: "/avisos", b: "Ligar os avisos" },
    { I: FileText, cor: "#B26B00", olho: "Já vem ligado", t: "Resumo de contrato", d: "Quando o contrato é assinado, a IA escreve o resumo do caso na nota e no card. Ajuste dentro do produto, no passo Contrato.", rota: "/meus-produtos", b: "Ver o produto" },
  ];
  const C = useMemo(() => 2 * Math.PI * 54, []);
  return (
    <div className="ag-cena">
      <section className="hero11">
        <div>
          <span className="data">Ligado agora{escritorio ? ` · ${escritorio}` : ""}</span>
          <h1>{artigo(nomeAgente, true)} {nomeAgente} <span className="hl">está atendendo</span> os seus leads! 🎉</h1>
          <p>Todo lead novo de {produto}{numero ? ` que chegar no ${numeroBonito(numero)}` : ""} é respondido na hora, 24 horas por dia. Cada um aparece no CRM, ganha a etiqueta da etapa e anda sozinho até o contrato assinado.</p>
          <div className="botoes">
            <button type="button" className="ag-btn branco" onClick={aoInicio}>Ir para o Painel inicial <ArrowRight size={16} /></button>
            <button type="button" className="ag-btn vidro" onClick={aoConversas}>Ver as conversas</button>
          </div>
        </div>
        <div className="anel"><svg viewBox="0 0 120 120"><circle className="fundo" cx="60" cy="60" r="54" /><circle className="frente" cx="60" cy="60" r="54" style={{ strokeDasharray: C, strokeDashoffset: 0 }} /></svg>
          <b>6/6<small>passos</small></b></div>
      </section>
      <div className="prox">
        <section className="ag-cartao"><em>Agora</em><b>Acompanhe no Atendimento</b><span>Veja as conversas acontecendo. Entre quando quiser: a IA pausa naquele lead e a sua equipe assume.</span></section>
        <section className="ag-cartao"><em>Hoje</em><b>Olhe o CRM</b><span>Os cartões andam sozinhos de coluna, e as etiquetas mostram em que etapa cada lead está.</span></section>
        <section className="ag-cartao"><em>Quando quiser</em><b>Ative outro agente</b><span>Os outros produtos ficam na Biblioteca, com a mesma ativação guiada.</span></section>
      </div>
      <h3 className="extras-tit">Mais coisas que você pode fazer no seu agente</h3>
      <div className="extras">
        {extras.map(({ I, cor, olho, t, d, rota, b }) => (
          <button key={t} type="button" className="ag-cartao extra" style={{ "--extra-cor": cor } as CSSProperties} onClick={() => aoAbrir(rota)}>
            <span className="extra-ic" aria-hidden><I size={18} /></span>
            <em>{olho}</em><b>{t}</b><span>{d}</span>
            <i className="extra-ir">{b} <ArrowRight size={14} /></i>
          </button>
        ))}
      </div>
    </div>
  );
}
