// Vitrine 3D das placas de mérito (dono, 11/12): clicou na placa, abre na tela cheia um troféu de vidro em 3D de verdade
// (WebGL, ./trofeu3d, carregado só aqui). Arrasta para girar; as setas passam para a anterior / próxima. Só as conquistadas
// e a próxima aparecem (as outras continuam surpresa). Sem WebGL, mostra a placa desenhada.
import { useEffect, useRef, useState, type CSSProperties } from "react";
import { createPortal } from "react-dom";
import { ChevronLeft, ChevronRight, Lock, RotateCcw, X } from "lucide-react";
import { NIVEIS_PLACA, PlacaMerito, type NivelPlaca } from "./PlacaMerito";
import type { Trofeu } from "./trofeu3d";

const fmt = (n: number) => n.toLocaleString("pt-BR");

export function VitrinePlaca({ total, inicial, aoFechar }: { total: number; inicial: string; aoFechar: () => void }) {
  const proximaIdx = NIVEIS_PLACA.findIndex((n) => total < n.marca);
  const visiveis: NivelPlaca[] = NIVEIS_PLACA.filter((n, i) => total >= n.marca || i === proximaIdx);
  const [idx, setIdx] = useState(Math.max(0, visiveis.findIndex((n) => n.chave === inicial)));
  const nivel = visiveis[idx] ?? visiveis[0];
  const tem = total >= nivel.marca;
  const tela = useRef<HTMLCanvasElement>(null);
  const trofeu = useRef<Trofeu | null>(null);
  const [estado, setEstado] = useState<"carregando" | "pronto" | "sem3d">("carregando");
  const estadoPlaca = { nivel, bloqueada: !tem, faltam: Math.max(0, nivel.marca - total) };
  const ultimo = useRef(estadoPlaca); ultimo.current = estadoPlaca;

  useEffect(() => {
    let vivo = true;
    (async () => {
      try {
        const { criarTrofeu } = await import("./trofeu3d");
        if (!vivo || !tela.current) return;
        const t = await criarTrofeu(tela.current, ultimo.current);
        if (!vivo) { t.destruir(); return; }
        trofeu.current = t; t.definir(ultimo.current); setEstado("pronto");
      } catch (e) {
        console.warn("vitrine 3D indisponível", e);
        if (vivo) setEstado("sem3d");
      }
    })();
    return () => { vivo = false; trofeu.current?.destruir(); trofeu.current = null; };
  }, []);
  useEffect(() => { trofeu.current?.definir(estadoPlaca); }, [nivel.chave, tem]); // eslint-disable-line react-hooks/exhaustive-deps

  const ir = (d: number) => setIdx((i) => Math.min(visiveis.length - 1, Math.max(0, i + d)));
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

  const cores = { "--c1": nivel.cor[0], "--c2": nivel.cor[1], "--c3": nivel.cor[2] } as CSSProperties;
  const escondidas = NIVEIS_PLACA.length - visiveis.length;
  return createPortal(
    <div className="vp-fundo" role="dialog" aria-modal="true" aria-label={`Placa ${nivel.nome}`} style={cores}>
      {estado !== "sem3d" && <canvas ref={tela} className={`vp-tela${estado === "pronto" ? " on" : ""}`} aria-label={`Troféu da placa ${nivel.nome} em 3D. Arraste para girar.`} />}
      {estado === "carregando" && <div className="vp-carregando" aria-hidden><span /></div>}
      {estado === "sem3d" && <div className="vp-plana"><PlacaMerito nivel={nivel} tamanho={Math.min(420, window.innerWidth - 60)} bloqueada={!tem} /></div>}
      <button type="button" className="vp-fechar" onClick={aoFechar} aria-label="Fechar"><X size={20} /></button>

      <div className="vp-info">
        <span className="vp-nivel">Nível {nivel.nome}</span>
        <h2>{nivel.marca === 1 ? "1º contrato assinado" : `${nivel.chave === "lenda" ? "+" : ""}${fmt(nivel.marca)} contratos assinados`}</h2>
        <p>{tem ? <>Conquistada · você está em <b>{fmt(total)}</b> {total === 1 ? "contrato" : "contratos"}</>
          : <><Lock size={14} /> Faltam <b>{fmt(nivel.marca - total)}</b> para desbloquear</>}</p>
        <div className="vp-nav">
          <button type="button" onClick={() => ir(-1)} disabled={idx === 0} aria-label="Placa anterior"><ChevronLeft size={20} /></button>
          <div className="vp-pontos">{visiveis.map((n, i) => (
            <button key={n.chave} type="button" className={i === idx ? "on" : ""} aria-label={`Placa ${n.nome}`}
              style={{ "--c1": n.cor[0], "--c2": n.cor[1] } as CSSProperties} onClick={() => setIdx(i)} />
          ))}{escondidas > 0 && <span className="vp-surpresa" title="As próximas placas aparecem quando chegar a vez">+{escondidas}</span>}</div>
          <button type="button" onClick={() => ir(1)} disabled={idx === visiveis.length - 1} aria-label="Próxima placa"><ChevronRight size={20} /></button>
        </div>
        {estado === "pronto" && <span className="vp-dica"><RotateCcw size={13} /> Arraste para girar · setas para trocar</span>}
      </div>
    </div>,
    document.body,
  );
}

export default VitrinePlaca;
