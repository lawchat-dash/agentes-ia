// Porta de entrada do site: escolhe entre o painel e as páginas avulsas (sem login) e baixa só a que vai abrir. Quem lê o
// QR code de gravação no celular não baixa mais o painel inteiro.
import { StrictMode, Suspense } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";
import { Toaster } from "@/components/ui/sonner";
import "./estilo.css";
import "./estilo-celular.css";
import { prepararCelular } from "@/lib/celular";
import { prepararInstalacao } from "@/lib/instalar";
import { acompanharVersaoNova } from "@/lib/versaoNova";
import { guardarArquivosNoAparelho } from "@/lib/arquivosNoAparelho";
import { api } from "./api";
import "@/lib/brilhoBotoes";   // brilho dos botões da gravação pelo celular (o painel o traz pela Estrutura)
import { CaixaDeErroDaTela, lazy } from "./componentes/telaSobDemanda";

// Depois de um deploy, uma aba aberta antes ainda pede os arquivos da versão antiga (que não existem mais) ao abrir
// uma tela: a página ficava em branco. Quando isso acontece, recarrega uma vez para pegar a versão nova.
function recarregarParaVersaoNova() {
  try {
    const ultima = Number(sessionStorage.getItem("agentesia_recarga_versao") || 0);
    if (Date.now() - ultima < 30_000) return false;
    sessionStorage.setItem("agentesia_recarga_versao", String(Date.now()));
  } catch { /* sem sessionStorage: recarrega mesmo assim */ }
  window.location.reload();
  return true;
}
window.addEventListener("vite:preloadError", (e) => { if (recarregarParaVersaoNova()) e.preventDefault(); });

const naPonte = window.location.pathname.replace(/\/+$/, "") === "/controle-ia/ponte";
// Central de ajuda pública (sem login), em /ajuda: tela própria, carregada à parte.
const naAjuda = /^\/ajuda(\/|$)/.test(window.location.pathname);
// Gravar o roteiro pelo celular (link do QR code), sem login: tela própria, sem o menu do painel.
const naGravacao = /^\/g\/[^/]+/.test(window.location.pathname);
const GravarCelular = lazy(() => import("./pages/GravarCelular"));
// Página-ponte do app "Controle da IA" na plataforma de atendimento: pública (usa o login do painel, se houver), sem menu.
const PonteControleIA = lazy(() => import("./componentes/PonteControleIA"));
const CentralAjuda = lazy(() => import("./ajuda/CentralAjuda"));
const Painel = lazy(() => import("./main"));

prepararInstalacao();
acompanharVersaoNova();
prepararCelular();      // antes de desenhar: a primeira tela já nasce no formato certo
guardarArquivosNoAparelho();
// Quem está logado é perguntado já, junto com o arquivo do painel: a sessão (sessao.tsx) aproveita o mesmo pedido.
if (!naPonte && !naAjuda && !naGravacao && !new URLSearchParams(window.location.search).has("escritorio")) void api("/eu").catch(() => undefined);

createRoot(document.getElementById("raiz")!).render(
  <StrictMode>
    <CaixaDeErroDaTela chave="entrada">
      <Suspense fallback={null}>
        {naGravacao ? <><GravarCelular /><Toaster position="top-center" closeButton /></>
          : naPonte ? <PonteControleIA />
          : naAjuda ? <CentralAjuda />
          : <Painel />}
      </Suspense>
    </CaixaDeErroDaTela>
  </StrictMode>,
);
