// Painel inicial de quem terminou o guia do primeiro login (/guia) e ainda não tem agente no ar: faixa verde "Sua conta
// está pronta" + cartão escuro "Ative o seu primeiro agente de IA" ocupando a área (desenho: TELAS[13] de
// design-novo/jornada/guia-ativacao.html). E a faixa "Continuar o guia" para quem saiu do guia antes de terminar.
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { ArrowRight, Bot, Check, Compass, LifeBuoy, ListChecks, Play } from "lucide-react";
import { Modal, useCarregar } from "@/componentes/ui";
import { useSessao } from "@/sessao";
import { VideoDoPasso } from "./VideoDoPasso";
import "@/pages/guia.css";

export function ContaPronta({ nome, pronta = true }: { nome: string; pronta?: boolean }) {
  const navegar = useNavigate();
  const { lawchat } = useSessao();
  // O mesmo vídeo "Ativar o agente" dos Primeiros passos (código "produto"); a equipe LawChat troca o link na engrenagem.
  const videos = useCarregar<{ videos: Record<string, string> }>("/inicio/tutoriais-video", []);
  const [ajuda, setAjuda] = useState(false);
  return (
    <div className="guia g-pronta">
      <header className="g-pi-topo">
        <span className="g-ic-olho">Painel inicial</span>
        <h1>Olá{nome ? `, ${nome}` : ""}! Falta pouco para a IA atender.</h1>
        <p>Ative o primeiro agente e ele começa a responder os leads no WhatsApp do escritório, 24 horas por dia: faz a triagem,
          explica o serviço e leva o lead até o contrato.</p>
      </header>
      {pronta && <section className="g-pi-ok"><span className="g-pi-ok-ic"><Check size={22} /></span>
        <div><b>Sua conta está pronta, {nome}!</b><span>WhatsApp conectado, CRM, etiquetas, equipe da IA e dados do escritório. O menu inteiro está liberado.</span></div></section>}
      <section className="g-pi-cta">
        <div className="g-pi-cta-txt"><span className="g-ic-olho">Próximo passo</span><h2>Ative o seu primeiro agente de IA</h2>
          <p>Escolha na Biblioteca o benefício que mais chega no seu WhatsApp. A ativação é guiada, passo a passo: identidade, áudios, conteúdo, contrato, teste e ligar.</p>
          <div className="g-pi-meta"><span>⏱ uns 20 minutos</span><span>🧪 testa antes de ligar</span><span>⏸ dá para parar e voltar</span></div>
          <button type="button" className="g-btn g-verde" onClick={() => navegar("/biblioteca")}><Bot size={16} />Ativar primeiro agente <ArrowRight size={16} /></button>
        </div>
        <div className="g-pi-cta-ag" aria-hidden>{["🦺", "👵", "♿", "🧩"].map((i) => <span key={i}>{i}</span>)}</div>
      </section>

      <div className="g-pi-duas">
        <section className="g-pi-cartao">
          <div className="g-pi-cab"><Play size={16} /><div><b>Veja como ativar o agente</b><span>Um vídeo curto com a ativação do começo ao fim.</span></div></div>
          <VideoDoPasso codigo="produto" titulo="Ativar o agente" grande url={videos.dados?.videos?.produto ?? null} lawchat={Boolean(lawchat)}
            aoMudar={(url) => videos.setDados((antes) => {
              const lista = { ...(antes?.videos ?? {}) };
              if (url) lista.produto = url; else delete lista.produto;
              return { videos: lista };
            })} />
        </section>
        <div className="g-pi-col">
          <section className="g-pi-cartao">
            <div className="g-pi-cab"><ListChecks size={16} /><div><b>Como é a ativação</b><span>Seis passos, um por vez. O que você faz fica guardado.</span></div></div>
            <ol className="g-pi-passos">
              {PASSOS_ATIVACAO.map(([t, d], i) => (
                <li key={t}><span className="g-pi-n">{i + 1}</span><div><b>{t}</b><small>{d}</small></div></li>
              ))}
            </ol>
          </section>
          <section className="g-pi-cartao g-pi-ajuda">
            <div><b>Travou em algum passo?</b><span>A equipe LawChat acompanha a sua ativação e responde em horário comercial.</span></div>
            <button type="button" className="g-btn g-borda g-peq" onClick={() => setAjuda(true)}><LifeBuoy size={14} />Falar com o suporte</button>
          </section>
        </div>
      </div>

      <section className="g-pi-cartao g-pi-fantasma" aria-label="O seu dia vai aparecer aqui">
        <div><b>O seu dia vai aparecer aqui</b><span>Depois que o agente estiver no ar, estes números se enchem sozinhos.</span></div>
        <dl>{["Conversas hoje", "Leads qualificados", "Contratos no mês", "Resposta média"].map((l) => <div key={l}><dt>{l}</dt><dd>—</dd></div>)}</dl>
      </section>

      {ajuda && (
        <Modal titulo="Falar com o suporte" aoFechar={() => setAjuda(false)}
          rodape={<><span className="sp" /><button type="button" className="btn pri" onClick={() => setAjuda(false)}>Entendi</button></>}>
          <div className="form">
            <p className="sec" style={{ margin: 0 }}>Fale com a equipe LawChat pelo mesmo WhatsApp de sempre, em horário comercial. Diga em qual passo travou: a equipe vê a sua conta e ajuda a terminar.</p>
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
  ["Testar", "Converse com o agente pelo seu celular"],
  ["Ligar", "O agente passa a atender os leads"],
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
