// Painel Inicial de quem ainda não tem IA no ar: faixa escura "Vamos colocar a sua IA para atender", lista dos
// primeiros passos (marcam-se sozinhos: GET /api/inicio/primeiros-passos, os mesmos dados do PrimeirosPassos),
// linha do tempo "Do contrato à IA atendendo" e ajuda. Ordem do processo da LawChat: número, CRM com as etapas,
// roteiro (plano com mídia), dados do escritório, ativar o agente e follow-up. CRM, Roteiro (gravar × áudios prontos da
// IA) e Dados abrem um pop-up aqui mesmo.
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { ArrowRight, Check, Clock, LifeBuoy, Play } from "lucide-react";
import { Modal, useCarregar } from "@/componentes/ui";
import { useSessao } from "@/sessao";
import type { PassoInicial, PrimeirosPassosDados } from "./PrimeirosPassos";
import { ModalCrmPasso } from "./CrmPasso";
import { ModalDadosEscritorio } from "./DadosEscritorio";
import { ModalEscolhaAudios } from "./EscolhaAudios";
import { VideoDoPasso, fonteDoVideo } from "./VideoDoPasso";
import { WHATSAPP_SUPORTE_BONITO, linkSuporte } from "@/lib/suporte";
import "./inicioNovo.css";

/** Texto de cada passo na tela (o servidor diz só se está pronto e para onde ir). */
export const PASSOS: Record<string, { titulo: string; porque: string; fazer: string; min: number; acao?: string; opcional?: boolean }> = {
  conta: { titulo: "Conta liberada para a IA", porque: "É o que libera os agentes de IA na sua conta.", fazer: "A equipe LawChat libera quando o contrato é assinado. Este passo se marca sozinho.", min: 0 },
  whatsapp: { titulo: "Conectar o número de WhatsApp", porque: "O agente conversa com os leads pelo seu número.", fazer: "Abra Canais de atendimento e conecte o WhatsApp do escritório (QR code). Leva 1 minuto.", min: 1, acao: "Conectar número" },
  crm: { titulo: "Criar o CRM", porque: "É por estas etapas que a IA move cada lead sozinha, do primeiro contato ao contrato assinado.", fazer: "Crie o painel no CRM com as etapas sugeridas. Depois volte e clique em “Já criei o CRM” para marcar cada etapa.", min: 5, acao: "Criar o CRM" },
  roteiro: { titulo: "Áudios do agente", porque: "Os áudios e vídeos deixam o atendimento mais humano e convertem mais.", fazer: "Grave o roteiro com a voz da equipe ou use os áudios prontos da IA: com eles o agente já sai com todos os áudios, sem gravar nada.", min: 5, acao: "Escolher os áudios" },
  dados: { titulo: "Dados do escritório", porque: "Nome, endereço, CNPJ e redes entram em todos os agentes: você preenche uma vez só.", fazer: "Preencha os dados da firma. Na ativação, o prompt já vem com eles.", min: 2, acao: "Preencher dados" },
  produto: { titulo: "Ativar o agente", porque: "O agente responde os leads por você, a qualquer hora.", fazer: "Escolha um produto na Biblioteca e siga os passos da ativação.", min: 10, acao: "Escolher produto" },
  followup: { titulo: "Ligar o follow-up", porque: "Chama de novo quem parou de responder, na hora certa.", fazer: "Abra o follow-up do agente, ligue e confira as mensagens.", min: 2, acao: "Abrir follow-up" },
};
const ORDEM = ["conta", "whatsapp", "crm", "roteiro", "dados", "produto", "followup"];
const pronto = (p: PassoInicial) => p.situacao !== "pendente";
/** Passos que abrem um pop-up aqui mesmo (em vez de ir para outra tela). */
export const NO_POPUP = new Set(["crm", "dados", "roteiro"]);

export function OnboardingInicial({ dados, aoMudar }: { dados: PrimeirosPassosDados; aoMudar?: () => void }) {
  const navegar = useNavigate();
  const { escritorio, podeGerir, lawchat } = useSessao();
  // Vídeo tutorial de cada passo (o mesmo para todas as contas; a equipe LawChat cola o link no próprio passo).
  const videos = useCarregar<{ videos: Record<string, string> }>("/inicio/tutoriais-video", []);
  const [ajuda, setAjuda] = useState(false);
  const [boasVindas, setBoasVindas] = useState(false);
  const [popup, setPopup] = useState<"crm" | "dados" | "roteiro" | null>(null);
  const [aberto, setAberto] = useState<string | null>(null);   // passo aberto na linha (null = o próximo a fazer)
  const porCodigo = Object.fromEntries(dados.passos.map((p) => [p.codigo, p]));
  const passos = ORDEM.map((c) => porCodigo[c]).filter(Boolean) as PassoInicial[];
  const total = passos.length;
  const feitos = passos.filter(pronto).length;
  const faltam = total - feitos;
  const proximo = passos.find((p) => p.codigo === dados.proximo) ?? passos.find((p) => !pronto(p)) ?? null;
  const minutos = passos.filter((p) => !pronto(p)).reduce((s, p) => s + (p.minutos ?? PASSOS[p.codigo]?.min ?? 0), 0);

  // Agente criado mas desligado: o botão leva direto à ativação dele (como no PrimeirosPassos).
  const passoProduto = porCodigo.produto as PassoInicial | undefined;
  const precisaAgente = passoProduto?.situacao === "pendente" && passoProduto.para === "/meus-produtos";
  const agentes = useCarregar<{ id: string; nome: string; situacao?: string }[]>(precisaAgente && escritorio ? "/agentes" : null, [escritorio, precisaAgente]);
  const destinoDe = (p: PassoInicial): string | null => {
    if (p.codigo === "produto" && precisaAgente) {
      const nome = p.detalhe.replace(/ criado, mas ainda desligado$/, "");
      const ag = (agentes.dados ?? []).find((a) => a.nome === nome) ?? (agentes.dados ?? []).find((a) => a.situacao !== "ativo");
      if (ag) return `/agentes/${ag.id}/ativacao`;
    }
    if (NO_POPUP.has(p.codigo)) return "#popup";
    return p.para;
  };
  const resolver = (p: PassoInicial) => {
    if (p.codigo === "crm" || p.codigo === "dados" || p.codigo === "roteiro") { setPopup(p.codigo); return; }
    const destino = destinoDe(p);
    if (!destino) return;
    navegar(destino);                                  // sem tour guiado (pedido do dono): vai direto à tela
  };

  // O vídeo de boas-vindas é o do passo "conta" (que o cliente já recebe pronto): fica no topo, num botão.
  const videoBoasVindas = videos.dados?.videos?.conta ?? null;
  const fonteBoasVindas = videoBoasVindas ? fonteDoVideo(videoBoasVindas) : null;

  const C = 2 * Math.PI * 54;
  const linhaDoTempo = [
    { t: "Contratou", d: "A equipe libera a conta", feito: true },
    { t: "Recebeu o login", d: "Você está aqui", feito: true, aqui: true },
    { t: "Ativou o agente", d: "Número, escritório e contrato", feito: passoProduto?.situacao === "feito" },
    { t: "IA atendendo", d: "Leads 24 horas por dia", feito: false },
  ];

  return (
    <div className="lc-ob">
      <section className="lc-ob-hero" aria-label="Boas-vindas">
        <div className="lc-hero__brilho" aria-hidden />
        <div className="lc-ob-hero__texto">
          <span className="lc-hero__data">Boas-vindas à LawChat</span>
          <h1 className="lc-hero__titulo">
            {proximo ? <>Vamos colocar a sua IA para atender. Faltam <span className="lc-hero__hl">{faltam} {faltam === 1 ? "passo" : "passos"}</span>.</> : "Tudo pronto. Falta só ligar um agente."}
          </h1>
          <p className="lc-ob-hero__sub">
            {proximo ? `É uma linha só, em ordem: em uns ${Math.max(1, minutos)} minutos o seu agente de IA está respondendo os leads no WhatsApp do escritório. Cada passo explica o porquê, mostra como fazer e leva você ao lugar certo.` : "Abra Meus agentes e ligue o agente para a IA começar a atender."}
          </p>
          <div className="lc-ob-hero__botoes">
            {videoBoasVindas && (
              <button type="button" className="lc-ob-btn lc-ob-btn--vidro" onClick={() => setBoasVindas(true)}>
                <Play aria-hidden /> Assistir as boas-vindas
              </button>
            )}
            {proximo && (
              <button type="button" className="lc-ob-btn lc-ob-btn--verde" onClick={() => resolver(proximo)} disabled={!destinoDe(proximo)}>
                Próximo passo: {PASSOS[proximo.codigo]?.titulo ?? proximo.titulo} <ArrowRight aria-hidden />
              </button>
            )}
          </div>
        </div>
        <div className="lc-ob-anel" role="img" aria-label={`${feitos} de ${total} passos prontos`}>
          <svg viewBox="0 0 120 120" aria-hidden>
            <circle className="fundo" cx="60" cy="60" r="54" />
            <circle className="frente" cx="60" cy="60" r="54" strokeDasharray={C}
              style={{ strokeDashoffset: C * (1 - feitos / Math.max(1, total)), ["--c" as string]: C }} />
          </svg>
          <b>{feitos}/{total}<small>prontos</small></b>
        </div>
      </section>

      <div className="lc-ob-grade">
        <section id="lc-ob-passos" className="lc-ob-cartao" aria-label="Primeiros passos">
          <header className="lc-ob-cartao__cab">
            <div>
              <h3>Primeiros passos</h3>
              <p>Siga a linha de cima para baixo. Clique num passo para ver como fazer; cada um se marca sozinho quando fica pronto.</p>
            </div>
            <span className="lc-ob-tag">{feitos} de {total}</span>
          </header>
          <ol className="lc-ob-lista lc-ob-linha">
            {passos.map((p, i) => {
              const info = PASSOS[p.codigo] ?? { titulo: p.titulo, porque: "", fazer: p.detalhe, min: 0 };
              const feito = pronto(p);
              const atual = proximo?.codigo === p.codigo;
              const expandido = !feito && (aberto ? aberto === p.codigo : atual);
              const destino = destinoDe(p);
              const comEquipe = p.codigo === "conta";
              const antes = feito ? [] : (p.falta_antes ?? []);
              const travado = p.codigo === "followup" && antes.length > 0;   // sem agente ligado não há follow-up para ligar
              const porque = p.porque ?? info.porque;
              const como = p.codigo === "produto" && precisaAgente
                ? [`O agente ${p.detalhe.replace(/ criado, mas ainda desligado$/, "")} já existe, mas está desligado.`, "Clique em “Abrir a ativação” e siga os passos até ligar o agente."]
                : p.como?.length ? p.como : [info.fazer];
              const minutos = p.minutos ?? info.min;
              const rotulo = p.codigo === "produto" && precisaAgente ? "Abrir a ativação" : p.acao ?? info.acao;
              return (
                <li key={p.codigo} className={`lc-ob-passo${feito ? " is-feito" : ""}${atual ? " is-atual" : ""}${expandido ? " is-aberto" : ""}${travado ? " is-travado" : ""}`} style={{ ["--n" as string]: i }}>
                  <span className="lc-ob-passo__n" aria-hidden>{feito ? <Check /> : i + 1}</span>
                  <div className="lc-ob-passo__corpo">
                    <button type="button" className="lc-ob-passo__titulo" aria-expanded={expandido} disabled={feito}
                      onClick={() => setAberto(expandido ? "__nenhum__" : p.codigo)}>
                      <b>{info.titulo}{info.opcional && <span className="lc-ob-opcional">opcional</span>}</b>
                      {!feito && atual && <span className="lc-ob-agora">Agora</span>}
                    </button>
                    <p className="lc-ob-passo__porque">
                      {feito ? (p.situacao === "nao_se_aplica" ? `Não é preciso na sua conta: ${p.detalhe}.` : `Tudo certo: ${p.detalhe}.`) : porque}
                    </p>
                    {expandido && (
                      <div className="lc-ob-passo__guia lc-ob-passo__guia--video">
                        <div className="lc-ob-passo__guia-texto">
                        {antes.length > 0 && (
                          <p className="lc-ob-passo__antes">Antes, conclua {antes.length === 1 ? "o passo" : "os passos"} {antes.join(", ").replace(/, (\d+)$/, " e $1")}.{travado ? "" : " Dá para começar, mas o agente só atende bem com eles prontos."}</p>
                        )}
                        <b className="lc-ob-passo__rot">Como fazer</b>
                        <ol className="lc-ob-passo__como">{como.map((c) => <li key={c}>{c}</li>)}</ol>
                        {p.ganho && <p className="lc-ob-passo__ganho"><b>Ao concluir:</b> {p.ganho}</p>}
                        </div>
                        <VideoDoPasso codigo={p.codigo} titulo={info.titulo} url={videos.dados?.videos?.[p.codigo] ?? null}
                          lawchat={Boolean(lawchat)}
                          aoMudar={(url) => videos.setDados((antes) => {
                            const lista = { ...(antes?.videos ?? {}) };
                            if (url) lista[p.codigo] = url; else delete lista[p.codigo];
                            return { videos: lista };
                          })} />
                      </div>
                    )}
                    {!feito && minutos > 0 && <span className="lc-ob-tempo"><Clock aria-hidden /> {minutos} min</span>}
                  </div>
                  <div className="lc-ob-passo__acao">
                    {feito ? (p.codigo === "dados" || p.codigo === "crm"
                      ? <span style={{ display: "inline-flex", alignItems: "center", gap: 10 }}>
                          <span className="lc-ob-selo is-ok">Pronto</span>
                          <button type="button" onClick={() => resolver(p)}
                            style={{ background: "none", border: 0, padding: 0, font: "inherit", fontSize: 12, fontWeight: 600,
                              color: "#475467", textDecoration: "underline", textUnderlineOffset: 3, cursor: "pointer" }}>
                            {p.codigo === "dados" ? "Editar" : "Alterar"}</button>
                        </span>
                      : <span className="lc-ob-selo is-ok">{p.situacao === "nao_se_aplica" ? "Não se aplica" : "Pronto"}</span>)
                      : comEquipe ? <span className="lc-ob-selo">Com a equipe</span>
                        : travado ? <span className="lc-ob-selo">Depois do passo {antes.join(" e ")}</span>
                        : destino ? (
                          <button type="button" className={`lc-ob-btn lc-ob-btn--pequeno${atual ? " lc-ob-btn--verde" : ""}`} onClick={() => resolver(p)}>
                            {rotulo} {atual && <ArrowRight aria-hidden />}
                          </button>
                        ) : null}
                  </div>
                </li>
              );
            })}
          </ol>
        </section>

        <div className="lc-ob-lateral">
          <section className="lc-ob-cartao" aria-label="Do contrato à IA atendendo">
            <header className="lc-ob-cartao__cab">
              <div><h3>Do contrato à IA atendendo</h3><p>O caminho de quem acabou de entrar</p></div>
            </header>
            <ol className="lc-ob-tempo-linha">
              {linhaDoTempo.map((x) => (
                <li key={x.t} className={x.feito ? "is-feito" : undefined}>
                  <span className="ponto" aria-hidden />
                  <div><b>{x.t}</b><p className={x.aqui ? "is-aqui" : undefined}>{x.d}</p></div>
                </li>
              ))}
            </ol>
          </section>
          <section className="lc-ob-cartao lc-ob-ajuda" aria-label="Ajuda">
            <b>Travou em algum passo?</b>
            <p>A equipe LawChat acompanha a sua ativação e responde em horário comercial.</p>
            <a className="lc-ob-btn lc-ob-btn--zap" href={linkSuporte()} target="_blank" rel="noopener noreferrer">Chamar no WhatsApp</a>
            <button type="button" className="lc-ob-btn lc-ob-btn--borda" onClick={() => setAjuda(true)}><LifeBuoy aria-hidden /> Falar com o suporte</button>
          </section>
        </div>
      </div>

      <section className="lc-ob-cartao lc-ob-fantasma" aria-label="O seu dia vai aparecer aqui">
        <div><h3>O seu dia vai aparecer aqui</h3><p>Depois que um agente estiver no ar, estes números se enchem sozinhos.</p></div>
        <dl>{["Conversas hoje", "Leads qualificados", "Contratos no mês", "Resposta média"].map((l) => <div key={l}><dt>{l}</dt><dd>—</dd></div>)}</dl>
      </section>

      {popup === "crm" && <ModalCrmPasso aoFechar={() => setPopup(null)} aoSalvar={aoMudar} />}
      {popup === "dados" && <ModalDadosEscritorio aoFechar={() => setPopup(null)} aoSalvar={aoMudar} />}
      {popup === "roteiro" && <ModalEscolhaAudios aoFechar={() => setPopup(null)} />}
      {boasVindas && fonteBoasVindas && (
        <Modal titulo="Boas-vindas à LawChat" largura={880} aoFechar={() => setBoasVindas(false)}
          rodape={<><span className="sp" /><button type="button" className="btn pri" onClick={() => setBoasVindas(false)}>Fechar</button></>}>
          <div className="pp-video">
            {fonteBoasVindas.tipo === "arquivo"
              ? <video className="pp-video-tela" src={fonteBoasVindas.src} controls autoPlay playsInline />
              : fonteBoasVindas.tipo === "iframe"
                ? <iframe className="pp-video-tela" src={fonteBoasVindas.src} title="Vídeo de boas-vindas"
                    allow="autoplay; encrypted-media; picture-in-picture; fullscreen" allowFullScreen />
                : <a className="btn pri" href={fonteBoasVindas.src} target="_blank" rel="noreferrer">Assistir o vídeo</a>}
          </div>
        </Modal>
      )}
      {ajuda && (
        <Modal titulo="Falar com o suporte" aoFechar={() => setAjuda(false)}
          rodape={<><span className="sp" /><button type="button" className="btn pri" onClick={() => setAjuda(false)}>Entendi</button></>}>
          <div className="form">
            <p className="sec" style={{ margin: 0 }}>Fale com a equipe LawChat pelo WhatsApp <a href={linkSuporte()} target="_blank" rel="noopener noreferrer"><b>{WHATSAPP_SUPORTE_BONITO}</b></a>, em horário comercial. Diga em qual passo travou: a equipe vê a sua conta e ajuda a terminar.</p>
            <p className="sec" style={{ margin: 0 }}>Para colocar um agente no ar: <b>Apps</b> → <b>Biblioteca</b> → escolha o produto → <b>Ativar</b>. As conversas ficam no <b>Atendimento</b>.</p>
            <p className="sec" style={{ margin: 0 }}><b>Ctrl K</b> abre a busca de telas. <b>Ctrl B</b> recolhe o menu lateral.</p>
          </div>
        </Modal>
      )}
    </div>
  );
}
