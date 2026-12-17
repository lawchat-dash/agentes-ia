import { useState } from "react";
import { Save } from "lucide-react";
import { enviar } from "@/api";
import { useAcao, useCarregar } from "@/componentes/ui";

type NumeroDoAgente = { id: string; numero: string; numero_formatado: string; tipo: string; ativo: boolean; nome: string | null };
type NumerosResposta = { principal: NumeroDoAgente | null; extras: NumeroDoAgente[]; livres: NumeroDoAgente[] };

/** Números extras do agente (031): lê e troca a lista. Usado pelos cartões da ativação e pela página do agente. */
export function useNumerosExtras(idAgente: string | null | undefined) {
  const { dados, setDados } = useCarregar<NumerosResposta>(idAgente ? `/agentes/${idAgente}/numeros` : null, [idAgente], { guardar: false });
  const { ocupado, executar } = useAcao();
  const extras = new Set((dados?.extras ?? []).map((n) => n.id));
  const salvar = (ids: string[], aviso = "Números do agente salvos.") => executar(async () => {
    const salvo = await enviar<NumerosResposta>(`/agentes/${idAgente}/numeros`, { ids }, "PUT");
    setDados(salvo);
    return salvo;
  }, aviso);
  /** Liga/desliga um número extra (id do canal) e já salva. */
  const alternar = (idCanal: string) => {
    const novo = new Set(extras);
    const tirar = novo.has(idCanal);
    if (tirar) novo.delete(idCanal); else novo.add(idCanal);
    return salvar([...novo], tirar ? "A IA parou de atender neste número." : "A IA também vai atender neste número.");
  };
  return { dados, extras, ocupado, salvar, alternar };
}

/** Outros números que o mesmo agente atende (031). Cada lead segue no número em que escreveu: a resposta e o follow-up
 *  saem por ele. Tirar um número daqui faz a IA parar de responder nele. */
export function NumerosExtras({ idAgente }: { idAgente: string }) {
  const { dados, extras: atuais, ocupado, salvar } = useNumerosExtras(idAgente);
  const [marcados, setMarcados] = useState<Set<string> | null>(null);
  if (!dados) return null;
  const escolha = marcados ?? atuais;
  const opcoes = [...dados.extras, ...dados.livres];
  const mudou = escolha.size !== atuais.size || [...escolha].some((i) => !atuais.has(i));
  if (opcoes.length === 0) return null;
  const alternar = (id: string) => {
    const novo = new Set(escolha);
    if (novo.has(id)) novo.delete(id); else novo.add(id);
    setMarcados(novo);
  };
  return (
    <div className="field">
      <span className="lbl">Outros números deste agente</span>
      <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
        {opcoes.map((n) => (
          <label key={n.id} style={{ display: "flex", alignItems: "center", gap: 10, justifyContent: "flex-start", cursor: "pointer" }}>
            <input type="checkbox" style={{ width: 16, height: 16, margin: 0, flex: "none", accentColor: "#00a32c" }}
              checked={escolha.has(n.id)} disabled={ocupado} onChange={() => alternar(n.id)} />
            <span>{n.numero_formatado}{n.tipo === "oficial" ? " · oficial" : ""}{n.nome ? ` · ${n.nome}` : ""}</span>
          </label>
        ))}
      </div>
      <span className="ajuda">O mesmo agente responde também nesses números. Cada lead continua no número em que escreveu.</span>
      {mudou && <div><button className="btn sm" disabled={ocupado}
        onClick={() => void salvar([...escolha]).then((r) => { if (r) setMarcados(null); })}><Save />Salvar números</button></div>}
    </div>
  );
}
