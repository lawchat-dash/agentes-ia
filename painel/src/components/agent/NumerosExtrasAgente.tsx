import { useState } from "react";
import { Save } from "lucide-react";
import { enviar } from "@/api";
import { useAcao, useCarregar } from "@/componentes/ui";

type NumeroDoAgente = { id: string; numero: string; numero_formatado: string; tipo: string; ativo: boolean; nome: string | null };
type NumerosResposta = { principal: NumeroDoAgente | null; extras: NumeroDoAgente[]; livres: NumeroDoAgente[] };

/** Outros números que o mesmo agente atende (031). Cada lead segue no número em que escreveu: a resposta e o follow-up
 *  saem por ele. Tirar um número daqui faz a IA parar de responder nele. */
export function NumerosExtras({ idAgente }: { idAgente: string }) {
  const { dados, setDados } = useCarregar<NumerosResposta>(`/agentes/${idAgente}/numeros`, [idAgente], { guardar: false });
  const { ocupado, executar } = useAcao();
  const [marcados, setMarcados] = useState<Set<string> | null>(null);
  if (!dados) return null;
  const atuais = new Set(dados.extras.map((n) => n.id));
  const escolha = marcados ?? atuais;
  const opcoes = [...dados.extras, ...dados.livres];
  const mudou = escolha.size !== atuais.size || [...escolha].some((i) => !atuais.has(i));
  if (opcoes.length === 0) return null;
  const alternar = (id: string) => {
    const novo = new Set(escolha);
    if (novo.has(id)) novo.delete(id); else novo.add(id);
    setMarcados(novo);
  };
  const salvar = () => executar(async () => {
    const salvo = await enviar<NumerosResposta>(`/agentes/${idAgente}/numeros`, { ids: [...escolha] }, "PUT");
    setDados(salvo); setMarcados(null);
  }, "Números do agente salvos.");
  return (
    <div className="field">
      <span className="lbl">Outros números deste agente</span>
      <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
        {opcoes.map((n) => (
          <label key={n.id} className="check">
            <input type="checkbox" checked={escolha.has(n.id)} disabled={ocupado} onChange={() => alternar(n.id)} />
            {n.numero_formatado}{n.tipo === "oficial" ? " · oficial" : ""}{n.nome ? ` · ${n.nome}` : ""}
          </label>
        ))}
      </div>
      <span className="ajuda">O mesmo agente responde também nesses números. Cada lead continua no número em que escreveu.</span>
      {mudou && <div><button className="btn sm" disabled={ocupado} onClick={salvar}><Save />Salvar números</button></div>}
    </div>
  );
}
