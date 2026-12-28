// Relatório de tráfego pago: os textos que a equipe revisa, na ordem das páginas. Os números não se editam aqui: vêm das conversas e
// dos contratos. O formato é o de app/relatorio_pdf/trafego/conferencia.py.
import { ExternalLink } from "lucide-react";
import { Campo, ListaDeTextos, Parte, useTextos } from "./relatorioPdfTextos";

type Criativo = { chave: string; nome: string; leads: number; conversaram: number; qualificados: number; contratos: number; situacao: string; link: string | null };
type Ajuste = { acao: string; porque: string; como: string; quem: string; prazo: string; medir: string };
export type TelaTrafego = {
  limites: Record<string, any>; situacoes_retro: Record<string, string>; min_ajustes: number; max_ajustes: number; criativos: Criativo[];
};
export type Anterior = { id: string; de: string; ate: string; ajustes: Ajuste[] } | null;

const COR_SITUACAO: Record<string, string> = { "Deu resultado": "ok", "Trouxe contrato": "ok", "Bom sinal": "tipo", "Não está convertendo": "erro" };
const diaBr = (d: string) => `${d.slice(8, 10)}/${d.slice(5, 7)}`;

export function TextosDoTrafego({ tela, anterior }: { tela: TelaTrafego; anterior: Anterior }) {
  const { texto, mudar, travado } = useTextos();
  const L = tela.limites;
  const retro: { ajuste: string; situacao: string; texto: string }[] = texto.retrospectiva ?? [];
  const usarAnterior = () => mudar(["retrospectiva"], (anterior?.ajustes ?? []).slice(0, 5).map((a) => ({ ajuste: a.acao, situacao: "", texto: "" })));
  return (
    <>
      <Parte titulo="Capa: o resumo da semana" prefixos={["resumo"]} aberta>
        <Campo rotulo="O que funcionou" caminho={["resumo", "funcionou"]} max={L.resumo.funcionou} />
        <Campo rotulo="O que travou" caminho={["resumo", "travou"]} max={L.resumo.travou} />
        <Campo rotulo="Próximo passo" caminho={["resumo", "proximo"]} max={L.resumo.proximo} />
      </Parte>

      {(anterior || retro.length > 0) && (
        <Parte titulo="O que foi combinado antes" prefixos={["retrospectiva"]}
          texto={anterior ? <>Ajustes do relatório de {diaBr(anterior.de)} a {diaBr(anterior.ate)}. Diga o que foi feito e o que mudou nos números.</> : undefined}>
          {!retro.length && !travado && <button type="button" className="btn sm" onClick={usarAnterior}>Trazer os ajustes combinados</button>}
          {retro.length > 0 && <ListaDeTextos caminho={["retrospectiva"]} min={0} max={5} item="Ajuste combinado" novo={() => ({ ajuste: "", situacao: "", texto: "" })}>
            {(i) => (
              <>
                <Campo rotulo="Ajuste" caminho={["retrospectiva", i, "ajuste"]} max={L.retro.ajuste} linhas={1} />
                <div className="rp-campo" data-campo={`retrospectiva[${i}].situacao`}><span className="rp-campo-tit">Foi feito?</span>
                  <div className="seg" role="group" aria-label="Foi feito?">{Object.entries(tela.situacoes_retro).map(([codigo, nome]) => (
                    <button key={codigo} type="button" disabled={travado} className={retro[i]?.situacao === codigo ? "on" : ""} aria-pressed={retro[i]?.situacao === codigo}
                      onClick={() => mudar(["retrospectiva", i, "situacao"], codigo)}>{nome}</button>))}</div></div>
                <Campo rotulo="O que mudou" caminho={["retrospectiva", i, "texto"]} max={L.retro.texto} />
              </>
            )}
          </ListaDeTextos>}
        </Parte>
      )}

      <Parte titulo="Criativos" prefixos={["criativos"]} texto="A situação e os números vêm das conversas. Aqui se escreve o porquê e o que fazer.">
        {tela.criativos.map((c) => (
          <div key={c.chave} className="rp-item">
            <div className="rp-item-topo"><b>{c.nome}</b>{c.link && <a href={c.link} target="_blank" rel="noopener noreferrer" title="Abrir o anúncio"><ExternalLink size={14} /></a>}</div>
            <div className="rp-numeros"><span className={`rd-pill ${COR_SITUACAO[c.situacao] ?? ""}`}>{c.situacao}</span>
              {c.leads} leads · {c.conversaram} conversaram · {c.qualificados} qualificado{c.qualificados === 1 ? "" : "s"} · {c.contratos} contrato{c.contratos === 1 ? "" : "s"}</div>
            <Campo rotulo="O que o anúncio mostra (opcional)" caminho={["criativos", c.chave, "leitura"]} max={L.criativo.leitura} />
            <Campo rotulo="Por que deve ser" caminho={["criativos", c.chave, "por_que"]} max={L.criativo.por_que} />
            <Campo rotulo="O que fazer" caminho={["criativos", c.chave, "fazer"]} max={L.criativo.fazer} />
          </div>
        ))}
      </Parte>

      <Parte titulo="Por que o lead não virou contrato" prefixos={["leads"]}>
        <Campo rotulo="Texto do topo" caminho={["leads", "texto"]} max={L.leads.texto} />
        <ListaDeTextos caminho={["leads", "achados"]} min={0} max={4} item="Achado" novo={() => ""}>
          {(i) => <Campo rotulo="Achado" caminho={["leads", "achados", i]} max={L.leads.achado} />}
        </ListaDeTextos>
      </Parte>

      <Parte titulo="Quem chega e quem assina" prefixos={["publico"]}>
        <Campo rotulo="Texto do topo" caminho={["publico", "texto"]} max={L.publico.texto} />
        <ListaDeTextos caminho={["publico", "achados"]} min={0} max={4} item="Achado" novo={() => ""}>
          {(i) => <Campo rotulo="Achado" caminho={["publico", "achados", i]} max={L.publico.achado} />}
        </ListaDeTextos>
      </Parte>

      <Parte titulo="Pontos fortes" prefixos={["pontos_fortes"]}>
        <ListaDeTextos caminho={["pontos_fortes"]} min={0} max={5} item="Ponto forte" ordenar novo={() => ({ titulo: "", texto: "" })}>
          {(i) => (
            <>
              <Campo rotulo="Título" caminho={["pontos_fortes", i, "titulo"]} max={L.ponto.titulo} linhas={1} />
              <Campo rotulo="Texto" caminho={["pontos_fortes", i, "texto"]} max={L.ponto.texto} />
            </>
          )}
        </ListaDeTextos>
      </Parte>

      <Parte titulo="Próximos criativos" prefixos={["novos_criativos"]} texto="As frases passam pelo filtro das regras da OAB e do Meta: promessa, valor em dinheiro e “você tem direito” não entram.">
        <ListaDeTextos caminho={["novos_criativos"]} min={1} max={3} item="Ideia" ordenar rotulo={(i) => texto.novos_criativos?.[i]?.assunto || `Ideia ${i + 1}`}
          novo={() => ({ assunto: "", formato: "Vídeo de 20 a 40 s, com legenda", gancho: "", roteiro: ["", "", ""], mensagem: "", por_que: "" })}>
          {(i) => (
            <>
              <Campo rotulo="Assunto" caminho={["novos_criativos", i, "assunto"]} max={L.novo.assunto} linhas={1} />
              <Campo rotulo="Formato" caminho={["novos_criativos", i, "formato"]} max={L.novo.formato} linhas={1} />
              <Campo rotulo="Primeira frase" caminho={["novos_criativos", i, "gancho"]} max={L.novo.gancho} />
              <ListaDeTextos caminho={["novos_criativos", i, "roteiro"]} min={3} max={5} item="Passo" ordenar novo={() => ""}>
                {(j) => <Campo rotulo="Passo do roteiro" caminho={["novos_criativos", i, "roteiro", j]} max={L.novo.passo} />}
              </ListaDeTextos>
              <Campo rotulo="Mensagem pronta do botão" caminho={["novos_criativos", i, "mensagem"]} max={L.novo.mensagem} linhas={1} />
              <Campo rotulo="Por que esta ideia" caminho={["novos_criativos", i, "por_que"]} max={L.novo.por_que} />
            </>
          )}
        </ListaDeTextos>
      </Parte>

      <Parte titulo="Ajustes necessários" prefixos={["ajustes"]} texto="O primeiro sai em destaque: é o que mais aproxima do contrato. De 4 a 6, com no máximo 3 para a mesma pessoa.">
        <ListaDeTextos caminho={["ajustes"]} min={tela.min_ajustes} max={tela.max_ajustes} item="Ajuste" ordenar novo={() => ({ acao: "", porque: "", como: "", quem: "", prazo: "", medir: "" })}>
          {(i) => (
            <>
              <Campo rotulo="O que fazer" caminho={["ajustes", i, "acao"]} max={L.ajuste.acao} linhas={1} />
              <Campo rotulo="Por quê (com o número)" caminho={["ajustes", i, "porque"]} max={L.ajuste.porque} />
              <Campo rotulo="Como" caminho={["ajustes", i, "como"]} max={L.ajuste.como} />
              <div className="rp-dupla">
                <Campo rotulo="Quem" caminho={["ajustes", i, "quem"]} max={L.ajuste.quem} linhas={1} />
                <Campo rotulo="Até quando" caminho={["ajustes", i, "prazo"]} max={L.ajuste.prazo} linhas={1} />
              </div>
              <Campo rotulo="Como medir" caminho={["ajustes", i, "medir"]} max={L.ajuste.medir} />
            </>
          )}
        </ListaDeTextos>
      </Parte>
    </>
  );
}
