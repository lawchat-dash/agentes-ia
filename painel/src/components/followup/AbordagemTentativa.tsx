import { useState } from "react";
import { Check, ChevronRight, CircleAlert, Gavel, HandCoins, Heart, Lightbulb, MessageCircleQuestion, ShieldCheck, Sparkles, Timer, TrendingUp, Video, Zap, type LucideIcon } from "lucide-react";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";

/** As abordagens que o escritório pode fixar numa tentativa. Os códigos são os de app/followup/estrategia.py (ABORDAGENS):
 * regras.validar recusa qualquer outro. Os exemplos são só ilustração; quem escreve é a IA, com o caso de cada lead. */
interface Abordagem { codigo: string; nome: string; resumo: string; exemplo: string; nota?: string; Icone: LucideIcon; cor: string }
export const ABORDAGENS: Abordagem[] = [
  { codigo: "pergunta_com_motivo", nome: "Retomar a pergunta", Icone: MessageCircleQuestion, cor: "verde",
    resumo: "Volta à pergunta que ficou parada e explica por que ela importa.",
    exemplo: "Falta só um detalhe para eu entender o seu caso, e ele muda o caminho do pedido. Posso te perguntar agora?" },
  { codigo: "facilitar", nome: "Facilitar a resposta", Icone: Zap, cor: "azul",
    resumo: "Tira o esforço: aceita data aproximada, poucas palavras ou um áudio.",
    exemplo: "Não precisa lembrar a data certinha. Pode ser bem por alto, ou um áudio do seu jeito. 🙂" },
  { codigo: "urgencia", nome: "Mostrar a urgência", Icone: Timer, cor: "ambar",
    resumo: "Mostra o que a pessoa pode perder se deixar para depois, sem ameaça.",
    exemplo: "⚠️ Quem demora para fazer o pedido pode deixar de receber por esses meses. Vamos adiantar hoje?" },
  { codigo: "ganho", nome: "Mostrar o ganho", Icone: TrendingUp, cor: "verde",
    resumo: "Faz a pessoa enxergar o dinheiro que pode entrar todo mês, sempre “se for aprovado”.",
    exemplo: "💰 Se for aprovado, é um valor que entra todo mês e ajuda nas contas da casa. Quer seguir?" },
  { codigo: "confianca", nome: "Passar confiança", Icone: ShieldCheck, cor: "azul",
    resumo: "Para quem está com receio: tudo por aqui, sem pressa e com espaço para perguntar.",
    exemplo: "É tudo por aqui mesmo, e você decide no seu tempo. Ficou alguma dúvida antes de seguir?" },
  { codigo: "dor", nome: "Lembrar o que a pessoa contou", Icone: Heart, cor: "vermelho",
    resumo: "Parte da dificuldade que a própria pessoa contou, com respeito.",
    exemplo: "Você me contou que ficou difícil fazer o serviço de antes. Isso conta bastante na hora de ver o seu caso.",
    nota: "Só entra se o lead já contou algo do caso dele." },
  { codigo: "mito", nome: "Corrigir uma ideia errada", Icone: Lightbulb, cor: "ambar",
    resumo: "Para quem acha que não tem direito: explica algo que muita gente entende errado.",
    exemplo: "Muita gente desiste por achar que não tem direito, sem nem conferir. Vamos olhar o seu caso com calma?" },
  { codigo: "custo_zero", nome: "Sem risco para começar", Icone: HandCoins, cor: "roxo",
    resumo: "Lembra que os honorários só são pagos se o benefício for aprovado.",
    exemplo: "Os honorários só são pagos se o benefício for aprovado, como está no contrato. Podemos seguir?",
    nota: "Só entra do Closer em diante. Antes disso, a IA usa a automática." },
  { codigo: "videochamada", nome: "Oferecer videochamada", Icone: Video, cor: "azul",
    resumo: "Para quem está com receio: oferece uma videochamada com a sua equipe.",
    exemplo: "Se quiser, alguém da nossa equipe faz uma videochamada com você e tira as dúvidas. Quer que eu peça para marcarem?",
    nota: "Só entra do Closer em diante. Se a pessoa aceitar, a IA sai da conversa e a sua equipe é avisada para marcar." },
  { codigo: "decisao", nome: "Pedir uma decisão", Icone: Gavel, cor: "cinza",
    resumo: "Pergunta direta e leve, com duas opções para a pessoa escolher.",
    exemplo: "Seu caso continua aberto aqui comigo. Fica melhor seguir agora ou mais tarde?" },
];
const porCodigo = (codigo?: string) => ABORDAGENS.find((a) => a.codigo === codigo);

/** A ordem da automática em cada tempo (estrategia.MOMENTOS e o plano do SDR, sem "dor", que depende do relato do lead). */
const ORDEM: [number, string[]][] = [[2.5, ["pergunta_com_motivo", "facilitar"]], [12, ["facilitar", "mito"]], [36, ["urgencia", "mito", "ganho"]],
  [120, ["ganho", "mito", "confianca"]], [264, ["confianca", "decisao", "ganho", "mito"]],
  [Infinity, ["decisao", "ganho", "mito", "urgencia", "confianca"]]];
export interface PlanoDaTentativa { codigo: string; automatica: string; repete?: number }
/** A abordagem de cada tentativa, como o motor faz (agente.planejar): nada repete na mesma sequência, e a que está marcada para
 * uma tentativa seguinte fica guardada para ela. Recebe as tentativas em ordem de tempo. */
export function planoDasAbordagens(passos: { apos_horas: number; abordagem?: string }[]): PlanoDaTentativa[] {
  const usadas: string[] = [];
  return passos.map((p, i) => {
    const guardadas = passos.slice(i + 1).map((x) => x.abordagem);
    const ordem = [...ORDEM.find(([ate]) => p.apos_horas <= ate)?.[1] ?? ORDEM[0][1], ...ORDEM.flatMap(([, l]) => l)];
    const automatica = ordem.find((a) => !usadas.includes(a) && !guardadas.includes(a)) ?? ordem.find((a) => !usadas.includes(a)) ?? ordem[0];
    const repete = p.abordagem && usadas.includes(p.abordagem) ? usadas.indexOf(p.abordagem) + 1 : undefined;
    const codigo = p.abordagem && !repete ? p.abordagem : automatica;
    usadas.push(codigo);
    return { codigo, automatica, repete };
  });
}
export const nomeDaAbordagem = (codigo: string) => porCodigo(codigo)?.nome ?? "";

/** A abordagem de uma tentativa: o bloco no cartão e a janela para trocar. `outras`: onde cada abordagem já foi escolhida. */
export function AbordagemTentativa({ numero, plano, tempo, valor, outras, aoMudar }: {
  numero: number; plano: PlanoDaTentativa; tempo: string; valor?: string; outras: Record<string, number>; aoMudar: (codigo?: string) => void;
}) {
  const [aberta, setAberta] = useState(false);
  const fixa = porCodigo(valor);
  const auto = porCodigo(plano.automatica) ?? ABORDAGENS[0];
  const atual = fixa ?? auto;
  const escolher = (codigo?: string) => { aoMudar(codigo); setAberta(false); };
  return (
    <>
      <button type="button" className={`fu2-abord${fixa ? " fixa" : ""}`} onClick={() => setAberta(true)} aria-haspopup="dialog"
        aria-label={`Abordagem da tentativa ${numero}: ${atual.nome}${fixa ? "" : " (automática)"}. Trocar`}>
        <span className={`fu2-chip ${atual.cor}`}><atual.Icone size={16} /></span>
        <span className="tx"><small>Abordagem {fixa ? "escolhida por você" : "automática"}</small><b>{atual.nome}</b><span>{atual.resumo}</span>
          {fixa && plano.repete && <span className="rep"><CircleAlert size={12} />Já sai na tentativa {plano.repete}. Para não repetir, aqui a IA usa outra.</span>}</span>
        <span className="tr">Trocar<ChevronRight size={14} /></span>
      </button>
      <Dialog open={aberta} onOpenChange={setAberta}>
        <DialogContent className="max-w-3xl max-h-[88vh] flex flex-col gap-0 p-0 overflow-hidden">
          <DialogHeader className="px-5 pt-5 pb-3 border-b">
            <DialogTitle>Abordagem da tentativa {numero}</DialogTitle>
            <DialogDescription>Enviada {tempo} depois da última mensagem da IA, se a pessoa não responder. Escolha a ideia; a IA escreve a mensagem com o caso de cada lead.</DialogDescription>
          </DialogHeader>
          <div className="fu2-abord-lista" role="radiogroup" aria-label={`Abordagem da tentativa ${numero}`}>
            <button type="button" role="radio" aria-checked={!fixa} className={`fu2-abord-op auto${fixa ? "" : " on"}`} onClick={() => escolher(undefined)}>
              <span className="fu2-chip roxo"><Sparkles size={16} /></span>
              <span className="tx"><b>Automática <em>Recomendada</em></b>
                <span>A IA segue o tempo da tentativa e o que a pessoa falou, sem repetir. Para {tempo}, começa por <strong>{auto.nome.toLowerCase()}</strong>.</span></span>
              <span className="ok">{!fixa && <Check size={14} strokeWidth={3} />}</span>
            </button>
            {ABORDAGENS.map((a) => (
              <button key={a.codigo} type="button" role="radio" aria-checked={fixa === a} className={`fu2-abord-op${fixa === a ? " on" : ""}`} onClick={() => escolher(a.codigo)}>
                <span className={`fu2-chip ${a.cor}`}><a.Icone size={16} /></span>
                <span className="tx"><b>{a.nome}{outras[a.codigo] ? <em className="amb">Na tentativa {outras[a.codigo]}</em> : null}</b>
                  <span>{a.resumo}</span><q>{a.exemplo}</q>{a.nota && <small>{a.nota}</small>}</span>
                <span className="ok">{fixa === a && <Check size={14} strokeWidth={3} />}</span>
              </button>
            ))}
          </div>
          <p className="fu2-abord-pe">As mensagens acima são só exemplos. Se a abordagem não combinar com o caso do lead, a IA usa a automática.</p>
        </DialogContent>
      </Dialog>
    </>
  );
}
