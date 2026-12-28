import { useEffect, useState } from "react";
import { Bell, Check, ChevronRight } from "lucide-react";
import { api, enviar, ErroApi } from "../../api";
import { eIPhone, noAplicativo } from "@/lib/celular";
import { daParaNotificar, desligarNotificacoes, ligarNotificacoes, notificacoesLigadas, testarNotificacao, type OpcoesDeAviso } from "@/lib/push";
import { useSessao } from "../../sessao";
import { Interruptor, useAvisar } from "../ui";
import { Folha } from "./Folha";

/** Linha do "Mais" e a folha das notificações. Só aparece quando o servidor diz que esta pessoa pode ligar. */
export function NotificacoesCelular() {
  const { eu } = useSessao();
  const avisar = useAvisar();
  const [opcoes, setOpcoes] = useState<OpcoesDeAviso | null>(null);
  const [aberta, setAberta] = useState(false);
  const [contasAbertas, setContasAbertas] = useState(false);
  const [ligado, setLigado] = useState(false);
  const [bloqueado, setBloqueado] = useState(false);
  const [ocupado, setOcupado] = useState(false);

  useEffect(() => {
    let vivo = true;
    api<OpcoesDeAviso>("/notificacoes-celular").then((o) => { if (vivo) setOpcoes(o); }).catch(() => undefined);
    notificacoesLigadas().then((v) => { if (vivo) setLigado(v); }).catch(() => undefined);
    return () => { vivo = false; };
  }, []);

  if (!opcoes?.disponivel || !eu) return null;
  const precisaInstalar = eIPhone() && !noAplicativo();
  const pode = daParaNotificar() && !precisaInstalar;
  const escolhidos = opcoes.escolhidos ?? [];
  const contas = opcoes.contas ?? null;
  const lista = opcoes.opcoes_contas ?? null;

  const mudar = async (v: boolean) => {
    if (ocupado) return;
    setOcupado(true);
    try {
      if (!v) { await desligarNotificacoes(); setLigado(false); }
      else if ((await ligarNotificacoes(opcoes.chave!, eu.id)) === "negado") setBloqueado(true);
      else { setLigado(true); setBloqueado(false); }
    } catch (e) { avisar(e instanceof ErroApi ? e.message : "Não deu para ligar as notificações neste celular. Confira a internet e tente de novo.", "bad"); } finally { setOcupado(false); }
  };
  const salvar = async (novo: Partial<OpcoesDeAviso>) => {
    const antes = opcoes, depois = { ...opcoes, ...novo };
    setOpcoes(depois);
    try { await enviar("/notificacoes-celular/preferencias", { grupos: depois.escolhidos, contas: depois.contas }, "PUT"); }
    catch (e) { setOpcoes(antes); avisar(e instanceof Error ? e.message : "Não deu para salvar.", "bad"); }
  };
  const trocarGrupo = (codigo: string, v: boolean) => void salvar({ escolhidos: v ? [...escolhidos, codigo] : escolhidos.filter((g) => g !== codigo) });
  const trocarConta = (id: string) => {
    const atual = contas ?? [];
    const nova = atual.includes(id) ? atual.filter((c) => c !== id) : [...atual, id];
    void salvar({ contas: nova.length ? nova : null });
  };
  const testar = async () => {
    setOcupado(true);
    try { await testarNotificacao(); avisar("Enviada. Ela chega em alguns segundos.", "ok"); }
    catch (e) { avisar(e instanceof Error ? e.message : "Não deu para mandar.", "bad"); } finally { setOcupado(false); }
  };

  return (
    <section className="cel-grupo">
      <ul><li>
        <button type="button" className="cel-linha" onClick={() => setAberta(true)}>
          <span className="cel-linha-ic"><Bell aria-hidden /></span><span className="cel-linha-t">Notificações</span>
          <span className="cel-linha-v">{ligado ? "Ligadas" : "Desligadas"}</span><ChevronRight className="cel-linha-seta" aria-hidden />
        </button>
      </li></ul>
      <Folha aberta={aberta} aoFechar={() => setAberta(false)} titulo="Notificações">
        {!pode ? (
          <p className="cel-nota">{precisaInstalar
            ? "No iPhone, as notificações só funcionam com o painel na tela inicial. Coloque por \"Colocar na tela inicial\", abra pelo ícone e volte aqui."
            : "O navegador deste celular não aceita notificações. Abra o painel pelo Chrome."}</p>
        ) : <>
          <div className="cel-opcoes">
            <div className="cel-opcao"><span>Receber neste celular<small>Os mesmos avisos do sininho</small></span>
              <Interruptor ligado={ligado} aoMudar={(v) => void mudar(v)} rotulo="Receber notificações neste celular" /></div>
          </div>
          {bloqueado && <p className="cel-nota">O celular está bloqueando. Libere as notificações do {noAplicativo() ? "LawChat" : "navegador"} nos Ajustes do aparelho e ligue de novo.</p>}
          {ligado && <>
            <h3 className="cel-opcoes-t">Avisar quando</h3>
            <div className="cel-opcoes">
              {(opcoes.grupos ?? []).map((g) => (
                <div className="cel-opcao" key={g.codigo}><span>{g.nome}<small>{g.descricao}</small></span>
                  <Interruptor ligado={escolhidos.includes(g.codigo)} aoMudar={(v) => trocarGrupo(g.codigo, v)} rotulo={g.nome} /></div>
              ))}
            </div>
            {lista && <>
              <h3 className="cel-opcoes-t">De quais contas</h3>
              <div className="cel-opcoes">
                <button type="button" className="cel-opcao" onClick={() => setContasAbertas(true)}>
                  <span>{contas ? `${contas.length} ${contas.length === 1 ? "conta" : "contas"}` : "Todas as contas"}</span><ChevronRight className="cel-linha-seta" aria-hidden /></button>
              </div>
            </>}
            <p className="cel-nota">O nome do lead não aparece na notificação. Ao tocar, ela abre a conversa.</p>
            <button type="button" className="btn cel-largo" disabled={ocupado} onClick={() => void testar()}>Mandar uma de teste</button>
          </>}
        </>}
      </Folha>
      <Folha aberta={contasAbertas} aoFechar={() => setContasAbertas(false)} titulo="De quais contas" cheia
        rodape={<button type="button" className="btn pri" onClick={() => setContasAbertas(false)}>Pronto</button>}>
        <div className="cel-opcoes">
          <button type="button" className="cel-opcao" aria-pressed={!contas} onClick={() => void salvar({ contas: null })}><span>Todas as contas</span>{!contas && <Check className="cel-opcao-ok" aria-hidden />}</button>
          {(lista ?? []).map((c) => {
            const on = Boolean(contas?.includes(c.id));
            return <button type="button" className="cel-opcao" key={c.id} aria-pressed={on} onClick={() => trocarConta(c.id)}><span>{c.nome}</span>{on && <Check className="cel-opcao-ok" aria-hidden />}</button>;
          })}
        </div>
      </Folha>
    </section>
  );
}
