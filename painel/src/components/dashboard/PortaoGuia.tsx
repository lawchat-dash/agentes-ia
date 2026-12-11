// Portão do guia do primeiro login: enquanto o guia (/guia) não termina (conta nova, com ou sem agente), o painel
// fica BLOQUEADO (pedido do dono, 07/12). Ao abrir, vai direto para o guia; quem saiu dele ("Continuar depois") vê o
// painel apagado atrás da caixa "Que bom te ver de novo", só com o botão de continuar (desenho A-guia-pausado-parou-na-03).
// A equipe LawChat (admin) não é travada, e quem não gere a conta (atendente) também não.
import { useEffect, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Navigate, useNavigate } from "react-router-dom";
import { ArrowRight, RotateCcw } from "lucide-react";
import { api } from "@/api";
import { useSessao } from "@/sessao";
import { guiaSessao, type SituacaoGuia } from "@/lib/guiaSessao";
import "@/pages/guia.css";

const NOMES = ["Boas-vindas", "Como funciona", "WhatsApp", "CRM, etiquetas e equipe", "Dados do escritório"];
const PROXIMO = ["ver as boas-vindas", "entender como funciona", "conectar o número do WhatsApp", "criar o CRM, as etiquetas e a equipe da IA",
  "preencher os dados do escritório"];

export function PortaoGuia({ children }: { children: ReactNode }) {
  const { eu, admin, podeGerir, escritorio } = useSessao();
  const navegar = useNavigate();
  const deveOlhar = !!escritorio && podeGerir && !admin;
  const [guia, setGuia] = useState<SituacaoGuia | null>(null);
  const [lido, setLido] = useState(!deveOlhar || guiaSessao.liberado);

  useEffect(() => {
    if (!deveOlhar || guiaSessao.liberado) { setLido(true); return; }
    let vivo = true;
    api<SituacaoGuia>("/guia").then((g) => { if (vivo) { setGuia(g); setLido(true); } })
      .catch(() => { if (vivo) setLido(true); });   // sem resposta: não trava ninguém
    return () => { vivo = false; };
  }, [deveOlhar, escritorio]);

  if (!lido) return null;
  // 11/12 (dono): toda conta nova passa pelo guia, mesmo com agente já ativado pela equipe LawChat (o servidor decide em
  // "obrigatorio"; conta antiga só trava sem nenhum agente). Sem o campo (servidor antigo): a regra de antes.
  const travado = deveOlhar && !!guia && !guia.concluido && (guia.obrigatorio
    ?? (guia.situacao?.agentes_total ?? guia.situacao?.agentes_ativos ?? 0) === 0);
  if (!travado) { if (guia) guiaSessao.liberado = true; return <>{children}</>; }
  if (!guiaSessao.mostrou) return <Navigate to="/guia" replace />;

  const etapa = Math.min(Math.max(guia!.etapa || 1, 1), 5);
  const feitas = etapa - 1;
  const nome = (eu?.nome ?? "").split(" ")[0];
  return (
    <div style={{ position: "relative" }}>
      <div aria-hidden style={{ filter: "blur(6px)", pointerEvents: "none", userSelect: "none", opacity: .6 }}>{children}</div>
      {/* No body (portal): a página tem transformação da animação de entrada, que tiraria o "fixed" do lugar. */}
      {createPortal(<div className="guia">
        <div className="g-modal" role="dialog" aria-modal="true" aria-label="Continuar o guia">
          <div className="g-mp-fundo" />
          <div className="g-mp-caixa">
            <span className="g-mp-ico" style={{ background: "#E6F5EB", color: "#00852A" }}><RotateCcw size={22} /></span>
            <h3>Que bom te ver de novo{nome ? `, ${nome}` : ""}!</h3>
            <p>Você parou na etapa <b>{String(etapa).padStart(2, "0")} · {NOMES[etapa - 1]}</b>. O próximo passo é <b>{PROXIMO[etapa - 1]}</b>.
              O painel fica liberado assim que o guia terminar.</p>
            <div style={{ height: 8, borderRadius: 99, background: "#E8EEEA", overflow: "hidden", marginTop: 14 }}>
              <div style={{ width: `${(feitas / 5) * 100}%`, height: "100%", background: "linear-gradient(90deg,#14C949,#00A32C)", borderRadius: 99 }} />
            </div>
            <p style={{ fontSize: 12.5, marginTop: 8, color: "var(--ink-3)" }}>{feitas} de 5 etapas concluídas</p>
            <div className="g-mp-botoes">
              <button type="button" className="g-btn g-verde" onClick={() => navegar("/guia")}>Continuar de onde parei <ArrowRight size={16} /></button>
            </div>
          </div>
        </div>
      </div>, document.body)}
    </div>
  );
}
