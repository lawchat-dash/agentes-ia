import { useMemo, useState } from "react";
import { Check, CircleAlert, Clock, ExternalLink, Info, PlayCircle, Plus, RefreshCw, X } from "lucide-react";
import { GuiaCriarMensagem } from "./GuiaCriarMensagem";
import { useCarregar } from "../../componentes/ui";
import { formatarTelefone } from "../../api";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";

// Follow-up no número oficial (docs/API_OFICIAL.md, 5.2): o escritório escolhe, por etapa, as mensagens aprovadas pela
// Meta que podem sair quando a janela de 24 h fecha. O motor reveza entre elas e nunca repete a mesma para o mesmo lead.
// Backend: GET /agentes/:id/followup/mensagens-oficiais (as de cada número do agente, com o número quando há mais de um) e config.followup.oficial.

export interface MensagemEscolhida { id: string; texto: string; canal?: string | null; numero?: string | null; horas?: number | null }
export type PorEtapa = Record<string, MensagemEscolhida[]>;
interface Mensagem { id: string; texto: string; situacao: "aprovado" | "em_analise" | "pausado" | "desconhecido"; categoria: string | null; numero?: string | null; canal?: string | null; horas?: number | null }
interface Resposta { oficial: boolean; mensagens: Mensagem[]; lido_em?: string }

const JANELA_H = 24;
/** Onde o escritório cria as mensagens do número oficial (pedido do dono, 13/12). */
export const URL_CRIAR_MENSAGEM = "https://painel.lawchat.com.br/minha-conta/modelos";
function CriarMensagem({ classe = "fu2-of-criar" }: { classe?: string }) {
  return <a className={classe} href={URL_CRIAR_MENSAGEM} target="_blank" rel="noopener noreferrer"><Plus size={14} />Criar mensagem<ExternalLink size={12} /></a>;
}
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
  const [guia, setGuia] = useState(false);
  const porId = useMemo(() => new Map((lista.dados?.mensagens ?? []).map((m) => [m.id, m])), [lista.dados]);
  const semMensagem = etapas.filter((e) => !(valor[e.codigo] ?? []).length);
  // Agente com vários números: cada número oficial tem as suas mensagens; a etapa precisa de uma em cada número.
  const numeros = useMemo(() => [...new Set((lista.dados?.mensagens ?? []).map((m) => m.numero).filter((n): n is string => Boolean(n)))].sort(), [lista.dados]);
  const faltaEm = (escolhidas: MensagemEscolhida[]) => numeros.filter((n) => !escolhidas.some((m) => (m.numero ?? porId.get(m.id)?.numero) === n));

  const ordenados = [...passos].sort((a, b) => a - b);
  const rotulo = (h: number) => h < 1 ? `${Math.round(h * 60)} min` : h >= 24 && h % 24 === 0 ? `${h / 24} ${h === 24 ? "dia" : "dias"}` : `${Math.round(h)} h`;
  const livres = ordenados.filter((h) => h < JANELA_H - 1).map(rotulo);
  const aprovadas = ordenados.filter((h) => h >= JANELA_H - 1).map(rotulo);
  const juntar = (l: string[]) => l.length <= 1 ? l.join("") : `${l.slice(0, -1).join(", ")} e ${l[l.length - 1]}`;

  return (
    <div className="fu2-card fu2-painel fu2-of sobrio">
      <div className="fu2-of-cab">
        <div>
          <h3>Mensagens aprovadas por etapa</h3>
          <p>Depois de 24 h sem o lead escrever, o WhatsApp oficial só aceita mensagens aprovadas pela Meta. Aqui você escolhe quais delas cada etapa pode usar.</p>
        </div>
        <div className="fu2-of-ph-acoes">
          <button type="button" className="fu2-of-criar" onClick={() => setGuia(true)}><PlayCircle size={14} />Ver passo a passo</button>
          <CriarMensagem classe="fu2-of-criar forte" />
        </div>
      </div>

      <ol className="fu2-of-como">
        <li><span>1</span><div><b>Crie as mensagens</b><small>Em Minha conta › Modelos, tipo Atendimento, categoria Marketing, no número deste agente.</small></div></li>
        <li><span>2</span><div><b>Espere a aprovação</b><small>A Meta analisa cada mensagem. Costuma levar de minutos a 24 h.</small></div></li>
        <li><span>3</span><div><b>Escolha por etapa</b><small>Marque 2 ou mais por etapa. O sistema reveza e nunca repete para o mesmo lead.</small></div></li>
      </ol>

      <p className="fu2-of-resumo">
        <Info size={14} />
        {aprovadas.length
          ? <span>Neste agente, {livres.length ? <>as tentativas de <b>{juntar(livres)}</b> a IA escreve; </> : null}as de <b>{juntar(aprovadas)}</b> saem com uma das mensagens escolhidas para a etapa do lead.</span>
          : <span>Com a cadência atual, todas as tentativas saem antes de 24 h, escritas pela IA. As mensagens daqui ficam de reserva.</span>}
      </p>

      {lista.erro && <p className="fu2-of-erro"><CircleAlert size={14} />Não deu para buscar as mensagens do número: {lista.erro}</p>}

      <div className="fu2-of-tabela" role="table" aria-label="Mensagens por etapa">
        <div className="fu2-of-tr cab" role="row"><span role="columnheader">Etapa</span><span role="columnheader">Mensagens</span><span role="columnheader">Situação</span><span /></div>
        {etapas.map((e) => {
          const escolhidas = valor[e.codigo] ?? [];
          const n = escolhidas.length;
          return (
            <div key={e.codigo} className="fu2-of-tr" role="row">
              <b role="cell">{e.nome}</b>
              <div role="cell" className="fu2-of-msgs">
                {n === 0 ? <span className="fu2-of-nada">Nenhuma mensagem escolhida</span>
                  : escolhidas.map((m) => {
                    const atual = porId.get(m.id);
                    return (
                      <div key={m.id} className="fu2-of-item">
                        <Saude situacao={lista.dados ? atual?.situacao : "aprovado"} />
                        <span className="fu2-of-txt" title={exemplo(atual?.texto ?? m.texto)}>{atual?.numero ? `${formatarTelefone(atual.numero)} · ` : ""}{exemplo(atual?.texto ?? m.texto)}</span>
                        <button type="button" className="fu2-of-tirar" aria-label="Tirar esta mensagem da etapa"
                          onClick={() => aoMudar({ ...valor, [e.codigo]: escolhidas.filter((x) => x.id !== m.id) })}><X size={13} /></button>
                      </div>
                    );
                  })}
              </div>
              {(() => {
                const falta = n ? faltaEm(escolhidas) : [];
                return falta.length
                  ? <span role="cell" className="fu2-of-sit aviso" title={`Sem mensagem em: ${falta.map(formatarTelefone).join(", ")}`}>
                      <i />{`Falta em ${falta.length === 1 ? formatarTelefone(falta[0]) : `${falta.length} números`}`}</span>
                  : <span role="cell" className={`fu2-of-sit ${n === 0 ? "ruim" : n === 1 ? "aviso" : "ok"}`}>
                      <i />{n === 0 ? "Não sai depois de 24 h" : n === 1 ? "Só 1: sem revezar" : `Revezando ${n}`}</span>;
              })()}
              <span role="cell"><button type="button" className="fu2-of-escolher" onClick={() => setAberta(e.codigo)}>{n ? "Alterar" : "Escolher"}</button></span>
            </div>
          );
        })}
      </div>

      <GuiaCriarMensagem aberto={guia} aoFechar={() => setGuia(false)} />
      <Escolha aberta={aberta} etapas={etapas} valor={valor} lista={lista.dados?.mensagens ?? null} carregando={lista.carregando}
        aoAtualizar={() => lista.recarregar()} aoFechar={() => setAberta(null)}
        aoSalvar={(codigo, ids) => {
          const porIdAgora = new Map((lista.dados?.mensagens ?? []).map((m) => [m.id, m]));
          aoMudar({ ...valor, [codigo]: ids.map((id) => {
            const m = porIdAgora.get(id);
            return { id, texto: m?.texto ?? "", ...(m?.canal ? { canal: m.canal, numero: m.numero ?? null } : {}),
                     ...(m?.horas != null ? { horas: m.horas } : {}) };
          }) });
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

  const aprovadas = (lista ?? []).filter((m) => m.situacao === "aprovado");
  const esperando = (lista ?? []).filter((m) => m.situacao !== "aprovado");
  const linha = (m: Mensagem) => {
    const pode = m.situacao === "aprovado";
    const on = pode && marcadas.includes(m.id);
    const outras = usadaEm(m.id);
    return (
      <button key={m.id} type="button" role="checkbox" aria-checked={on} disabled={!pode}
        className={`fu2-of-opcao${on ? " on" : ""}${pode ? "" : " off"}`} onClick={() => alternar(m.id)}>
        <span className="fu2-of-marca" aria-hidden>{on && <Check size={13} strokeWidth={3} />}</span>
        <span className="fu2-of-corpo">
          <Balao texto={m.texto} apagado={!pode} />
          <span className="fu2-of-info">
            {pode
              ? <>{m.numero && <span className="fu2-of-tipo">{formatarTelefone(m.numero)}</span>}
                  {m.categoria && <span className="fu2-of-tipo">{CATEGORIA[m.categoria] ?? m.categoria}</span>}
                  {outras.length > 0 && <span className="fu2-of-tambem">Também em {outras.join(", ")}</span>}</>
              : <span className="fu2-of-tipo espera"><Clock size={11} />{m.situacao === "em_analise" ? "Aguardando aprovação da Meta" : "Pausada pela Meta"}</span>}
          </span>
        </span>
      </button>
    );
  };

  return (
    <Dialog open={Boolean(aberta)} onOpenChange={(v) => { if (!v) aoFechar(); }}>
      <DialogContent className="sm:max-w-xl fu2-of-dialogo">
        <DialogHeader>
          <DialogTitle>Mensagens de {etapa?.nome}</DialogTitle>
          <DialogDescription>Marque as mensagens aprovadas que podem sair nesta etapa. Com 2 ou mais, o sistema reveza entre elas.</DialogDescription>
        </DialogHeader>
        <div className="fu2-of-lista">
          {carregando && !lista ? <p className="fu2-of-vazio">Buscando as mensagens do número…</p>
            : !lista?.length ? <p className="fu2-of-vazio">Este número ainda não tem mensagem aprovada pela Meta. Crie a mensagem, espere a aprovação e clique em <b>Atualizar lista</b>.<br /><CriarMensagem classe="fu2-of-criar cheio" /></p>
            : <>
                {aprovadas.map(linha)}
                {esperando.length > 0 && <>
                  <p className="fu2-of-grupo">Ainda não podem ser usadas</p>
                  {esperando.map(linha)}
                </>}
              </>}
        </div>
        <div className="fu2-of-rodape">
          <button type="button" className="fu2-of-atualizar" onClick={aoAtualizar} disabled={carregando}>
            <RefreshCw size={14} className={carregando ? "gira" : ""} />Atualizar lista</button>
          <CriarMensagem classe="fu2-of-atualizar" />
          <span className="fu2-of-conta">{marcadas.length ? `${marcadas.length} ${marcadas.length === 1 ? "marcada" : "marcadas"}` : "Nenhuma marcada"}</span>
          <button type="button" className="fu2-of-salvar" onClick={() => aberta && aoSalvar(aberta, marcadas)}>
            {marcadas.length ? "Usar nesta etapa" : "Deixar sem mensagem"}</button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
