// Relatórios em PDF: as peças do editor de textos, iguais para todo tipo de relatório (dono, 27/12). A análise é um objeto
// livre por tipo; cada campo sabe o próprio caminho ("ajustes[2].porque"), o mesmo que a conferência do servidor devolve no erro.
import { createContext, useContext, useEffect, useRef, type ReactNode } from "react";
import { ArrowDown, ArrowUp, Check, ChevronDown, Plus, X } from "lucide-react";

export type Caminho = (string | number)[];
type Textos = {
  texto: any; mudar: (caminho: Caminho, valor: unknown) => void; travado: boolean;
  problemas: string[]; avisos: string[]; numeros: string[]; confirmar: (problema: string) => void;
};

const Contexto = createContext<Textos | null>(null);
export const ProvedorTextos = Contexto.Provider;
export const useTextos = () => useContext(Contexto)!;

export const emTexto = (c: Caminho) => c.reduce<string>((s, p) => (typeof p === "number" ? `${s}[${p}]` : s ? `${s}.${p}` : p), "");
export const lerCaminho = (o: any, c: Caminho) => c.reduce((v, p) => (v == null ? v : v[p]), o);

/** Cópia do objeto com um caminho trocado. */
export function trocarCaminho(o: any, [p, ...resto]: Caminho, valor: unknown): any {
  const copia = Array.isArray(o) ? [...o] : { ...(o ?? {}) };
  copia[p as any] = resto.length ? trocarCaminho(copia[p as any] ?? (typeof resto[0] === "number" ? [] : {}), resto, valor) : valor;
  return copia;
}

const semLugar = (p: string) => p.slice(p.indexOf(": ") + 2);
const noCampo = (p: string, caminho: string) => p.startsWith(`${caminho}:`);

/** Um texto do relatório, com o que cabe na página e o que a conferência achou nele. */
export function Campo({ rotulo, caminho, max, linhas = 2, dica }: { rotulo: string; caminho: Caminho; max: number; linhas?: number; dica?: string }) {
  const { texto, mudar, travado, problemas, avisos, numeros, confirmar } = useTextos();
  const onde = emTexto(caminho);
  const valor = String(lerCaminho(texto, caminho) ?? "");
  const erros = problemas.filter((p) => noCampo(p, onde));
  const notas = avisos.filter((p) => noCampo(p, onde));
  const area = useRef<HTMLTextAreaElement>(null);
  // a caixa cresce com o texto: ninguém revisa um parágrafo por uma fresta
  useEffect(() => {
    const a = area.current;
    if (!a) return;
    const crescer = () => { if (!a.offsetWidth) return; a.style.height = "auto"; a.style.height = `${a.scrollHeight + 2}px`; };
    crescer();
    // escondida (seção fechada, ou a aba Textos no celular) ela não tem medida: mede de novo quando aparece ou muda de largura
    let largura = a.offsetWidth;
    const o = new ResizeObserver(() => { if (a.offsetWidth !== largura) { largura = a.offsetWidth; crescer(); } });
    o.observe(a);
    return () => o.disconnect();
  }, [valor]);
  return (
    <label className={`rp-campo ${erros.length ? "ruim" : ""}`} data-campo={onde}>
      <span className="rp-campo-tit">{rotulo}<small className={valor.length > max ? "passou" : ""}>{valor.length}/{max}</small></span>
      <textarea ref={area} className="inp" rows={linhas} value={valor} readOnly={travado} onChange={(e) => mudar(caminho, e.target.value.replace(/\n+/g, " "))} />
      {dica && !erros.length && <span className="rp-campo-dica">{dica}</span>}
      {erros.map((p) => (
        <span key={p} className="rp-campo-erro">{semLugar(p)}
          {numeros.includes(p) && !travado && <button type="button" onClick={(e) => { e.preventDefault(); confirmar(p); }}><Check size={12} />O número está certo</button>}</span>
      ))}
      {notas.map((p) => <span key={p} className="rp-campo-dica">{semLugar(p)}</span>)}
    </label>
  );
}

/** Uma parte do relatório: abre e fecha, e avisa quando há algo a corrigir dentro dela. */
export function Parte({ titulo, texto, prefixos, aberta, children }: { titulo: string; texto?: ReactNode; prefixos: string[]; aberta?: boolean; children: ReactNode }) {
  const { problemas } = useTextos();
  const meus = problemas.filter((p) => prefixos.some((x) => p.startsWith(x)));
  const gerais = meus.filter((p) => prefixos.some((x) => noCampo(p, x)));
  const caixa = useRef<HTMLDetailsElement>(null);
  useEffect(() => { if (meus.length && caixa.current) caixa.current.open = true; }, [meus.length]);
  return (
    <details ref={caixa} className="rp-parte" open={aberta || undefined}>
      <summary><b>{titulo}</b>{meus.length > 0 && <span className="rd-pill erro">{meus.length} para ajustar</span>}<ChevronDown size={16} /></summary>
      <div className="rp-parte-corpo">
        {texto && <p className="cfg-bloco-txt">{texto}</p>}
        {gerais.map((p) => <span key={p} className="rp-campo-erro">{semLugar(p)}</span>)}
        {children}
      </div>
    </details>
  );
}

/** Lista de itens que a equipe pode acrescentar, tirar e trocar de ordem. */
export function ListaDeTextos({ caminho, min, max, novo, item, rotulo, ordenar, children }: {
  caminho: Caminho; min: number; max: number; novo: () => unknown; item: string; rotulo?: (i: number) => string; ordenar?: boolean; children: (i: number) => ReactNode;
}) {
  const { texto, mudar, travado } = useTextos();
  const itens: unknown[] = lerCaminho(texto, caminho) ?? [];
  const mover = (i: number, para: number) => {
    const l = [...itens];
    [l[i], l[para]] = [l[para], l[i]];
    mudar(caminho, l);
  };
  return (
    <div className="rp-itens">
      {itens.map((_, i) => (
        <div key={i} className="rp-item">
          <div className="rp-item-topo">
            <b>{rotulo?.(i) ?? `${item} ${i + 1}`}</b>
            {!travado && <span>
              {ordenar && <button type="button" title="Subir" aria-label={`Subir ${item.toLowerCase()} ${i + 1}`} disabled={i === 0} onClick={() => mover(i, i - 1)}><ArrowUp size={14} /></button>}
              {ordenar && <button type="button" title="Descer" aria-label={`Descer ${item.toLowerCase()} ${i + 1}`} disabled={i === itens.length - 1} onClick={() => mover(i, i + 1)}><ArrowDown size={14} /></button>}
              <button type="button" title={itens.length <= min ? `Precisa de pelo menos ${min}` : "Tirar"} aria-label={`Tirar ${item.toLowerCase()} ${i + 1}`} disabled={itens.length <= min}
                onClick={() => mudar(caminho, itens.filter((__, j) => j !== i))}><X size={14} /></button>
            </span>}
          </div>
          {children(i)}
        </div>
      ))}
      {!travado && itens.length < max && <button type="button" className="btn sm" onClick={() => mudar(caminho, [...itens, novo()])}><Plus size={14} />Acrescentar {item.toLowerCase()}</button>}
    </div>
  );
}
