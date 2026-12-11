// Vitrine 3D das placas de mérito (dono, 11/12): clicou na placa, abre grande na tela; arrasta para girar (tem verso),
// gira devagar sozinha quando ninguém mexe, e as setas passam para a anterior / próxima. Só as conquistadas e a próxima
// aparecem (as outras continuam surpresa).
import { useEffect, useRef, useState, type CSSProperties, type PointerEvent } from "react";
import { createPortal } from "react-dom";
import { ChevronLeft, ChevronRight, Lock, RotateCcw, X } from "lucide-react";
import { NIVEIS_PLACA, PlacaMerito, type NivelPlaca } from "./PlacaMerito";
import iconeLawChat from "@/assets/lawchat-icone.svg";

const fmt = (n: number) => n.toLocaleString("pt-BR");

export function VitrinePlaca({ total, inicial, aoFechar }: { total: number; inicial: string; aoFechar: () => void }) {
  // conquistadas + a próxima
  const proximaIdx = NIVEIS_PLACA.findIndex((n) => total < n.marca);
  const visiveis: NivelPlaca[] = NIVEIS_PLACA.filter((_, i) => total >= NIVEIS_PLACA[i].marca || i === proximaIdx);
  const [idx, setIdx] = useState(Math.max(0, visiveis.findIndex((n) => n.chave === inicial)));
  const [rot, setRot] = useState({ x: -6, y: -18 });
  const arrasto = useRef<{ x: number; y: number; rx: number; ry: number } | null>(null);
  const parado = useRef(0);
  const nivel = visiveis[idx] ?? visiveis[0];
  const tem = total >= nivel.marca;
  const tamanho = typeof window !== "undefined" ? Math.min(520, Math.round(window.innerHeight * 0.56), window.innerWidth - 80) : 480;

  // giro lento sozinho (para quando a pessoa arrasta e volta 2,5 s depois); sem giro para quem pede menos movimento
  useEffect(() => {
    if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
    let quadro = 0;
    const passo = () => {
      if (!arrasto.current && Date.now() - parado.current > 2500) setRot((r) => ({ x: r.x * 0.98 - 6 * 0.02, y: r.y + 0.25 }));
      quadro = requestAnimationFrame(passo);
    };
    quadro = requestAnimationFrame(passo);
    return () => cancelAnimationFrame(quadro);
  }, []);

  useEffect(() => {
    const tecla = (e: KeyboardEvent) => {
      if (e.key === "Escape") aoFechar();
      if (e.key === "ArrowRight") ir(1);
      if (e.key === "ArrowLeft") ir(-1);
    };
    window.addEventListener("keydown", tecla);
    const antes = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { window.removeEventListener("keydown", tecla); document.body.style.overflow = antes; };
  }); // eslint-disable-line react-hooks/exhaustive-deps

  const ir = (d: number) => {
    setIdx((i) => Math.min(visiveis.length - 1, Math.max(0, i + d)));
    setRot({ x: -6, y: d > 0 ? -40 : 20 });
    parado.current = Date.now();
  };
  const descer = (e: PointerEvent) => {
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    arrasto.current = { x: e.clientX, y: e.clientY, rx: rot.x, ry: rot.y };
  };
  const mover = (e: PointerEvent) => {
    const a = arrasto.current; if (!a) return;
    setRot({ x: Math.max(-35, Math.min(35, a.rx - (e.clientY - a.y) * 0.3)), y: a.ry + (e.clientX - a.x) * 0.45 });
  };
  const soltar = () => { arrasto.current = null; parado.current = Date.now(); };

  const cores = { "--c1": nivel.cor[0], "--c2": nivel.cor[1], "--c3": nivel.cor[2] } as CSSProperties;
  return createPortal(
    <div className="vp-fundo" role="dialog" aria-modal="true" aria-label={`Placa ${nivel.nome}`} style={cores}
      onMouseDown={(e) => { if (e.target === e.currentTarget) aoFechar(); }}>
      <button type="button" className="vp-fechar" onClick={aoFechar} aria-label="Fechar"><X size={20} /></button>
      <div className="vp-luz" aria-hidden />
      <div className="vp-palco" onPointerDown={descer} onPointerMove={mover} onPointerUp={soltar} onPointerCancel={soltar}
        style={{ width: tamanho, height: tamanho }}>
        <div className="vp-giro" style={{ transform: `rotateX(${rot.x}deg) rotateY(${rot.y}deg)` }}>
          <div className="vp-face vp-frente"><PlacaMerito key={nivel.chave} nivel={nivel} tamanho={tamanho} bloqueada={!tem} /></div>
          <div className="vp-face vp-verso" aria-hidden>
            <div className="vp-verso__placa">
              <img src={iconeLawChat} alt="" />
              <b><span>law</span>chat</b>
              <small>Placa de mérito · Nível {nivel.nome}</small>
              <em>{nivel.marca === 2000 ? "+2.000" : fmt(nivel.marca)} {nivel.marca === 1 ? "contrato assinado" : "contratos assinados"}</em>
            </div>
          </div>
        </div>
        <div className="vp-chao" aria-hidden />
      </div>

      <div className="vp-info">
        <span className="vp-nivel">Nível {nivel.nome}</span>
        <h2>{nivel.marca === 1 ? "1º contrato assinado" : `${nivel.marca === 2000 ? "+2.000" : fmt(nivel.marca)} contratos assinados`}</h2>
        <p>{tem ? <>Conquistada · você está em <b>{fmt(total)}</b> {total === 1 ? "contrato" : "contratos"}</>
          : <><Lock size={14} /> Faltam <b>{fmt(nivel.marca - total)}</b> para desbloquear</>}</p>
        <div className="vp-nav">
          <button type="button" onClick={() => ir(-1)} disabled={idx === 0} aria-label="Placa anterior"><ChevronLeft size={20} /></button>
          <div className="vp-pontos">{visiveis.map((n, i) => (
            <button key={n.chave} type="button" className={i === idx ? "on" : ""} aria-label={`Placa ${n.nome}`}
              style={{ "--c1": n.cor[0], "--c2": n.cor[1] } as CSSProperties} onClick={() => ir(i - idx)} />
          ))}<span className="vp-surpresa" title="As próximas placas aparecem quando chegar a vez">+{NIVEIS_PLACA.length - visiveis.length}</span></div>
          <button type="button" onClick={() => ir(1)} disabled={idx === visiveis.length - 1} aria-label="Próxima placa"><ChevronRight size={20} /></button>
        </div>
        <span className="vp-dica"><RotateCcw size={13} /> Arraste para girar · setas para trocar</span>
      </div>
    </div>,
    document.body,
  );
}

export default VitrinePlaca;
