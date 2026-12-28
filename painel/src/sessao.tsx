import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { PAPEIS_LAWCHAT, api, ativarCacheDoUsuario, escolherEscritorio, escolherVisao, escritorioEscolhido, visaoEscolhida, type Catalogo, type Eu, type Visao } from "./api";
import { conferirNotificacoes, desligarAoSair } from "@/lib/push";

interface Sessao {
  eu: Eu | null;
  catalogo: Catalogo | null;
  carregando: boolean;
  admin: boolean;                          // vale para a tela: LawChat olhando como LawChat
  podeGerir: boolean;
  lawchat: boolean;                        // a pessoa é da LawChat (dono ou equipe), qualquer que seja a visão
  dono: boolean;                           // dono da LawChat (cuida da equipe)
  visao: Visao;                            // como a LawChat está olhando o escritório
  trocarVisao: (v: Visao) => void;
  escritorio: string | null;               // escritório em uso (admin escolhe; os outros têm o seu)
  escritorioLawchat: string | null;        // a conta da própria LawChat (para onde "Voltar para a conta" leva)
  trocarEscritorio: (id: string | null) => void;
  recarregar: () => Promise<void>;
  sair: () => Promise<void>;
}

const Contexto = createContext<Sessao | null>(null);

export function ProvedorSessao({ children }: { children: ReactNode }) {
  const [eu, setEu] = useState<Eu | null>(null);
  const [catalogo, setCatalogo] = useState<Catalogo | null>(null);
  const [carregando, setCarregando] = useState(true);
  const [escritorio, setEscritorio] = useState<string | null>(null);
  const [visao, setVisao] = useState<Visao>(visaoEscolhida());

  const recarregar = useCallback(async () => {
    // Quem entrou pela LawChat como equipe LawChat chega com ?escritorio=... na URL.
    const parametros = new URLSearchParams(window.location.search);
    const daUrl = parametros.get("escritorio");
    if (daUrl) {
      escolherEscritorio(daUrl);
      const lead = parametros.get("lead");            // notificação do celular: a conta e a conversa que ela abre
      window.history.replaceState(null, "", window.location.pathname + (lead ? `?lead=${encodeURIComponent(lead)}` : ""));
    }
    try {
      const [usuario, cat] = await Promise.all([api<Eu>("/eu"), api<Catalogo>("/catalogo")]);
      // Antes de as telas abrirem: põe na memória as respostas guardadas DESTE usuário (abrem na hora, sem esqueleto).
      ativarCacheDoUsuario(usuario.id);
      // Equipe LawChat sem conta escolhida (primeira entrada, ou depois de sair): a conta LawChat passa a ser a
      // escolhida também para os pedidos. Só na tela, a API respondia "Escolha um escritório" em tudo.
      if (PAPEIS_LAWCHAT.includes(usuario.papel) && !escritorioEscolhido() && usuario.escritorio_lawchat) {
        escolherEscritorio(usuario.escritorio_lawchat);
      }
      setEu(usuario);
      setCatalogo(cat);
      void conferirNotificacoes(usuario.id).catch(() => undefined);
      // Equipe LawChat: sem escritório escolhido, abre na própria conta LawChat.
      setEscritorio(PAPEIS_LAWCHAT.includes(usuario.papel) ? (escritorioEscolhido() ?? usuario.escritorio_lawchat ?? null) : usuario.id_escritorio);
    } catch {
      setEu(null);
    } finally {
      setCarregando(false);
    }
  }, []);

  useEffect(() => {
    recarregar();
    const aoSair = () => setEu(null);
    window.addEventListener("agentesia:sair", aoSair);
    return () => window.removeEventListener("agentesia:sair", aoSair);
  }, [recarregar]);

  const trocarEscritorio = useCallback((id: string | null) => {
    escolherEscritorio(id);
    setEscritorio(id);
    if (!id) { escolherVisao("lawchat"); setVisao("lawchat"); }
  }, []);

  const trocarVisao = useCallback((v: Visao) => {
    // Entrar na visão do cliente fica no log da plataforma (Superadmin › Logs). Sem esperar e sem atrapalhar a troca.
    const conta = escritorioEscolhido();
    if (v !== "lawchat" && conta && visaoEscolhida() !== v) {
      api("/admin/logs/acesso-cliente", { metodo: "POST", corpo: { id_escritorio: conta, visao: v } }).catch(() => undefined);
    }
    escolherVisao(v);
    setVisao(v);
  }, []);

  const sair = useCallback(async () => {
    await desligarAoSair();                           // o celular de quem saiu não recebe mais notificação
    await api("/sair", { metodo: "POST" }).catch(() => undefined);
    // Avisa todo o painel (cópias guardadas na memória, no navegador e no React Query são apagadas).
    window.dispatchEvent(new Event("agentesia:sair"));
    escolherEscritorio(null);
    escolherVisao("lawchat");
    setVisao("lawchat");
    setEu(null);
  }, []);

  const lawchat = Boolean(eu && PAPEIS_LAWCHAT.includes(eu.papel));
  // A visão do cliente só vale dentro de um escritório.
  const visaoAtual: Visao = lawchat && escritorio ? visao : "lawchat";
  const papel = lawchat ? (visaoAtual === "lawchat" ? "lawchat" : visaoAtual) : eu?.papel;
  const admin = papel === "lawchat";
  return (
    <Contexto.Provider value={{
      eu, catalogo, carregando, admin, podeGerir: admin || papel === "gestor",
      lawchat, dono: eu?.papel === "dono_lawchat", visao: visaoAtual, trocarVisao,
      escritorio, escritorioLawchat: eu?.escritorio_lawchat ?? null, trocarEscritorio, recarregar, sair,
    }}>
      {children}
    </Contexto.Provider>
  );
}

export function useSessao(): Sessao {
  const valor = useContext(Contexto);
  if (!valor) throw new Error("useSessao fora do ProvedorSessao");
  return valor;
}
