import { useEffect, useRef, useState } from "react";
import "./demoAnimada.css";

/**
 * Demonstração animada do guia (vídeo nítido gravado do desenho em design-novo/jornada) com a trilha de passos embaixo:
 * o passo acende conforme o vídeo anda, e clicar num passo volta o vídeo para ele ("rever").
 * Os vídeos e os tempos de cada passo ficam em /guia/<nome>.mp4 e /guia/demos.json.
 */
interface Passo { t: number | null; linhas: string[] }
interface Demo { duracao: number; passos: Passo[] }

let indice: Promise<Record<string, Demo>> | null = null;
const lerIndice = () => (indice ??= fetch("/guia/demos.json").then((r) => (r.ok ? r.json() : {})).catch(() => ({})));

export function DemoAnimada({ nome, alt }: { nome: string; alt: string }) {
  const [demo, setDemo] = useState<Demo | null>(null);
  const [atual, setAtual] = useState(0);
  const video = useRef<HTMLVideoElement>(null);

  useEffect(() => {
    let vivo = true;
    void lerIndice().then((i) => { if (vivo) setDemo(i[nome] ?? null); });
    return () => { vivo = false; };
  }, [nome]);

  const passos = (demo?.passos ?? []).filter((p) => p.t !== null) as { t: number; linhas: string[] }[];

  useEffect(() => {
    if (!passos.length) return;
    let raf = 0;
    const olhar = () => {
      const t = video.current?.currentTime ?? 0;
      let k = 0;
      passos.forEach((p, i) => { if (t + 0.05 >= p.t) k = i; });
      setAtual((v) => (v === k ? v : k));
      raf = requestAnimationFrame(olhar);
    };
    raf = requestAnimationFrame(olhar);
    return () => cancelAnimationFrame(raf);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [demo]);

  const rever = (i: number) => {
    const v = video.current;
    if (!v) return;
    v.currentTime = passos[i].t;
    void v.play().catch(() => { /* o navegador pode pedir um clique */ });
  };

  return (
    <div className="demo-ani">
      <div className="demo-ani-tela">
        <video ref={video} src={`/guia/${nome}.mp4`} autoPlay muted loop playsInline preload="auto" aria-label={alt} />
      </div>
      {passos.length > 0 && (
        <ol className="demo-ani-trilha">
          {passos.map((p, i) => (
            <li key={i} className={i === atual ? "on" : i < atual ? "feito" : ""}>
              <button type="button" onClick={() => rever(i)} title="Rever este passo">
                <span className="n">{i + 1}</span>
                <span className="t">{p.linhas.slice(0, -1).join(" ")}{p.linhas.length > 1 ? <br /> : null}<b>{p.linhas[p.linhas.length - 1]}</b></span>
              </button>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
