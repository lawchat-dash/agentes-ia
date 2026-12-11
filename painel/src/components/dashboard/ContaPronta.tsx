// Painel inicial de quem terminou o guia do primeiro login (/guia) e ainda não tem agente no ar: faixa verde "Sua conta
// está pronta" + cartão escuro "Ative o seu primeiro agente de IA" ocupando a área (desenho: TELAS[13] de
// design-novo/jornada/guia-ativacao.html). E a faixa "Continuar o guia" para quem saiu do guia antes de terminar.
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { ArrowRight, Bot, Check, Compass, LifeBuoy, ListChecks, Play } from "lucide-react";
import { Modal, useCarregar } from "@/componentes/ui";
import { useSessao } from "@/sessao";
import { VideoDoPasso } from "./VideoDoPasso";
import { PASSOS as PASSOS_ATIV, useAtivacoesPendentes } from "./ContinuarAtivacao";
import { WHATSAPP_SUPORTE_BONITO, linkSuporte } from "@/lib/suporte";

/** Logo do WhatsApp (glifo cheio). */
function LogoZap() {
  return (
    <svg viewBox="0 0 24 24" width="15" height="15" fill="currentColor" aria-hidden>
      <path d="M17.47 14.38c-.3-.15-1.76-.87-2.03-.97-.27-.1-.47-.15-.67.15-.2.3-.77.97-.94 1.16-.17.2-.35.22-.64.08-.3-.15-1.26-.46-2.39-1.48-.88-.79-1.48-1.76-1.65-2.06-.17-.3-.02-.46.13-.6.13-.14.3-.35.45-.52.15-.17.2-.3.3-.5.1-.2.05-.37-.03-.52-.07-.15-.67-1.61-.92-2.2-.24-.58-.49-.5-.67-.51h-.57c-.2 0-.52.07-.79.37-.27.3-1.04 1.02-1.04 2.48 0 1.46 1.07 2.88 1.21 3.07.15.2 2.1 3.2 5.08 4.49.71.31 1.26.49 1.7.63.71.23 1.36.2 1.87.12.57-.09 1.76-.72 2-1.41.25-.7.25-1.29.17-1.41-.07-.13-.27-.2-.57-.35zM12.05 21.8h-.01a9.8 9.8 0 0 1-5-1.37l-.36-.21-3.72.98 1-3.63-.24-.37a9.82 9.82 0 0 1-1.5-5.22c0-5.43 4.42-9.85 9.86-9.85 2.63 0 5.1 1.03 6.96 2.89a9.78 9.78 0 0 1 2.88 6.97c0 5.43-4.42 9.85-9.85 9.85zm8.38-18.23A11.77 11.77 0 0 0 12.05.1C5.5.1.17 5.43.17 11.97c0 2.1.55 4.14 1.59 5.94L.07 24l6.25-1.64a11.86 11.86 0 0 0 5.72 1.46h.01c6.55 0 11.88-5.33 11.88-11.88 0-3.17-1.24-6.16-3.48-8.4z" />
    </svg>
  );
}
import "@/pages/guia.css";

export function ContaPronta({ nome, pronta = true }: { nome: string; pronta?: boolean }) {
  const navegar = useNavigate();
  const { lawchat } = useSessao();
  // O mesmo vídeo "Ativar o agente" dos Primeiros passos (código "produto"); a equipe LawChat troca o link na engrenagem.
  const videos = useCarregar<{ videos: Record<string, string> }>("/inicio/tutoriais-video", []);
  const [ajuda, setAjuda] = useState(false);
  // Primeiro agente com a ativação pela metade (pedido do dono, 10/12): o próprio cartão vira o "continuar de onde parei"
  // (a faixa "Continue a ativação" do topo fica só a partir do 2º produto).
  const pendente = useAtivacoesPendentes()[0] ?? null;
  return (
    <div className="guia g-pronta">
      <header className="g-pi-topo">
        <span className="g-ic-olho">Painel inicial</span>
        <h1>Olá{nome ? `, ${nome}` : ""}! Falta pouco para a IA atender.</h1>
        <p>Ative o primeiro agente e ele começa a responder os leads no WhatsApp do escritório, 24 horas por dia: faz a triagem,
          explica o serviço e leva o lead até o contrato.</p>
      </header>
      {pronta && <section className="g-pi-ok"><span className="g-pi-ok-ic"><Check size={22} /></span>
        <div className="g-pi-ok-txt"><span className="g-pi-ok-olho">Guia concluído 🎉</span>
          <b>Parabéns{nome ? `, ${nome}` : ""}! A sua conta está preparada.</b>
          <span>Agora falta só um passo: ativar o agente. O menu inteiro já está liberado.</span>
          <ul className="g-pi-ok-itens">
            {["WhatsApp conectado", "CRM criado", "Etiquetas e equipe da IA", "Dados do escritório"].map((t) => <li key={t}><Check size={13} />{t}</li>)}
          </ul></div></section>}
      <section className="g-pi-cta">
        {pendente ? (
          <div className="g-pi-cta-txt"><span className="g-ic-olho">Continue a ativação</span>
            <h2>{pendente.produto}{pendente.agente && pendente.agente !== pendente.produto ? ` · ${pendente.agente}` : ""}</h2>
            <p>{pendente.passo === 6 ? <>O agente já foi criado em modo teste. <b>Falta só ligar.</b></> : <>Você parou no <b>Passo {pendente.passo} · {PASSOS_ATIV[pendente.passo - 1]}</b>. Está tudo guardado: continue de onde parou.</>}</p>
            <div className="g-pi-meta">{PASSOS_ATIV.map((n, i) => <span key={n}>{i + 1 < pendente.passo ? "✓" : i + 1 === pendente.passo ? "▶" : "○"} {n}</span>)}</div>
            <button type="button" className="g-btn g-verde" onClick={() => navegar(`/guia/ativar/${pendente.slug}`)}><Bot size={16} />{pendente.passo === 6 ? "Ir para ligar" : "Continuar de onde parei"} <ArrowRight size={16} /></button>
          </div>
        ) : (
          <div className="g-pi-cta-txt"><span className="g-ic-olho">Próximo passo</span><h2>Ative o seu primeiro agente de IA</h2>
            <p>Escolha na Biblioteca o benefício que mais chega no seu WhatsApp. A ativação é guiada, passo a passo: identidade, áudios, conteúdo, contrato, follow-up e ligar.</p>
            <div className="g-pi-meta"><span>⏱ uns 20 minutos</span><span>🧪 dá para testar antes de ligar</span><span>⏸ dá para parar e voltar</span></div>
            <button type="button" className="g-btn g-verde" onClick={() => navegar("/biblioteca")}><Bot size={16} />Ativar primeiro agente <ArrowRight size={16} /></button>
          </div>
        )}
        <div className="g-pi-cta-ag" aria-hidden>{["🦺", "👵", "♿", "🧩"].map((i) => <span key={i}>{i}</span>)}</div>
      </section>

      <div className="g-pi-duas">
        <div className="g-pi-col">
        <section className="g-pi-cartao">
          <div className="g-pi-cab"><Play size={16} /><div><b>Veja como ativar o agente</b><span>Um vídeo curto com a ativação do começo ao fim.</span></div></div>
          <VideoDoPasso codigo="produto" titulo="Ativar o agente" grande url={videos.dados?.videos?.produto ?? null} lawchat={Boolean(lawchat)}
            aoMudar={(url) => videos.setDados((antes) => {
              const lista = { ...(antes?.videos ?? {}) };
              if (url) lista.produto = url; else delete lista.produto;
              return { videos: lista };
            })} />
        </section>
        </div>
        <div className="g-pi-col">
          <section className="g-pi-cartao">
            <div className="g-pi-cab"><ListChecks size={16} /><div><b>Como é a ativação</b><span>Seis passos, um por vez. O que você faz fica guardado.</span></div></div>
            <ol className="g-pi-passos">
              {PASSOS_ATIVACAO.map(([t, d], i) => (
                <li key={t}><span className="g-pi-n">{i + 1}</span><div><b>{t}</b><small>{d}</small></div></li>
              ))}
            </ol>
          </section>
        </div>
      </div>
      <section className="g-pi-cartao g-pi-ajuda g-pi-ajuda-linha">
            <div><b>Travou em algum passo?</b><span>A equipe LawChat acompanha a sua ativação e responde em horário comercial.</span></div>
            <div className="g-pi-ajuda-bt">
              <a className="g-btn g-zap g-peq" href={linkSuporte()} target="_blank" rel="noopener noreferrer"><LogoZap />Chamar no WhatsApp</a>
              <button type="button" className="g-btn g-borda g-peq" onClick={() => setAjuda(true)}><LifeBuoy size={14} />Outras formas</button>
            </div>
          </section>


      {ajuda && (
        <Modal titulo="Falar com o suporte" aoFechar={() => setAjuda(false)}
          rodape={<><span className="sp" /><button type="button" className="btn pri" onClick={() => setAjuda(false)}>Entendi</button></>}>
          <div className="form">
            <p className="sec" style={{ margin: 0 }}>Fale com a equipe LawChat pelo WhatsApp <a href={linkSuporte()} target="_blank" rel="noopener noreferrer"><b>{WHATSAPP_SUPORTE_BONITO}</b></a>, em horário comercial. Diga em qual passo travou: a equipe vê a sua conta e ajuda a terminar.</p>
            <p className="sec" style={{ margin: 0 }}>Para colocar um agente no ar: <b>Apps</b> → <b>Biblioteca</b> → escolha o produto → <b>Ativar produto</b>.</p>
          </div>
        </Modal>
      )}
    </div>
  );
}

const PASSOS_ATIVACAO: [string, string][] = [
  ["Identidade", "Nome do agente, número e como ele atende"],
  ["Áudios", "Voz pronta da IA ou gravada pela equipe"],
  ["Conteúdo", "Já vem pronto; confira os dados do escritório"],
  ["Contrato", "Conecte a ZapSign e escolha o modelo"],
  ["Follow-up", "Já vem ligado; confira os lembretes"],
  ["Ligar", "O agente passa a atender os leads (dá para testar antes pelo celular)"],
];

export function FaixaContinuarGuia() {
  const navegar = useNavigate();
  return (
    <section className="guia g-faixa-guia">
      <span className="g-pf-ico"><Compass size={20} /></span>
      <div><b>O guia de ativação está esperando você</b><span>Ele continua exatamente de onde você parou: WhatsApp, CRM e dados do escritório.</span></div>
      <button type="button" className="g-btn g-verde g-peq" onClick={() => navegar("/guia")}>Continuar o guia <ArrowRight size={14} /></button>
    </section>
  );
}
