// Período do Placar (dono, 20/12): os atalhos de sempre e "Escolher dia" (um dia ou um intervalo). O valor é o código do
// atalho ("3d") ou a data ("2026-12-18", "2026-12-15..2026-12-18"), igual ao que o servidor entende.
import { useState } from "react";
import { CalendarDays, RefreshCw } from "lucide-react";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";

export const PERIODOS = [["hoje", "Hoje"], ["ontem", "Ontem"], ["3d", "3 dias"], ["7d", "7 dias"], ["30d", "30 dias"], ["total", "Total"]] as const;

const curta = (d: string) => `${d.slice(8, 10)}/${d.slice(5, 7)}`;
export const ehData = (v: string) => /^\d{4}-/.test(v);
export function nomeDoPeriodo(v: string): string {
  if (!ehData(v)) return PERIODOS.find(([c]) => c === v)?.[1] ?? v;
  const [de, ate] = v.split("..");
  return ate ? `${curta(de)} a ${curta(ate)}` : curta(de);
}
/** Hoje em Brasília, como AAAA-MM-DD. */
const hoje = () => new Date().toLocaleDateString("sv-SE", { timeZone: "America/Sao_Paulo" });

export function FiltroPeriodo({ valor, aoMudar }: { valor: string; aoMudar: (v: string) => void }) {
  const [aberto, setAberto] = useState(false);
  const [de, setDe] = useState(() => (ehData(valor) ? valor.split("..")[0] : hoje()));
  const [ate, setAte] = useState(() => (ehData(valor) ? valor.split("..")[1] ?? "" : ""));
  const errado = !de || (ate !== "" && ate < de);
  const data = ehData(valor);
  return (
    <div className="pl-seg" role="group" aria-label="Período">
      {PERIODOS.map(([v, r]) => <button key={v} type="button" aria-pressed={valor === v} className={valor === v ? "on" : ""} onClick={() => aoMudar(v)}>{r}</button>)}
      <Popover open={aberto} onOpenChange={setAberto}>
        <PopoverTrigger asChild>
          <button type="button" aria-pressed={data} className={`pl-seg-dia${data ? " on" : ""}`}><CalendarDays size={14} /> {data ? nomeDoPeriodo(valor) : "Escolher dia"}</button>
        </PopoverTrigger>
        <PopoverContent align="end" className="pl-dia">
          <form onSubmit={(e) => { e.preventDefault(); if (errado) return; aoMudar(ate && ate !== de ? `${de}..${ate}` : de); setAberto(false); }}>
            <label>Dia <input type="date" required value={de} max={hoje()} onChange={(e) => setDe(e.target.value)} /></label>
            <label>Até <small>(opcional)</small> <input type="date" value={ate} min={de} max={hoje()} onChange={(e) => setAte(e.target.value)} /></label>
            <button type="submit" className="btn pri" disabled={errado}>Ver este período</button>
          </form>
        </PopoverContent>
      </Popover>
    </div>
  );
}

/** Aviso de que os números do filtro estão a caminho (dono, 20/12: "não tem uma tela que fala: estamos buscando"). */
export function Buscando({ texto }: { texto: string }) {
  return <div className="pl-buscando" role="status"><RefreshCw size={16} className="gira" /> {texto}</div>;
}
