import { useEffect, useLayoutEffect, useRef, type RefObject } from "react";
import { useLocation, useNavigationType } from "react-router-dom";
import { profundidade } from "./telas";

/**
 * Troca de tela no celular: entra deslizando no sentido certo (para dentro, da direita; de volta, da esquerda), começa do
 * alto e, voltando, reabre no ponto da página em que a pessoa estava. No computador não faz nada.
 */
export function useTrocaDeTela(pagina: RefObject<HTMLElement>, celular: boolean) {
  const { pathname, state } = useLocation();
  const tipo = useNavigationType();
  const antes = useRef(pathname);
  const rolagens = useRef(new Map<string, number>());

  useEffect(() => {
    const rolagem = pagina.current?.parentElement;
    if (!celular || !rolagem) return;
    const guardar = () => rolagens.current.set(pathname, rolagem.scrollTop);
    rolagem.addEventListener("scroll", guardar, { passive: true });
    return () => rolagem.removeEventListener("scroll", guardar);
  }, [celular, pathname, pagina]);

  useLayoutEffect(() => {
    const de = antes.current;
    antes.current = pathname;
    const el = pagina.current;
    const rolagem = el?.parentElement;
    if (!celular || !el || !rolagem || de === pathname) return;

    if (!el.classList.contains("page-lawchat") && !window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      const sentido = Math.sign(profundidade(pathname) - profundidade(de));
      el.animate([{ opacity: 0, transform: `translateX(${sentido * 28}px)` }, { opacity: 1, transform: "none" }],
        { duration: sentido ? 280 : 180, easing: "cubic-bezier(.32, .72, 0, 1)" });
    }

    const voltando = tipo === "POP" || Boolean((state as { manterRolagem?: boolean } | null)?.manterRolagem);
    const alvo = voltando ? rolagens.current.get(pathname) ?? 0 : 0;
    rolagem.scrollTop = alvo;
    if (!alvo) return;
    // A tela ainda pode estar carregando (baixa o arquivo, busca os dados): tenta até caber, por no máximo 1,5 s ou até a
    // pessoa encostar o dedo.
    const ate = performance.now() + 1500;
    let quadro = 0;
    const tentar = () => {
      if (Math.abs(rolagem.scrollTop - alvo) < 2 || performance.now() > ate) return;
      rolagem.scrollTop = alvo;
      quadro = requestAnimationFrame(tentar);
    };
    quadro = requestAnimationFrame(tentar);
    const parar = () => cancelAnimationFrame(quadro);
    rolagem.addEventListener("touchstart", parar, { passive: true, once: true });
    return () => { parar(); rolagem.removeEventListener("touchstart", parar); };
  }, [pathname]); // eslint-disable-line react-hooks/exhaustive-deps
}
