// A conversa na hora do clique: as últimas mensagens que o navegador já tinha, enquanto a tela da plataforma abre por trás.
import { useLayoutEffect, useRef, useSyncExternalStore } from "react";
import { assinarProntas, conversaPronta } from "./conversasProntas";
import "../telas/supervisao.css";

const hora = (iso: string | null) => (iso ? new Date(iso).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "");
const QUEM = { ia: "IA", humano: "Equipe", lead: "" };

export function ConversaAbrindo({ escritorio, id, nome }: { escritorio: string | null; id: string; nome: string }) {
  const pronta = useSyncExternalStore(assinarProntas, () => conversaPronta(escritorio, id));
  const rolagem = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => { if (rolagem.current) rolagem.current.scrollTop = rolagem.current.scrollHeight; }, [pronta]);
  return (
    <div className="sup-abrindo" role="status" aria-label={`Abrindo a conversa de ${nome}`}>
      <span className="sup-abrindo-barra" aria-hidden />
      <div className="sup-abrindo-lista" aria-hidden>{[0, 1, 2, 3, 4, 5, 6].map((i) => <span key={i}><i /><b /><b /></span>)}</div>
      <section>
        <header><span aria-hidden>{nome.trim().charAt(0).toUpperCase()}</span><b>{nome}</b></header>
        <div ref={rolagem} className="sup-abrindo-falas">
          {pronta?.mensagens.map((m, i) => (
            <p key={i} className={m.autor === "lead" ? "do-lead" : ""}>{m.texto}<small>{[QUEM[m.autor], hora(m.em)].filter(Boolean).join(" · ")}</small></p>
          ))}
        </div>
        <footer>Abrindo o chat para você responder…</footer>
      </section>
    </div>
  );
}
