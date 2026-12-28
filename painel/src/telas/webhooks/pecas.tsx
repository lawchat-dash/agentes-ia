import { createContext, useContext, useEffect, useRef, useState, type MutableRefObject, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { AlertTriangle, Check, CheckCircle2, Copy, XCircle } from "lucide-react";
import type { Resultado } from "./tipos";

/** O popup é um só; cada tela dele põe os próprios botões no rodapé e diz se pode sair (há algo sem salvar?). */
export interface Moldura { rodape: HTMLElement | null; podeSair: MutableRefObject<(() => Promise<boolean>) | null> }
export const ContextoMoldura = createContext<Moldura>({ rodape: null, podeSair: { current: null } });

export function Rodape({ children }: { children: ReactNode }) {
  const { rodape } = useContext(ContextoMoldura);
  return rodape ? createPortal(children, rodape) : null;
}

/** Ao trocar de tela dentro do popup, volta ao topo e leva o foco junto (o botão clicado já não existe). */
export function Quadro({ children, classe = "" }: { children: ReactNode; classe?: string }) {
  const caixa = useRef<HTMLDivElement>(null);
  useEffect(() => {
    caixa.current?.closest(".modal-b")?.scrollTo({ top: 0 });
    caixa.current?.focus({ preventScroll: true });
  }, []);
  return <div ref={caixa} tabIndex={-1} data-autofocus className={`wh outline-none ${classe}`}>{children}</div>;
}

export function Copiar({ texto, rotulo = "Copiar", classe = "btn sm", aoCopiar }: { texto: string; rotulo?: string; classe?: string; aoCopiar?: () => void }) {
  const [copiado, setCopiado] = useState(false);
  useEffect(() => {
    if (!copiado) return;
    const t = window.setTimeout(() => setCopiado(false), 1800);
    return () => window.clearTimeout(t);
  }, [copiado]);
  const copiar = async () => {
    try { await navigator.clipboard.writeText(texto); setCopiado(true); aoCopiar?.(); } catch { /* sem acesso à área de transferência: o texto está à vista para selecionar */ }
  };
  return <button type="button" className={classe} onClick={copiar}>{copiado ? <Check /> : <Copy />}{copiado ? "Copiado" : rotulo}</button>;
}

const TIPO = (p: string) => p.startsWith('"') ? (p.endsWith(":") ? "ch" : "tx") : p === "null" ? "nu" : p === "true" || p === "false" ? "lo" : "no";
/** O JSON como ele vai, colorido. */
export function Json({ valor }: { valor: unknown }) {
  const texto = JSON.stringify(valor, null, 2) ?? "";
  const partes = texto.split(/("(?:\\.|[^"\\])*"(?:\s*:)?|\b(?:true|false|null)\b|-?\d+(?:\.\d+)?)/g);
  return <pre className="wh-json" tabIndex={0} aria-label="Dados em JSON"><code>{partes.map((p, i) => (i % 2 ? <span key={i} className={TIPO(p)}>{p}</span> : p))}</code></pre>;
}

/** Respondeu com erro é diferente de não chegar: quem lê sabe de que lado procurar. */
export const tituloDo = (r: Resultado) => r.ok ? "Chegou!" : r.status ? "O sistema respondeu com erro" : "Não chegou";

/** O que o outro sistema respondeu, em português primeiro. */
export function RespostaDoSistema({ resultado, host, oQue = "o exemplo" }: { resultado: Resultado; host: string; oQue?: string }) {
  const { ok, status, ms, resposta, erro, aviso } = resultado;
  const tempo = ms >= 1000 ? `${(ms / 1000).toFixed(1).replace(".", ",")} s` : `${ms} ms`;
  return (
    <div className={`wh-resposta ${ok ? "ok" : "ruim"}`} role="status">
      <div className="wh-resposta-t">{ok ? <CheckCircle2 /> : <XCircle />}
        <b>{tituloDo(resultado)}</b>
        <span>{status ? `Resposta ${status} em ${tempo}` : tempo}</span></div>
      <p>{ok ? <>O sistema em <b>{host}</b> recebeu {oQue}.</> : erro}</p>
      {resposta && <><span className="lbl">O que ele respondeu</span><pre className="wh-texto">{resposta}</pre></>}
      {aviso && <p className="wh-aviso"><AlertTriangle />{aviso}</p>}
    </div>
  );
}
