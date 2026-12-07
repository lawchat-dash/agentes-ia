// Painel inicial de quem terminou o guia do primeiro login (/guia) e ainda não tem agente no ar: faixa verde "Sua conta
// está pronta" + cartão escuro "Ative o seu primeiro agente de IA" ocupando a área (desenho: TELAS[13] de
// design-novo/jornada/guia-ativacao.html). E a faixa "Continuar o guia" para quem saiu do guia antes de terminar.
import { useNavigate } from "react-router-dom";
import { ArrowRight, Bot, Check, Compass } from "lucide-react";
import "@/pages/guia.css";

export function ContaPronta({ nome, pronta = true }: { nome: string; pronta?: boolean }) {
  const navegar = useNavigate();
  return (
    <div className="guia g-pronta">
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
    </div>
  );
}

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
