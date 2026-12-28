// Guia do primeiro login, em tela cheia (/guia). Cópia do desenho aprovado pelo dono:
// design-novo/jornada/guia-ativacao.html (TELAS 1 a 5). Cinco etapas em duas fases:
//   Conhecer: 01 Boas-vindas · 02 Como os seus agentes atendem
//   Preparar a conta: 03 WhatsApp (2 partes) · 04 CRM, etiquetas e equipe (3 partes) · 05 Dados do escritório
// O progresso fica no servidor (GET/PUT /api/guia, app/gestao/rotas_guia.py): salva a cada troca de etapa ou parte e,
// ao abrir, retoma de onde parou. Ao salvar os dados do escritório (05), o guia fica concluído e volta ao Painel inicial.
import { DemoAnimada } from "@/components/common/DemoAnimada";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import {
  ArrowLeft, ArrowRight, Bot, Check, Clock, Copy, Eye, Hand, Home, LifeBuoy, Lock, MessageCircle, Play, RefreshCw, RotateCcw, Tag, Workflow,
} from "lucide-react";
import { api, enviar, formatarTelefone, rotaEmNovaAba } from "@/api";
import { useCarregar } from "@/componentes/ui";
import { useSessao } from "@/sessao";
import { VideoDoPasso } from "@/components/dashboard/VideoDoPasso";
import { ModalCrmPasso, chaveDoTitulo } from "@/components/dashboard/CrmPasso";
import { Campos, ESTILO_DADOS, mensagemSalvo, useDados } from "@/components/dashboard/DadosEscritorio";
import { guiaSessao, type SituacaoGuia } from "@/lib/guiaSessao";
import iconeLawChat from "@/assets/lawchat-icone.svg";
import escritaLawChat from "@/assets/lawchat-escrita.svg";
import "./guia.css";

const NOMES: Record<number, string> = { 1: "Boas-vindas", 2: "Como funciona", 3: "WhatsApp", 4: "CRM, etiquetas e equipe", 5: "Dados do escritório" };
const FASES: [string, number[]][] = [["Conhecer", [1, 2]], ["Preparar a conta", [3, 4, 5]]];
const PARTES: Record<number, number> = { 1: 1, 2: 1, 3: 2, 4: 3, 5: 1 };

/** Textos prontos para copiar no CRM (o painel e as 7 colunas, na ordem). */
const TITULO_CRM = "🤖 CRM COMERCIAL IA";
const COLUNAS_CRM = ["📞SDR", "🛒 Comercial", "Análise Manual", "📄 Contrato em Elaboração", "✍️ Aguardando Assinatura", "✅ Contrato Assinado", "❌ Desqualificado"];

/** As 7 etiquetas da IA (as mesmas do servidor, sincronizar_conta.ETIQUETAS_PADRAO), com a cor e o momento. */
const ETIQUETAS: [string, string, string][] = [
  ["📞 SDR", "#3B82F6", "Primeiras perguntas"], ["🛒 Comercial", "#8B5CF6", "Explicação e honorários"],
  ["📄 Contrato em Elaboração", "#CA8A04", "Dados e documentos"], ["✍️ Etapa de Assinatura", "#EAB308", "Contrato enviado"],
  ["✅ Contrato Assinado", "#16A34A", "Caso fechado"], ["❌ Desqualificado", "#F87171", "Sem direito"],
  ["🤖 IA Desativada", "#4B5563", "Você assumiu a conversa"], ["🙋 Análise Humana", "#F97316", "A IA passou o caso para a equipe"],
];
/** Exemplo "ao vivo" da etiqueta trocando conforme o lead avança. */
const EXEMPLO: [string, string, string][] = [
  ["📞 SDR", "#3B82F6", "A IA está fazendo as primeiras perguntas"], ["🛒 Comercial", "#8B5CF6", "A IA explica e apresenta os honorários"],
  ["📄 Contrato em Elaboração", "#CA8A04", "A IA pede os dados e documentos"], ["✍️ Etapa de Assinatura", "#EAB308", "O contrato foi enviado para assinar"],
  ["🤖 IA Desativada", "#4B5563", "Você entrou na conversa: a IA pausou"], ["✅ Contrato Assinado", "#16A34A", "Contrato assinado! O caso é da sua equipe"],
];
const FUNIL: [string, string, string, string, string][] = [
  ["📞", "SDR", "#3B82F6", "#EFF5FF", "Recebe o lead, se apresenta e faz as perguntas para ver se ele tem direito."],
  ["🛒", "Comercial", "#8B5CF6", "#F4F0FF", "Explica como funciona, tira dúvidas com os áudios e apresenta os honorários."],
  ["📄", "Contrato", "#D97706", "#FFF6E8", "Pede os dados e os documentos e prepara o contrato."],
  ["✍️", "Assinatura", "#CA8A04", "#FFFBE6", "Manda o contrato para assinar no celular e acompanha até assinar."],
  ["✅", "Assinado", "#16A34A", "#ECF8F0", "Contrato assinado. A sua equipe assume o caso."],
];

interface CanalSinc { id: string; numero_normalizado: string; tipo: string | null; ativo: boolean; nome_exibicao?: string | null }
interface RespEtiquetas { total: number; criadas: string[]; ja_existiam: string[]; etiquetas: string[] }
interface RespEquipe { id: string | null; nome: string; criada: boolean }
type Travado = { titulo: string; texto: string; alvo?: string } | null;

const msg = (e: unknown) => (e instanceof Error ? e.message : "Não deu certo agora. Tente de novo.");

function Cabeca({ n, titulo, sub, min }: { n: number; titulo: ReactNode; sub: ReactNode; min: string }) {
  return (
    <div className="g-cabeca">
      <div>
        <span className="g-olho">Etapa {String(n).padStart(2, "0")} de 05 · {NOMES[n]}</span>
        <h1>{titulo}</h1>
        <p>{sub}</p>
      </div>
      <span className="g-tempo"><Clock size={14} />{min}</span>
    </div>
  );
}

function SubTrilha({ parte }: { parte: number }) {
  const nomes = ["CRM", "Etiquetas", "Equipe"];
  return (
    <div className="g-sub-trilha">
      {nomes.map((n, x) => (
        <span key={n} style={{ display: "contents" }}>
          {x > 0 && <b />}
          <span className={x + 1 < parte ? "f" : x + 1 === parte ? "a" : ""}><i>{x + 1 < parte ? "✓" : x + 1}</i>{n}</span>
        </span>
      ))}
    </div>
  );
}

export default function Guia() {
  const navegar = useNavigate();
  const { eu, lawchat } = useSessao();
  const videos = useCarregar<{ videos: Record<string, string> }>("/inicio/tutoriais-video", []);
  const [guia, setGuia] = useState<SituacaoGuia | null>(null);
  const [erroGuia, setErroGuia] = useState<string | null>(null);
  const [etapa, setEtapa] = useState(1);
  const [parte, setParte] = useState(1);
  const [viu, setViu] = useState<Record<string, boolean>>({});
  const [conexao, setConexao] = useState(false);
  const [crmAberto, setCrmAberto] = useState(false);
  const [sinc, setSinc] = useState<{ fase: 0 | 1 | 2 | 3; canais: CanalSinc[]; erro?: string }>({ fase: 0, canais: [] });
  const [pular, setPular] = useState(false);
  const [modalCrm, setModalCrm] = useState(false);
  const [etiq, setEtiq] = useState<{ fase: 0 | 1 | 2; r?: RespEtiquetas; erro?: string }>({ fase: 0 });
  const [equipe, setEquipe] = useState<{ fase: 0 | 1 | 2; r?: RespEquipe; erro?: string }>({ fase: 0 });
  const [copiado, setCopiado] = useState<string | null>(null);
  const [aviso, setAviso] = useState<{ titulo: string; texto: string } | null>(null);
  const [exemplo, setExemplo] = useState(0);
  const [concluindo, setConcluindo] = useState(false);
  const dados = useDados();
  const timerAviso = useRef<number>();

  const primeiroNome = eu?.nome?.split(" ")[0] || "você";
  const nomeEsc = eu?.nome_escritorio || "Seu escritório";

  // Abre: marca que o guia já apareceu neste carregamento e retoma de onde a pessoa parou.
  const carregar = () => {
    setErroGuia(null);
    api<SituacaoGuia>("/guia")
      .then((r) => {
        setGuia(r);
        const e = Math.min(5, Math.max(1, r.etapa || 1));
        const p = Math.min(PARTES[e], Math.max(1, r.parte || 1));
        setEtapa(e); setParte(p);
        // O que ficou para trás já foi visto: os vídeos dessas etapas não travam de novo.
        const v: Record<string, boolean> = {};
        if (e > 1) v["1"] = true;
        if (e > 3 || (e === 3 && p > 1)) { v["3"] = true; setConexao(true); }
        if (e > 4 || (e === 4 && p > 1)) v["4.1"] = true;
        setViu(v);
      })
      .catch((e) => setErroGuia(msg(e)));
  };
  useEffect(() => { guiaSessao.mostrou = true; carregar(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Etiqueta do lead de exemplo trocando sozinha (só na parte das etiquetas).
  useEffect(() => {
    if (!(etapa === 4 && parte === 2)) return;
    const t = window.setInterval(() => setExemplo((i) => (i + 1) % EXEMPLO.length), 1800);
    return () => window.clearInterval(t);
  }, [etapa, parte]);

  const avisar = (titulo: string, texto: string, alvo?: string) => {
    setAviso({ titulo, texto });
    window.clearTimeout(timerAviso.current);
    timerAviso.current = window.setTimeout(() => setAviso(null), 3400);
    if (alvo) {
      const el = document.querySelector<HTMLElement>(alvo);
      if (el) {
        el.scrollIntoView({ behavior: "smooth", block: "center" });
        el.classList.remove("g-chamar"); void el.offsetWidth; el.classList.add("g-chamar");
        if (el instanceof HTMLInputElement) el.focus();
      }
    }
  };

  const ir = (e: number, p = 1) => {
    setEtapa(e); setParte(p);
    window.scrollTo(0, 0);
    enviar<SituacaoGuia>("/guia", { etapa: e, parte: p, concluido: false }, "PUT").then(setGuia).catch(() => undefined);
  };
  const sairDepois = () => {
    enviar("/guia", { etapa, parte, concluido: false }, "PUT").catch(() => undefined);
    navegar("/");
  };

  /* ---------- vídeo: play obrigatório (quando a etapa tem vídeo) ---------- */
  const urlVideo = (codigo: string) => videos.dados?.videos?.[codigo] ?? null;
  const faltaPlay = (chave: string, codigo: string) => Boolean(urlVideo(codigo)) && !viu[chave];
  // Função (não componente): o VideoDoPasso não pode remontar a cada render, senão o vídeo para ao marcar o play.
  const video = (codigo: string, titulo: string, chave: string) => (
    <div className={`g-video${faltaPlay(chave, codigo) ? " g-pede" : ""}`} data-video={chave}
      onClickCapture={(ev) => {
        const alvo = ev.target as HTMLElement;
        if (alvo.closest(".pp-video-capa, a.pp-video-vazio, .pp-video-ampliar")) setViu((v) => ({ ...v, [chave]: true }));
      }}>
      <VideoDoPasso grande codigo={codigo} titulo={titulo} url={urlVideo(codigo)} lawchat={lawchat}
        aoMudar={(url) => videos.setDados((antes) => {
          const lista = { ...(antes?.videos ?? {}) };
          if (url) lista[codigo] = url; else delete lista[codigo];
          return { videos: lista };
        })} />
    </div>
  );
  const travaVideo = (chave: string, codigo: string): Travado => faltaPlay(chave, codigo)
    ? { titulo: "Dê play no vídeo para continuar", texto: "É rapidinho e mostra exatamente o que fazer nesta etapa.", alvo: `[data-video="${chave}"]` } : null;

  /* ---------- ações das etapas ---------- */
  const sincronizar = async () => {
    setSinc({ fase: 1, canais: [] });
    try {
      const lista = await api<CanalSinc[]>("/integracoes/helena/canais", { metodo: "POST" });
      const g = await api<SituacaoGuia>("/guia");
      setGuia(g);
      const ativos = (lista ?? []).filter((c) => c.ativo);
      setSinc(g.situacao.canais > 0 ? { fase: 2, canais: ativos } : { fase: 3, canais: [] });
    } catch (e) {
      setSinc({ fase: 0, canais: [], erro: msg(e) });
    }
  };
  const recarregarGuia = async () => { try { setGuia(await api<SituacaoGuia>("/guia")); } catch { /* fica como estava */ } };
  const criarEtiquetas = async () => {
    setEtiq({ fase: 1 });
    try { setEtiq({ fase: 2, r: await api<RespEtiquetas>("/guia/etiquetas", { metodo: "POST" }) }); }
    catch (e) { setEtiq({ fase: 0, erro: msg(e) }); }
  };
  const criarEquipe = async () => {
    setEquipe({ fase: 1 });
    try { setEquipe({ fase: 2, r: await api<RespEquipe>("/guia/equipe", { metodo: "POST" }) }); }
    catch (e) { setEquipe({ fase: 0, erro: msg(e) }); }
  };
  const copiar = (texto: string) => {
    navigator.clipboard?.writeText(texto).catch(() => undefined);
    setCopiado(texto);
    window.setTimeout(() => setCopiado((c) => (c === texto ? null : c)), 1400);
  };
  const concluir = async () => {
    setConcluindo(true);
    try {
      const r = await dados.salvar();
      toast.success(mensagemSalvo(r));
      // Campo recusado: fica aqui para corrigir, sem dar o guia por concluído.
      if (r.alertas?.length) { setConcluindo(false); return; }
      await enviar("/guia", { etapa: 5, parte: 1, concluido: true }, "PUT");
      guiaSessao.liberado = true;   // o portão do painel abre na hora
      navegar("/");
    } catch (e) {
      toast.error(msg(e));
      setConcluindo(false);
    }
  };

  if (!guia) {
    return (
      <div className="guia g-tela" style={{ display: "grid", placeItems: "center" }}>
        {erroGuia ? (
          <div className="g-cartao" style={{ padding: 24, maxWidth: 440, textAlign: "center" }}>
            <b style={{ display: "block", fontSize: 16, marginBottom: 6 }}>Não deu para abrir o guia agora</b>
            <p style={{ margin: "0 0 14px", color: "var(--ink-3)", fontSize: 13.5 }}>{erroGuia}</p>
            <div style={{ display: "flex", gap: 8, justifyContent: "center" }}>
              <button type="button" className="g-btn g-borda g-peq" onClick={() => navegar("/")}>Ir ao Painel inicial</button>
              <button type="button" className="g-btn g-verde g-peq" onClick={carregar}><RefreshCw size={14} />Tentar de novo</button>
            </div>
          </div>
        ) : <span className="g-giro" aria-label="Carregando" />}
      </div>
    );
  }

  /* ---------- cada tela: conteúdo + rodapé ---------- */
  let conteudo: ReactNode = null;
  let dica: ReactNode = null;
  let continuar = { rotulo: "Continuar", travado: null as Travado, acao: () => {} };
  let voltar: { rotulo: string; acao: () => void } | null = null;
  let extra: ReactNode = null;

  if (etapa === 1) {
    conteudo = (
      <div className="g-boas">
        <span className="g-chip-esc"><span className="g-bolinha">{nomeEsc.charAt(0).toUpperCase()}</span>{nomeEsc}<span className="g-sep" />Boas-vindas à LawChat</span>
        <h1>Olá, {primeiroNome}! 👋<br /><span className="g-grad">Comece por este vídeo de 1 minuto.</span></h1>
        <p>Ele mostra o caminho todo. Em uns 15 minutos a sua conta fica pronta: WhatsApp, CRM e dados do escritório. Depois é só ativar o seu primeiro agente de IA.</p>
        <div className="g-metas">
          <span><Play size={12} />1 minuto de vídeo</span><span><Clock size={13} />15 minutos no total</span><span><RotateCcw size={13} />Dá para parar e voltar depois</span>
        </div>
        {video("conta", "Boas-vindas à LawChat", "1")}
        <section className="g-rota" aria-label="O caminho até a IA atender">
          <header><b>O caminho até a sua IA atender</b><span>3 partes · uns 15 minutos</span></header>
          <ol>
            <li className="agora"><span className="g-ponto">1</span><div className="g-txt"><div className="g-lin"><b>Conhecer</b><em>2 min</em></div><span className="g-aqui">Você está aqui</span>
              <ul><li>Vídeo de boas-vindas</li><li>Como os agentes atendem</li></ul></div></li>
            <li><span className="g-ponto">2</span><div className="g-txt"><div className="g-lin"><b>Preparar a conta</b><em>5 min</em></div>
              <ul><li>Conectar o WhatsApp</li><li>CRM, etiquetas e equipe</li><li>Dados do escritório</li></ul></div></li>
            <li><span className="g-ponto">3</span><div className="g-txt"><div className="g-lin"><b>Ativar o agente</b><em>8 min</em></div>
              <ul><li>Escolher o agente na Biblioteca</li><li>Áudios, contrato e nome</li><li>Ligar o agente</li></ul></div></li>
          </ol>
          <footer><Check size={14} /> No fim, a IA atende os seus leads 24 horas por dia.</footer>
        </section>
      </div>
    );
    const t = travaVideo("1", "conta");
    dica = t ? <><Lock size={13} /> Dê play no vídeo para liberar o próximo passo.</> : urlVideo("conta") ? <><Check size={14} /> Vídeo iniciado. Pode continuar quando quiser.</> : null;
    continuar = { rotulo: "Continuar", travado: t, acao: () => ir(2) };
  } else if (etapa === 2) {
    conteudo = (
      <>
        <Cabeca n={2} titulo={<>Como os seus <em>agentes de IA</em> atendem</>} min="1 min"
          sub="Todo lead passa por estas 5 etapas. A IA conduz cada uma e, quando precisa, vai do primeiro “oi” até o contrato assinado. Com a sua equipe acompanhando, o resultado fica ainda melhor." />
        <section className="g-cartao g-funil-cartao"><div className="g-corpo">
          <ol className="g-funil3">
            {FUNIL.map(([i, t, c, f, d]) => (
              <li key={t} style={{ ["--c" as string]: c, ["--f" as string]: f }}><span className="g-bola3">{i}</span><b>{t}</b><span>{d}</span></li>
            ))}
          </ol>
          <div className="g-papel"><span className="g-papel-ico">🤝</span><div><span className="g-papel-olho">O mais importante</span>
            <b>A IA é o braço direito da sua equipe comercial</b>
            <span className="g-papel-txt">Ela faz o primeiro atendimento e o trabalho repetitivo, e pode fechar do início ao fim. Quando alguém da equipe acompanha os leads e entra na hora certa, o escritório fecha mais e mais rápido.</span></div></div>
        </div></section>
        <div className="g-dicas3">
          <span><Eye size={14} /><b>Acompanhe pelo CRM:</b> cada lead anda de coluna, na mesma cor da etapa.</span>
          <span><Hand size={14} /><b>Quer assumir?</b> É só mandar mensagem: a IA pausa naquele lead.</span>
          <span><Check size={14} /><b>Quem tem direito</b> segue os critérios do seu escritório.</span>
        </div>
      </>
    );
    voltar = { rotulo: "Voltar", acao: () => ir(1) };
    dica = "A seguir: preparar a sua conta, em 3 etapas rápidas.";
    continuar = { rotulo: "Entendi, vamos preparar a conta", travado: null, acao: () => ir(3, 1) };
  } else if (etapa === 3 && parte === 1) {
    conteudo = (
      <>
        <Cabeca n={3} titulo={<>Conecte o número em que <em>a IA vai atender</em></>} min="2 min"
          sub="Parte 1 de 2 · Assista o vídeo e abra os Canais de atendimento numa aba nova. Este guia continua aberto aqui." />
        <div className="g-pilha3">
          <div className="g-avisos2">
            <section className="g-aviso-num"><span className="g-an-ico">☝️</span><div><span className="g-an-olho">Importante · por que um número só?</span>
              <b>A IA atende em um número só: o que você conectar aqui</b>
              <span className="g-an-txt">Assim fica claro onde a IA responde e onde é a sua equipe. Os outros números da conta continuam só com a equipe. Se quiser, depois dá para ativar outro agente em outro número.</span></div></section>
            <section className="g-aviso-num alerta"><span className="g-an-ico">💬</span><div><span className="g-an-olho">Dica · use um número sem histórico</span>
              <b>De preferência, um número novo, sem conversas antigas</b>
              <span className="g-an-txt">A IA responde todo mundo que manda mensagem. Se um cliente ou lead antigo escrever, ela pode tratar como lead novo e tentar fechar, porque o histórico fica no WhatsApp do celular, não na memória da IA.</span></div></section>
          </div>
          {video("whatsapp", "Como conectar o número da IA", "3")}
          <section className={`g-cta g-cta-canal${conexao ? " andando" : ""}`}>
            <div className="g-cta-topo">
              <span className="g-cta-ico"><MessageCircle size={24} /></span>
              <div className="g-cta-txt"><span className="g-cta-olho">{conexao ? "Agora é lá na outra aba" : "Faça agora · é aqui que você conecta o número"}</span>
                <b>{conexao ? "Conecte o número na aba dos Canais que abriu" : "Clique no botão para abrir a tela de conectar o número"}</b>
                <span className="g-cta-sub">{conexao ? "Não achou a aba? Clique em Abrir de novo. Este guia continua aqui." : "A conexão do WhatsApp é feita na tela Canais de atendimento. Ela abre numa aba nova e este guia continua aqui."}</span></div>
              {conexao
                ? <a className="g-btn g-borda" href={rotaEmNovaAba("/minha-conta/canais")} target="_blank" rel="noreferrer"><ArrowRight size={14} />Abrir de novo</a>
                : <a className="g-btn g-verde" href={rotaEmNovaAba("/minha-conta/canais")} target="_blank" rel="noreferrer" onClick={() => setConexao(true)}>Abrir tela de conectar <ArrowRight size={16} /></a>}
            </div>
            <ol className="g-cta-passos">
              <li className={conexao ? "ok" : "agora"}><span>{conexao ? <Check size={13} /> : 1}</span><div><b>Abrir os Canais</b><small>pelo botão acima</small></div></li>
              <li className={conexao ? "agora" : ""}><span>2</span><div><b>Novo canal → API Lite - QR Code</b><small>leia o QR code com o celular do número</small></div></li>
              <li><span>3</span><div><b>Voltar aqui e ir para a parte 2</b><small>para conferir se conectou</small></div></li>
            </ol>
          </section>
        </div>
      </>
    );
    voltar = { rotulo: "Voltar", acao: () => ir(2) };
    const t = travaVideo("3", "whatsapp");
    dica = t ? <><Lock size={13} /> Dê play no vídeo da etapa para liberar o próximo passo.</> : conexao ? "Conectou na outra aba? Vá para a parte 2 para conferir." : "Primeiro clique em Abrir tela de conectar, ali em cima.";
    extra = <button type="button" className="g-btn g-borda g-peq" onClick={() => setPular(true)}>Não vou conectar agora</button>;
    continuar = { rotulo: "Ir para a parte 2", travado: t, acao: () => ir(3, 2) };
  } else if (etapa === 3) {
    conteudo = (
      <>
        <Cabeca n={3} titulo={<>Conecte o canal e <em>confira se deu certo</em></>} min="2 min"
          sub="Parte 2 de 2 · Faça igual à demonstração na aba dos Canais. Depois volte aqui e clique em Sincronizar." />
        <div className="g-split3b">
          <section className="g-cartao">
            <header className="g-cab"><div><h3>Veja como fazer lá nos Canais</h3><p>Ao clicar em <b>Novo canal</b>, abre uma janela: siga as etapas dela e conecte o canal.</p></div><span className="g-tag">demonstração</span></header>
            <div className="g-demo-grade">
              <DemoAnimada nome="etapa-03-conectar-whatsapp" alt="Demonstração: Novo canal, API Lite - QR Code, ler o QR code e o canal aparece como Estável" />
              <p className="g-demo-nota"><Eye size={12} /> Não escolha a CloudAPI agora: ela pede aprovação da Meta e demora.</p>
            </div>
          </section>
          <section className={`g-cartao g-sinc${sinc.fase === 2 ? " ok" : ""}`} data-sinc>
            <header className="g-cab"><div><h3>Confira se o número conectou</h3><p>Depois de conectar nos Canais, volte aqui e clique em Sincronizar.</p></div>
              <button type="button" className={`g-btn g-peq ${sinc.fase === 2 ? "g-borda" : "g-verde"}`} disabled={sinc.fase === 1} onClick={sincronizar}>
                <RefreshCw size={14} />{sinc.fase === 1 ? "Sincronizando…" : sinc.fase >= 2 ? "Sincronizar de novo" : "Sincronizar"}
              </button></header>
            <div className="g-corpo">
              {sinc.fase === 1 ? (
                <div className="g-sinc-vazio"><span className="g-giro" /><div><b>Conferindo os números da sua conta…</b><span>Leva só alguns segundos.</span></div></div>
              ) : sinc.fase === 2 ? (<>
                <div className="g-sinc-certo"><Check size={16} /><b>Deu certo! Encontramos o seu número conectado.</b></div>
                <div className="g-numeros">
                  {sinc.canais.map((c) => (
                    <div key={c.id} className="g-num-op"><span className="g-radio" /><div><b>{formatarTelefone(c.numero_normalizado)}</b>
                      <span>Conectado{c.nome_exibicao ? ` · ${c.nome_exibicao}` : ""}{c.tipo === "oficial" ? " · API oficial" : c.tipo === "nao_oficial" ? " · API Lite" : ""}</span></div>
                      <span className="g-tag-ia"><Bot size={12} />A IA pode atender aqui</span></div>
                  ))}
                </div>
                <p className="g-sinc-dica">Não é este o número? Conecte o certo nos Canais e clique em <b>Sincronizar de novo</b>.</p>
              </>) : sinc.fase === 3 ? (
                <div className="g-sinc-vazio erro"><RefreshCw size={22} /><div><b>Ainda não achamos nenhum número conectado</b><span>Confira se o canal aparece como <b>Estável</b> nos Canais de atendimento e clique em <b>Sincronizar de novo</b>.</span></div></div>
              ) : (
                <div className={`g-sinc-vazio${sinc.erro ? " erro" : ""}`}><RefreshCw size={22} /><div>
                  <b>{sinc.erro ? "Não deu para conferir agora" : "Ainda não sincronizamos"}</b>
                  <span>{sinc.erro ?? <>Conectou o número na outra aba? Clique em <b>Sincronizar</b> para a gente conferir se deu certo.</>}</span></div></div>
              )}
            </div>
          </section>
        </div>
      </>
    );
    voltar = { rotulo: "Voltar à parte 1", acao: () => ir(3, 1) };
    dica = sinc.fase === 2 ? "Número conectado e conferido. Pode continuar." : "Conectou? Clique em Sincronizar para conferir.";
    if (sinc.fase !== 2) extra = <button type="button" className="g-btn g-borda g-peq" onClick={() => setPular(true)}>Não vou conectar agora</button>;
    continuar = {
      rotulo: "Continuar", acao: () => ir(4, 1),
      travado: sinc.fase === 2 ? null : { titulo: "Clique em Sincronizar antes de continuar", texto: "Assim a gente confere se o número conectou nos Canais.", alvo: "[data-sinc]" },
    };
  } else if (etapa === 4 && parte === 1) {
    const crmOk = guia.situacao.crm;
    conteudo = (
      <>
        <Cabeca n={4} titulo={<>Crie o seu <em>CRM</em></>} min="1 min"
          sub="Parte 1 de 3 · Siga o vídeo: você cria um quadro com 7 colunas, uma para cada etapa do lead (a “Análise Manual” é nova e não aparece no vídeo). A IA vai mover os cartões sozinha entre elas." />
        <SubTrilha parte={1} />
        <section className="g-ia-crm"><div className="g-ic-txt"><span className="g-ic-olho">Por que o CRM é importante</span><b>O CRM é onde você acompanha a jornada de cada lead</b>
          <p>Quando alguém manda mensagem, a IA cria um cartão na coluna <b>📞 SDR</b>. Conforme a conversa avança, ela move o cartão sozinha: <b>Comercial</b>, <b>Contrato</b>, <b>Assinatura</b>, até <b>Contrato assinado</b>. Assim você vê, num só lugar, quem está em cada etapa e sabe a hora certa de entrar na conversa.</p></div>
          <ol className="g-ic-fluxo">{[["💬", "Lead manda mensagem"], ["📞", "Cartão nasce no SDR"], ["🤖", "A IA move de coluna"], ["👀", "Você acompanha e entra"]].map(([i, t]) => <li key={t}><span>{i}</span><b>{t}</b></li>)}</ol></section>
        <div className="g-pilha3">
          {video("crm", "Como criar o CRM", "4.1")}
          <section className={`g-cta${crmAberto ? " feito" : ""}`}>
            <span className={`g-cta-ico${crmAberto ? "" : " crm"}`}>{crmAberto ? <Check size={24} /> : <Workflow size={24} />}</span>
            <div className="g-cta-txt"><span className="g-cta-olho">{crmAberto ? "CRM aberto numa nova aba" : "Faça agora · próximo passo"}</span>
              <b>{crmAberto ? "Crie as 7 colunas lá, na ordem abaixo" : "Crie o CRM com as 7 colunas da IA"}</b>
              <span className="g-cta-sub">{crmAberto ? "Depois volte para esta aba e clique em Conferir o CRM." : "Abre a tela de painéis do CRM numa aba nova. Este guia continua aberto aqui."}</span></div>
            {crmAberto
              ? <a className="g-btn g-borda" href={rotaEmNovaAba("/crm/paineis")} target="_blank" rel="noreferrer"><ArrowRight size={14} />Abrir de novo</a>
              : <a className="g-btn g-verde" href={rotaEmNovaAba("/crm/paineis")} target="_blank" rel="noreferrer" onClick={() => setCrmAberto(true)}>Criar CRM <ArrowRight size={16} /></a>}
          </section>
        </div>
        <div className="g-split3b crm">
          <section className="g-cartao">
            <header className="g-cab"><div><h3>Veja como criar lá no CRM</h3><p>Clique em <b>Novo painel</b>, preencha com os textos ao lado e adicione as 6 etapas.</p></div><span className="g-tag">demonstração</span></header>
            <div className="g-demo-grade">
              <DemoAnimada nome="etapa-04-criar-crm" alt="Demonstração: Novo painel, preencher o título, adicionar as 6 etapas e salvar" />
            </div>
          </section>
          <section className="g-cartao g-copiar">
            <header className="g-cab"><div><h3>Textos prontos para copiar</h3><p>Copie e cole cada um no campo certo. Assim a IA reconhece as etapas.</p></div></header>
            <div className="g-corpo">
              <div className="g-cp-linha"><small>Título</small><b>{TITULO_CRM}</b><BotaoCopiar texto={TITULO_CRM} copiado={copiado} copiar={copiar} /></div>
              <div className="g-cp-linha marcar"><small>Tipo</small><b>Marque a opção <span className="g-cp-opcao">$ Vendas</span></b><span className="g-cp-tag">é só clicar</span></div>
              <small className="g-cp-sub">Etapas, nesta ordem:</small>
              {COLUNAS_CRM.map((v, x) => (
                <div key={v} className="g-cp-linha et"><small>{x + 1}</small><b>{v}</b><BotaoCopiar texto={v} copiado={copiado} copiar={copiar} /></div>
              ))}
              <button type="button" className={`g-btn g-borda g-peq g-cp-tudo${copiado === COLUNAS_CRM.join("\n") ? " ok" : ""}`} onClick={() => copiar(COLUNAS_CRM.join("\n"))}>
                {copiado === COLUNAS_CRM.join("\n") ? <><Check size={13} />Copiado</> : <><Copy size={13} />Copiar as 6 etapas de uma vez</>}
              </button>
            </div>
          </section>
          <section className={`g-cartao g-sinc${crmOk ? " ok" : ""}`} data-crm>
            <header className="g-cab"><div><h3>Confira se o CRM ficou certo</h3><p>Depois de criar as colunas, volte aqui e clique em Conferir.</p></div>
              <button type="button" className={`g-btn g-peq ${crmOk ? "g-borda" : "g-verde"}`} onClick={() => setModalCrm(true)}>
                <RefreshCw size={14} />{crmOk ? "Conferir de novo" : "Conferir o CRM"}
              </button></header>
            <div className="g-corpo">
              {crmOk ? (<>
                <div className="g-sinc-certo"><Check size={16} /><b>Deu certo! O seu CRM está ligado às etapas da IA.</b></div>
                <div className="g-crm-achado"><b>{TITULO_CRM}</b><span>Cada etapa da IA tem a sua coluna no CRM</span></div>
              </>) : (
                <div className="g-sinc-vazio"><RefreshCw size={22} /><div><b>Ainda não conferimos</b><span>Criou o painel e as 7 colunas? Clique em <b>Conferir o CRM</b> e confirme qual coluna é cada etapa.</span></div></div>
              )}
            </div>
          </section>
        </div>
      </>
    );
    voltar = { rotulo: "Voltar", acao: () => ir(3, 2) };
    const t = travaVideo("4.1", "crm");
    dica = t ? <><Lock size={13} /> Dê play no vídeo da etapa para liberar o próximo passo.</> : crmOk ? "CRM conferido. A seguir: as etiquetas da IA." : "Crie o CRM e clique em Conferir para continuar.";
    continuar = {
      rotulo: "Ir para as etiquetas", acao: () => ir(4, 2),
      travado: t ?? (crmOk ? null : { titulo: "Clique em Conferir o CRM antes de continuar", texto: "Assim a gente confere se as 7 colunas ficaram certas.", alvo: "[data-crm]" }),
    };
  } else if (etapa === 4 && parte === 2) {
    const pronto = etiq.fase === 2;
    const k = (n: string) => chaveDoTitulo(n);
    const criadas = new Set((etiq.r?.criadas ?? []).map(k));
    const ex = EXEMPLO[exemplo];
    conteudo = (
      <>
        <Cabeca n={4} titulo={<>Crie as <em>etiquetas da IA</em></>} min="1 min"
          sub="Parte 2 de 3 · A IA coloca e troca sozinha uma etiqueta em cada lead. Assim você sabe, de relance, em que etapa ele está e qual agente está atendendo." />
        <SubTrilha parte={2} />
        <section className="g-ia-crm"><div className="g-ic-txt"><span className="g-ic-olho">Como funciona</span><b>A etiqueta mostra onde cada lead está</b>
          <p>Quando o lead muda de etapa, a IA troca a etiqueta dele na hora. Se você entrar na conversa, ele ganha <b>🤖 IA Desativada</b>. Quando a própria IA passa o caso para a equipe (pedido de ligação, quem não sabe ler, dúvida sobre o direito...), ele ganha <b>🙋 Análise Humana</b>. Lead <b>sem essas etiquetas</b> está sendo atendido pela IA.</p></div>
          <div className="g-ex-lead"><small>Exemplo, ao vivo</small>
            <div className="g-ex-linha"><span className="g-ex-av">M</span><div><b>Maria Souza</b><span>Auxílio-Acidente · agora</span></div>
              <span key={exemplo} className="g-etq g-ex-tag" style={{ background: ex[1] }}>{ex[0]}</span></div>
            <span className="g-ex-leg">{ex[2]}</span></div></section>
        <div className="g-pilha3">
          <section className={`g-cartao g-foco4${pronto ? " feito" : ""}`} data-etiq>
            <header className="g-cab"><div><h3>{pronto ? "As 7 etiquetas estão na sua conta" : "A gente cria as 7 etiquetas para você"}</h3>
              <p>{etiq.fase === 1 ? "Criando e conferindo as etiquetas na sua conta…" : pronto ? "Criadas e conferidas. A IA já pode usar." : "É automático: um clique e nós criamos tudo na sua conta. Depois conferimos se ficou certo."}</p></div>
              {pronto ? <span className="g-pronto"><Check size={13} />Criadas e conferidas</span>
                : etiq.fase === 1 ? <span className="g-espera"><i />Criando…</span>
                : <button type="button" className="g-btn g-verde g-grande" onClick={criarEtiquetas}><Tag size={16} />Criar as 7 etiquetas <ArrowRight size={16} /></button>}
            </header>
            <div className="g-corpo">
              <div className="g-etq-lista">
                {ETIQUETAS.map(([t, c, d]) => (
                  <div key={t} className={`g-etq-item${pronto ? " ok" : ""}${etiq.fase === 1 ? " vez" : ""}`}>
                    <span className="g-etq" style={{ background: c }}>{t}</span><span className="g-etq-d">{d}</span>
                    <span className="g-etq-st">{pronto ? (criadas.has(k(t)) ? <Check size={13} /> : <span title="Já existia na conta">já existia</span>) : etiq.fase === 1 ? <span className="g-giro mini" /> : null}</span>
                  </div>
                ))}
              </div>
              {etiq.erro && <div className="g-erro" style={{ marginTop: 12 }}>{etiq.erro}</div>}
              {pronto && <div className="g-sinc-certo" style={{ margin: "12px 0 0" }}><Check size={16} />
                <b>Tudo certo! {etiq.r?.criadas.length ? `${etiq.r.criadas.length} criada${etiq.r.criadas.length > 1 ? "s" : ""} agora` : "Elas já estavam na sua conta"}{etiq.r?.criadas.length && etiq.r?.ja_existiam.length ? ` e ${etiq.r.ja_existiam.length} já existia${etiq.r.ja_existiam.length > 1 ? "m" : ""}` : ""}.</b></div>}
            </div>
          </section>
        </div>
      </>
    );
    voltar = { rotulo: "Voltar ao CRM", acao: () => ir(4, 1) };
    dica = pronto ? "Etiquetas criadas. A seguir: a equipe da IA." : "Crie as etiquetas para continuar.";
    continuar = {
      rotulo: "Ir para a equipe", acao: () => ir(4, 3),
      travado: pronto ? null : { titulo: "Crie as etiquetas antes de continuar", texto: "É um clique só: a gente cria e confere na sua conta.", alvo: "[data-etiq]" },
    };
  } else if (etapa === 4) {
    const pronto = equipe.fase === 2;
    const nomeEquipe = equipe.r?.nome ?? "Equipe da IA";
    conteudo = (
      <>
        <Cabeca n={4} titulo={<>Crie a <em>equipe da IA</em></>} min="1 min"
          sub="Parte 3 de 3 · É uma forma de filtrar e identificar, de relance, os leads que estão sendo atendidos pela IA." />
        <SubTrilha parte={3} />
        <section className="g-ia-crm"><div className="g-ic-txt"><span className="g-ic-olho">Como funciona</span><b>A equipe é um filtro dos leads da IA</b>
          <p>Os leads que a IA está atendendo ficam marcados na <b>equipe da IA</b>. No Atendimento, é só filtrar por essa equipe para ver, de uma vez, quais conversas estão com a IA. Fica fácil identificar e acompanhar.</p></div>
          <ol className="g-ic-fluxo">{[["🤖", "A IA atende o lead"], ["🏷️", "Ele fica na equipe da IA"], ["🔎", "Você filtra no Atendimento"], ["👀", "Vê só os leads da IA"]].map(([i, t]) => <li key={t}><span>{i}</span><b>{t}</b></li>)}</ol></section>
        <div className="g-pilha3">
          <section className={`g-cartao g-foco4${pronto ? " feito" : ""}`} data-equipe>
            <header className="g-cab"><div><h3>{pronto ? "A equipe da IA está na sua conta" : "A gente cria a equipe para você"}</h3>
              <p>{equipe.fase === 1 ? "Criando e conferindo a equipe na sua conta…" : pronto ? "Criada e conferida. Os leads da IA já aparecem nela." : "É automático: um clique e nós criamos a equipe. Depois conferimos se ficou certo."}</p></div>
              {pronto ? <span className="g-pronto"><Check size={13} />Criada e conferida</span>
                : equipe.fase === 1 ? <span className="g-espera"><i />Criando…</span>
                : <button type="button" className="g-btn g-verde g-grande" onClick={criarEquipe}><Hand size={16} />Criar a equipe <ArrowRight size={16} /></button>}
            </header>
            <div className="g-corpo">
              <div className={`g-equipe${pronto ? " pronta" : equipe.fase === 1 ? " criando" : ""}`}><span className="g-av">🤖</span>
                <div><b>{nomeEquipe}</b><span>Equipe padrão das conversas da IA</span></div></div>
              {equipe.fase > 0 && (
                <div style={{ display: "grid", gap: 8 }}>
                  {[pronto && !equipe.r?.criada ? "A equipe já existia na sua conta" : "Criando a equipe da IA", "Ligando a equipe aos atendimentos da IA", "Conferindo se tudo ficou certo"].map((t) => (
                    <div key={t} className={`g-etq-item${pronto ? " ok" : " vez"}`}><span className="g-etq-d" style={{ color: "var(--ink-2)" }}>{t}</span>
                      <span className="g-etq-st">{pronto ? <Check size={13} /> : <span className="g-giro mini" />}</span></div>
                  ))}
                </div>
              )}
              {equipe.erro && <div className="g-erro" style={{ marginTop: 12 }}>{equipe.erro}</div>}
              {pronto && <div className="g-sinc-certo" style={{ margin: "12px 0 0" }}><Check size={16} /><b>Tudo certo! A equipe da IA foi {equipe.r?.criada ? "criada" : "encontrada"} e conferida.</b></div>}
              <ul className="g-explica">
                <li><Eye size={14} /><span><b>Identifique de relance</b> quais leads estão sendo atendidos pela IA.</span></li>
                <li><Tag size={14} /><span><b>Filtre no Atendimento</b> pela equipe da IA para ver só essas conversas.</span></li>
                <li><Check size={14} /><span><b>Uma equipe só</b> para não misturar com as equipes do escritório.</span></li>
              </ul>
            </div>
          </section>
        </div>
      </>
    );
    voltar = { rotulo: "Voltar às etiquetas", acao: () => ir(4, 2) };
    dica = pronto ? "Tudo criado. A seguir: os dados do escritório." : "Crie a equipe para continuar.";
    continuar = {
      rotulo: "Continuar", acao: () => ir(5),
      travado: pronto ? null : { titulo: "Crie a equipe antes de continuar", texto: "É um clique só: a gente cria e confere na sua conta.", alvo: "[data-equipe]" },
    };
  } else {
    const campos = dados.dados?.campos ?? [];
    const usados = campos.filter((c) => !dados.naoTem.includes(c.chave));
    const cheios = usados.filter((c) => (dados.valores[c.chave] ?? "").trim());
    const vazios = usados.length - cheios.length;
    const endereco = (dados.valores.endereco ?? "").trim();
    const temNome = Boolean((dados.valores.nome ?? "").trim());
    conteudo = (
      <>
        <style>{ESTILO_DADOS}</style>
        <Cabeca n={5} titulo={<>Confira os <em>dados do escritório</em></>} min="2 min"
          sub="Deixe só o que é útil. Tudo o que fica aqui a IA usa nas conversas. O que você marcar como “Não tenho”, a IA não fala." />
        <section className="g-exp5"><div className="g-exp5-txt"><b>A IA usa esses dados em vários momentos da conversa</b>
          <span>Valem para todos os seus agentes. O que você marcar como <b>Não tenho</b> sai dos agentes e a IA não fala disso.</span></div>
          <div className="g-exp5-chips">{[["👋", "Ao se apresentar"], ["📍", "Onde fica"], ["📞", "Outro contato"], ["🔒", "Quando o lead desconfia"], ["🌐", "Site e redes sociais"]].map(([i, t]) => <span key={t}>{i} {t}</span>)}</div></section>
        <div className="g-grade5">
          <section className="g-cartao"><header className="g-cab"><div><h3>Dados do escritório</h3><p>Preencha uma vez. Corrija, complete ou marque “Não tenho” no que não usa.</p></div>
            <span className="g-tag">{cheios.length} preenchido{cheios.length === 1 ? "" : "s"}</span></header>
            <div className="g-corpo">
              {dados.dados ? <Campos campos={campos} valores={dados.valores} mudar={(k, v) => dados.setValores((x) => ({ ...x, [k]: v }))}
                naoTem={dados.naoTem} setNaoTem={dados.setNaoTem} />
                : dados.erro ? <div className="g-erro">{dados.erro}</div> : <div style={{ display: "grid", placeItems: "center", padding: 24 }}><span className="g-giro" /></div>}
            </div></section>
          <div className="g-col"><section className="g-cartao"><header className="g-cab"><div><h3>O que a IA vai saber</h3><p>Muda na hora conforme você edita</p></div></header><div className="g-corpo">
            <div className="g-sabe">{cheios.map((c) => <span key={c.chave}><Check size={12} />{c.rotulo.replace(/ \(opcional\)$/, "")}</span>)}</div>
            {vazios > 0 && <p className="g-nota" style={{ marginTop: 12 }}>{vazios === 1 ? "1 campo está vazio" : `${vazios} campos estão vazios`}: preencha ou marque “Não tenho”.</p>}
            <div className="g-chat"><div className="g-msg eu">Vocês ficam onde?<small>Lead</small></div>
              <div className="g-msg ia">{endereco ? <>Ficamos na <mark>{endereco}</mark>. Mas pode falar comigo por aqui a qualquer hora 😊</> : "Atendemos 100% online, pelo WhatsApp mesmo 😊 Posso te ajudar por aqui!"}<small>IA</small></div></div>
          </div></section></div>
        </div>
      </>
    );
    voltar = { rotulo: "Voltar", acao: () => ir(4, 3) };
    dica = !temNome ? "Preencha pelo menos o nome do escritório para concluir." : "Tudo certo. Dá para editar depois em Ajustes › Dados do escritório.";
    continuar = {
      rotulo: concluindo ? "Salvando…" : "Salvar e concluir", acao: () => { if (!concluindo && dados.dados) void concluir(); },
      travado: !dados.dados ? { titulo: "Carregando os dados do escritório", texto: "Espere um instante e tente de novo." }
        : temNome ? null : { titulo: "Preencha o nome do escritório", texto: "É como a IA apresenta o escritório aos leads.", alvo: "#dados-nome" },
    };
  }

  const fases = FASES.map(([nome, ns]) => {
    const on = ns.includes(etapa);
    const feitos = ns.filter((n) => n < etapa).length;
    return (
      <div key={nome} className={`g-fase${on ? " on" : ""}`}>
        <small><span>{nome}</span><span>{feitos}/{ns.length}</span></small>
        <div className="g-segs">{ns.map((n) => <i key={n} className={n < etapa ? "f" : n === etapa ? "a" : ""} />)}</div>
      </div>
    );
  });

  return (
    <div className="guia g-tela">
      <div className="g-topo"><nav className="g-barra" aria-label="Guia de ativação">
        <div className="g-marca"><img className="g-ic" src={iconeLawChat} alt="" /><img className="g-esc" src={escritaLawChat} alt="LawChat" /></div>
        <div className="g-menu"><span className="g-item"><Home size={16} />Guia de ativação</span></div>
        <div className="g-dir">
          <a className="g-pilula" href={rotaEmNovaAba("/ajuda")} target="_blank" rel="noreferrer"><LifeBuoy size={15} />Ajuda</a>
          <button type="button" className="g-pilula" onClick={sairDepois} title="O guia continua de onde você parou">Continuar depois</button>        </div>
      </nav></div>

      <div className="g-fases">{fases}</div>
      <main className="g-main">
        <div key={`${etapa}.${parte}`} className="g-cena anima">{conteudo}</div>
      </main>

      <div className="g-rodape"><div className="g-dentro">
        {voltar && <button type="button" className="g-btn g-borda g-peq" onClick={voltar.acao}><ArrowLeft size={14} />{voltar.rotulo}</button>}
        {dica && <span className="g-dica">{dica}</span>}
        <span className="g-sp" />
        {extra}
        <button type="button" className={`g-btn g-verde${continuar.travado ? " g-travado" : ""}`} disabled={etapa === 5 && concluindo}
          onClick={() => { if (continuar.travado) avisar(continuar.travado.titulo, continuar.travado.texto, continuar.travado.alvo); else continuar.acao(); }}>
          {continuar.rotulo} <ArrowRight size={16} />
        </button>
      </div></div>

      <div className={`g-aviso${aviso ? " mostra" : ""}`} role="status" aria-live="polite">
        <span className="g-av-ico"><Lock size={15} /></span>
        <div><b>{aviso?.titulo}</b><span>{aviso?.texto}</span></div>
      </div>

      {pular && (
        <div className="g-modal" role="dialog" aria-modal="true" aria-label="Não vou conectar agora">
          <div className="g-mp-fundo" onClick={() => setPular(false)} />
          <div className="g-mp-caixa"><span className="g-mp-ico"><Lock size={22} /></span>
            <h3>Sem o número, o agente não tem por onde atender</h3>
            <p>A IA conversa com os leads pelo WhatsApp do escritório. Sem um número conectado, não dá para ativar o agente, e por isso o guia fica parado nesta etapa.</p>
            <p>A gente quer te levar do início ao fim, até a IA atender o primeiro lead. Quando estiver com o celular do número em mãos, é só voltar: o guia continua exatamente daqui.</p>
            <div className="g-mp-botoes">
              <button type="button" className="g-btn g-borda" onClick={() => { setPular(false); sairDepois(); }}>Sair e continuar depois</button>
              <button type="button" className="g-btn g-verde" onClick={() => setPular(false)}>Vou conectar agora <ArrowRight size={16} /></button>
            </div>
          </div>
        </div>
      )}

      {modalCrm && (
        <ModalCrmPasso inicial="marcar" aoFechar={() => setModalCrm(false)} aoSalvar={() => { void recarregarGuia(); }}
          aoAbrirCrm={() => { setCrmAberto(true); window.open(rotaEmNovaAba("/crm/paineis"), "_blank", "noopener"); }} />
      )}
    </div>
  );
}

function BotaoCopiar({ texto, copiado, copiar }: { texto: string; copiado: string | null; copiar: (t: string) => void }) {
  const ok = copiado === texto;
  return (
    <button type="button" className={`g-cp-btn${ok ? " ok" : ""}`} onClick={() => copiar(texto)}>
      {ok ? <><Check size={12} />Copiado</> : <><Copy size={12} />Copiar</>}
    </button>
  );
}
