import { useEffect, useRef, type ReactNode } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { ChevronLeft } from "lucide-react";
import iconeLawChat from "@/assets/lawchat-icone.svg";
import { registrarTela, telaDoCelular, voltarUmaTela } from "./telas";
import { BotaoAmpliar, TopoDaConversa } from "./TopoDaConversa";
import { sairDaTelaCheia, useTelaCheia } from "@/lib/telaCheia";

/**
 * Topo do celular: Voltar (ou a marca, na primeira tela de cada aba), o nome da tela e no máximo dois botões.
 * O nome aparece quando o título grande da página sai de vista, como no iPhone; tela sem título mostra sempre.
 * `conta`: a equipe LawChat está na conta de um cliente. A faixa amarela fica à vista o tempo todo, para nunca esquecer.
 * `inicio`: o que vai no lugar da marca na primeira tela de cada aba (a equipe LawChat tem ali o Superadmin).
 */
export function TopoCelular({ conta, superadmin, aoSairDaConta, inicio, acoes }: {
  conta: string | null; superadmin: boolean; aoSairDaConta: () => void; inicio?: ReactNode; acoes: ReactNode;
}) {
  const { pathname, search } = useLocation();
  const navegar = useNavigate();
  const tela = telaDoCelular(pathname);
  const topo = useRef<HTMLElement>(null);
  // Atendimento: as abas da supervisão sobem para a linha do topo; com a conversa em tela cheia, sobra só a linha dela.
  const noAtendimento = /^\/atendimento\/?$/.test(pathname);
  const cheia = useTelaCheia();
  const conversa = noAtendimento ? cheia : null;
  useEffect(() => { if (!noAtendimento) sairDaTelaCheia(); }, [noAtendimento]);
  useEffect(() => {
    const raiz = document.documentElement.classList;
    raiz.toggle("conversa-cheia", Boolean(conversa));
    raiz.toggle("no-atendimento", noAtendimento && !conversa);
    return () => raiz.remove("conversa-cheia", "no-atendimento");
  }, [conversa, noAtendimento]);

  useEffect(() => { registrarTela(pathname + search); }, [pathname, search]);

  useEffect(() => {
    const el = topo.current;
    const rolagem = document.querySelector<HTMLElement>(".lc-conteudo > .scroll");
    if (!el || !rolagem) return;
    let quadro = 0;
    const conferir = () => {
      quadro = 0;
      const r = rolagem.querySelector("h1")?.getBoundingClientRect();
      // altura > 12: há telas com o título só para leitor de tela (1 px)
      const tituloAVista = Boolean(r && r.height > 12 && r.bottom > el.getBoundingClientRect().bottom + 6 && r.top < window.innerHeight / 2);
      el.classList.toggle("com-titulo", !tituloAVista);
      el.classList.toggle("rolou", rolagem.scrollTop > 4);
    };
    const pedir = () => { if (!quadro) quadro = requestAnimationFrame(conferir); };
    rolagem.addEventListener("scroll", pedir, { passive: true });
    const mudou = new MutationObserver(pedir);                 // a tela carrega depois: o título aparece mais tarde
    mudou.observe(rolagem, { childList: true, subtree: true });
    pedir();
    return () => { cancelAnimationFrame(quadro); mudou.disconnect(); rolagem.removeEventListener("scroll", pedir); };
  }, [pathname, conversa]);

  // A cor da barra do sistema acompanha o topo (o iPhone novo tira a cor do que está preso na borda; o Android, desta etiqueta).
  useEffect(() => {
    const cor = document.querySelector<HTMLMetaElement>('meta[name="theme-color"]');
    if (!cor) return;
    const antes = cor.content;
    const estilo = getComputedStyle(document.documentElement);
    cor.content = conta ? "#FACC15" : estilo.getPropertyValue(conversa ? "--surface" : "--bg").trim() || antes;
    return () => { cor.content = antes; };
  }, [conta, conversa]);

  if (conversa) return <header ref={topo} className="cel-topo"><TopoDaConversa nome={conversa.nome} conta={conta} /></header>;
  return (
    <header ref={topo} className="cel-topo com-titulo">
      {conta && (
        <button type="button" className="cel-conta" onClick={aoSairDaConta}>
          <span>Conta de <b>{conta}</b></span><em>Sair</em>
        </button>
      )}
      <div className="cel-topo-linha">
        <div className="cel-topo-lado">
          {tela.acima
            ? <button type="button" className="cel-topo-bt" onClick={() => voltarUmaTela(navegar, pathname)} aria-label="Voltar"><ChevronLeft aria-hidden /></button>
            : inicio || <img src={iconeLawChat} alt="" className="cel-topo-marca" />}
        </div>
        <div className="cel-topo-tit">{superadmin && <small>Superadmin</small>}<b>{tela.nome}</b></div>
        <div className="cel-topo-lado fim">{noAtendimento && <BotaoAmpliar />}{acoes}</div>
      </div>
    </header>
  );
}
