import ProductConfigurator from "@/components/agent/ProductConfigurator";

/**
 * Ativação GUIADA do agente (6 passos: Identidade, Áudios, Conteúdo, Contrato, Follow-up, Ligar), rota /guia/ativar/:slug.
 * O mesmo ProductConfigurator do /ativar/:slug (mesmo estado, rascunho e tela de Conteúdo), com a casca do guia.
 * O agente nasce em modo teste ao sair do Contrato e só liga para os leads no último passo.
 */
const AtivarGuiado = () => <ProductConfigurator mode="create" variante="guia" />;

export default AtivarGuiado;
