import { useMemo, useState } from "react";
import { CircleAlert, ListChecks, RefreshCw, Repeat, Sparkles, BadgeCheck, X } from "lucide-react";
import { useCarregar } from "../../componentes/ui";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";

// Follow-up no número oficial (docs/API_OFICIAL.md, 5.2): o escritório escolhe, por etapa, as mensagens aprovadas pela
// Meta que podem sair quando a janela de 24 h fecha. O motor reveza entre elas e nunca repete a mesma para o mesmo lead.
// Backend: GET /agentes/:id/followup/mensagens-oficiais (só as do número deste agente) e config.followup.oficial.

export interface MensagemEscolhida { id: string; texto: string }
export type PorEtapa = Record<string, MensagemEscolhida[]>;
interface Mensagem { id: string; texto: string; situacao: "aprovado" | "em_analise" | "pausado" | "desconhecido"; categoria: string | null }
interface Resposta { oficial: boolean; mensagens: Mensagem[]; lido_em?: string }

const JANELA_H = 24;
const CATEGORIA: Record<string, string> = { marketing: "Marketing", utilidade: "Aviso", autenticacao: "Código" };

/** O texto como o lead vê: {{1}} / {{nome}} viram um nome de exemplo; outras variáveis, reticências. */
export function exemplo(texto: string): string {
  let primeira = true;
  return texto.replace(/\{\{\s*([^}]*)\s*\}\}/g, (_t, nome: string) => {
    const n = nome.trim().toLowerCase();
    if (n === "1" || n === "nome" || (primeira && !n)) { primeira = false; return "Maria"; }
    primeira = false;
    return n.includes("benef") || n === "2" ? "BPC" : "…";
  });
}

function Balao({ texto, apagado = false }: { texto: string; apagado?: boolean }) {
  return <div className={`fu2-of-balao${apagado ? " apagado" : ""}`}>{exemplo(texto) || "(mensagem sem texto)"}</div>;
}

function Saude({ situacao }: { situacao?: Mensagem["situacao"] }) {
  const mapa: Record<string, [string, string]> = {
    aprovado: ["ok", "Aprovada"], em_analise: ["espera", "Aguardando a Meta"], pausado: ["ruim", "Pausada pela Meta"],
    desconhecido: ["ruim", "Não está mais aprovada"],
  };
  const [classe, rotulo] = mapa[situacao ?? "desconhecido"] ?? mapa.desconhecido;
  return <span className={`fu2-of-saude ${classe}`} title={rotulo} aria-label={rotulo} />;
}

export function MensagensOficiais({ idAgente, etapas, passos, valor, aoMudar }: {
  idAgente: string;
  etapas: { codigo: string; nome: string }[];
  passos: number[];                      // horas de cada tentativa (as de 24 h em diante saem como mensagem aprovada)
  valor: PorEtapa;
  aoMudar: (v: PorEtapa) => void;
}) {
  const lista = useCarregar<Resposta>(`/agentes/${idAgente}/followup/mensagens-oficiais`, [idAgente], { guardar: false });
  const [aberta, setAberta] = useState<string | null>(null);
  const porId = useMemo(() => new Map((lista.dados?.mensagens ?? []).map((m) => [m.id, m])), [lista.dados]);
  const comModelo = passos.filter((h) => h >= JANELA_H - 1).length;
  const semMensagem = etapas.filter((e) => !(valor[e.codigo] ?? []).length);

  return (
    <div className="fu2-card fu2-painel fu2-of">
      <div className="fu2-ph"><h3><BadgeCheck size={16} className="c-verde" />Mensagens aprovadas do número oficial</h3>
        {semMensagem.length
          ? <span className="fu2-of-selo aviso">{semMensagem.length === etapas.length ? "Nenhuma etapa com mensagem" : `${semMensagem.length} ${semMensagem.length === 1 ? "etapa" : "etapas"} sem mensagem`}</span>
          : <span className="fu2-of-selo ok">Pronto</span>}
      </div>
      <p className="fu2-sub">Depois de 24 h sem o lead escrever, o WhatsApp só aceita mensagem aprovada pela Meta.
        {comModelo ? ` ${comModelo === 1 ? "A última tentativa sai" : `As ${comModelo} últimas tentativas saem`} com uma das mensagens escolhidas para a etapa do lead.` : " Com a cadência atual, todas as tentativas saem antes disso, escritas pela IA."}
        {" "}O sistema reveza as mensagens e nunca manda a mesma duas vezes para a mesma pessoa.</p>

      <div className="fu2-of-linha">
        {[...passos].sort((a, b) => a - b).map((h) => {
          const modelo = h >= JANELA_H - 1;
          const [n, u] = h < 1 ? [Math.round(h * 60), "min"] : h >= 24 && h % 24 === 0 ? [h / 24, h === 24 ? "dia" : "dias"] : [Math.round(h), Math.round(h) === 1 ? "hora" : "horas"];
          return <span key={h} className={`fu2-of-passo${modelo ? " modelo" : ""}`}>
            {modelo ? <BadgeCheck size={13} /> : <Sparkles size={13} />}{n} {u} · {modelo ? "mensagem aprovada" : "IA escreve"}</span>;
        })}
      </div>

      {lista.erro && <p className="fu2-of-erro"><CircleAlert size={14} />Não deu para buscar as mensagens do número: {lista.erro}</p>}

      <div className="fu2-of-etapas">
        {etapas.map((e) => {
          const escolhidas = valor[e.codigo] ?? [];
          const n = escolhidas.length;
          return (
            <div key={e.codigo} className="fu2-of-etapa">
              <div className="fu2-of-etapa-cab"><b>{e.nome}</b>
                {n === 0 ? <span className="fu2-of-selo ruim">Nenhuma mensagem</span>
                  : n === 1 ? <span className="fu2-of-selo aviso">Só 1 mensagem</span>
                  : <span className="fu2-of-selo ok"><Repeat size={12} />Rodízio · {n} mensagens</span>}
              </div>
              {escolhidas.map((m) => {
                const atual = porId.get(m.id);
                return (
                  <div key={m.id} className="fu2-of-msg">
                    <Saude situacao={lista.dados ? atual?.situacao : "aprovado"} />
                    <Balao texto={atual?.texto ?? m.texto} />
                    {atual?.categoria && <span className="fu2-of-tipo">{CATEGORIA[atual.categoria] ?? atual.categoria}</span>}
                    <button type="button" className="fu2-of-tirar" aria-label="Tirar esta mensagem da etapa"
                      onClick={() => aoMudar({ ...valor, [e.codigo]: escolhidas.filter((x) => x.id !== m.id) })}><X size={14} /></button>
                  </div>
                );
              })}
              {n === 0 && <p className="fu2-ajuda">Sem mensagem, as tentativas depois de 24 h desta etapa não saem.</p>}
              {n === 1 && <p className="fu2-ajuda">Escolha pelo menos 2 para revezar e proteger o número.</p>}
              <button type="button" className="fu2-btn-borda" onClick={() => setAberta(e.codigo)}><ListChecks size={14} />Escolher mensagens</button>
            </div>
          );
        })}
      </div>

      <Escolha aberta={aberta} etapas={etapas} valor={valor} lista={lista.dados?.mensagens ?? null} carregando={lista.carregando}
        aoAtualizar={() => lista.recarregar()} aoFechar={() => setAberta(null)}
        aoSalvar={(codigo, ids) => {
          const textos = new Map((lista.dados?.mensagens ?? []).map((m) => [m.id, m.texto]));
          aoMudar({ ...valor, [codigo]: ids.map((id) => ({ id, texto: textos.get(id) ?? "" })) });
          setAberta(null);
        }} />
    </div>
  );
}

function Escolha({ aberta, etapas, valor, lista, carregando, aoAtualizar, aoFechar, aoSalvar }: {
  aberta: string | null; etapas: { codigo: string; nome: string }[]; valor: PorEtapa; lista: Mensagem[] | null; carregando: boolean;
  aoAtualizar: () => void; aoFechar: () => void; aoSalvar: (codigo: string, ids: string[]) => void;
}) {
  const [marcadas, setMarcadas] = useState<string[]>([]);
  const [deQual, setDeQual] = useState<string | null>(null);
  if (aberta !== deQual) {                     // abriu outra etapa: começa com o que ela já tem
    setDeQual(aberta);
    setMarcadas((aberta ? valor[aberta] ?? [] : []).map((m) => m.id));
  }
  const etapa = etapas.find((e) => e.codigo === aberta);
  const usadaEm = (id: string) => etapas.filter((e) => e.codigo !== aberta && (valor[e.codigo] ?? []).some((m) => m.id === id)).map((e) => e.nome);
  const alternar = (id: string) => setMarcadas((m) => (m.includes(id) ? m.filter((x) => x !== id) : [...m, id]));

  return (
    <Dialog open={Boolean(aberta)} onOpenChange={(v) => { if (!v) aoFechar(); }}>
      <DialogContent className="sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>Escolher mensagens · {etapa?.nome}</DialogTitle>
          <DialogDescription>Mensagens aprovadas pela Meta para este número. Marque as que podem sair nesta etapa.</DialogDescription>
        </DialogHeader>
        <div className="fu2-of-lista">
          {carregando && !lista ? <p className="fu2-ajuda">Buscando as mensagens do número…</p>
            : !lista?.length ? <p className="fu2-ajuda">Este número ainda não tem mensagem aprovada. Crie na Helena (Configurações › Modelos) e volte aqui.</p>
            : lista.map((m) => {
              const pode = m.situacao === "aprovado";
              const outras = usadaEm(m.id);
              return (
                <label key={m.id} className={`fu2-of-opcao${pode ? "" : " off"}`}>
                  <input type="checkbox" disabled={!pode} checked={marcadas.includes(m.id)} onChange={() => alternar(m.id)} />
                  <Balao texto={m.texto} apagado={!pode} />
                  <small>{!pode ? (m.situacao === "em_analise" ? "Aguardando a Meta" : "Pausada pela Meta")
                    : outras.length ? `Também em ${outras.join(", ")}` : m.categoria ? CATEGORIA[m.categoria] ?? "" : ""}</small>
                </label>
              );
            })}
        </div>
        <div className="fu2-of-rodape">
          <button type="button" className="fu2-btn-borda" onClick={aoAtualizar}><RefreshCw size={14} />Atualizar da Helena</button>
          <span className="fu2-ajuda">{marcadas.length} {marcadas.length === 1 ? "marcada" : "marcadas"}</span>
          <button type="button" className="fu2-btn-borda alto" onClick={() => aberta && aoSalvar(aberta, marcadas)}>Usar nesta etapa</button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
