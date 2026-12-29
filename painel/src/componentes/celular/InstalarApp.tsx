import { useState } from "react";
import { ChevronRight, MoreVertical, Share, SquarePlus } from "lucide-react";
import { eIPhone, noAplicativo } from "@/lib/celular";
import { instalarDireto, useAcabouDeInstalar } from "@/lib/instalar";
import icone from "@/assets/lawchat-icone.svg";
import { Folha } from "./Folha";

const ehSafari = () => !/CriOS|FxiOS|EdgiOS|OPiOS|Instagram|FBAN|FBAV|WhatsApp/i.test(navigator.userAgent);

/** Linha do "Mais": colocar o painel na tela inicial. Some quando já está aberto como aplicativo. */
export function InstalarApp() {
  const [passos, setPassos] = useState(false);
  const instalado = useAcabouDeInstalar();
  if (noAplicativo() || instalado) return null;
  const iphone = eIPhone();
  const tocar = async () => { if (iphone || !(await instalarDireto())) setPassos(true); };
  return (
    <section className="cel-grupo">
      <ul><li>
        <button type="button" className="cel-linha cel-instalar" onClick={() => void tocar()}>
          <img src={icone} alt="" /><span className="cel-linha-t">Colocar na tela inicial<small>Abre como aplicativo, em tela cheia</small></span><ChevronRight className="cel-linha-seta" aria-hidden />
        </button>
      </li></ul>
      <Folha aberta={passos} aoFechar={() => setPassos(false)} titulo="Colocar na tela inicial"
        rodape={<button type="button" className="btn pri" onClick={() => setPassos(false)}>Entendi</button>}>
        <ol className="cel-passos">
          {iphone ? <>
            <li><span><Share aria-hidden /></span><p>Toque em <b>Compartilhar</b>{ehSafari() ? ", na barra do Safari" : ", ao lado do endereço"}.</p></li>
            <li><span><SquarePlus aria-hidden /></span><p>Role a lista e toque em <b>Adicionar à Tela de Início</b>.</p></li>
            <li><span><img src={icone} alt="" /></span><p>Deixe <b>Abrir como App da Web</b> ligado e toque em <b>Adicionar</b>.</p></li>
          </> : <>
            <li><span><MoreVertical aria-hidden /></span><p>Abra o menu do navegador, os <b>três pontinhos</b>.</p></li>
            <li><span><SquarePlus aria-hidden /></span><p>Toque em <b>Adicionar à tela inicial</b> ou <b>Instalar app</b>.</p></li>
            <li><span><img src={icone} alt="" /></span><p>Confirme em <b>Instalar</b>. O ícone aparece junto dos outros aplicativos.</p></li>
          </>}
        </ol>
        <p className="cel-nota">Na primeira vez que abrir pelo ícone, entre com seu e-mail e sua senha.</p>
      </Folha>
    </section>
  );
}
