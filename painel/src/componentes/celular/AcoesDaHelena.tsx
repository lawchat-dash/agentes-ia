import { useState } from "react";
import { Ellipsis, ExternalLink, RefreshCw } from "lucide-react";
import { toast } from "sonner";
import { abrirEmJanela, recarregarLawChat, useTelaLawChat } from "../camadaLawChat";
import { Folha } from "./Folha";

/**
 * Celular, telas da LawChat (Atendimento, CRM, ajustes): recarregar e abrir fora do painel. No aplicativo da tela inicial
 * não existe o recarregar do navegador, e a tela pode ficar parada depois de um tempo com o aparelho no bolso.
 */
export function AcoesDaHelena() {
  const tela = useTelaLawChat();
  const [aberta, setAberta] = useState(false);
  const [abrindo, setAbrindo] = useState(false);
  if (!tela) return null;
  const fora = async () => {
    setAbrindo(true);
    try { await abrirEmJanela(tela.codigo); setAberta(false); } catch (e) { toast.error((e as Error).message); } finally { setAbrindo(false); }
  };
  return (
    <>
      <button type="button" className="cel-topo-bt" onClick={() => setAberta(true)} aria-label="Opções desta tela" aria-haspopup="dialog"><Ellipsis aria-hidden /></button>
      <Folha aberta={aberta} aoFechar={() => setAberta(false)} titulo={tela.titulo}>
        <section className="cel-grupo">
          <ul>
            <li><button type="button" className="cel-linha" onClick={() => { setAberta(false); recarregarLawChat(tela.codigo); }}>
              <span className="cel-linha-ic"><RefreshCw aria-hidden /></span><span className="cel-linha-t">Recarregar</span>
            </button></li>
            <li><button type="button" className="cel-linha" disabled={abrindo} onClick={() => void fora()}>
              <span className="cel-linha-ic"><ExternalLink aria-hidden /></span><span className="cel-linha-t">{abrindo ? "Abrindo…" : "Abrir fora do painel"}</span>
            </button></li>
          </ul>
          <p className="cel-nota">Use se a tela ficar parada ou em branco, ou se as mensagens novas não aparecerem sozinhas.</p>
        </section>
      </Folha>
    </>
  );
}
