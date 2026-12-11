// Painel inicial (pedido do dono, 10/12): "Conquistas" (a placa de mérito do nível atual e quanto falta para a próxima)
// e "Honorários projetados" (contratos assinados × ticket médio de cada produto; só quem gere a conta vê).
import { useState, type CSSProperties } from "react";
import { Link } from "react-router-dom";
import { CircleHelp, Trophy } from "lucide-react";
import { Modal } from "@/componentes/ui";
import { NIVEIS_PLACA, PlacaMerito, nivelDaConta } from "./PlacaMerito";
import { VitrinePlaca } from "./VitrinePlaca";
import "./placaMerito.css";

const fmt = (n: number) => n.toLocaleString("pt-BR");

export function CartaoConquistas({ total }: { total: number }) {
  const [galeria, setGaleria] = useState(false);
  const [vitrine, setVitrine] = useState<string | null>(null);   // 11/12: placa grande em 3D
  const { atual, proximo } = nivelDaConta(total);
  const nivel = atual ?? NIVEIS_PLACA[0];
  const base = atual?.marca ?? 0;
  const pct = proximo ? Math.max(3, Math.min(100, ((total - base) / Math.max(1, proximo.marca - base)) * 100)) : 100;
  const faltam = proximo ? proximo.marca - total : 0;
  return (
    <section className="lc-ini-cartao lc-conq" aria-label="Conquistas">
      <header className="lc-ini-cartao__cab">
        <h3><Trophy aria-hidden /> Conquistas</h3>
        <button type="button" className="lc-ini-link" onClick={() => setGaleria(true)}>Ver todas</button>
      </header>
      <div className="lc-conq-linha">
        <button type="button" onClick={() => setVitrine(nivel.chave)} aria-label="Ver a placa em 3D" style={{ padding: 0, background: "none", border: 0, cursor: "zoom-in" }}>
          <PlacaMerito nivel={nivel} tamanho={210} bloqueada={!atual} />
        </button>
        <div className="lc-conq-txt">
          <span className="lc-conq-olho">{atual ? `Nível ${atual.nome}` : "Primeira placa"}</span>
          <b>{atual ? `${fmt(total)} ${total === 1 ? "contrato assinado" : "contratos assinados"}` : "Ainda sem contrato assinado"}</b>
          <small>{atual ? "Cada contrato (IA + equipe) conta para a próxima placa." : "A primeira placa chega no 1º contrato assinado."}</small>
          {proximo ? <>
            <div className="lc-conq-barra" role="progressbar" aria-valuemin={base} aria-valuemax={proximo.marca} aria-valuenow={total}
              aria-label={`Progresso até a placa ${proximo.nome}`}><span style={{ width: `${pct}%` }} /></div>
            <span className="lc-conq-faltam">Faltam <b>{fmt(faltam)}</b> para a placa <b>{proximo.nome}</b> ({fmt(proximo.marca)})</span>
          </> : <span className="lc-conq-faltam">Você chegou ao nível máximo. Lenda! 🏆</span>}
        </div>
      </div>
      <div className="lc-conq-trilha" aria-label="Todas as placas">
        {NIVEIS_PLACA.map((n) => (
          <button key={n.chave} type="button" className={total >= n.marca ? "" : "off"}
            onClick={() => (total >= n.marca || proximo?.chave === n.chave ? setVitrine(n.chave) : setGaleria(true))}
            title={`${n.nome}: ${n.marca === 2000 ? "+2.000" : fmt(n.marca)} ${n.marca === 1 ? "contrato" : "contratos"}${total >= n.marca ? " · conquistada" : ""}`}
            style={{ "--c1": n.cor[0], "--c2": n.cor[1], "--c3": n.cor[2] } as CSSProperties}>
            {n.marca >= 1000 ? `${n.marca / 1000}k` : n.marca === 1 ? "1º" : n.marca}
          </button>
        ))}
      </div>
      {vitrine && <VitrinePlaca total={total} inicial={vitrine} aoFechar={() => setVitrine(null)} />}
      {galeria && (
        <Modal titulo="Placas de mérito" aoFechar={() => setGaleria(false)} largura={980}
          rodape={<><span className="sp" /><button type="button" className="btn pri" onClick={() => setGaleria(false)}>Fechar</button></>}>
          <p className="sec" style={{ marginTop: 0 }}>Uma placa a cada marca de contratos assinados. {proximo ? <>Faltam <b>{fmt(faltam)}</b> para a placa {proximo.nome}.</> : "Todas conquistadas!"}</p>
          <div className="lc-conq-galeria">
            {NIVEIS_PLACA.map((n) => {
              const tem = total >= n.marca;
              const ehProxima = !tem && proximo?.chave === n.chave;
              // Só as conquistadas e a próxima à mostra; as outras ficam atrás do vidro até chegar a vez (dono, 11/12).
              return (
                <div key={n.chave} className="lc-conq-item">
                  {tem || ehProxima ? (
                    <button type="button" onClick={() => { setGaleria(false); setVitrine(n.chave); }} aria-label={`Ver a placa ${n.nome} em 3D`}
                      style={{ padding: 0, background: "none", border: 0, cursor: "zoom-in" }}><PlacaMerito nivel={n} tamanho={200} bloqueada={!tem} /></button>
                  ) : (
                    <div className="lc-conq-oculta" style={{ width: 200, height: 200 }}>
                      <PlacaMerito nivel={n} tamanho={200} bloqueada animada={false} />
                      <div className="lc-conq-vidro"><span>?</span><b>Placa surpresa</b></div>
                    </div>
                  )}
                  <small>{tem ? <b>Conquistada</b> : ehProxima ? <>Próxima: faltam <b>{fmt(n.marca - total)}</b></> : "Ainda escondida"}</small>
                </div>
              );
            })}
          </div>
        </Modal>
      )}
    </section>
  );
}

/** "R$ 120 mil", "R$ 1,2 mi", "R$ 950". */
export function reaisCurto(v: number): string {
  if (v >= 1_000_000) return `R$ ${(v / 1_000_000).toLocaleString("pt-BR", { maximumFractionDigits: 1 })} mi`;
  if (v >= 1_000) return `R$ ${(v / 1_000).toLocaleString("pt-BR", { maximumFractionDigits: v >= 100_000 ? 0 : 1 })} mil`;
  return v.toLocaleString("pt-BR", { style: "currency", currency: "BRL", maximumFractionDigits: 0 });
}

export interface Honorarios { periodo: number; total: number; produtos_com_ticket: number; contratos_sem_ticket: number }

export function CartaoHonorarios({ h, dias }: { h: Honorarios; dias: number }) {
  const [ajuda, setAjuda] = useState(false);
  const semTicket = h.produtos_com_ticket === 0;
  return (
    <section className="lc-ini-cartao lc-hon" aria-label="Honorários projetados">
      <div className="lc-hon-brilho" aria-hidden />
      <header className="lc-ini-cartao__cab">
        <h3><span className="lc-hon-ico" aria-hidden>💰</span> Honorários projetados</h3>
        <button type="button" className="lc-hon-ajuda" aria-label="Como é calculado" aria-expanded={ajuda} onClick={() => setAjuda((v) => !v)}><CircleHelp size={16} /></button>
      </header>
      {ajuda && (
        <p className="lc-hon-balao">Seguindo os processos operacionais certinho (atender, conferir o caso e protocolar), os contratos que a IA fechou
          projetam este valor de honorários: <b>contratos assinados × ticket médio</b> de cada produto. O ticket médio é configurado em
          <b> definido pela equipe LawChat</b> para cada produto.</p>
      )}
      {semTicket ? (
        <div className="lc-hon-vazio">
          <b>Em breve, os seus honorários projetados</b>
          <span>A equipe LawChat define o valor médio de honorários de cada produto. Assim que estiver definido, este cartão mostra quanto os contratos da IA projetam.</span>
        </div>
      ) : <>
        <b className="lc-hon-valor">{reaisCurto(h.periodo)}</b>
        <span className="lc-hon-sub">projetados nos últimos {dias} dias</span>
        <div className="lc-hon-total"><span>Desde o início</span><b>{reaisCurto(h.total)}</b></div>
        {h.contratos_sem_ticket > 0 && <span className="lc-hon-nota">{fmt(h.contratos_sem_ticket)} {h.contratos_sem_ticket === 1 ? "contrato" : "contratos"} de produto sem ticket médio não {h.contratos_sem_ticket === 1 ? "entra" : "entram"} na conta.</span>}
      </>}
    </section>
  );
}
