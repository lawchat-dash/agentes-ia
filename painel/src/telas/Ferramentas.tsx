import { type CSSProperties, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { ArrowRight, BellRing, CalendarClock, Library, Lock } from "lucide-react";
import { Cabecalho } from "../componentes/ui";
import SpotlightCard from "@/components/reactbits/SpotlightCard";
import "../estilo-ferramentas.css";

/** Ferramentas: recursos extras dos agentes num lugar só. */
export function TelaFerramentas() {
  const navegar = useNavigate();
  return (
    <>
      <Cabecalho eyebrow="Recursos extras" titulo="Ferramentas"
        texto="Recursos extras para potencializar seus agentes: avisos, mídias e mensagens agendadas num só lugar." />
      <div className="fer-grade">
        {/* Central de notificações e Avisos no WhatsApp num cartão só (dono, 11/12): os avisos ficam dentro da central. */}
        <Cartao icone={<BellRing />} cor="#00A32C" titulo="Central de notificações" novo onClick={() => navegar("/ferramentas/notificacoes")}
          texto="Acompanhe ao vivo o que acontece com os leads (qualificados, contratos, quem precisa da equipe) e escolha o que avisar no WhatsApp." />
        <Cartao icone={<Library />} cor="#7C3AED" titulo="Biblioteca de Mídia" onClick={() => navegar("/ferramentas/midia")}
          texto="Áudios, vídeos e imagens num só lugar, prontos para inserir nos prompts dos agentes." />
        {/* Mensagem Agendada (dono, 16/12): toda a configuração fica aqui; em Relatórios só o acompanhamento. */}
        <Cartao icone={<CalendarClock />} cor="#2563EB" titulo="Mensagens agendadas" novo onClick={() => navegar("/ferramentas/mensagens-agendadas")}
          texto="Sequências que saem sozinhas, com etiqueta e parada quando o contato responde. Agende texto, áudio, imagem, documento ou modelo aprovado, com ou sem IA." />
        {/* "Roteiros de gravação" saiu (pedido do dono, 08/12): o roteiro fica só dentro do produto, na ativação
            (passo Áudios) e no editor do agente. */}
        {/* Resumo de contrato foi para dentro do produto (edição › Contrato), ligado por padrão (dono, 11/12). */}
      </div>
    </>
  );
}

function Cartao({ icone, cor, titulo, texto, emBreve = false, novo = false, onClick }: {
  icone: ReactNode; cor: string; titulo: string; texto: string; emBreve?: boolean; novo?: boolean; onClick?: () => void;
}) {
  return (
    // Luz que segue o cursor dentro do cartão (SpotlightCard do React Bits), em verde bem suave.
    <SpotlightCard theme="light" className="fer-spot" spotlightColor="rgba(0, 188, 51, 0.55)" intensity={0.5} spotlightSize={260}
      borderGlow={0.5} flare={false}>
    <button type="button" className="fer-card" disabled={emBreve} onClick={onClick} style={{ "--fer-cor": cor } as CSSProperties}>
      <div className="fer-topo">
        <span className="fer-ic" aria-hidden>{icone}</span>
        {emBreve ? <span className="chip"><Lock size={11} /> Em breve</span>
          : novo ? <span className="chip fer-novo">Novo</span>
          : <span className="chip ok"><span className="d" /> Disponível</span>}
      </div>
      <b>{titulo}</b>
      <p>{texto}</p>
      <span className="fer-rodape">
        {emBreve ? "Em breve" : "Abrir"}
        {!emBreve && <ArrowRight aria-hidden />}
      </span>
    </button>
    </SpotlightCard>
  );
}
