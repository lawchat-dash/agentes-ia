import { Link } from "react-router-dom";
import { useEstadoCarteira } from "./AvisoSaldo";
import "./saldoTopo.css";

/** Pílula de saldo no topo (só quem gere a conta vê valores): ● Saldo R$ 482,10  [Recarregar].
 *  Usa a mesma rota leve do aviso de saldo (/carteira/estado, guardada 15 s no servidor). */
export function SaldoTopo({ escritorio }: { escritorio: string }) {
  const { dados } = useEstadoCarteira<{ bloqueado: boolean; disponivel_brl?: number | string | null; infinito?: boolean }>(escritorio);
  if (dados?.infinito) return (
    <span className="lc-saldo-topo lc-saldo-ok lc-saldo-infinito" title="Saldo ilimitado para a IA" aria-label="Saldo ilimitado para a IA">
      <i className="lc-saldo-ponto" aria-hidden />
      <span className="lc-saldo-rotulo">Saldo</span>
      <b className="lc-saldo-valor" aria-hidden>∞</b>
    </span>
  );
  if (dados?.disponivel_brl == null) return null;
  const valor = Number(dados.disponivel_brl) || 0;
  // 11/12: a IA só pausa abaixo de -R$ 20; entre 0 e -20 o saldo está negativo, mas ela ainda atende
  const tom = dados.bloqueado ? "zerado" : valor < 50 ? "baixo" : "ok";
  const texto = valor.toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
  return (
    <span className={`lc-saldo-topo lc-saldo-${tom}`} title={tom === "zerado" ? "Sem saldo: a IA está pausada" : valor <= 0 ? "Créditos acabaram: a IA segue até -R$ 20 e depois pausa. Recarregue." : "Saldo disponível para a IA"}>
      <i className="lc-saldo-ponto" aria-hidden />
      <span className="lc-saldo-rotulo">Saldo</span>
      <b className="lc-saldo-valor">{texto}</b>
      <Link to="/consumo" className="lc-saldo-botao">Recarregar</Link>
    </span>
  );
}
