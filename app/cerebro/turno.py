"""Um turno do cérebro: recebe o lote de mensagens do lead e devolve o que fazer.

Não conhece WhatsApp, Helena nem banco. Por isso roda igual no atendimento de
verdade, no Laboratório e nos testes.

Ordem: extrator -> fatos conferidos -> decisão de etapa (código) -> agente da
etapa nova -> travas -> formatação.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from typing import Any

from app import tempos
from app.cerebro import agente, auditor, base_conhecimento, contexto, extrator, formatador, travas
from app.cerebro import auxilio_acidente as aa
from app.cerebro.produto import AuxilioAcidente, Produto
from app.modelo import Chamada, ErroModelo, Modelo

MENSAGENS_FIXAS: dict[str, str] = {
    "pediu_humano": "Claro! Vou chamar uma pessoa da equipe para continuar com você por aqui.",
    "pediu_para_parar": "Tudo bem, não vou mais te mandar mensagens. Se precisar, é só chamar por aqui.",
    "engano": "Sem problema, desculpe o incômodo! Se precisar de algo, é só chamar.",
    "sinal": "Entendi! Vou passar para uma pessoa da equipe continuar com você por aqui, tá bom?",
    "seguranca": "Vou confirmar uma informação com a equipe e já te retorno por aqui.",
    "contrato_com_a_equipe": "Para finalizar o seu contrato, vou pedir ajuda a uma pessoa da nossa equipe. "
                             "Ela continua com você por aqui, tá bom?",
    # Leva 1 (25/11): resposta da IA fora do formato (B3) e as outras passagens do código para a equipe (B4, B6, B7).
    "formato_invalido": "Recebi sua mensagem! Vou pedir para alguém da equipe continuar com você por aqui.",
    "equipe_continua": "Recebi sua mensagem! Vou pedir para alguém da equipe continuar com você por aqui.",
    # Cat. 19: desqualificação em análise manual (opção desqualificar_modo): nunca diz ao lead que ele não tem direito.
    "analise_manual": "Obrigado pelas informações! Vou pedir para uma pessoa da nossa equipe analisar o seu caso com "
                      "atenção, e ela continua com você por aqui, tá bom?",
    # B6: tentativa de manipular. Fixa e segura: não confirma nem nega regra, prompt ou instrução nenhuma.
    "manipulacao": "Por aqui eu só consigo te ajudar com o seu caso no escritório.",
    # 14/12 (Coelho f0fd0dd9): o lead só passa os dados pessoalmente. Sem prometer visita: a equipe combina com ele.
    "dados_so_pessoalmente": "Entendo, fique à vontade. Vou avisar a equipe do escritório para combinar com você a "
                             "melhor forma de seguir, tá bom?",
}
# Na 3ª mensagem seguida fora do tema (B6), a IA sai da conversa e a equipe assume com a ficha.
FORA_DO_TEMA_PAUSA = 3


@dataclass
class Entrada:
    escritorio: str
    agente: str
    etapa: str
    novas: list[str]                                            # mensagens novas do lead, já em texto
    fatos: dict[str, Any] = field(default_factory=dict)         # fatos vigentes
    historico: list[dict[str, str]] = field(default_factory=list)  # [{autor, texto}], mais antiga primeiro
    instrucoes: dict[str, str | None] = field(default_factory=dict)  # instrução por etapa (vazio = padrão)
    honorarios: str | None = None
    midias: dict[str, str] = field(default_factory=dict)        # chave -> quando usar
    regras: aa.Regras = field(default_factory=aa.Regras)
    produto: Produto | None = None                              # vazio = Auxílio-Acidente com as regras acima
    mensagens_fixas: dict[str, str] = field(default_factory=dict)
    modelo_extrator: str = "gpt-4.1"
    modelo_etapa: str = "gpt-4.1"
    esforco_etapa: str = "medium"
    modelo_auditor: str | None = None                           # None = sinal vale sem conferir
    # Verificador antes do envio (11/12): um modelo lê a conversa e barra a pergunta que o lead já respondeu. None = sem.
    modelo_verificador: str | None = None
    enriquecer: Any = None      # async (fatos) -> [fatos novos com fonte], ex.: endereço pelo CEP
    conhecimento: dict[str, Any] = field(default_factory=dict)  # FAQ, objeções e dados do escritório
    fatos_sistema: dict[str, Any] = field(default_factory=dict) # nome, primeiro contato, contrato (do banco)
    temperatura: float | None = None                            # do assistente (agentes do catálogo)
    agora: datetime | None = None                               # data de hoje no prompt (vazio = agora; os testes fixam)
    comeco_conversa: Any = None                                 # memoria.ComecoDaConversa: ficha e antigas fora da janela
    obrigatorios_contrato: tuple[str, ...] | None = None        # do modelo ZapSign do agente (vazio = padrão do contrato)
    # Áudios dinâmicos (migração 021): nome normalizado do marcador -> URL da mídia de hoje do escritório para o produto
    # (app/gestao/midias_do_roteiro.py). O turno troca cada [[audio:Nome]] dos textos do escritório por ela. O valor
    # também pode ser {"url", "texto_alternativo"} (o texto do áudio, para quem não pode ouvir agora).
    midias_roteiro: dict[str, Any] = field(default_factory=dict)
    # Como os áudios do roteiro entram neste turno ("" | "texto" | "junto"): o turno decide (_modo_do_audio).
    modo_audio: str = ""
    # Mensagens novas que vieram de áudio (a transcrição): o nome dito só no áudio não vai para o cumprimento (AA P34).
    novas_de_audio: list[str] = field(default_factory=list)
    # 09/12 (lead real D): o áudio do lead saiu ANTES da última pergunta da IA (chegou enquanto ela respondia) e foi lido
    # como a resposta dela ("fariam diferença?" -> "boas chances" -> honorários). Com isso marcado, não avança de etapa.
    novas_antes_da_pergunta: bool = False
    # Entrada do lead (app/cerebro/entrada_do_lead.py): o que o modelo da etapa vê (a mensagem original). None = novas.
    # O turno troca `novas` pelo texto limpo (sem anúncio, citação nem ruído) para o extrator e os detectores.
    novas_do_modelo: list[str] | None = None
    # Anúncios dos outros produtos ativos do escritório, montados pelo pipeline na 1ª resposta:
    # [{"nome": "Auxílio-Acidente", "familia": "auxilio_acidente", "padroes": [regex, ...]}].
    anuncios_de_outros: list[dict[str, Any]] = field(default_factory=list)
    # Primeiros nomes de quem é da equipe do escritório (usuários ativos), lidos pelo pipeline só quando o lead chama
    # alguém pelo nome ("oi Manu"): quem fala com a equipe não é lead (_contato_interno).
    nomes_da_equipe: list[str] = field(default_factory=list)


@dataclass
class Saida:
    situacao: str = "respondido"                                # respondido | silencio | erro
    motivo: str = ""
    etapa_antes: str = ""
    etapa_depois: str = ""
    estado_lead: str | None = None                              # None = não muda; pausado | encerrado
    motivo_estado: str | None = None
    mensagens: list[dict[str, Any]] = field(default_factory=list)   # prontas para envio
    fatos_novos: list[dict[str, Any]] = field(default_factory=list)
    fatos_rejeitados: list[dict[str, Any]] = field(default_factory=list)
    fatos_depois: dict[str, Any] = field(default_factory=dict)
    sinais: list[str] = field(default_factory=list)
    intencoes: dict[str, bool] = field(default_factory=dict)
    decisoes: list[dict[str, Any]] = field(default_factory=list)
    faltam: list[str] = field(default_factory=list)
    reprovacoes: list[list[dict[str, str]]] = field(default_factory=list)  # uma lista por tentativa
    eventos: list[dict[str, Any]] = field(default_factory=list)
    chamadas: list[Chamada] = field(default_factory=list)
    contexto: dict[str, Any] = field(default_factory=dict)      # o que foi enviado à IA
    ficha: str | None = None                                    # ficha do caso na passagem para humano (pipeline, B2)

    def como_dict(self) -> dict[str, Any]:
        return asdict(self)


def _evento(tipo: str, gravidade: str, responsavel: str, descricao: str, **detalhe: Any) -> dict[str, Any]:
    return {"tipo": tipo, "gravidade": gravidade, "responsavel": responsavel,
            "descricao": descricao, "detalhe": detalhe}


# 09/12 (Coelho): clientes do escritório perguntando do processo ("o número do processo eu quero", "aquele prazo dos 5
# dias do processo são corridos ou úteis?", "já está com determinação do juiz", "e já estava falando com vcs") receberam
# a apresentação e "em que mês foi o acidente?". O extrator ou o auditor deixavam passar; estas falas valem sozinhas.
_CLIENTE_ANTIGO_PELA_FALA = re.compile(
    r"\b(?:ja (?:estava|tava|estou|to|estive) (?:falando|conversando) com (?:voces|vcs|vc|a equipe|a doutora|o doutor|a dra|o dr)"
    r"|ja (?:falei|conversei) com (?:voces|vcs|a doutora|o doutor)"
    r"|ja sou cliente|sou cliente (?:de|da|do|dos|das) (?:voces|vcs|escritorio)"
    r"|numero do (?:meu )?processo|andamento do (?:meu )?processo|meu processo (?:com|ai com) (?:voces|vcs)"
    r"|determinacao do juiz|despacho do juiz|prazo d[oe]s? \d+ dias do processo"
    r"|(?:assinei|mandei|enviei) (?:o|a) (?:termo|procuracao|contrato) (?:pra|para) (?:voces|vcs)"
    # 10/12 (regra geral do dono): quem diz que é ou foi cliente, ou que o caso já está com o escritório, vai para a
    # equipe (a IA pausa e avisa).
    r"|(?:ja )?(?:sou|era|fui) client\w*|(?:ta|esta|esteja|fica|ficou|ja e) com (?:voces|vcs)\b"
    r"|(?:voces|vcs) (?:ja )?(?:cuidam|cuidaram|estao cuidando|pegaram|entraram com|deram entrada)"
    r"|o escritorio (?:de voces|de vcs|ai) (?:ja )?(?:cuida|cuidou|entrou|pegou)"
    # 11/12 (varredura da noite, leads 278ba153 e 48c8e75f): "minha perícia vcs marcaram", "vcs ficaram de marcar de
    # novo", "já contei tudinho pra vcs", "arrumei mais um cliente pra vocês".
    r"|(?:voces|vcs) (?:ja )?(?:marcaram|agendaram|ficaram de|pediram (?:pra|para) eu|mandaram (?:eu|o meu|a minha))"
    r"|(?:ja )?(?:contei|falei|expliquei) (?:tudo|tudinho) (?:pra|para|a) (?:voces|vcs)"
    r"|(?:arrumei|indiquei|mandei) (?:mais )?(?:um|uma|outro|outra) client\w* (?:pra|para) (?:voces|vcs))\b")
# Auditoria de 10/12: cliente com o caso andando ("Oi boa tarde como está o andamento das coisas", termo assinado e
# documentos com a equipe) recebeu "em que mês e ano aconteceu o acidente?". No Pedido em Análise (13/12) o lead fala do
# andamento do pedido NO INSS ("como está o andamento do meu pedido?"): ali essas falas não valem.
_ANDAMENTO_DO_CASO = re.compile(
    r"\b(?:como (?:esta|ta|anda|vai|ficou) (?:o )?andamento|andamento (?:do|da|das|dos) (?:meu |minha |meus |minhas )?"
    r"(?:caso|pedido|coisas|beneficio|documentos|acao)"
    r"|(?:alguma|tem|teve) novidade (?:do|da|sobre o|sobre a|no|na) (?:meu |minha )?(?:caso|processo|pedido|beneficio|acao))\b")
_PEDIDO_FEITO_FORA = re.compile(r"\b(?:inss|meu inss|cras|conta propria|eu mesm\w*|sozinh\w*|em analise|135)\b")
# A IA ofereceu trocar de advogado ("quer continuar com ele ou prefere seguir com a gente?"): "com vocês" é a escolha,
# não um caso que já está no escritório (teste do Pedido em Análise, 13/12).
_PERGUNTA_DE_TROCA_DE_ADVOGADO = re.compile(r"\b(?:continuar com (?:ele|ela)|prefere seguir|seguir com a gente)\b")
# Resposta à pergunta da IA "esse pedido está com o nosso escritório ou foi por conta própria?" (10/12: "Acredito que
# esteja com vcs" e a IA seguiu perguntando a profissão).
_PERGUNTA_SE_E_DO_ESCRITORIO = re.compile(r"\b(?:nosso escritorio|com a gente|aqui com a gente|com o escritorio)\b")
_RESPOSTA_E_DO_ESCRITORIO = re.compile(r"\b(?:com voces|com vcs|com vc|com o escritorio|com a doutora|com o doutor|"
                                       r"acredito que (?:esteja|esta)|acho que (?:esta|esteja))\b")


_FALA_DE_DINHEIRO_ANTES = re.compile(r"\b(?:beneficio\w*|parcela\w*|salario\w*|valor\w*|dinheiro|por ?cento|honorari\w*|mes\w*|atrasad\w*|retroativ\w*|reais|pagamento\w*)\b|%|\d")


def _cliente_antigo_pela_fala(entrada: Entrada) -> str:
    fala = normalizar_texto(" ".join(str(t or "") for t in entrada.novas or []))
    achado = _CLIENTE_ANTIGO_PELA_FALA.search(fala)
    familia = _familia(entrada.produto)
    if not achado and familia != "pedido_em_analise" and not _e_bpc(familia) and not _PEDIDO_FEITO_FORA.search(fala):
        # 14/12 (dono): no BPC, "o andamento do meu pedido" é de quem já pediu e quer o escritório (fecha como os
        # outros); quem é cliente da casa é marcado pelo extrator ou pela pergunta "está com a gente?". Pedido feito no
        # INSS, pelo CRAS ou por conta própria também não é cliente antigo em nenhum produto.
        achado = _ANDAMENTO_DO_CASO.search(fala)
    if achado and re.match(r"fic", achado.group(0)) and _FALA_DE_DINHEIRO_ANTES.search(fala[max(0, achado.start() - 60):achado.start()]):
        # 15/12 (Elson e7618d0f): "os quatro primeiros benefícios fica com vocês" é sobre os honorários, não processo.
        achado = None
    if achado:
        return achado.group(0)
    pergunta = normalizar_texto(" ".join(_ultimo_bloco_sem_o_lead(entrada.historico)))
    if _PERGUNTA_SE_E_DO_ESCRITORIO.search(pergunta) and _RESPOSTA_E_DO_ESCRITORIO.search(fala) \
            and not _PERGUNTA_DE_TROCA_DE_ADVOGADO.search(pergunta) \
            and not re.search(r"\b(?:conta propria|eu mesm\w*|sozinh\w*|outro escritorio|outr\w* advogad\w*)\b", fala):
        return fala[:80]
    # O lead cita pelo nome o advogado do próprio escritório ("paguei a doutora Elisângela"): é cliente da casa.
    for nome in re.findall(r"\b(?:doutora|doutor|dra|dr)\.?\s+([a-z]{4,})", fala):
        if nome[:5] in _nomes_do_escritorio(entrada):
            return f"doutor(a) {nome}"
    return ""


# 14/12 (Elson e3b829a6, Meire edc353e3): o número interno do escritório mandando tarefas ("FULANO - pedir ao autor /
# PRAZO FINAL: 11/12/2026", "(Documentos no drive)") e uma pessoa falando com a Manoela da equipe ("oi Manu", "tá joia,
# Manu!") receberam a apresentação e "em que mês e ano aconteceu o acidente?". Mensagem com cara de tarefa interna, ou
# que chama alguém da equipe pelo nome, não é de lead: a IA não responde, sai da conversa e a equipe é avisada.
# Pedido de tempo na mensagem NOVA do lead (a pausa temporária do extrator só vale com ele).
_PEDIDO_DE_TEMPO = re.compile(r"\b(?:depois|mais tarde|amanha|agora nao|agora n|por enquanto|corrid\w*|ocupad\w*|"
                              r"trabalh\w*|volto|retomo|chamo|aviso|te falo|tempo|calma|aguard\w*|esper\w*|semana|"
                              r"mes que vem|nao (?:me )?mand\w*|para(?:r)? de mandar|viaj\w*|hospital|medico|internad\w*|"
                              r"dirigindo|nao posso|nao da|nao consigo|outra hora|outro dia|quando (?:eu )?puder|"
                              r"melhorar|resolver|acalmar)\b")
MARCA_CONTATO_INTERNO = "_contato_interno_avisado"
_TAREFA_INTERNA = re.compile(r"\bprazo final\b|\bpedir (?:ao|a|para o|para a|pro|pra) (?:autor|autora)\b|\bparte autora\b|"
                             r"\bdocumentos (?:estao )?no drive\b")
# "FULANO DE TAL - pedir ao autor", "FULANA - verificar o motivo...": nome em caixa alta, travessão e a tarefa.
_NOME_E_TAREFA = re.compile(r"(?m)^\s*[A-ZÀ-Ý]{2,}(?: [A-ZÀ-Ý]{2,}){2,}\s+-\s+(?i:pedir|verificar|cobrar|ligar|solicitar|"
                            r"protocolar|aguardar|juntar|providenciar|conferir)\b")
_CHAMA_NO_COMECO = re.compile(r"^(?:oi+|ola|opa|e ai|bom dia|boa tarde|boa noite|obrigad[ao]|valeu|ta joia|ta bom|"
                                 r"tudo bem|beleza|blz)\s+([a-z]{3,12})\b")
_CHAMA_NO_FIM = re.compile(r",\s*([a-zà-ÿ]{3,12})\s*[!.]*\s*$")


def chamados_pelo_nome(textos: list[str]) -> list[str]:
    """Nomes que o lead usa como vocativo ("oi Manu", "tá joia, Manu!"), normalizados. O pipeline só lê a equipe quando
    há algum."""
    nomes = []
    for texto in textos or []:
        texto = str(texto or "").strip()
        if achado := _CHAMA_NO_COMECO.match(normalizar_texto(texto)):
            nomes.append(achado.group(1))
        if achado := _CHAMA_NO_FIM.search(texto.lower()):
            nomes.append(normalizar_texto(achado.group(1)))
    return [n for n in dict.fromkeys(nomes) if n and n not in _NAO_E_NOME]


# O que vem depois do "oi" e não é nome (varredura de 14/12): sem isto o pipeline lia a equipe a cada "oi, quero saber".
_NAO_E_NOME = frozenset("""quero queria gostaria preciso tenho sou vou estou esta tava bom boa bem sim nao esse essa isso
    entao combinado desde muito por meu minha seria fiquei doutor doutora dra tudo gente pessoal moca amiga amigo querida
    querido senhora senhor tarde dia noite obrigado obrigada como sobre quanto qual quem onde aqui voce voces vcs ainda
    acho pode posso""".split())


def _e_da_equipe(chamado: str, nome: str) -> bool:
    """O nome chamado é o de alguém da equipe ou o apelido dele ("manu" de Manoela)."""
    return chamado == nome or (4 <= len(chamado) <= 5 and len(nome) > len(chamado) and nome[:3] == chamado[:3])


def _contato_interno(entrada: Entrada) -> str:
    """O que mostra que a mensagem é de dentro do escritório ("" se nada). A conversa antiga só conta enquanto a IA
    nunca respondeu ao contato e uma vez só (marca): religada pela equipe, a IA segue com as mensagens novas."""
    novas = [str(t or "") for t in entrada.novas or []]
    textos = list(novas)
    if not entrada.fatos.get(MARCA_CONTATO_INTERNO) and not any(
            m.get("autor") in _FALAS_DA_CASA for m in entrada.historico or []):
        textos += [str(m.get("texto") or "") for m in entrada.historico or [] if m.get("autor") == "lead"]
    for texto in textos:
        if achado := (_TAREFA_INTERNA.search(normalizar_texto(texto)) or _NOME_E_TAREFA.search(texto)):
            return texto.strip()[:160] if achado.re is _NOME_E_TAREFA else achado.group(0)
    da_ia = (normalizar_texto(entrada.agente or "").split() or [""])[0]
    lead = (normalizar_texto(str(entrada.fatos.get("nome") or "")).split() or [""])[0]
    equipe = {normalizar_texto(str(x)).split()[0] for x in entrada.nomes_da_equipe or [] if normalizar_texto(str(x))}
    # "Oi Elson" num escritório "ELSON ALMEIDA" é o lead chamando o advogado dono, não alguém de dentro (Elson 9d24156c,
    # 16/12: a lead perguntou se o escritório era de BH e a IA saiu da conversa).
    do_escritorio = set(normalizar_texto(entrada.escritorio or "").split())
    for chamado in chamados_pelo_nome(novas):
        if chamado in (da_ia, lead) or chamado in do_escritorio:
            continue
        if any(_e_da_equipe(chamado, nome) for nome in equipe if nome != da_ia):
            return f"chamou {chamado}"
    return ""


def _pausa_de_contato_interno(saida: "Saida", trecho: str) -> "Saida":
    saida.estado_lead, saida.motivo_estado = "pausado", "analise_manual:contato_interno"
    saida.motivo = saida.motivo_estado
    saida.mensagens = []
    _gravar_controle(saida, MARCA_CONTATO_INTERNO, True)
    saida.eventos.append(_evento("contato_interno", "aviso", "lead",
                                 "A mensagem parece de alguém do escritório (tarefa interna ou falando com uma pessoa da "
                                 "equipe pelo nome), não de um lead: a IA não respondeu e saiu da conversa. Se for um "
                                 "lead, é só religar a IA.", trecho=trecho[:160]))
    return saida


def _nomes_do_escritorio(entrada: Entrada) -> set[str]:
    """Raízes (5 letras) dos nomes próprios do escritório: o nome dele e os do cadastro (razão social, advogados)."""
    texto = normalizar_texto(f"{entrada.escritorio} {(entrada.conhecimento or {}).get('dados_escritorio') or ''}")
    vazias = {"advog", "advoc", "escri", "assoc", "socie", "indiv", "ltda", "endere", "telef", "email", "cnpj",
              "rua", "centro", "avali", "googl", "conhe", "traba", "atend", "brasi", "onlin", "insta"}
    return {p[:5] for p in re.findall(r"[a-z]{5,}", texto)} - vazias


async def _auditar_sinais(modelo: Modelo, entrada: Entrada, sinais: list[str], saida: "Saida",
                          partes: dict[str, tuple[str, ...]] | None = None) -> tuple[list[str], str]:
    """Confere cada sinal com o auditor. Devolve os válidos e a mensagem para o lead (do primeiro válido)."""
    if not entrada.modelo_auditor:
        return list(sinais), ""
    validos, mensagem, conferidos = [], "", []
    for sinal in sinais:
        auditoria = await auditor.auditar_sinal(modelo, sinal=sinal, historico=entrada.historico, novas=entrada.novas,
                                                nome_modelo=entrada.modelo_auditor, escritorio=entrada.escritorio,
                                                partes=partes)
        saida.chamadas.extend(auditoria.chamadas)
        conferidos.append({"sinal": sinal, "valido": auditoria.valido, "motivo": auditoria.motivo, "falhou": auditoria.falhou})
        if auditoria.falhou:
            saida.eventos.append(_evento("auditor_falhou", "aviso", "provedor",
                                         f"Não deu para conferir o sinal {sinal}; a equipe foi chamada por segurança.",
                                         motivo=auditoria.motivo))
        if auditoria.valido:
            validos.append(sinal)
            mensagem = mensagem or auditoria.mensagem
        else:
            saida.eventos.append(_evento("sinal_recusado", "info", "lawchat",
                                         f"Sinal {sinal} não confirmado: {auditoria.motivo}", sinal=sinal))
    saida.contexto["auditor"] = conferidos
    return validos, mensagem


def _guardar_tentativa(saida: "Saida", texto: str, reprovacoes: list[str]) -> None:
    """Guarda o texto que a trava barrou e por quê: sem isso, ninguém sabia o que caiu (só a versão refeita ficava).
    Formato lido pelo sistema de teste: contexto["tentativas"] = [{"texto", "reprovacoes": [motivo, ...]}, ...]."""
    saida.contexto.setdefault("tentativas", []).append({"texto": texto, "reprovacoes": list(reprovacoes)})


def _texto_fixo(entrada: Entrada, chave: str) -> str:
    """Mensagem fixa do escritório (ou a padrão). Marcador de mídia não cabe numa mensagem fixa (vai só texto): sai."""
    texto = entrada.mensagens_fixas.get(chave) or MENSAGENS_FIXAS[chave]
    if "[" in texto:
        from app.cerebro import catalogo
        texto = catalogo.sem_marcadores_de_midia(texto).strip() or MENSAGENS_FIXAS.get(chave) or texto
    return texto


def _com_midias(entrada: Entrada, texto: str | None) -> str:
    """Marcadores [[audio:Nome]] do texto do escritório trocados pela mídia de hoje (Entrada.midias_roteiro)."""
    from app.cerebro import catalogo
    return catalogo.com_midias_do_roteiro(texto, entrada.midias_roteiro, entrada.modo_audio)


def _texto_da_base(entrada: Entrada, bloco: str | None) -> str | None:
    """Texto que montar_sistema não limpa (bloco da base de conhecimento, honorários do escritório) com os marcadores
    trocados pela mídia de hoje; os sem mídia saem."""
    if not bloco or "[" not in bloco:
        return bloco
    from app.cerebro import catalogo
    return catalogo.sem_marcadores_de_midia(_com_midias(entrada, bloco))


def _fixa(entrada: Entrada, chave: str) -> list[dict[str, Any]]:
    return formatador.formatar([{"tipo": "texto", "texto": _texto_fixo(entrada, chave)}])


async def _esperar_base(entrada: Entrada) -> Any:
    """Resultado da busca na base (já rodando junto do extrator); o tempo de espera entra em "tempos"."""
    with tempos.passo("espera_base"):
        return await base_conhecimento.resolver(entrada)


async def processar(modelo: Modelo, entrada: Entrada) -> Saida:
    """Roda o turno. Erro inesperado (fora de ErroModelo) sobe com as chamadas já pagas em `erro.chamadas`, para o
    pipeline gravar o custo antes de fechar o turno como erro."""
    saida = Saida(etapa_antes=entrada.etapa, etapa_depois=entrada.etapa, fatos_depois=dict(entrada.fatos))
    try:
        return await _processar(modelo, entrada, saida)
    except Exception as erro:
        try:
            proprias = [c for c in getattr(erro, "chamadas", None) or [] if c not in saida.chamadas]
            erro.chamadas = list(saida.chamadas) + proprias  # type: ignore[attr-defined]
        except Exception:                      # exceção que não aceita atributo novo
            pass
        raise


# Pedido de pessoa de verdade: atendente, humano, "não é robô", "pessoa real". "Especialista", "advogado" e "pessoalmente"
# sozinhos não contam: são a abertura do anúncio da Meta e quem quer conhecer o escritório (a IA segue atendendo).
_PESSOA_CLARA = re.compile(r"\b(atendentes?|humanos?|humanas?|pessoa\s+(de\s+verdade|real|f[ií]sica)|uma\s+pessoa|"
                           r"de\s+verdade|rob[oô]s?|bot|m[aá]quina|intelig[eê]ncia\s+artificial|"
                           r"me\s+liga|ligar\s+pra\s+mim|ligar\s+para\s+mim)\b", re.I)
_SO_ANUNCIO = re.compile(r"\b(especialista|advogad[oa]s?|doutor[a]?|pessoalmente|presencial|conhecer\s+os?\s+"
                         r"(profissionais|advogados|escrit[oó]rio)|mais\s+informa[cç][oõ]es|saber\s+mais)\b", re.I)


# "Pode passar minha mensagem para um advogado especialista?" (B2927 r25-r27) é pedido de pessoa, mesmo com "advogado".
_PASSA_A_MENSAGEM = re.compile(r"\b(?:passa\w*|encaminh\w*|transfer\w*|lev\w*)\s+(?:a\s+)?minha\s+mensagem\b|"
                               r"\b(?:passa\w*|encaminh\w*|transfer\w*)\s+(?:(?:a\s+)?minha\s+mensagem\s+)?(?:para|pra)\s+"
                               r"(?:um|uma|o|a)\s+(?:advogad\w*|doutor\w*|especialista|pessoa|atendente|respons[aá]vel)",
                               re.I)
# Algum pedido de contato ou de outra pessoa no texto de agora (sem ele, o pediu_humano do extrator não vale).
_PEDE_CONTATO = re.compile(r"\b(?:falar|conversar|atendimento|atender|fala)\s+com\b|\bliga(?:r|ção|cao|ção|cão|ções|coes)?\b|"
                           r"\bme\s+liga\b|\btelefon\w*|\bchamad[ao]\b|\bv[ií]deo\s*chamada|\bchama\w*\s+(?:algu[eé]m|"
                           r"uma\s+pessoa|o|a)\b|\bpassa\w*\s+(?:pra|para)\b|\btem\s+algu[eé]m\b|\bquero\s+(?:um|uma|o|a)\s+"
                           r"(?:pessoa|atendente|respons[aá]vel|gerente)|\bpessoa\b|\balgu[eé]m\s+(?:da|do)\s+"
                           r"(?:equipe|escrit[oó]rio)|\bn[uú]mero\s+(?:de|do|da)\b|\bcontato\b", re.I)


def pedido_de_pessoa_claro(novas: list[str]) -> bool:
    """O lead pediu uma pessoa no lugar da IA. Falso quando o texto só fala de especialista, advogado, informações ou
    atendimento presencial (a mensagem pronta do anúncio). Sem nenhuma das duas pistas, vale o que o extrator marcou."""
    texto = " ".join(novas or [])
    if _PESSOA_CLARA.search(texto) or _PASSA_A_MENSAGEM.search(texto):
        return True
    if _SO_ANUNCIO.search(texto):
        return False
    # Bateria real (B2864 r5): "São muitos casos, alguns idosos tiveram laudos recusados…" pausou como pedido de pessoa
    # (o extrator repetiu o pedido de ligação da r3). Sem nenhum pedido no texto de agora, não é pedido de pessoa.
    return bool(_PEDE_CONTATO.search(texto))


def _novas_do_modelo(entrada: Entrada) -> list[str]:
    """O que o modelo da etapa lê como MENSAGENS NOVAS: a mensagem original (o extrator e os detectores leem a limpa)."""
    return list(entrada.novas_do_modelo) if entrada.novas_do_modelo is not None else list(entrada.novas)


def _limpar_entrada(entrada: Entrada, produto: Any, saida: Saida) -> tuple[Entrada, Any]:
    """Roda app/cerebro/entrada_do_lead.py e devolve a entrada com `novas` limpas (o original fica em novas_do_modelo)."""
    from app.cerebro import entrada_do_lead

    codigo = getattr(produto, "codigo", "")
    familia = _familia(produto) if codigo == "catalogo" else ("auxilio_acidente" if codigo == "auxilio_acidente"
                                                             else "previdenciario")
    limpeza = entrada_do_lead.limpar(entrada.novas, config=getattr(produto, "config", None) or {},
                                     historico=entrada.historico, familia=familia, agente=entrada.agente,
                                     outros=entrada.anuncios_de_outros)
    saida.contexto["entrada_do_lead"] = {**limpeza.resumo(), "linhas": list(limpeza.linhas)}
    if limpeza.codigo:
        # O código de campanha vai só para o evento: nunca vira fato (era lido como idade ou CID).
        saida.eventos.append(_evento("codigo_anuncio", "info", "lead",
                                     f"A mensagem do anúncio veio com o código de campanha {limpeza.codigo}.",
                                     codigo_anuncio=limpeza.codigo))
    if limpeza.anuncio or limpeza.citacoes or limpeza.repetidas or limpeza.ruido:
        saida.eventos.append(_evento("entrada_limpa", "info", "lawchat",
                                     "Parte do lote do lead não foi lida como fato (anúncio, citação, ruído do WhatsApp "
                                     "ou repetida).", **{k: v for k, v in limpeza.resumo().items() if v}))
    if limpeza.sobrou and _inteiro(entrada.fatos.get(MARCA_CORRENTE_SEGUIDAS)):
        _gravar_controle(saida, MARCA_CORRENTE_SEGUIDAS, 0)
    novas_do_modelo = entrada.novas_do_modelo if entrada.novas_do_modelo is not None else limpeza.para_o_modelo
    return replace(entrada, novas=list(limpeza.novas), novas_do_modelo=list(novas_do_modelo)), limpeza


def _silencio_por_ruido(entrada: Entrada, limpeza: Any, saida: Saida) -> bool:
    """Lote só com resposta automática do WhatsApp do lead (ou só corrente encaminhada): não gera resposta, a não ser na
    1ª resposta da conversa (as boas-vindas seguem normais). A corrente sozinha ganha no máximo uma resposta curta a cada
    3 lotes assim. Análise das conversas reais (01/2026): a IA respondia cada "Agradecemos o seu contato" do lead."""
    from app.cerebro import entrada_do_lead

    tipo = limpeza.so_ruido
    if not tipo or not any(m.get("autor") == "você" for m in entrada.historico):
        return False
    if tipo == "corrente":
        seguidas = _inteiro(entrada.fatos.get(MARCA_CORRENTE_SEGUIDAS))
        _gravar_controle(saida, MARCA_CORRENTE_SEGUIDAS, seguidas + 1)
        if seguidas % 3 == 0:
            saida.contexto["entrada_do_lead"].setdefault("linhas", []).append(entrada_do_lead.LINHA_CORRENTE)
            return False
    saida.situacao, saida.motivo = "silencio", "so_ruido:" + tipo
    saida.mensagens = []
    saida.eventos.append(_evento("ruido_sem_resposta", "info", "lead",
                                 "O lote do lead era só " + ("corrente ou propaganda encaminhada" if tipo == "corrente"
                                                             else "resposta automática do WhatsApp") + ": a IA não respondeu.",
                                 ruido=tipo))
    return True


# Lotes seguidos sem conteúdo (SM P15): só emoji, figurinha, "k", sequência de teclado. Na 2ª vez seguida a IA retoma a
# pergunta pendente; no 3º lote seguido de texto desconexo a equipe olha (análise humana). Nunca silêncio automático.
LINHA_SEM_CONTEUDO = ("(sistema) O lead mandou de novo uma mensagem sem conteúdo: diga \"Quero te ajudar direitinho. "
                      "Quando puder, me responde {pendente} (pode ser por áudio).\".")
# 07/12 (lead real): "H" e "AHV" logo depois da pergunta de saúde eram a mãe tentando escrever "HIV"; a IA repetiu a
# explicação do BPC e depois mandou "Quero te ajudar direitinho". Letras soltas que não dá para entender: pedir para
# explicar, sem repetir nada.
LINHA_NAO_ENTENDI = ("(sistema) A mensagem do lead (\"{texto}\") não ficou clara: pode ser uma palavra abreviada ou "
                     "escrita errado. Diga com gentileza que não entendeu e peça para explicar (\"Não entendi bem, pode "
                     "me explicar o que seria? Se preferir, pode mandar por áudio.\"). Não repita explicação nem "
                     "pergunta de antes nesta resposta.")
_FIGURINHA = re.compile(r"\[O lead enviou uma figurinha[^\]]*\]")
_TECLADO = re.compile(r"(?:k+|(?:ha)+h?|(?:he)+h?|(?:hi)+|(?:rs)+|a+f+|u+e+|[a-z]*(?:asd|sdf|dfg|qwe|wer|zxc|jkl|hjk)[a-z]*"
                      r"|([a-z])\1{2,})")
_RESPOSTA_CURTA = {"sim", "s", "ss", "nao", "n", "nn", "ok", "oi", "ola", "ta", "to", "e", "eh", "isso", "uhum", "aham",
                   "blz", "vlw", "obg", "bom", "boa", "dia", "tarde", "noite", "td", "bem", "tudo",
                   # Revisão da noite: confirmações comuns ("Beleza", "Combinado", "Perfeito") não são texto desconexo
                   # (3 seguidas chamavam a equipe e tiravam a IA).
                   "beleza", "combinado", "perfeito", "certinho", "entendido", "claro", "show", "otimo", "joia",
                   "valeu", "tranquilo", "tranquila", "amem", "gloria", "deus", "abencoe", "obrigada", "obrigado",
                   "pode", "ser", "sei", "beijo", "beijos", "abraco",
                   # 09/12 (lead real, Auxílio): "Si" a "o acidente foi no fim de 2013, certo?" virou "Não entendi bem,
                   # pode me explicar?" e a conversa travou um turno. Grafias comuns de sim e não.
                   "si", "sm", "simm", "siim", "sin", "isos", "iso", "iss", "issu", "exato", "certo", "correto",
                   "verdade", "positivo", "naum", "nop", "nops", "na", "uhm", "hum", "unhum", "ahan",
                   # 09/12 (Auxílio): "Com certeza" a "fariam diferença?" virou "Não entendi bem".
                   "com", "certeza", "demais", "muito", "bastante", "faria", "fariam", "ajudaria", "senhor", "senhora",
                   # Auditoria de 10/12: "Sem problemas" e "Solteiro" viraram "Não entendi bem".
                   "sem", "problema", "problemas", "imagina", "pois", "nada", "nenhum", "nenhuma", "ninguem",
                   "solteiro", "solteira", "casado", "casada", "viuvo", "viuva", "separado", "separada", "divorciado",
                   "divorciada", "amasiado", "amasiada", "junto", "juntos", "uniao", "estavel",
                   # Validação de 10/12: "só essa" (a pensão) e "vivo da pesca" viraram "Não entendi bem".
                   "essa", "esse", "esta", "este", "isto", "mesma", "aquela", "aquele", "vivo", "sempre", "toda", "vida",
                   # 14/12 (leads reais): "Por favor" a "Posso te enviar os dados?", "Tbom" (tá bom) e "Oque" (o quê?,
                   # o lead pedindo para explicar) viraram "Não entendi bem".
                   "por", "favor", "tbom", "tabom", "tbm", "tb", "oque", "oq", "que", "hein", "quais", "vez"}
# 👍 👌 ✅ 🙏 sozinhos respondem à pergunta (resposta_curta e REGRAS_CONVERSA tratam o "sim" do emoji): não são vazio.
_EMOJI_DE_RESPOSTA = re.compile("[\U0001F44D\U0001F44C✅\U0001F64F]")
_VOCABULARIO = re.compile(
    r"\b(?:inss|benefici\w*|direito\w*|advogad\w*|doutor\w*|escritorio|processo|pedido|caso|document\w*|laudo\w*|"
    r"medic\w*|doen\w*|saude|hospital|trabalh\w*|carteira|emprego|empresa|patrao|salario|dinheiro|pag\w*|receb\w*|"
    r"valor\w*|contrato|assin\w*|filh\w*|mae|pai|marido|esposa|espos\w*|bebe|nenem|crianca|famili\w*|casa|renda|cpf|"
    r"rg|nome|endereco|idade|anos?|mes\w*|eu|meu|minha|mim|voce\w*|ele|ela|nos|quero|queria|preciso|tenho|tinha|tive|"
    r"sou|era|estou|estava|pode|posso|como|quando|onde|qual|quanto|porque|obrigad\w*|entendi|certo|ajud\w*|duvida\w*|"
    r"informac\w*|saber|gravid\w*|gestant\w*|gestacao|parto|nasc\w*|maternidade|licenca|adot\w*|adocao|aborto|perd\w*|"
    r"acident\w*|sequela\w*|queda|cai\w*|quebr\w*|fratur\w*|cirurgi\w*|moto|carro|afastad\w*|auxilio|bpc|loas|"
    r"autis\w*|tea|tdah|deficien\w*|cadeirante|idos\w*|cid|terapia\w*|escola|cadunico|cras|aposent\w*|pensao|"
    r"contribu\w*|desempregad\w*|mei|autonom\w*|roca|lavoura|pesca\w*|rural|sitio|fazenda|colonia|encostad\w*|"
    r"pensao|morte|faleceu|comissionad\w*|prefeitura)\b")


# 14/12 (Coelho, 08f314a0): "2yiodiiitott", "j4ii5dtsl..." e "1111111111" (teclado do celular) contavam como número e
# a IA mandou a mesma retomada duas vezes seguidas. Número é o que está solto (idade, ano, CPF, "1.500", "15 anos"), não
# dígito no meio de letras nem o mesmo dígito repetido.
_NUMERO_DE_VERDADE = re.compile(r"(?<![a-z\d])(?!(\d)\1{4,}(?![\d]))\d+(?:[.,/:-]\d+)*(?:anos?|mes(?:es)?|dias?|hs?|"
                                r"kg|reais|mil|x)?(?![a-z\d])")
# Palavra que parece palavra (letras, com vogal, sem sequência de teclado), para lote de 3 ou mais palavras.
_PALAVRA_DE_VERDADE = re.compile(r"(?=[a-z]*[aeiouy])[a-z]{2,15}")


def _tipo_de_conteudo(entrada: Entrada, saida: Saida) -> str:
    """"vazio" (até 3 letras úteis, só emoji, figurinha ou sequência de teclado), "desconexo" (texto sem fato, sem
    intenção e sem nenhuma palavra do caso), "conteudo" ou "" (lote que a limpeza esvaziou: anúncio, link, citação)."""
    if not any(t.strip() for t in entrada.novas):
        return ""
    if (any(f.get("fonte", "extrator") != "sistema" for f in saida.fatos_novos) or any(saida.intencoes.values())
            or saida.sinais):
        return "conteudo"
    texto = _FIGURINHA.sub(" ", " ".join(entrada.novas))
    if _MARCA_DE_MIDIA.search(texto) or "?" in texto or _NUMERO_DE_VERDADE.search(texto.lower()) or MASCARA_SENHA in texto:
        return "conteudo"                   # áudio, imagem ou documento; pergunta; número (idade, data, CPF)
    if _EMOJI_DE_RESPOSTA.search(texto):
        return "conteudo"                   # 👍 / 👌 / ✅ / 🙏: resposta à pergunta, não lote vazio
    palavras = normalizar_texto(texto).split()
    if not palavras:
        return "vazio"
    if all(p in _RESPOSTA_CURTA for p in palavras):
        return "conteudo"                   # "sim", "não", "ok", "oi tudo bem": resposta ou conversa, não vazio
    if _ecoa_a_pergunta(entrada, palavras):
        return "conteudo"                   # "Faz" a "Faz sentido para você?", "fariam" a "fariam diferença?" (04/12)
    # Auditoria de 10/12: "Eu" à pergunta "para o seu filho, para você ou para outra pessoa?" tinha só 2 letras e virou
    # "Não entendi bem". Palavra do caso (eu, mãe, pai, ele) vale antes da conta de letras; plural também ("contratos").
    if any(_VOCABULARIO.fullmatch(p) or (p.endswith("s") and _VOCABULARIO.fullmatch(p[:-1])) for p in palavras):
        return "conteudo"
    if _responde_o_nome(entrada, palavras):
        return "conteudo"                   # 13/12 (Coelho): "Lea" a "me diz seu nome?" virou "Não entendi bem"
    if sum(len(p) for p in palavras) <= 3 or all(_TECLADO.fullmatch(p) for p in palavras):
        return "vazio"
    if any(p in _RESPOSTA_CURTA for p in palavras):
        return "conteudo"
    if _responde_pergunta_aberta(entrada, palavras):
        return "conteudo"
    reais = [p for p in palavras if _PALAVRA_DE_VERDADE.fullmatch(p) and not _TECLADO.fullmatch(p)]
    if len(reais) >= 3 and 2 * len(reais) >= len(palavras):
        return "conteudo"                   # 14/12: "Se assim pudermos conversar melhor", "Uma vez só / Mas pouco dias"
    return "desconexo"


# 09/12 (Auxílio, 3 leads): "Bancário", "Rodoviário / Cobrador de ônibus" e "Só remédios" responderam a "qual era a sua
# profissão?" / "tem gasto fixo?" e viraram "Não entendi bem, pode me explicar?". Até 6 palavras de verdade depois de
# uma pergunta aberta (qual, o que, como, onde, profissão, função) são a resposta.
_PERGUNTA_ABERTA = re.compile(r"\b(?:qual|quais|o que|como|onde|quem|profissao|funcao|trabalhava|trabalha|fazia|cidade|"
                              r"gasto\w*|remedio\w*|tratamento|nome)\b")


def _responde_o_nome(entrada: Entrada, palavras: list[str]) -> bool:
    """Nome curto ("Lea", "Ivo", "Ana Lu") logo depois de a IA pedir o nome: é a resposta, não mensagem vazia."""
    from app.cerebro import resposta_curta

    pergunta = normalizar_texto(resposta_curta.ultima_pergunta(entrada.historico or []))
    return bool(re.search(r"\bnome\b", pergunta)) and 0 < len(palavras) <= 4 \
        and all(re.fullmatch(r"[a-z]{2,}", p) for p in palavras) and not all(_TECLADO.fullmatch(p) for p in palavras)


def _responde_pergunta_aberta(entrada: Entrada, palavras: list[str]) -> bool:
    from app.cerebro import resposta_curta

    pergunta = normalizar_texto(resposta_curta.ultima_pergunta(entrada.historico or []))
    return bool(pergunta) and bool(_PERGUNTA_ABERTA.search(pergunta)) and 0 < len(palavras) <= 10 \
        and sum(len(p) for p in palavras) >= 4 and not all(_TECLADO.fullmatch(p) for p in palavras)


def _ecoa_a_pergunta(entrada: Entrada, palavras: list[str]) -> bool:
    """O lead respondeu com palavras da última pergunta da IA (o verbo dela): "Faz" a "Faz sentido para você?",
    "fariam" a "Essas vantagens fariam diferença?". Raiz de 3 letras ou mais, comparada com as palavras da pergunta."""
    from app.cerebro import resposta_curta

    pergunta = normalizar_texto(resposta_curta.ultima_pergunta(entrada.historico or []))
    raizes = {p[:4] for p in pergunta.split() if len(p) >= 3}
    return bool(raizes) and 0 < len(palavras) <= 3 and all(len(p) >= 3 and p[:4] in raizes for p in palavras)


def _pergunta_pendente(entrada: Entrada, produto: Any) -> str:
    if _familia(produto) == "salario_maternidade" and not entrada.fatos.get("situacao"):
        return "se você está grávida ou se o bebê já nasceu"
    from app.cerebro import resposta_curta

    for mensagem in reversed(entrada.historico):
        if mensagem.get("autor") == "você" and "?" in str(mensagem.get("texto") or ""):
            return f"a pergunta que ficou pendente (\"{resposta_curta.so_a_pergunta(str(mensagem['texto']))[:160]}\")"
    return "a pergunta que ficou pendente"


def _sem_conteudo(entrada: Entrada, produto: Any, saida: Saida, primeira: bool) -> dict[str, Any]:
    """Contador de lotes seguidos sem conteúdo (MARCA_SEM_CONTEUDO). Zera quando chega conteúdo; não vale na 1ª
    resposta da conversa. Devolve {"linha"} no 2º lote seguido e {"analise"} no 3º lote seguido de texto desconexo."""
    if primeira:
        return {}
    tipo = _tipo_de_conteudo(entrada, saida)
    if not tipo:
        return {}
    antes = entrada.fatos.get(MARCA_SEM_CONTEUDO)
    antes = antes if isinstance(antes, dict) else {}
    seguidas, desconexas = _inteiro(antes.get("seguidas")), _inteiro(antes.get("desconexas"))
    if tipo == "conteudo":
        if seguidas or desconexas:
            _gravar_controle(saida, MARCA_SEM_CONTEUDO, {"seguidas": 0, "desconexas": 0})
        return {}
    seguidas += 1
    desconexas = desconexas + 1 if tipo == "desconexo" else 0
    _gravar_controle(saida, MARCA_SEM_CONTEUDO, {"seguidas": seguidas, "desconexas": desconexas})
    if desconexas >= 3:
        return {"analise": True, "desconexas": desconexas}
    letras = re.sub(r"[^A-Za-zÀ-ÿ ]", "", _FIGURINHA.sub(" ", " ".join(entrada.novas))).strip()
    pediu_algo = any("?" in str(m.get("texto") or "") for m in _ultima_resposta_da_ia_brutas(entrada.historico))
    so_risada = all(_TECLADO.fullmatch(p) for p in normalizar_texto(letras).split()) if letras else True
    if tipo == "vazio" and letras and not so_risada and pediu_algo and desconexas < 2:
        # Letras soltas depois de uma pergunta ("H", "AHV"): não entendeu, pede para explicar (antes do "Quero te
        # ajudar"). Palavra inteira que o motor não conhece ("Amputação", "Tbom", "Oque", 14/12) não é letra solta: a
        # IA lê pela conversa (o "Não entendi bem" ia para respostas claras).
        return {"linha": LINHA_NAO_ENTENDI.format(texto=" ".join(entrada.novas).strip()[:40])}
    if seguidas >= 2:
        return {"linha": LINHA_SEM_CONTEUDO.format(pendente=_pergunta_pendente(entrada, produto))}
    return {}


def _ultima_resposta_da_ia_brutas(historico: list[dict[str, Any]]) -> list[dict[str, Any]]:
    bloco: list[dict[str, Any]] = []
    for mensagem in reversed(historico or []):
        if mensagem.get("autor") == "você":
            bloco.insert(0, mensagem)
        elif bloco:
            break
    return bloco


async def _processar(modelo: Modelo, entrada: Entrada, saida: Saida) -> Saida:
    produto = entrada.produto or AuxilioAcidente(entrada.regras)
    terminais = {e.codigo for e in produto.etapas if e.tipo == "terminal"}
    agora = contexto.agora_em_brasilia(entrada.agora)    # um relógio só para o turno inteiro
    catalogo = getattr(produto, "codigo", "") == "catalogo"
    if catalogo and hasattr(produto, "para_o_papel"):
        # O extrator do catálogo é do papel do turno: os campos do contrato só entram onde o contrato é coletado.
        papel_do_turno = entrada.etapa if entrada.etapa in produto.papeis else produto.etapa_inicial()
        produto = produto.para_o_papel(papel_do_turno, entrada.instrucoes.get(papel_do_turno))

    # 0. Senha mandada no chat sai de tudo antes de qualquer leitura (BPC P12/P13/P29): vira MASCARA_SENHA.
    entrada = _sem_senha(entrada, saida)
    entrada = _sem_dado_bancario(entrada, saida)      # agência e conta, chave PIX aleatória (SM P38)
    # Entrada do lead: anúncio, código de campanha, citação da IA, ruído do WhatsApp e repetidas saem do que vai ao
    # extrator e aos detectores (entrada.novas passa a ser o texto limpo); o modelo da etapa vê a mensagem original.
    entrada, limpeza = _limpar_entrada(entrada, produto, saida)
    if _silencio_por_ruido(entrada, limpeza, saida):
        return saida
    if interno := _contato_interno(entrada):
        return _pausa_de_contato_interno(saida, interno)

    # 1. Extrator: o que o lead disse de novo. Sem nada do lead depois da limpeza (só o anúncio, um link, a citação), o
    # extrator de IA nem é chamado: não há o que extrair, e o anúncio não vira fato.
    try:
        with tempos.passo("extrator"):
            antigas = _conversa_antiga_sem_ficha(entrada, limpeza.historico)
            if antigas:
                # Lead importado (migração do n8n, 11/12) chega com a conversa e a ficha vazia: sem isto o motor e a
                # IA perguntavam de novo tudo o que ele já tinha respondido no n8n. Uma vez: o extrator lê as falas
                # antigas do lead junto com as novas.
                _gravar_controle(saida, MARCA_FICHA_DA_CONVERSA_ANTIGA, True)
                saida.eventos.append(_evento("ficha_da_conversa_antiga", "info", "lawchat",
                                             f"A ficha foi montada lendo a conversa antiga ({len(antigas)} falas do lead)."))
            if limpeza.sobrou or antigas:
                extracao = await extrator.extrair(
                    modelo, nome_modelo=entrada.modelo_extrator, fatos_conhecidos=entrada.fatos,
                    historico=limpeza.historico, novas=entrada.novas, produto=produto, agora=agora,
                    tolerar_falha=catalogo, de_audio=entrada.novas_de_audio, conversa_inteira=bool(antigas),
                )
            else:
                extracao = extrator.conferir({}, [], entrada.fatos, produto)
    except ErroModelo as erro:
        saida.chamadas.extend(getattr(erro, "chamadas", []))
        return _falha(saida, "extrator", erro)
    saida.chamadas.extend(extracao.chamadas)
    if extracao.falha:
        # Saída do extrator cortada (repetição sem fim) ou fora do formato: o turno segue sem os fatos de IA deste lote,
        # em vez de pausar o lead já na 1ª falha (ver extrator.FALHAS_TOLERADAS).
        saida.eventos.append(_evento("extrator_falhou", "aviso", "provedor",
                                     f"O extrator falhou ({extracao.falha}); o turno seguiu sem os fatos novos deste "
                                     "lote.", motivo=extracao.falha))
    saida.contexto["extrator"] = {
        "conteudo": extrator.montar_conteudo(entrada.fatos, limpeza.historico, entrada.novas, agora,
                                             entrada.novas_de_audio),
        "resposta": extracao.bruto,
    }
    if catalogo:
        # Catálogo: só os sinais que o papel atual pode disparar; a videochamada tem prioridade (como no n8n).
        from app.cerebro import sinais as sinais_catalogo
        papel = entrada.etapa if entrada.etapa in produto.papeis else produto.etapa_inicial()
        extracao.sinais = sinais_catalogo.ordenar([s for s in extracao.sinais if s in produto.sinais_do_papel(papel)])
    if "deficiencia_auditiva" in extracao.sinais and _surdez_de_outra_pessoa(entrada.novas):
        # BPC Autismo P27 (conversas reais): "meu filho é surdo" é a condição de saúde do beneficiário, não o lead que
        # não ouve áudio. O sinal não vale (a conversa segue com áudio).
        extracao.sinais = [s for s in extracao.sinais if s != "deficiencia_auditiva"]
        saida.eventos.append(_evento("sinal_recusado", "info", "lawchat",
                                     "Sinal deficiencia_auditiva não confirmado: quem não ouve é o beneficiário, não o "
                                     "lead.", sinal="deficiencia_auditiva"))
    if "nao_sabe_ler" in extracao.sinais and _so_outra_pessoa_nao_le(entrada):
        # 14/12: "meu filho ainda não sabe ler" é fato do caso (BPC), não um lead que não lê: a IA segue.
        extracao.sinais = [s for s in extracao.sinais if s != "nao_sabe_ler"]
        saida.eventos.append(_evento("nao_sabe_ler_de_outra_pessoa", "info", "lawchat", "Quem não sabe ler é outra "
                                     "pessoa, não o lead: a IA segue.", texto=" ".join(entrada.novas)[:200]))
    if catalogo:
        _nome_de_quem_recebe(entrada, produto, extracao, saida)
        _dados_da_crianca_pela_pergunta(entrada, produto, extracao, saida)
    saida.fatos_novos = [asdict(f) for f in extracao.fatos]
    saida.fatos_rejeitados = extracao.rejeitados
    saida.sinais, saida.intencoes = extracao.sinais, extracao.intencoes
    for fato in extracao.fatos:
        saida.fatos_depois[fato.chave] = fato.valor
    if getattr(produto, "contrato", False):
        _cep_que_e_cpf(entrada, saida)
    if catalogo and getattr(produto, "contrato", False) and not any(f.get("chave") == "cep" for f in saida.fatos_novos):
        _cep_pelo_texto(entrada, saida)
    if getattr(produto, "contrato", False):
        # Qualquer produto com contrato (pedido do dono, 07/12): não dependem do produto, só da pergunta e da resposta.
        _telefone_sem_pedido(entrada, saida)
        _numero_da_casa_pela_resposta(entrada, saida)
        _complemento_pela_resposta(entrada, saida)
        # 14/12: dados do contrato que saíram errados com o lead escrevendo certo (ver cada função).
        _naturalidade_nao_e_endereco(entrada, saida)
        _nacionalidade_pelo_lugar(entrada, saida)
        _cidade_corrigida_pelo_lead(entrada, saida)
        _dados_do_contrato_no_lugar(entrada, saida)
        _nome_reescrito_pelo_lead(entrada, saida)
        _cpf_valido_mantido(entrada, saida)
        _estado_civil_do_papel(entrada, saida)
    if catalogo:
        _beneficiario_proprio_pela_fala(entrada, produto, saida)
        _mora_sozinho_pela_fala(entrada, produto, saida)
        _sem_beneficio_pela_fala(entrada, produto, saida)
        _numero_junto_da_rua(entrada, saida)
        _renda_listada_pela_fala(entrada, produto, saida)
        _conta_propria_do_pedido(entrada, saida)
        _data_confirmada_pela_pergunta(entrada, saida)
        _ano_dito_por_extenso(entrada, saida)
        _ja_recebe_era_auxilio_doenca(entrada, saida)
        _data_na_virada_do_ano(entrada, saida)
        _vinculo_sem_confirmacao(entrada, saida)
        _renda_total_pela_fala(entrada, produto, saida)
        _renda_junta(entrada, produto, saida)
        if _e_bpc(_familia(produto)):
            _crianca_mora_com_pela_resposta(entrada, saida)
            _guarda_pela_resposta(entrada, saida)
            _limitacao_pela_resposta(entrada, saida)
        if _familia(produto) == "auxilio_acidente":
            _documento_so_de_hoje(saida)
            _sequela_so_da_fratura(entrada, saida)
            _documento_medico_pela_resposta(entrada, saida)
            _aposentadoria_pedida_pela_fala(entrada, saida)
            _advogado_pela_fala(entrada, saida)
            _invalidez_pela_fala(entrada, saida)
            _clt_pelo_sim(entrada, saida)
            _sequela_pela_fala(entrada, saida)
        _nome_que_e_mes(entrada, saida)
        _nome_completo_pelo_nome(saida)
    if entrada.enriquecer is not None:
        await _enriquecer(entrada, saida)
    _nome_so_do_audio(entrada, saida)
    if catalogo:
        _fatos_pelos_descartados(entrada, produto, extracao.rejeitados, saida)
    vistos: set[tuple[str, str, str]] = set()
    for rejeitado in extracao.rejeitados:
        # 07/12: o mesmo descarte saiu 15 vezes no mesmo turno: uma vez basta.
        chave = (str(rejeitado.get("chave")), str(rejeitado.get("motivo")), str(rejeitado.get("valor")))
        if chave in vistos:
            continue
        vistos.add(chave)
        saida.eventos.append(_evento(
            "fato_sem_prova", "aviso", "lawchat",
            f"Fato descartado ({rejeitado['motivo']}): {rejeitado.get('chave')}", fato=rejeitado,
        ))
    for resolvido in extracao.resolvidos:
        # Resposta curta ("Não") ligada pelo código à última pergunta da IA (extrator.pela_pergunta).
        saida.eventos.append(_evento(
            "fato_pela_pergunta", "info", "lawchat",
            f"Resposta curta à última pergunta gravada como {resolvido['chave']} = {resolvido['valor']}", fato=resolvido,
        ))

    # 2. Pedidos do lead que encerram ou passam a conversa, sem chamar o agente.
    if extracao.intencoes.get("pediu_humano") and not pedido_de_pessoa_claro(entrada.novas):
        # A mensagem pronta do anúncio ("Quero falar com um especialista em Auxílio-Acidente") e "quero conhecer
        # pessoalmente" não são pedido de humano: a IA atende normalmente.
        extracao.intencoes["pediu_humano"] = False
        saida.eventos.append(_evento("pediu_humano_ignorado", "info", "lawchat",
                                     "Pedido de humano ignorado: abertura do anúncio, pedido de atendimento presencial "
                                     "ou mensagem sem pedido de pessoa.",
                                     texto=" ".join(entrada.novas)[:200]))
    if (catalogo and extracao.intencoes.get("pediu_humano") and not entrada.fatos.get(MARCA_PEDIU_PESSOA)
            and pedir_pessoa_na_segunda(getattr(produto, "config", {}))):
        # 1º pedido de pessoa: a IA tenta resolver (a pessoa só entra em último caso). No 2º pedido, pausa como antes.
        extracao.intencoes["pediu_humano"] = False
        _gravar_controle(saida, MARCA_PEDIU_PESSOA, True)
        saida.contexto.setdefault("orientacoes_sinal", []).append(ORIENTACAO_PRIMEIRO_PEDIDO)
        saida.eventos.append(_evento("pediu_humano_primeira_vez", "info", "lead",
                                     "Lead pediu uma pessoa pela 1ª vez: a IA tentou resolver por aqui.",
                                     texto=" ".join(entrada.novas)[:200]))
    if _pediu_para_parar_numa_palavra(entrada.novas) and not extracao.intencoes.get("pediu_para_parar"):
        # BPC P18: "Sair", "Stop", "Descadastrar" sozinhos (o extrator nem sempre marcava).
        extracao.intencoes["pediu_para_parar"] = True
        saida.intencoes = extracao.intencoes
    if extracao.intencoes.get("pausa_temporaria") and not _PEDIDO_DE_TEMPO.search(
            normalizar_texto(" ".join(str(t or "") for t in entrada.novas))):
        # 16/12 (Viana CCIA-2965): o lead voltou com "Bom dia!!!" e o extrator leu o "tá corrido, assim que acalmar chamo"
        # de dois dias antes: a IA respondeu "cuide disso com calma" e jogou a retomada 30 dias para frente.
        extracao.intencoes["pausa_temporaria"] = False
        saida.intencoes = extracao.intencoes
        saida.eventos.append(_evento("pausa_temporaria_recusada", "info", "lawchat",
                                     "Pausa temporária sem pedido de tempo na mensagem nova do lead: a conversa segue.",
                                     texto=" ".join(entrada.novas)[:200]))
    if (_vai_procurar(entrada.novas) or _sai_e_volta_depois(entrada.novas) or _pediu_outro_dia(entrada.novas, entrada.historico)) \
            and not extracao.intencoes.get("pausa_temporaria"):
        extracao.intencoes["pausa_temporaria"] = True
        saida.intencoes = extracao.intencoes
    if _combinou_outro_dia(entrada) or _pediu_outro_dia(entrada.novas, entrada.historico):
        extracao.intencoes["pausa_temporaria"] = True
        saida.intencoes = extracao.intencoes
        saida.contexto["combinou_outro_dia"] = True
    if extracao.intencoes.get("pediu_para_parar") and _para_e_pra_quem(entrada.novas):
        extracao.intencoes["pediu_para_parar"] = False
        saida.intencoes = extracao.intencoes
        saida.eventos.append(_evento("parar_recusado", "info", "lawchat", "'Para' seguido de quem é ('para o meu "
                                     "genro') não é pedido para parar.", texto=" ".join(entrada.novas)[:200]))
    if extracao.intencoes.get("engano") and not engano_explicito(entrada.novas):
        # Dono (15/12, todos os clientes): "fui enganado" foi lido como "foi engano" e o lead foi encerrado. Só encerra
        # por engano com frase explícita do lead ("foi engano", "cliquei errado", "número errado"...).
        extracao.intencoes["engano"] = False
        saida.intencoes = extracao.intencoes
        saida.eventos.append(_evento("engano_recusado", "info", "lawchat", "O extrator marcou engano sem frase explícita "
                                     "de engano do lead: a conversa segue.", texto=" ".join(entrada.novas)[:200]))
    for intencao, estado in (("pediu_para_parar", "encerrado"), ("engano", "encerrado"), ("pediu_humano", "pausado")):
        if extracao.intencoes.get(intencao):
            saida.estado_lead, saida.motivo_estado, saida.motivo = estado, intencao, intencao
            saida.mensagens = _fixa(entrada, intencao)
            saida.eventos.append(_evento(intencao, "aviso", "lead", f"Lead: {intencao}"))
            return saida
    if entrada.etapa == "assinatura" and (ofensa := ofensa_na_assinatura(entrada.novas)):
        # 14/12 (Alves, 4e003cd7): com o contrato para assinar, "A polícia ja te rastreou fdp" recebeu a resposta de
        # objeção e depois saíram o lembrete da ZapSign e o da IA. Ofensa, ameaça ou acusação de golpe nesta etapa: a
        # IA não responde, pausa e a equipe é avisada (sinal com a ficha; os lembretes não saem com o lead pausado).
        saida.estado_lead, saida.motivo_estado = "pausado", "sinal:" + SINAL_OFENSA_NA_ASSINATURA
        saida.motivo = saida.motivo_estado
        saida.sinais = [SINAL_OFENSA_NA_ASSINATURA]
        saida.mensagens = []
        saida.eventos.append(_evento("sinal_" + SINAL_OFENSA_NA_ASSINATURA, "aviso", "lead",
                                     "Na assinatura, o lead mandou ofensa, ameaça ou acusação de golpe: a IA não "
                                     "respondeu, pausou e os lembretes do contrato pararam. A equipe assume.",
                                     motivo=ofensa, trecho=" ".join(entrada.novas)[:200]))
        return saida
    if barreira := _barreiras(entrada, saida, extracao.intencoes):
        return barreira
    if catalogo and (recusa := _recusa_dados_pelo_chat(entrada, saida)):
        return recusa
    cliente_antigo_pela_fala = _cliente_antigo_pela_fala(entrada)
    if cliente_antigo_pela_fala and "cliente_antigo" not in extracao.sinais:
        extracao.sinais = [*extracao.sinais, "cliente_antigo"]
    if "atendimento_presencial" in extracao.sinais and not _PEDE_PRESENCIAL.search(
            normalizar_texto(" ".join(str(t or "") for t in entrada.novas))):
        # Auditoria de 10/12 (3 leads do BPC): "é pra quem faz tratamento no CAPS", "estou no Poupatempo" e "como faz pra
        # pedir?" viraram pedido de atendimento presencial e a IA respondeu "o atendimento é todo por aqui". Citar um
        # lugar não é pedir para ser atendido lá.
        extracao.sinais = [s for s in extracao.sinais if s != "atendimento_presencial"]
        saida.eventos.append(_evento("presencial_recusado", "info", "lawchat", "O lead citou um lugar, mas não pediu "
                                     "atendimento presencial.", texto=" ".join(entrada.novas)[:200]))
    # Dono (14/12): "prefiro passar o CPF aí no escritório" é pedido de atendimento presencial, e a IA não pode seguir
    # pedindo o CPF por aqui. Vale sem depender do extrator; e a IA sai já na 1ª vez (insistir é o erro).
    presencial_para_dados = _presencial_para_dados(entrada.novas)
    if presencial_para_dados and "atendimento_presencial" not in extracao.sinais:
        extracao.sinais = [*extracao.sinais, "atendimento_presencial"]
    # Paloma (15/12, 2d07e787): "Marcar para ir no seu escritório" e "tenho que ir no seu escritório" não viraram pedido
    # presencial e a IA seguiu pedindo o nome para o contrato. Pedido explícito de ir ao escritório vale sem o extrator
    # (na 1ª vez a IA quebra a objeção; na 2ª, a equipe assume, como os outros pedidos presenciais).
    quer_ir_ao_escritorio = _quer_ir_ao_escritorio(entrada.novas)
    if quer_ir_ao_escritorio and "atendimento_presencial" not in extracao.sinais:
        extracao.sinais = [*extracao.sinais, "atendimento_presencial"]
    # Dono (14/12, Julio Cesar da Laura): "manda em áudio porque eu não sei ler" e a IA seguiu escrevendo. Dito com
    # todas as letras, vale sem depender do extrator nem do auditor.
    nao_le_pela_fala = _nao_sabe_ler_pela_fala(entrada)
    if nao_le_pela_fala and "nao_sabe_ler" not in extracao.sinais:
        extracao.sinais = [*extracao.sinais, "nao_sabe_ler"]
    if extracao.sinais:
        from app.cerebro.sinais import partes_do_auditor
        with tempos.passo("auditor"):
            validos, mensagem = await _auditar_sinais(modelo, entrada, extracao.sinais, saida,
                                                      partes_do_auditor(getattr(produto, "beneficio", None)) if catalogo else None)
        if cliente_antigo_pela_fala and "cliente_antigo" not in validos:
            # A fala é inequívoca (número do processo, prazo do juiz, "já estava falando com vocês"): vale sem o auditor.
            validos = [*validos, "cliente_antigo"]
            saida.eventos.append(_evento("cliente_antigo_pela_fala", "info", "lawchat",
                                         "O lead falou de um atendimento ou processo já em andamento com o escritório: "
                                         "tratado como cliente antigo (a equipe assume).",
                                         trecho=cliente_antigo_pela_fala))
        if nao_le_pela_fala and "nao_sabe_ler" not in validos:
            validos = ["nao_sabe_ler", *validos]
            saida.eventos.append(_evento("nao_sabe_ler_pela_fala", "info", "lawchat", "O lead disse que não sabe ler: "
                                         "vale sem o auditor (a equipe assume).", trecho=nao_le_pela_fala))
        saida.sinais = validos
        from app.cerebro.sinais import SEM_PAUSA
        # "Quero ir pessoalmente": na 1ª vez a IA quebra a objeção (por aqui é mais rápido); se insistir, a equipe assume.
        # 17/12 (dono, Sousa & Costa 2f4801c8): já tinha pedido para falar com alguém ("onde fica o escritório?
        # queria conversar com vocês") e depois "posso ir segunda feira no escritório": a equipe assume (Análise Humana).
        visita_marcada = bool(quer_ir_ao_escritorio and _DIA_DA_VISITA.search(quer_ir_ao_escritorio))
        sem_pausa = tuple(s for s in SEM_PAUSA if not (s == "atendimento_presencial" and (
            entrada.fatos.get(MARCA_PRESENCIAL) or presencial_para_dados or visita_marcada
            or (quer_ir_ao_escritorio and entrada.fatos.get(MARCA_PEDIU_PESSOA)))))
        if (presencial_para_dados or quer_ir_ao_escritorio) and "atendimento_presencial" not in validos:
            validos = [*validos, "atendimento_presencial"]
            saida.sinais = validos
        # "Manda um áudio": com o áudio gravado da objeção no produto, a IA responde com ele em vez de pausar.
        from app.cerebro.sinais import tem_audio_de_pedido
        # Mas "manda áudio porque não sei ler" é outro caso: a equipe assume (notificação de não sabe ler, IA pausada).
        audio_de_novo = False
        if "quer_audio" in validos and "nao_sabe_ler" not in validos and _NAO_SABE_LER.search(
                normalizar_texto(" ".join(entrada.novas))) and not _so_outra_pessoa_nao_le(entrada):
            validos = ["nao_sabe_ler"] + validos
            saida.sinais = validos
            saida.eventos.append(_evento("nao_sabe_ler_pelo_texto", "info", "lawchat", "O lead pediu áudio dizendo que não "
                                         "sabe ler: tratado como não sabe ler (a equipe assume).", trecho=" ".join(entrada.novas)[:200]))
        elif catalogo and "quer_audio" in validos and entrada.fatos.get(MARCA_PEDIU_AUDIO):
            # Acidente A08 (conversas reais): o 2º pedido de áudio é de quem tem dificuldade de ler; o áudio da objeção já
            # foi. Pausa pelo caminho normal dos sinais (não é troca de etapa).
            audio_de_novo = True
        elif catalogo and (tem_audio_de_pedido(entrada.conhecimento) or _tem_audio_de_pedido_hoje(entrada, produto)):
            sem_pausa += ("quer_audio",)
            if "quer_audio" in validos:
                _gravar_controle(saida, MARCA_PEDIU_AUDIO, True)
        if "nao_sabe_ler" in validos:
            # Dono (14/12): quem não sabe ler não lê o que a IA escreve. A IA sai da conversa SEM mandar nada ao lead
            # (nem a frase de passagem, que ele não leria): fica a nota "Lead não sabe ler", a etiqueta 🤖 IA Desativada e
            # o aviso à equipe, que segue por áudio. Os outros sinais do mesmo lote vão juntos no motivo.
            validos = ["nao_sabe_ler", *[s for s in validos if s != "nao_sabe_ler"]]
            saida.sinais = validos
            saida.estado_lead, saida.motivo_estado = "pausado", "sinal:" + ",".join(validos)
            saida.motivo = saida.motivo_estado
            saida.mensagens = []
            for sinal in validos:
                saida.eventos.append(_evento("sinal_" + sinal, "aviso", "lead", f"Lead sinalizou: {sinal}"))
            return saida
        if validos and all(s in sem_pausa for s in validos):
            if "atendimento_presencial" in validos:
                _gravar_controle(saida, MARCA_PRESENCIAL, True)
            # Sinal que só avisa a equipe (deficiência auditiva): a IA segue a conversa, com a orientação do sinal.
            for sinal in validos:
                saida.eventos.append(_evento("sinal_" + sinal, "aviso", "lead", f"Lead sinalizou: {sinal}",
                                             pausa=False))
            if "deficiencia_auditiva" in validos:
                _gravar_controle(saida, MARCA_SO_TEXTO, True)
            from app.cerebro.sinais import ORIENTACAO_SEM_PAUSA
            saida.contexto.setdefault("orientacoes_sinal", []).extend([ORIENTACAO_SEM_PAUSA[s] for s in validos
                                                   if s != "deficiencia_auditiva" and s in ORIENTACAO_SEM_PAUSA])
            validos = []
        if validos:
            saida.estado_lead, saida.motivo_estado = "pausado", "sinal:" + ",".join(validos)
            saida.motivo = saida.motivo_estado
            saida.mensagens = formatador.formatar([{"tipo": "texto", "texto": mensagem}]) if mensagem else _fixa(entrada, "sinal")
            for sinal in validos:
                saida.eventos.append(_evento("sinal_" + sinal, "aviso", "lead",
                                             AVISO_AUDIO_DE_NOVO if sinal == "quer_audio" and audio_de_novo
                                             else f"Lead sinalizou: {sinal}"))
            return saida

    if catalogo:
        return await _turno_catalogo(modelo, entrada, produto, saida, agora)

    # 3. O código decide a etapa a partir dos fatos. A coleta do contrato confere os obrigatórios do modelo do agente.
    if entrada.obrigatorios_contrato and "obrigatorios_contrato" in getattr(produto, "__dataclass_fields__", {}):
        produto = replace(produto, obrigatorios_contrato=tuple(entrada.obrigatorios_contrato))
    passo = produto.decidir_etapa(entrada.etapa, saida.fatos_depois, extracao.intencoes)
    saida.etapa_depois, saida.motivo = passo.etapa, passo.motivo
    saida.decisoes = [d.como_dict() for d in passo.decisoes]
    saida.faltam = list(passo.faltam)

    # 4. O agente da etapa NOVA escreve a resposta (a troca já vale neste turno).
    sistema = agente.montar_sistema(
        nome=entrada.agente, escritorio=entrada.escritorio, etapa=passo.etapa,
        instrucao=_com_midias(entrada, entrada.instrucoes.get(passo.etapa)) or None, produto=produto,
        conhecimento=entrada.conhecimento,
    )
    sistema = _com_comeco_da_conversa(sistema, entrada)
    bloco_base = base_conhecimento.bloco(await _esperar_base(entrada))   # busca já rodou junto do extrator
    correcao: list[str] | None = [LINHA_FORA_DO_TEMA] if saida.contexto.get("barreira") == "fora_do_tema" else None
    mensagens: list[dict[str, str]] = []
    aprovado = False
    resposta = None
    for _tentativa in range(2):
        conteudo = agente.montar_conteudo(
            etapa=passo.etapa, fatos=saida.fatos_depois, faltam=passo.faltam, motivo=passo.motivo,
            sinais=extracao.sinais, honorarios=entrada.honorarios, midias=entrada.midias,
            historico=entrada.historico, novas=_novas_do_modelo(entrada), correcao=correcao, produto=produto,
            fatos_sistema=entrada.fatos_sistema, agora=agora, base=bloco_base,
        )
        try:
            with tempos.passo("agente" if _tentativa == 0 else "agente_correcao"):
                resposta = await agente.responder(
                    modelo, nome_modelo=entrada.modelo_etapa, esforco=entrada.esforco_etapa,
                    sistema=sistema, conteudo=conteudo,
                    esquema=base_conhecimento.com_base(agente.ESQUEMA, entrada.conhecimento),
                )
        except ErroModelo as erro:
            saida.chamadas.extend(getattr(erro, "chamadas", []))
            return _falha(saida, "etapa", erro)
        saida.chamadas.extend(resposta.chamadas)
        saida.contexto["etapa"] = {"sistema": sistema, "conteudo": conteudo, "resposta": resposta.mensagens}
        mensagens = resposta.mensagens

        # 5. Travas: nada sai sem passar por aqui.
        reprovacoes = travas.conferir(
            mensagens, etapa=passo.etapa, honorarios=entrada.honorarios,
            midias=entrada.midias, faltam=passo.faltam, produto=produto,
        )
        saida.reprovacoes.append([asdict(r) for r in reprovacoes])
        if not reprovacoes:
            aprovado = True
            break
        _guardar_tentativa(saida, "\n".join(str(m.get("texto") or m.get("chave") or "") for m in mensagens),
                           [r.orientacao for r in reprovacoes])
        for reprovacao in reprovacoes:
            saida.eventos.append(_evento(
                "trava_" + reprovacao.codigo, "aviso", "lawchat", reprovacao.orientacao, etapa=passo.etapa,
            ))
        correcao = [r.orientacao for r in reprovacoes]

    if not aprovado:
        # Reprovou duas vezes: não manda o texto da IA. Mensagem segura e passa para a equipe.
        saida.estado_lead, saida.motivo_estado = "pausado", "trava_persistente"
        saida.mensagens = _fixa(entrada, "seguranca")
        saida.eventos.append(_evento(
            "trava_persistente", "erro", "lawchat",
            "A IA foi reprovada duas vezes nas travas; conversa passada para a equipe.",
        ))
        return saida

    saida.mensagens = formatador.formatar(mensagens)
    base_conhecimento.registrar(saida, entrada, resposta.base if resposta else None, entrada.etapa)

    # 6. Etapas terminais: depois da mensagem de passagem, a IA sai da conversa.
    if passo.etapa in terminais and passo.etapa != "analise_manual":
        saida.estado_lead, saida.motivo_estado = "encerrado", f"{passo.etapa}:{passo.motivo}"
    elif passo.etapa == "analise_manual":
        saida.estado_lead, saida.motivo_estado = "pausado", "analise_manual:" + passo.motivo
        saida.eventos.append(_evento(
            "analise_manual", "aviso", "lawchat", f"Caso para a equipe avaliar: {passo.motivo}",
        ))
    return saida


async def _turno_catalogo(modelo: Modelo, entrada: Entrada, produto: Any, saida: Saida,
                          agora: datetime | None = None) -> Saida:
    """Agente do funil (catálogo): o prompt do papel conduz; a saída diz se transfere ou aciona ferramenta; o código confere."""
    from app.cerebro import catalogo, sinais as sinais_catalogo

    if entrada.etapa and entrada.etapa not in produto.papeis:
        # Etapa fora dos papéis (contrato assinado): não há agente para ela. Cair no papel inicial fazia o SDR recomeçar a
        # qualificação e gravava o lead de volta em SDR (o card voltava junto). O pipeline já barra antes; isto é a defesa.
        saida.situacao, saida.motivo = "silencio", "etapa_terminal"
        saida.etapa_antes = saida.etapa_depois = entrada.etapa
        saida.mensagens = []
        return saida
    etapa = entrada.etapa or produto.etapa_inicial()
    saida.etapa_antes = saida.etapa_antes or etapa
    _dados_do_escritorio_validos(entrada, saida)        # SM P23: dado de modelo ou CNPJ errado não chega ao lead
    # Lead que não pode ouvir agora, que não ouve ou cujo áudio não abriu (BPC Autismo P27 / BPC P24): decide como os
    # [[audio:X]] entram neste turno, antes de qualquer troca de marcador.
    entrada = replace(entrada, modo_audio=_modo_do_audio(entrada, saida))
    # Variáveis {{X}} (nome da atendente, do escritório, honorários, config.variables): o motor troca no roteiro, nas
    # regras, no conhecimento e nas mensagens de entrada e boas-vindas. A linha com variável sem valor sai inteira.
    valores = catalogo.valores_das_variaveis(entrada.agente, entrada.escritorio, entrada.honorarios, produto.config)
    papeis = catalogo.papeis_com_variaveis((produto.config.get("catalogo") or {}).get("papeis") or {}, valores)
    # Áudios dinâmicos (migração 021): o prompt e os outros textos do escritório guardam o marcador [[audio:Nome]]; aqui
    # ele vira a URL da mídia de hoje (gravação própria, áudio atual da voz pronta). O que não casa sai em montar_sistema.
    papeis = catalogo.papeis_com_midias(papeis, entrada.midias_roteiro, entrada.modo_audio)
    bruto = _com_midias(entrada, entrada.instrucoes.get(etapa))
    do_prompt, acoes = catalogo.ferramentas_do_prompt(bruto)
    # "@Transferência: X" cru (prompt gravado sem a expansão do painel) vira a frase de entrada de X: o chip nunca vai
    # ao modelo, que o copiava para o lead.
    prompt = catalogo.expandir_transferencias(bruto, papeis)
    destinos = _destinos_permitidos(entrada, produto, saida, etapa,
                                    list(dict.fromkeys((papeis.get(etapa) or {}).get("destinos", []) + do_prompt)),
                                    do_prompt=do_prompt)
    _arrobas_sem_destino(saida, etapa, bruto)
    ferramentas = produto.ferramentas_do_papel(etapa)      # mapa papel -> ferramentas (zapsign, buscar_cep, alertas, contas)
    # As ações tiradas do prompt passam pelo mesmo filtro do mapa: sem a função de contrato, nada de zapsign.
    acoes = [a for a in dict.fromkeys(acoes + ferramentas["acoes"]) if a != "zapsign" or produto.contrato]
    # O chip "→ @Análise da equipe" no roteiro liga o aviso à equipe do papel (a ferramenta é do motor).
    notificacoes = sinais_catalogo.DO_AGENTE if ferramentas["notificacao"] or catalogo.pede_analise_da_equipe(prompt) else ()
    agora = agora or contexto.agora_em_brasilia(entrada.agora)
    # BPC: idade pela data de nascimento escrita e benefício sem dono certo, antes das contas e das travas do turno.
    _idade_pela_data(entrada, produto, saida, acoes, agora)
    linha_beneficio = _beneficio_a_confirmar(entrada, produto, saida)
    fatos_sistema = dict(entrada.fatos_sistema)
    regras = _regras_do_periodo(entrada, produto)
    if ferramentas["calculadora"]:
        if catalogo.familia_do_produto(produto.config) == "salario_maternidade":
            # Salário-Maternidade: período de graça na data do evento e prazo de 5 anos (contas próprias da família).
            fatos_sistema.update(contexto.fatos_da_calculadora_maternidade(saida.fatos_depois, agora))
        else:
            fatos_sistema.update(contexto.fatos_da_calculadora(saida.fatos_depois, agora, regras))
    # Conferências do sistema neste turno (antigas tools BUSCARCPF e BUSCAR CEP do n8n): vão no conteúdo, não no sistema
    # (o sistema fica igual entre turnos e entra no cache do provedor).
    conferencias = _conferir_cpfs(entrada, saida) if produto.contrato else []
    if linha_cep := _linha_da_busca_de_cep(saida):
        conferencias.append(linha_cep)
    if produto.contrato and etapa == "contratos" and (faltam_contrato := _linha_dados_que_faltam(entrada, saida)):
        conferencias.append(faltam_contrato)
    if produto.contrato and etapa == "contratos" and (titular_aa := _linha_titular_do_aa(entrada, produto, saida)):
        conferencias.append(titular_aa)
    # Regras do sistema editadas no painel do super admin (config.catalogo.regras_sistema); vazio = o padrão do código.
    regras_sistema = catalogo.regras_sistema_do_config(produto.config)
    conhecimento_texto = _com_midias(entrada, agente.montar_conhecimento(
        entrada.conhecimento, catalogo.texto_do_bloco("objecoes", regras_sistema)))
    regras_escritorio = _com_midias(entrada, (produto.config.get("catalogo") or {}).get("regras")) or None
    # Honorários do produto (transcrição do áudio): só em Closer, Contratos e Assinatura (montar_sistema decide).
    honorarios_texto = _com_midias(entrada, str((produto.config.get("conhecimento") or {}).get("honorarios") or ""))
    sistema = catalogo.montar_sistema(
        prompt=prompt, nome_agente=entrada.agente, escritorio=entrada.escritorio,
        conhecimento_texto=conhecimento_texto, regras=regras_escritorio, destinos=destinos, acoes=acoes,
        fatos_sistema=fatos_sistema, notificacoes=notificacoes, papel=etapa, ferramentas=ferramentas, papeis=papeis,
        honorarios=_texto_da_base(entrada, entrada.honorarios) or None, variaveis=valores,
        familia=catalogo.familia_do_produto(produto.config),
        regras_sistema=regras_sistema, honorarios_texto=honorarios_texto)
    _variaveis_sem_valor(entrada, saida, etapa, catalogo.variaveis_sem_valor(
        [prompt, regras_escritorio, conhecimento_texto]
        + ([entrada.honorarios, honorarios_texto] if etapa in catalogo.PAPEIS_COM_HONORARIOS_TEXTO else [])
        + [str((c or {}).get(k) or "") for c in ((produto.config.get("catalogo") or {}).get("papeis") or {}).values()
           if isinstance(c, dict) for k in ("mensagem_troca", "boas_vindas")], valores),
        sem_uso=produto.config.get(catalogo.VARIAVEIS_SEM_USO))
    sistema = _com_comeco_da_conversa(sistema, entrada)
    # A equipe também conta (varredura de 07/12, lead 0b4c1e7b): a equipe atendia havia 1 h e a 1ª resposta da IA saiu
    # com o vídeo de boas-vindas. Conversa já aberta por alguém do escritório não tem abertura de novo.
    primeira = not any(m.get("autor") in ("você", "atendente") for m in entrada.historico)
    # Boas-vindas do papel: na primeira resposta da conversa e na primeira do papel que acabou de receber o lead
    # (marca gravada na troca). Sem a marca, as boas-vindas de Closer, Contratos e Assinatura nunca eram usadas.
    assumiu = str(entrada.fatos.get(MARCA_BOAS_VINDAS) or "") == etapa
    boas_vindas = (papeis.get(etapa) or {}).get("boas_vindas") if (primeira or assumiu) else None
    do_lead = saida.contexto.get("entrada_do_lead") or {}
    if do_lead.get("outro_produto"):
        boas_vindas = None              # anúncio de outro produto: nada de boas-vindas nem vídeo inicial deste produto
    if assumiu:
        _gravar_controle(saida, MARCA_BOAS_VINDAS, "")
    # A data com a hora vai no conteúdo, não no sistema: o sistema fica igual entre turnos e entra no cache do provedor.
    # E vai DEPOIS da conversa: de um turno para o outro a conversa só cresce no fim, então ela também entra no cache
    # (prefixo idêntico); a hora no começo do conteúdo quebrava o prefixo logo depois do sistema.
    linhas = ["CONVERSA ATÉ AQUI (mais antiga primeiro):"]
    linhas += [f"{m['autor']}: {m['texto']}" for m in entrada.historico[-60:]] or ["(nenhuma)"]
    linhas += ["", contexto.linha_de_hoje(agora)]
    # Trechos da base (FAQ e objeções indexadas) também guardam o marcador: vira a mídia de hoje ou sai.
    busca_base = await _esperar_base(entrada)
    _sem_objecao_de_golpe(busca_base, entrada, saida)
    if bloco_base := _texto_da_base(entrada, base_conhecimento.bloco(busca_base)):
        linhas.append("\n" + bloco_base)
    # Mídias que este turno pode mandar: só as do roteiro (sistema do papel, regras, objeções, base, boas-vindas) e de
    # config.midias. As URLs que vieram dos marcadores já estão nesses textos.
    permitidas = catalogo.midias_permitidas(sistema, bloco_base, boas_vindas, config=produto.config)
    ja_enviadas = _midias_ja_enviadas(entrada, permitidas)
    if entrada.modo_audio == "texto":
        # O áudio saiu do roteiro deste turno (vai o texto dele); se a IA ainda mandar o link, ele é trocado pelo texto
        # lá embaixo, em vez de cair como mídia desconhecida.
        permitidas |= set(catalogo.textos_alternativos(entrada.midias_roteiro))
    linhas.append("\nMENSAGENS NOVAS DO LEAD:")
    # A fala transcrita vai marcada ("- [áudio] ..."): o modelo lê pelo sentido (regra da conversa); o lead nunca vê.
    linhas += [f"- {extrator.com_marca_de_audio(t, entrada.novas_de_audio)}" for t in _novas_do_modelo(entrada)]
    if etapa in ("closer", "contratos", "assinatura"):
        _cpf_da_fala(entrada, saida)
    if dados := _dados_informados(saida):
        linhas.append("\nDADOS JÁ INFORMADOS PELO LEAD (não pergunte de novo): " + dados)
        # 10/12 (dono: "a IA manda, o motor auxilia"): a ficha é anotação do sistema e pode errar (renda "1000" no lugar
        # da soma, "conta própria" de quem fez o pedido virando vínculo). A conversa vale mais.
        linhas.append(LINHA_FICHA_E_RASCUNHO)
    if duvidosos := _dados_a_conferir(saida):
        linhas.append("\nPOSSÍVEIS DADOS QUE O SISTEMA NÃO CONFIRMOU (confira na CONVERSA ATÉ AQUI antes de perguntar de "
                      "novo; se o lead disse, use e siga): " + duvidosos)
    if primeiro := _primeiro_nome(saida.fatos_depois):
        linhas.append(f"\nChame o lead só pelo primeiro nome: {primeiro} (nunca pelo nome completo, fora o resumo dos "
                      "dados do contrato).")
    if conferencias:
        linhas += [""] + conferencias
    if linha_renda := (_renda_da_conversa_diverge(entrada, produto, saida.fatos_depois, saida)
                       or _linha_da_renda_bpc(produto, saida.fatos_depois)):
        linhas.append("\n" + linha_renda)
    elif _e_bpc(_familia(produto)) and saida.fatos_depois.get("renda_casa") not in (None, ""):
        linhas.append("\n" + LINHA_RENDA_SEM_CONTA)
        if saida.fatos_depois.get("moradores_fora_do_grupo"):
            linhas.append(LINHA_SO_RENDA_DO_GRUPO)
    if _e_bpc(_familia(produto)) and any(r.get("motivo") == "valor_ilegivel" for r in saida.fatos_rejeitados or []):
        linhas.append("\n" + LINHA_VALOR_ILEGIVEL)
    if linha_que_falta := _linha_da_renda_que_falta(produto, saida.fatos_depois):
        linhas.append("\n" + linha_que_falta)
    if _adulto_so_hiv_ou_dependencia(produto, saida.fatos_depois):
        linhas.append("\n" + LINHA_ADULTO_SO_HIV_OU_DEPENDENCIA)
    elif _beneficiario_adulto_no_bpc_infantil(produto, saida.fatos_depois):
        linhas.append("\n" + LINHA_BENEFICIARIO_ADULTO)
    if (_e_bpc(_familia(produto)) and str(saida.fatos_depois.get("guarda_com_quem_fala") or "") == "sim"
            and str(saida.fatos_depois.get("crianca_mora_com") or "") in ("quem_fala", "outro")):
        linhas.append("\n" + LINHA_GUARDA_DE_QUEM_FALA)
    _outro_beneficio_do_idoso(entrada, produto, saida, etapa)
    if _e_bpc(_familia(produto)) and (resposta_cad := _cadunico_respondido(entrada)):
        _gravar_controle(saida, MARCA_CADUNICO, resposta_cad)
        linhas.append(f"\nCadÚnico já respondido pelo lead (\"{resposta_cad}\"): não pergunte de novo.")
    for linha_bpc in (_linha_moradores_fora_do_grupo(entrada, produto, saida.fatos_depois), linha_beneficio,
                      _linha_auxilio_doenca(entrada, produto, saida.fatos_depois),
                      _mais_de_um_beneficiario(entrada, produto, saida, etapa), _parto_proximo(entrada, produto, saida)):
        if linha_bpc:
            linhas.append("\n" + linha_bpc)
    if linha_portao := _linha_do_portao(entrada, produto, papeis):
        linhas.append("\n" + linha_portao)
    if saida.contexto.get("barreira") == "fora_do_tema":
        linhas.append("\n" + LINHA_FORA_DO_TEMA)
    for linha in do_lead.get("linhas") or []:
        linhas.append("\n" + linha)          # anúncio, anúncio de outro produto, corrente (entrada_do_lead)
    sem_conteudo = _sem_conteudo(entrada, produto, saida, primeira)
    if sem_conteudo.get("linha"):
        linhas.append("\n" + sem_conteudo["linha"])
    if "zapsign" in acoes:
        # Teste do dono e teste do BPC (28/11): "não tenho e-mail", "não sei a data de nascimento", "não estou com o RG"
        # não viram fato, e a IA perguntava de novo 3 a 6 vezes ("Só para confirmar, você não tem e-mail, certo?").
        sem_resposta = [str(c) for c in (saida.fatos_depois.get(MARCA_SEM_RESPOSTA) or []) if c]
        if saida.fatos_depois.get(MARCA_SEM_EMAIL) and "email" not in sem_resposta:
            sem_resposta.append("email")
        novo = _campo_sem_resposta_agora(entrada)
        if novo and novo not in sem_resposta:
            sem_resposta.append(novo)
            _gravar_controle(saida, MARCA_SEM_RESPOSTA, sem_resposta)
        if sem_resposta:
            rotulos = ", ".join(_CAMPOS_OPCIONAIS[c][1] for c in sem_resposta if c in _CAMPOS_OPCIONAIS)
            linhas.append(f"\n(sistema) O lead já disse que não tem ou não sabe: {rotulos}. Não pergunte de novo nem "
                          "peça para confirmar; no resumo, \"não informado\".")
    if _familia(produto) == "auxilio_acidente" and (idade := _idade_do_lead_no_acidente(entrada.novas)) is not None \
            and idade != saida.fatos_depois.get(MARCA_IDADE_NO_ACIDENTE):
        _gravar_controle(saida, MARCA_IDADE_NO_ACIDENTE, idade)
    idade = saida.fatos_depois.get(MARCA_IDADE_NO_ACIDENTE)
    if _familia(produto) == "auxilio_acidente" and isinstance(idade, int) and 14 <= idade < 18 \
            and str(saida.fatos_depois.get("vinculo_na_data") or "") != "clt":
        linhas.append("\n(sistema) " + LINHA_MENOR_DE_IDADE.format(idade=idade))
    if _familia(produto) == "auxilio_acidente" and (
            saida.fatos_depois.get(MARCA_ACIDENTE_CRIANCA) or _acidente_de_crianca(entrada.novas)) \
            and _crianca_nao_vale(entrada, saida):
        # AA P15: o acidente do pedido é o de quem trabalhava. A marca cai (e com ela a isenção da pergunta no fim e a
        # passagem forçada); nada de conta de idade, que não há fato de ano de nascimento.
        if saida.fatos_depois.get(MARCA_ACIDENTE_CRIANCA):
            _gravar_controle(saida, MARCA_ACIDENTE_CRIANCA, False)
            saida.eventos.append(_evento("acidente_de_crianca_desfeito", "info", "lawchat",
                                         "Há um acidente de quando a pessoa trabalhava: a marca de acidente na infância "
                                         "deixou de valer."))
        ano = saida.fatos_depois.get("acidente_ano")
        linhas.append("\n(sistema) " + LINHA_INFANCIA_NAO_CONTA.format(
            ano=ano if ano not in (None, "") else "quando trabalhava"))
    elif _familia(produto) == "auxilio_acidente" and (
            saida.fatos_depois.get(MARCA_ACIDENTE_CRIANCA) or _acidente_de_crianca(entrada.novas)
            # 14/12 (Alves 923ba16d): "Sofri um acidente quando tinha 8 anos" gravou a idade, mas a marca não vinha.
            or (isinstance(idade, int) and idade < 14)):
        if not saida.fatos_depois.get(MARCA_ACIDENTE_CRIANCA):
            _gravar_controle(saida, MARCA_ACIDENTE_CRIANCA, True)
            saida.eventos.append(_evento("acidente_de_crianca", "info", "lead",
                                         "O acidente foi com uma criança: o Auxílio-Acidente não segue.",
                                         trecho=" ".join(entrada.novas)[:200]))
        linhas.append("\n(sistema) " + ORIENTACAO_CRIANCA)
    motivos_rejeitados = {str(r.get("motivo") or "") for r in saida.fatos_rejeitados or []}
    if "servidor_sem_regime" in motivos_rejeitados:
        linhas.append("\n(sistema) " + LINHA_PERGUNTA_DO_REGIME)
    elif "regime_nao_sabe" in motivos_rejeitados:
        linhas.append("\n(sistema) " + LINHA_REGIME_NAO_SABE)
    elif _falou_de_militar(entrada, saida, produto):
        linhas.append("\n(sistema) " + LINHA_PERGUNTA_DO_REGIME)
    desconfia = _lead_desconfia(entrada.novas)
    if desconfia:
        linhas.append("\n" + LINHA_DESCONFIANCA)
    nao_entendeu = _nao_entendeu(entrada)
    if nao_entendeu:
        linhas.append("\n" + LINHA_NAO_ENTENDEU)
    if entrada.novas_antes_da_pergunta:
        linhas.append("\n" + LINHA_ANTES_DA_PERGUNTA)
    if (etapa == "desqualificado" and "sdr" in destinos and not entrada.fatos.get(MARCA_VOLTOU_AO_SDR)
            and _LEAD_DESMENTE.search(normalizar_texto(" ".join(entrada.novas)))):
        linhas.append("\n(sistema) " + LINHA_DESQUALIFICADO_DESMENTIDO)
    if linha_midia := _linha_da_midia_do_roteiro(entrada, produto, etapa, permitidas, ja_enviadas,
                                                  bool(do_lead.get("outro_produto")), saida.fatos_depois):
        linhas.append("\n(sistema) " + linha_midia)
    if _enxurrada(entrada):
        linhas.append("\n" + LINHA_ENXURRADA)
    if entrada.etapa in ("sdr", "closer", "periododegraca") and _assinou_com_outro_advogado(entrada) \
            and str(saida.fatos_depois.get("tem_advogado_no_caso") or "") != "nao":
        # Regra geral do dono (10/12): contrato com outro advogado desqualifica; a IA fica sabendo já no SDR.
        linhas.append("\n(sistema) " + ORIENTACAO_ADVOGADO_COM_CONTRATO)
    elif entrada.etapa in ("sdr", "closer", "periododegraca", "contratos") and _outro_escritorio_pendente(entrada, saida):
        linhas.append("\n(sistema) " + LINHA_OUTRO_ESCRITORIO)
    if _familia(produto) in FAMILIAS_COM_VINCULO and _servidor_sem_regime(saida) \
            and "servidor_sem_regime" not in motivos_rejeitados:
        linhas.append("\n(sistema) " + ORIENTACAO_SERVIDOR_SEM_REGIME)
    if _familia(produto) == "auxilio_acidente" and entrada.etapa in ("sdr", "periododegraca") \
            and _sem_carteira_antes(entrada, saida):
        linhas.append("\n(sistema) " + LINHA_SEM_CARTEIRA_ANTES)
    if entrada.etapa == "periododegraca" and str(saida.fatos_depois.get("vinculo_na_data") or "") == "clt":
        linhas.append("\n(sistema) " + LINHA_CLT_NO_PERIODO)
    # A busca na base nem sempre acha a objeção ("tá parecendo golpe ganhar quase 7 mil", teste do dono 29/11; 08/12: com
    # 19 objeções elas só chegam pela busca, e a IA inventou o link do áudio de golpe). A objeção que o lead trouxe vai
    # junto, com o áudio de hoje, e o link passa a valer (pedido do dono, 09/12: todos os produtos, todas as objeções).
    objecao_confianca = _objecao_do_lead(entrada, produto, etapa, desconfia)
    if _PERGUNTA_DE_LUGAR.search(normalizar_texto(_do_proprio_lead(entrada.novas))):
        linhas.append("\n(sistema) " + ORIENTACAO_ENDERECO)
    if objecao_confianca:
        linhas.append(f"(sistema) O lead trouxe a objeção \"{objecao_confianca[2]}\". Resposta do escritório (o áudio "
                      "primeiro, sozinho no balão; depois o texto, com suas palavras): " + objecao_confianca[1])
        if objecao_confianca[0]:
            permitidas.add(catalogo.normalizar_url(objecao_confianca[0]))
    if linha_senha := _linha_da_senha(saida, acoes):
        linhas.append("\n" + linha_senha)
    for linha_situacao in _linhas_de_situacao(entrada, produto, etapa):
        linhas.append("\n" + linha_situacao)     # regras de situação rara (catalogo.REGRAS_DE_SITUACAO)
    if linha_pedido := _linha_do_pedido_bpc(produto, saida, etapa):
        linhas.append("\n" + linha_pedido)
    if etapa in ("sdr", "periododegraca", "closer") and (linha_combinado := _linha_ok_ao_combinado(entrada)):
        linhas.append("\n" + linha_combinado)
    elif linha_sem_resposta := _linha_sem_resposta(entrada, saida):
        linhas.append("\n" + linha_sem_resposta)
    if etapa == "closer" and (linha_hon := _linha_honorarios_ja_apresentados(entrada)):
        linhas.append("\n" + linha_hon)
    if linha_origem := _linha_da_origem(entrada, produto, saida):
        linhas.append("\n" + linha_origem)
    for linha_imagem in _linhas_so_da_imagem(saida):
        linhas.append("\n" + linha_imagem)
    nao_ouvidos = _audios_nao_ouvidos_seguidos(entrada, saida, etapa)
    if _audio_nao_ouvido(entrada) and _nao_sabe_ler(entrada, saida):
        # AA P34: quem não sabe ler e mandou um áudio que não deu para ouvir não recebe "pode escrever?".
        linhas.append("\n" + LINHA_AUDIO_DE_NOVO)
    elif nao_ouvidos >= 2:
        linhas.append("\n" + LINHA_AUDIO_NAO_OUVIDO_DE_NOVO)
    if linha_cpf := _linha_do_cpf_ditado(entrada, saida):
        linhas.append("\n" + linha_cpf)
    _contato_da_titular(entrada, saida)
    if _equipe_falou_por_ultimo(entrada):
        linhas.append("\n" + LINHA_DEPOIS_DA_EQUIPE + " " + PONTO_DA_EQUIPE)
    elif _equipe_conduziu_ha_pouco(entrada):
        linhas.append("\n" + LINHA_EQUIPE_HA_POUCO + " " + PONTO_DA_EQUIPE)
    retomada = str(entrada.fatos_sistema.get("retomada_agendada") or "").strip()
    if retomada:
        linhas.append(f"\n(sistema) Retomada agendada para {retomada}")
    if linha_violencia := _avisar_violencia(entrada, saida, etapa):
        linhas.append("\n" + linha_violencia)
    _avisar_outro_beneficio_pelo_texto(entrada, produto, saida, etapa)
    risco_de_terceiro = _risco_de_terceiro(entrada.novas)
    if risco_de_terceiro:
        linhas.append("\n" + LINHA_RISCO_DE_TERCEIRO)
    if linha_fraude := _linha_da_situacao_diferente(entrada.novas):
        linhas.append("\n" + linha_fraude)
    if (parada := _anuncio_de_novo(entrada)) or _so_texto_de_anuncio(entrada):
        linhas.append("\n" + LINHA_ANUNCIO_DE_NOVO + (PERGUNTA_PARADA_DO_ANUNCIO.format(pergunta=parada) if parada else ""))
    if _comeco_sem_leitura(entrada):
        linhas.append("\n" + LINHA_ABERTURA_SEM_LEITURA)
    if saida.contexto.get("recusou_dados_agora"):
        linhas.append("\n" + LINHA_RECUSOU_DADOS)
    if saida.intencoes.get("pausa_temporaria"):
        # BPC P18 / Autismo P38: pausa com volta. A IA responde uma vez, o lead segue aberto e o follow-up fica
        # PAUSA_TEMPORARIA_HORAS para depois (o pipeline lê saida.contexto["pausa_temporaria"] ao agendar).
        outro_dia = bool(saida.contexto.get("combinou_outro_dia"))
        linhas.append("\n" + (LINHA_OUTRO_DIA if outro_dia else LINHA_PAUSA_VOLTA_DEPOIS
                              if _sai_e_volta_depois(entrada.novas) else LINHA_PAUSA_TEMPORARIA))
        horas = _horas_ate_o_dia(entrada) if outro_dia else horas_da_pausa(entrada.novas, entrada.agora)
        saida.contexto["pausa_temporaria"] = {"horas": horas}
        if outro_dia and etapa in ("sdr", "closer", "periododegraca"):
            saida.contexto["so_despedida"] = True
        prazo = f"{horas // 24} dias" if horas >= 48 else f"{horas} horas"
        saida.eventos.append(_evento("pausa_temporaria", "info", "lead",
                                     f"O lead pediu um tempo: o follow-up fica {prazo} para depois e a conversa segue "
                                     "aberta.", horas=horas))
    if nota := _nota_do_atendimento(entrada):
        linhas.append("\n" + LINHA_DEU_A_NOTA.format(nota=nota))
    if etapa in ("sdr", "closer", "periododegraca") and _so_agradeceu_a_espera(entrada):
        linhas.append("\n" + LINHA_DESPEDIDA_DA_ESPERA)
        saida.contexto["so_despedida"] = True
        saida.contexto.setdefault("pausa_temporaria", {"horas": 20})
    if etapa == "closer" and _JA_SABE_COMO_FUNCIONA.search(normalizar_texto(" ".join(str(t or "") for t in entrada.novas))):
        linhas.append("\n" + LINHA_JA_SABE_COMO_FUNCIONA)
    so_texto = bool(saida.fatos_depois.get(MARCA_SO_TEXTO))
    if so_texto:
        linhas.append("\n(sistema) " + sinais_catalogo.ORIENTACAO_SEM_PAUSA["deficiencia_auditiva"])
    elif entrada.modo_audio == "texto":
        linhas.append("\n" + LINHA_AUDIO_INDISPONIVEL)
    if _audio_nao_abriu(entrada):
        linhas.append("\n" + LINHA_AUDIO_NAO_ABRIU)
    if etapa in ("sdr", "closer") and _ainda_recebe_auxilio_doenca(entrada, produto, saida):
        linhas.append("\n(sistema) " + ORIENTACAO_AINDA_RECEBE_AUXILIO_DOENCA)
    if orientacao_closer := _desqualificacao_no_closer(entrada, produto, saida, etapa, destinos):
        saida.contexto.setdefault("orientacoes_sinal", []).append(orientacao_closer)
    for orientacao in saida.contexto.get("orientacoes_sinal") or []:
        linhas.append("\n(sistema) " + orientacao)
    confirmou = _lead_confirmou_dados(entrada, saida) if "zapsign" in acoes and exigir_confirmacao_contrato(
        produto.config) else True
    if (produto.fatos_do_periodo and "zapsign" not in acoes and saida.fatos_depois.get("acidente_ano") in (None, "")
            and not saida.fatos_depois.get("acidente_quando_incerto")):
        # A vaga "[ocorrido em…]" do resumo saía com o ano de hoje (o "Hoje é" do conteúdo).
        linhas.append("\nData do acidente: o lead ainda não informou (nunca use a data de hoje no lugar dela).")
    if boas_vindas:
        # Só a boas-vindas perdia um turno e deixava sem resposta o "tenho direito?" do lead. O texto dela vem logo depois
        # do rótulo, entre aspas e na linha dele: no fim da regra da pergunta genérica, o modelo o tomava pela pergunta.
        rotulo = "É a primeira resposta." if primeira else \
            "Você acabou de assumir esta conversa (um colega da equipe passou o lead para você); é a sua primeira resposta."
        linhas.append(f"\n{rotulo} Mensagem de boas-vindas: \"{boas_vindas}\"\n"
                      "Comece com ela (pode ajustar o texto) e, na mesma resposta, faça a primeira pergunta do roteiro. "
                      "Se a boas-vindas terminar numa pergunta genérica (\"como posso ajudar?\"), troque essa pergunta "
                      "pela primeira do roteiro. Se a mensagem do lead já contou algo do caso ou fez uma pergunta "
                      "(\"sou aposentado, tenho direito?\"), depois da boas-vindas responda a isso e siga o roteiro a "
                      "partir daí (confirmar o que desqualifica, ou a próxima pergunta que ainda falta), em vez de "
                      "ignorar o que ele disse.")
    linhas = _avisos_de_pergunta_uma_vez(entrada, saida, linhas)
    correcao: list[str] | None = None
    marcas = [str(m) for m in (entrada.fatos.get(MARCA_PERGUNTOU) or []) if m]
    novas_marcas: list[str] = []
    tentativas: list[_Tentativa] = []
    repeticao_barrada = False
    faltou_no_aa = ""                   # pergunta obrigatória do Auxílio que segurou a passagem neste turno
    for _tentativa in range(2):
        conteudo = "\n".join(linhas) + ("\n\nCORRIJA: " + " ".join(correcao) if correcao else "")
        try:
            with tempos.passo("agente" if _tentativa == 0 else "agente_correcao"):
                resultado = await modelo.gerar(papel="etapa", sistema=sistema, conteudo=conteudo,
                                               esquema=base_conhecimento.com_base(catalogo.esquema(destinos, acoes, notificacoes),
                                                                                  entrada.conhecimento),
                                               modelo=entrada.modelo_etapa,
                                               esforco=entrada.esforco_etapa,
                                               **({"temperatura": entrada.temperatura} if entrada.temperatura is not None else {}))
        except ErroModelo as erro:
            saida.chamadas.extend(getattr(erro, "chamadas", []))
            # A 2ª chamada (a da CORRIJA) falhou no provedor: uma 1ª resposta sem erro e só com trava leve (que nunca
            # pausa) ainda serve. Descartá-la deixava o lead sem resposta por uma falha passageira.
            reserva = next((t for t in tentativas if not t.erros and not any(g.dura for g in t.guardas)), None)
            if reserva is None:
                return _falha(saida, "etapa", erro)
            saida.eventos.append(_evento("segunda_tentativa_falhou", "aviso", "provedor",
                                         f"A correção da IA falhou ({erro.motivo}); seguiu com a 1ª resposta.",
                                         detalhe=erro.detalhe))
            break
        saida.chamadas.extend(resultado.chamadas)
        resposta = resultado.dados
        textos = [str(m.get("texto") or "").strip() for m in resposta.get("mensagens", []) if str(m.get("texto") or "").strip()]
        mensagens = catalogo.separar_midias(textos)
        if etapa == "closer" and _familia(produto) == "pedido_em_analise":
            mensagens = _sem_explicacao_escrita_do_cenario(mensagens)
            mensagens = _itens_juntos(mensagens)
        saida.contexto["etapa"] = {"sistema": sistema, "conteudo": conteudo, "resposta": resposta}
        destino = resposta.get("transferir_para") or ""
        pela_frase = False
        if destino not in destinos:
            # Rede de segurança: a IA escreveu a frase de passagem EXATA de um destino e deixou transferir_para vazio.
            # Leva 1 (B1): sem paráfrase e nunca para "desqualificado" (essa troca ninguém decidiu).
            destino = catalogo.transferencia_pela_frase_exata(
                [m.get("texto", "") for m in mensagens if m["tipo"] == "texto"], destinos, papeis) or ""
            pela_frase = bool(destino)
        erros = catalogo.conferir(mensagens, etapa, do_lead=list(entrada.novas) + [
            str(m.get("texto") or "") for m in entrada.historico if m.get("autor") == "lead"])
        # Travas do motor sobre a resposta (CPF já conferido, laço, endereço inventado, troca de papel): ver _guardas_do_catalogo.
        guardas = _guardas_do_catalogo(entrada, produto, saida, etapa=etapa, destino=destino,
                                       textos=[m["texto"] for m in mensagens if m["tipo"] == "texto"], papeis=papeis,
                                       acoes=acoes, marcas=marcas, regras=regras, calculadora=ferramentas["calculadora"],
                                       fatos_sistema=fatos_sistema)
        if sem_fonte := base_conhecimento.guarda_de_fonte(entrada, textos, sistema, "\n".join(linhas), etapa=etapa):
            guardas.append(_Guarda("fato_sem_fonte", sem_fonte))    # valor/prazo fora de toda fonte: refaz uma vez (leve)
        guardas += _guardas_de_midia(entrada, mensagens, permitidas, ja_enviadas)
        if not destino and (faltando := _midia_do_roteiro_faltando(
                entrada, produto, mensagens, permitidas, ja_enviadas, bool(primeira),
                bool(do_lead.get("outro_produto")) or _turno_de_outro_beneficio(entrada, produto, saida),
                etapa=etapa, fatos=saida.fatos_depois)):
            guardas.append(_Guarda("midia_do_roteiro_faltando", faltando))     # leve: refaz uma vez
        if not destino and etapa == "closer" and _familia(produto) == "pedido_em_analise" and (
                errado := _honorario_de_outro_beneficio(entrada, {catalogo.normalizar_url(str(m.get("url") or ""))
                                                                  for m in mensagens if m.get("tipo") == "midia"},
                                                        permitidas)):
            # Trava de mídia: no refazer, o áudio errado da 1ª tentativa NÃO volta (teste real 13/12, rodada 8).
            guardas.append(_Guarda("honorario_de_outro_beneficio", errado))
        if _beneficiario_adulto_no_bpc_infantil(produto, saida.fatos_depois) and any(
                _e_midia_de_crianca(m) for m in mensagens):
            # 14/12 (Elson 71cf45a7): o Closer mandou o áudio de explicação feito para criança a um adulto; o filtro tirou
            # o áudio, o anúncio e a pergunta, a resposta ficou vazia e o lead ficou sem resposta (3 retomadas iguais).
            # Trava de mídia: refaz em texto, e no refazer a mídia de criança não volta.
            guardas.append(_Guarda("midia_de_crianca", ORIENTACAO_MIDIA_DE_CRIANCA))
        textos_ditos = [m["texto"] for m in mensagens if m["tipo"] == "texto"]
        if not destino and (sem_abertura := _apresentacao_faltando(
                entrada, textos_ditos,
                bool(do_lead.get("outro_produto")) or _turno_de_outro_beneficio(entrada, produto, saida),
                etapa=etapa, sistema=sistema)):
            guardas.append(_Guarda("apresentacao_faltando", sem_abertura))     # leve: refaz uma vez
        if _pede_renda_que_ja_tem(saida.fatos_depois, textos_ditos):
            guardas.append(_Guarda("renda_que_o_sistema_deduziu",
                                   "O sistema já fez a conta da renda (veja a linha do sistema): não pergunte esse valor. "
                                   "Confirme numa frase o valor que falta e siga o roteiro."))
        if crianca_adulto := _crianca_dito_a_adulto(produto, saida.fatos_depois, textos_ditos):
            guardas.append(_Guarda("crianca_dito_a_adulto", crianca_adulto))
        if dia_a_dia := _dia_a_dia_perguntado_demais(entrada, produto, textos_ditos):
            guardas.append(_Guarda("dia_a_dia_perguntado_demais", dia_a_dia))
        if renda_fora := _renda_de_quem_nao_e_do_grupo(produto, saida.fatos_depois, textos_ditos):
            guardas.append(_Guarda("renda_de_quem_nao_e_do_grupo", renda_fora))
        if renda_demais := _renda_perguntada_demais(entrada, produto, textos_ditos):
            guardas.append(_Guarda("renda_perguntada_demais", renda_demais))
        if _valor_sugerido_ao_lead(entrada, produto, textos_ditos, sistema + "\n" + "\n".join(linhas)):
            guardas.append(_Guarda("valor_sugerido_ao_lead", ORIENTACAO_VALOR_SUGERIDO))
        if not destino and (fora_de_ordem := _grupo_antes_da_hora(entrada, produto, saida.fatos_depois, textos_ditos)):
            guardas.append(_Guarda("grupo_antes_da_hora", fora_de_ordem))
            # Fernando (12/12, lead de 57 anos): a mesma correção mandava pôr o áudio do grupo familiar e tirar a
            # pergunta do grupo; saiu o áudio solto seguido de outra pergunta. Grupo fora de hora: o áudio dele também.
            guardas = [g for g in guardas if not (g.codigo == "midia_do_roteiro_faltando"
                                                  and "grupo familiar" in normalizar_texto(g.orientacao))]
        if _preco_lido_ao_contrario(entrada.novas, textos_ditos):
            guardas.append(_Guarda("preco_lido_ao_contrario", ORIENTACAO_PRECO_AO_CONTRARIO))
        if sem_honorarios := _closer_sem_honorarios(entrada, produto, etapa, destino, mensagens, permitidas):
            guardas.append(_Guarda("honorarios_antes_de_contratos", sem_honorarios))   # na insistência, fica no Closer
        # Anúncio de outro produto: a resposta é passagem para a equipe (acolhe e avisa), sem pergunta no fim.
        # 11/12 (Elson): mensagens cruzadas, a pergunta da IA acabou de sair; terminar sem outra pergunta é o certo.
        # 19/12: quem pediu um tempo recebe a despedida curta; cobrar a pergunta aqui desfazia a resposta certa da IA.
        if not do_lead.get("outro_produto") and not entrada.novas_antes_da_pergunta \
                and not saida.intencoes.get("pausa_temporaria") and _sem_pergunta_no_fim(
                mensagens, etapa, destino, str(resposta.get("ferramenta") or ""), saida.fatos_depois, entrada.novas):
            guardas.append(_Guarda("sem_pergunta_no_fim",
                                   "A resposta terminou sem pergunta e a conversa para aí. Termine com UMA pergunta curta "
                                   "que leve ao próximo passo do roteiro (ou retome a pergunta que ficou pendente), no "
                                   "último balão. Não mude o resto da resposta."))
        if emocao := _emocao_ignorada(entrada.novas, [m["texto"] for m in mensagens if m["tipo"] == "texto"]):
            guardas.append(_Guarda("emocao_ignorada",
                                   f"O lead mostrou emoção (\"{emocao}\") e a resposta passou direto para o roteiro. Comece com "
                                   "1 frase calorosa sobre isso, com as palavras dele (ex.: \"Que alegria! …\", \"Entendo o "
                                   "seu medo…\"), e depois siga com a mesma resposta."))
        ja_informados = _pergunta_de_dado_informado([m["texto"] for m in mensagens if m["tipo"] == "texto"],
                                                    saida.fatos_depois, entrada.novas)
        if _pergunta_de_quem_e_a_renda([m["texto"] for m in mensagens if m["tipo"] == "texto"], entrada, saida):
            ja_informados.append("que só ele(a) tem renda na casa")
        if _profissao_ja_respondida(entrada, [m["texto"] for m in mensagens if m["tipo"] == "texto"]):
            ja_informados.append("a profissão na época")
        if ja_informados:
            guardas.append(_Guarda("pergunta_de_dado_informado",
                                   "O lead já informou " + ", ".join(ja_informados) + " (veja DADOS JÁ INFORMADOS): não "
                                   "pergunte de novo. Reconheça em poucas palavras e faça a próxima pergunta do roteiro."))
        if _e_bpc(_familia(produto)) and _faixa_da_renda_bpc(produto, saida.fatos_depois) in (None, "qualifica") \
                and not _LEAD_PERGUNTOU_DO_LIMITE.search(normalizar_texto(" ".join(entrada.novas))) and any(
                _FALA_DE_LIMITE.search(normalizar_texto(m["texto"])) for m in mensagens if m["tipo"] == "texto"):
            # 07/12 (lead real): R$ 1.200 para 3 pessoas e a IA disse "a conta fica um pouco acima do limite". A conta é
            # do sistema e nunca vai ao lead; sem ela (ou na faixa que qualifica) ninguém fala de limite.
            guardas.append(_Guarda("renda_falada_ao_lead",
                                   "Não fale de limite, faixa ou conta da renda com o lead (a conta é interna do sistema "
                                   "e nunca é mostrada). Tire essa parte e siga com a próxima pergunta do roteiro."))
        if _e_bpc(_familia(produto)) and any(_FRASE_PROIBIDA_BPC.search(normalizar_texto(m["texto"] or ""))
                                             for m in mensagens if m["tipo"] == "texto"):
            # 07/12 (lead real, o dono reclamou): "O alcoolismo sozinho não garante o benefício", duas vezes. O prompt
            # proíbe; agora o motor barra e, se a IA insistir, a frase sai.
            guardas.append(_Guarda("frase_proibida_bpc",
                                   "Não diga que a condição \"não garante\", \"sozinha não basta\", \"por si só não\", "
                                   "\"não é deficiência\" nem que a pessoa \"não se enquadra\": quem decide é o INSS. "
                                   "Acolha e siga com a próxima pergunta do roteiro."))
        if quebradas := sorted({p.group(0) for m in mensagens if m["tipo"] == "texto"
                                for p in _PALAVRA_SEM_ACENTO.finditer(m["texto"] or "")
                                # 10/12: as palavras que o código conserta antes do envio (sem_robo) não pedem reescrita
                                if p.group(0).lower() not in _CONSERTADAS_NO_ENVIO}):
            guardas.append(_Guarda("palavra_sem_letra",
                                   "Sua resposta tem palavra com letra faltando (" + ", ".join(quebradas[:5]) + "). "
                                   "Reescreva a mesma resposta com as palavras completas e acentuadas (você, benefício, "
                                   "família, também...)."))
        if _faixa_da_renda_bpc(produto, saida.fatos_depois) == "qualifica" and any(
                _PERGUNTA_DE_GASTOS.search(normalizar_texto(q)) for m in mensagens if m["tipo"] == "texto"
                for q in _PERGUNTA.findall(m["texto"] or "")):
            guardas.append(_Guarda("gastos_com_renda_que_qualifica",
                                   "Pela conta do sistema, a renda já está na faixa que qualifica: não pergunte gastos. "
                                   "Tire essa pergunta e siga para o próximo passo do roteiro (o advogado)."))
        if destino == "closer" and (faltam := _falta_antes_do_closer_bpc(produto, saida.fatos_depois, entrada)):
            # 08/12 (lead real, Wesley): o caso foi para o Closer sem a renda nem o benefício do INSS perguntados.
            guardas.append(_Guarda("falta_antes_do_closer_bpc",
                                   "Ainda falta perguntar antes de passar para o Closer: " + " e ".join(faltam) + ". "
                                   "Deixe transferir_para vazio nesta resposta, não use a frase de passagem e faça UMA "
                                   "pergunta sobre o primeiro item."))
        longe_dos_pais = _e_bpc(_familia(produto)) and _crianca_longe_dos_pais(saida.fatos_depois)
        if longe_dos_pais and destino in ("closer", "contratos"):
            guardas.append(_Guarda("crianca_longe_dos_pais",
                                   "A criança não mora com a mãe nem com o pai: não passe para o Closer nem para o "
                                   "contrato. Diga com carinho que a equipe vai olhar o caso dela e já retorna, e marque "
                                   "notificacao analise_humana (sem transferir)."))
        if (_faixa_da_renda_bpc(produto, saida.fatos_depois) == "qualifica" and _familia(produto) != "reativacao_bpc"
                and not longe_dos_pais
                and (resposta.get("notificacao") == "analise_humana" or destino == "desqualificado")
                and str(saida.fatos_depois.get("tem_advogado_no_caso") or "") != "sim"
                and _beneficio_nao_impede(saida.fatos_depois)):
            guardas.append(_Guarda("renda_bpc_qualifica",
                                   "Pela conta do sistema, a renda por pessoa da casa está na faixa que qualifica. Não mande "
                                   "para a equipe nem desqualifique por renda ou gastos: siga o roteiro (advogado e, sem "
                                   "advogado, passe para o Closer). Deixe notificacao vazia."))
        textos_ditos = [m["texto"] for m in mensagens if m["tipo"] == "texto"]
        if renda_fora := _renda_nao_desqualifica(entrada, produto, saida, destino, textos_ditos):
            guardas.append(_Guarda("renda_nao_desqualifica", renda_fora))      # leve: na insistência não desqualifica
        if trocado := _motivo_trocado(produto, saida, tentativas, destino, textos_ditos):
            guardas.append(_Guarda("motivo_trocado", trocado))                  # só na 2ª: não desqualifica
        if _pede_documento_ja_enviado(entrada, textos_ditos):
            guardas.append(_Guarda("documento_ja_enviado", ORIENTACAO_DOCUMENTO_JA_ENVIADO))
        if _pede_prova_rural_sem_rural(entrada, textos_ditos):
            guardas.append(_Guarda("prova_rural_sem_rural", ORIENTACAO_PROVA_RURAL))
        if _familia(produto) == "auxilio_acidente" and _so_depois_que_acabar(textos_ditos):
            guardas.append(_Guarda("so_depois_que_acabar", ORIENTACAO_SO_DEPOIS_QUE_ACABAR))   # leve: refaz uma vez
        if _familia(produto) == "auxilio_acidente" and any(_PERGUNTA_DE_PENSAO.search(normalizar_texto(q))
                                                           for t in textos_ditos for q in _PERGUNTA.findall(t or "")):
            # 10/12 (lead real, lead B): "pensão por morte do meu marido" e a IA perguntou 2 vezes se era do INSS ou
            # alimentícia (pergunta do BPC). No auxílio-acidente a pensão não muda nada (dono, 10/12).
            guardas.append(_Guarda("pensao_no_auxilio", ORIENTACAO_PENSAO_NO_AUXILIO))
        if (_familia(produto) == "auxilio_acidente" and etapa in ("sdr", "periododegraca", "closer", "desqualificado")
                and _promete_seguir_sem_documento(produto, saida, textos_ditos)):
            guardas.append(_Guarda("seguir_sem_documento", ORIENTACAO_SEGUIR_SEM_DOCUMENTO))     # leve: a frase sai
        if etapa == "desqualificado" and destino in ("", "desqualificado") \
                and _desfaz_desqualificacao(entrada, produto, saida, textos_ditos):
            guardas.append(_Guarda("desfaz_desqualificacao", ORIENTACAO_DESFAZ_DESQUALIFICACAO))  # leve: a frase sai
        if etapa == "periododegraca" and destino not in ("closer", "desqualificado") \
                and _periodo_coberto_parado(entrada, produto, saida, textos_ditos):
            guardas.append(_Guarda("periodo_coberto_parado", ORIENTACAO_PERIODO_COBERTO_PARADO))
        if _so_eco_do_lead(entrada, textos_ditos):
            guardas.append(_Guarda("eco_sozinho", ORIENTACAO_ECO_SOZINHO))
        elif textos_ditos and all(_balao_so_eco(entrada, t) for t in textos_ditos):
            guardas.append(_Guarda("eco_sem_pergunta", ORIENTACAO_ECO_SEM_PERGUNTA))     # leve: refaz uma vez
        if _so_confirmacao_sem_objeto(textos_ditos):
            guardas.append(_Guarda("confirmacao_sem_objeto", ORIENTACAO_CONFIRMACAO_SEM_OBJETO))
        if destino == "closer" and _assinou_com_outro_advogado(entrada) \
                and str(saida.fatos_depois.get("tem_advogado_no_caso") or "") != "nao":
            # 10/12 (lead real, lead C): "assinei com o advogado, mas ele sumiu" e a IA foi ao Closer. Regra geral do dono
            # (todos os escritórios e produtos): contrato com outro advogado para este caso desqualifica.
            guardas.append(_Guarda("advogado_com_contrato", ORIENTACAO_ADVOGADO_COM_CONTRATO))
        if saida.fatos_depois.get(MARCA_OUTRO_ESCRITORIO):
            # 14/12 (Paloma a3538cb3, 6b9848ab): pedido com outro escritório/advogado ainda sem a confirmação do lead.
            if destino in ("closer", "contratos"):
                guardas.append(_Guarda("outro_escritorio_sem_confirmar", LINHA_OUTRO_ESCRITORIO))
            if any(_NOVA_ENTRADA_POR_CIMA.search(normalizar_texto(t)) for t in textos_ditos):
                guardas.append(_Guarda("nova_entrada_por_cima", LINHA_OUTRO_ESCRITORIO))     # leve: a frase sai
        if (destino in ("closer", "contratos") and saida.fatos_depois.get(MARCA_SERVIDOR_SEM_REGIME)
                and _familia(produto) in FAMILIAS_COM_VINCULO):
            guardas.append(_Guarda("servidor_sem_regime", ORIENTACAO_SERVIDOR_SEM_REGIME))
        if (etapa in ("sdr", "periododegraca") and saida.fatos_depois.get(MARCA_SEM_CARTEIRA_ANTES)
                and _familia(produto) == "auxilio_acidente" and any(
                    "?" in t and _PERGUNTA_DE_SAIDA_OU_SEGURO.search(normalizar_texto(t)) for t in textos_ditos)):
            # 14/12 (Coelho 320cd4a0, 30817254): "nunca tive carteira" e a pergunta do seguro-desemprego.
            guardas.append(_Guarda("seguro_sem_carteira", LINHA_SEM_CARTEIRA_ANTES))     # leve: a pergunta sai
        if etapa == "periododegraca" and destino == "closer" and _saida_depois_do_acidente(saida.fatos_depois):
            # 09/12 (lead real D): acidente em 1996, "última carteira antes do acidente" em 2008 e a IA disse "você
            # estava protegido pelo INSS" e foi ao Closer. Saída depois do acidente não conta para o período de graça.
            guardas.append(_Guarda("saida_depois_do_acidente", ORIENTACAO_SAIDA_DEPOIS_DO_ACIDENTE.format(
                saida=_ano(saida.fatos_depois.get("demissao_ano")), acidente=_ano(saida.fatos_depois.get("acidente_ano")))))
        if destino in ("periododegraca", "desqualificado") and _familia(produto) == "auxilio_acidente" \
                and _segurado_especial(entrada, saida):
            # 10/12 (dono): pescador artesanal é segurado especial, igual ao rural. Auditoria do dia: um pescador foi
            # desqualificado "por não ter carteira" e um rural e uma pescadora foram para o período de graça.
            guardas.append(_Guarda("segurado_especial", ORIENTACAO_SEGURADO_ESPECIAL))
        if destino == "periododegraca" and str(saida.fatos_depois.get("vinculo_na_data") or "") == "clt" \
                and not _sem_vinculo_na_data_pelo_lead(entrada, saida):
            # 09/12 (lead real, Auxílio): carteira assinada na data do acidente já confirmada e a IA foi ao período de
            # graça (umas seis perguntas a mais: saída do emprego, seguro-desemprego, data de novo).
            guardas.append(_Guarda("periodo_de_graca_com_clt", ORIENTACAO_PERIODO_COM_CLT))
        if (destino == "closer" and etapa == "sdr" and "periododegraca" in destinos
                and _familia(produto) == "auxilio_acidente" and not _segurado_especial(entrada, saida)
                and _sem_vinculo_na_data_pelo_lead(entrada, saida)):
            # 16/12 (Gasparotto 94349c47): "tinha um mês que eu tinha saído da empresa" e o lead foi ao Closer sem o
            # Período de Graça (a trava da 3ª pergunta mandou seguir). Alves 76fcd673: "não era registrado" e fechou
            # contrato. Sem registro ou desempregado na data do acidente: antes do Closer, o Período de Graça.
            guardas.append(_Guarda("closer_sem_periodo_de_graca", ORIENTACAO_CLOSER_SEM_PERIODO))
        if destino == "closer" and etapa in ("sdr", "periododegraca") \
                and (motivo := _motivo_na_passagem(entrada, produto, saida)):
            guardas.append(_Guarda("closer_com_motivo_de_desqualificar", motivo))
        if igual := _ja_mandou_igual(entrada, textos_ditos):
            guardas.append(_Guarda("ja_mandou_igual", ORIENTACAO_JA_MANDOU_IGUAL.format(
                pergunta=igual[0][:160], resposta=igual[1][:120])))
        if destino not in ("desqualificado",) and (sem_aceite := _formaliza_sem_aceite(entrada, etapa, textos_ditos)):
            guardas.append(_Guarda("formalizacao_sem_aceite", ORIENTACAO_FORMALIZA_SEM_ACEITE.format(fala=sem_aceite[:160])))
        if destino != "desqualificado" and (veredito := _equipe_disse_que_nao_segue(entrada)) \
                and (destino in ("closer", "contratos") or etapa in ("closer", "contratos")
                     or any(_FALA_DE_DADO_DO_CONTRATO.search(normalizar_texto(t)) for t in textos_ditos)):
            guardas.append(_Guarda("equipe_disse_que_nao_segue", ORIENTACAO_EQUIPE_DISSE_QUE_NAO_SEGUE.format(
                fala=veredito[:160])))
        if destino == "closer" and _familia(produto) == "auxilio_acidente" and _causa_nao_confirmada(entrada):
            guardas.append(_Guarda("causa_nao_confirmada", ORIENTACAO_CAUSA_PERGUNTADA if _ja_perguntou_a_causa(entrada)
                                   else ORIENTACAO_CAUSA_NAO_CONFIRMADA))
        if _familia(produto) == "auxilio_acidente" and _afirma_clt_negada(entrada, textos_ditos):
            guardas.append(_Guarda("clt_negada", ORIENTACAO_CLT_NEGADA))
        if _familia(produto) == "auxilio_acidente" and _servidor_e_pergunta_carteira(entrada, textos_ditos):
            guardas.append(_Guarda("carteira_do_servidor", ORIENTACAO_CARTEIRA_DO_SERVIDOR))
        if destino == "closer" and _familia(produto) == "auxilio_acidente" and _doenca_sem_acidente(entrada):
            guardas.append(_Guarda("doenca_sem_acidente", ORIENTACAO_DOENCA_SEM_ACIDENTE))
        elif (etapa == "sdr" and destino in (None, "", "sdr") and _familia(produto) == "auxilio_acidente"
              and _doenca_sem_acidente(entrada) and _segue_triagem_do_acidente(textos_ditos)):
            # 17/12 (Elson 435c1409): "hipertensão e problema cardíaco, pode ser que me possa aposentar" e a IA seguiu
            # cobrando a data do acidente e a carteira na época do acidente, 4 dias seguidos.
            guardas.append(_Guarda("doenca_sem_acidente_no_sdr", ORIENTACAO_DOENCA_SEM_ACIDENTE_NO_SDR))
        if (destino == "closer" and etapa in ("sdr", "periododegraca") and _familia(produto) == "auxilio_acidente"
                and _falta_o_ano_do_acidente(entrada, saida)):
            guardas.append(_Guarda("closer_sem_ano_do_acidente", ORIENTACAO_PERGUNTE_O_ANO))
        elif (destino == "closer" and etapa == "periododegraca" and _familia(produto) == "auxilio_acidente"
                and (falta_pg := _falta_no_periodo_de_graca(entrada, saida))):
            guardas.append(_Guarda("closer_sem_data_do_periodo", ORIENTACAO_DATA_DO_PERIODO.format(pergunta=falta_pg)))
        if (destino == "closer" and etapa in ("sdr", "periododegraca") and _familia(produto) == "auxilio_acidente"
                and saida.fatos_depois.get("documento_medico") in (None, "")
                and catalogo_sem_documento_desqualifica(produto, saida) and not _acha_que_tem_documento(entrada)):
            # 17/12 (Meire a210a1bb, acidente de 2003): foi até a formalização sem a pergunta do documento médico, que
            # decide o caso antigo (e todo caso do Coelho, f8184664).
            guardas.append(_Guarda("closer_sem_perguntar_documento", ORIENTACAO_PERGUNTE_DOCUMENTO))
        if (destino == "closer" and etapa in ("sdr", "periododegraca") and _familia(produto) == "auxilio_acidente"
                and not {g.codigo for g in guardas} & _JA_SEGURAM_O_CLOSER
                and (falta_aa := _falta_antes_do_closer_aa(entrada, saida, etapa, regras))):
            guardas.append(_Guarda("falta_antes_do_closer_aa", _orientacao_falta_aa(falta_aa)))
            faltou_no_aa = falta_aa[0]
        if (destino == "closer" and _e_bpc(_familia(produto)) and saida.fatos_depois.get("renda_total_reais") in (None, "")
                and _RENDA_SEM_MES.search(normalizar_texto(str(saida.fatos_depois.get("renda_casa") or "")))):
            guardas.append(_Guarda("renda_sem_valor_do_mes", ORIENTACAO_RENDA_DO_MES))
        if _diz_que_recebeu_documento(entrada, textos_ditos):
            guardas.append(_Guarda("disse_que_recebeu_documento", ORIENTACAO_NAO_RECEBEU_DOCUMENTO))
        if falta := _diz_que_ja_tem_dado(saida, textos_ditos):
            guardas.append(_Guarda("diz_que_ja_tem_dado", ORIENTACAO_DIZ_QUE_JA_TEM.format(dado=falta)))
        if presumido := _presume_o_que_o_lead_nao_disse(entrada, textos_ditos):
            guardas.append(_Guarda("presumiu_o_que_o_lead_nao_disse", ORIENTACAO_PRESUMIU.format(frase=presumido[:160])))
        if _advogado_negado(saida, destino, etapa, textos_ditos, entrada):
            guardas.append(_Guarda("advogado_negado", ORIENTACAO_ADVOGADO_NEGADO))
        if _ja_recebe_aa_negado(saida, destino, etapa, textos_ditos):
            guardas.append(_Guarda("ja_recebe_aa_negado", ORIENTACAO_JA_RECEBE_AA_NEGADO))
        if destino and destino != "desqualificado" and _nao_entendeu(entrada):
            guardas.append(_Guarda("nao_entendeu", ORIENTACAO_NAO_ENTENDEU))
        if etapa == "periododegraca" and destino == "desqualificado" and _familia(produto) == "auxilio_acidente" \
                and ferramentas["calculadora"] and (sem_conta := _periodo_sem_conta(entrada, produto, saida, regras)):
            guardas.append(_Guarda("periodo_desqualifica_sem_conta", sem_conta))
        if etapa != "periododegraca" and (sem_motivo := _desqualificacao_sem_motivo(entrada, produto, saida, destino)):
            # No Período de Graça quem decide é a conta das datas (linhas do sistema), não um fato de desqualificar.
            guardas.append(_Guarda("desqualificacao_sem_motivo", sem_motivo))
        if destino == "desqualificado" and any(
                "?" in t and (_CONFIRMACAO_FEITA.search(normalizar_texto(t)) or _CONFIRMACAO_NO_MEIO.search(t)) for t in
                (m["texto"] for m in mensagens if m["tipo"] == "texto")):
            guardas.append(_Guarda("desqualificou_sem_esperar",
                                   "Você pediu para o lead confirmar e desqualificou na mesma resposta. Mande só a "
                                   "pergunta de confirmação e deixe transferir_para vazio: decida depois da resposta dele."))
        textos_da_resposta = [m["texto"] for m in mensagens if m["tipo"] == "texto"]
        if ((terceira := _pergunta_pela_terceira_vez(entrada, textos_da_resposta))
                and not _fatos_respondem(entrada, saida.fatos_novos, terceira)):
            # Com dado novo do lead sobre o assunto (corrigiu a cidade, mandou o CPF) perguntar de novo é o certo.
            guardas.append(_Guarda("pergunta_pela_terceira_vez", ORIENTACAO_LEAD_NAO_SABE if _lead_nao_sabe(entrada) else (
                f"Você já fez esta pergunta duas vezes e o lead não respondeu direto: \"{terceira[:120]}\". "
                "Não pergunte de novo: aceite o que ele já disse (\"não sei\" também vale), responda ao "
                "que ele escreveu agora e siga para o próximo passo do roteiro.")))
        elif ((seguida := _pergunta_igual_seguida(entrada, textos_da_resposta))
                and not _fatos_respondem(entrada, saida.fatos_novos, seguida)
                # 17/12 (Meire 1ae8603d): "Advogada sumiu" e a IA perguntou "assinou contrato ou procuração com essa
                # advogada?"; a trava tirou a pergunta (parecida com a do advogado) e saiu "Tem mais alguma coisa?".
                and saida.contexto.get("desqualificacao_no_closer") != "confirmar"
                and not re.search(r"\b(?:contrato|procuracao)\b", normalizar_texto(seguida))):
            fala_sim = _reconheceu_entendimento(entrada)
            guardas.append(_Guarda("pergunta_igual_seguida", ORIENTACAO_LEAD_NAO_SABE if _lead_nao_sabe(entrada)
                                   else ORIENTACAO_JA_RESPONDEU.format(fala=fala_sim) if fala_sim
                                   else ORIENTACAO_PERGUNTA_IGUAL_SEGUIDA))     # leve: nunca pausa
        elif ((respondida := _pergunta_ja_respondida_na_resposta(entrada, textos_da_resposta))
                and not _fatos_respondem(entrada, saida.fatos_novos, respondida)):
            # Placar de 09/12: "tem alguém com 65 anos ou mais na família?" -> "Não"; laudo; e a mesma pergunta de novo.
            guardas.append(_Guarda("pergunta_respondida_de_novo",
                                   f"Você já fez esta pergunta e o lead respondeu: \"{respondida[:120]}\". Não pergunte de "
                                   "novo: use a resposta dele e faça a próxima pergunta do roteiro."))
        if (etapa == "closer" and _e_bpc(_familia(produto))
                and _segue_vendendo_bpc(entrada, textos_da_resposta, str(resposta.get("notificacao") or ""))):
            guardas.append(_Guarda("segue_vendendo_bpc", ORIENTACAO_NAO_QUER_BPC))          # leve: refaz uma vez
        textos_ia = [m["texto"] for m in mensagens if m["tipo"] == "texto"]
        if _e_bpc(_familia(produto)) and etapa == "sdr" and _supoe_negado(entrada, saida, textos_ia):
            guardas.append(_Guarda("supos_pedido_negado", ORIENTACAO_SUPOS_NEGADO))
        if etapa == "desqualificado" and _VOLTA_ATRAS.search(normalizar_texto(" ".join(textos_ia))):
            guardas.append(_Guarda("desqualificado_volta_atras", ORIENTACAO_NAO_VOLTA_ATRAS))
        if etapa == "desqualificado" and (inventado := _motivo_inventado(
                [m["texto"] for m in mensagens if m["tipo"] == "texto"], saida.fatos_depois,
                [str(m.get("texto") or "") for m in entrada.historico if m.get("autor") == "lead"] + list(entrada.novas),
                _familia(produto))):
            guardas.append(_Guarda("motivo_inventado_no_encerramento",
                                   f"Você disse que {inventado}, mas isso não é motivo que o lead contou nem motivo deste "
                                   "benefício. Não use esse motivo: refaça usando só o motivo que está nos fatos e na "
                                   "conversa; sem motivo claro, diga só que, pelo que ele contou, o caso não se encaixa "
                                   "neste benefício agora, e siga o encerramento."))
        if repetidos := _baloes_ja_enviados(entrada, [m["texto"] for m in mensagens if m["tipo"] == "texto"], papeis):
            guardas.append(_Guarda("balao_ja_enviado",
                                   "Você já mandou estas mensagens antes nesta conversa: " + " | ".join(
                                       r[:80] for r in repetidos[:3]) + ". Não mande de novo: responda ao que o lead "
                                   "escreveu agora e siga o próximo passo do roteiro."))
        if resposta.get("ferramenta") == "zapsign" and "zapsign" in acoes and not confirmou:
            guardas.append(_Guarda("contrato_sem_confirmacao", ORIENTACAO_SEM_CONFIRMACAO))
        if resposta.get("ferramenta") == "zapsign" and "zapsign" in acoes and _resumo_com_pendente(entrada):
            guardas.append(_Guarda("resumo_com_pendente", ORIENTACAO_RESUMO_COM_PENDENTE))
        if (ferramentas["calculadora"] and etapa == "periododegraca" and resposta.get("notificacao") == "analise_humana"
                and (cob := contexto.cobertura_na_data_do_acidente(saida.fatos_depois, regras)) and cob[0] == "dentro"):
            # Lead coberto pelas datas e a IA mandou para a equipe ("não lembro do seguro"): o seguro só importa fora do
            # prazo curto, então segue o roteiro de quem está coberto.
            guardas.append(_Guarda("periodo_coberto_analise",
                                   "Pelos FATOS DO SISTEMA a pessoa estava coberta na data do acidente: não peça análise "
                                   "da equipe por causa de seguro-desemprego ou de data (o seguro não muda nada aqui). "
                                   "Deixe notificacao vazia e siga o roteiro de quem está coberto (passe para o Closer)."))
        if esquecida := _desqualificacao_esquecida(entrada, produto, saida, etapa, destino, destinos):
            guardas.append(_Guarda("desqualificacao_esquecida", esquecida))
        vai_ao_closer = destino == "closer" or _anuncia_o_closer([m["texto"] for m in mensagens if m["tipo"] == "texto"], papeis)
        _lembrar_pedido_negado(entrada, saida)
        if (vai_ao_closer or _fim_do_sdr_bpc(etapa, destino, saida.fatos_depois)) \
                and (para_equipe := _bpc_para_equipe(produto, saida.fatos_depois)):
            guardas.append(_Guarda("bpc_para_equipe", _orientacao_bpc_para_equipe(produto, para_equipe)))
        elif vai_ao_closer and _falta_pedido_bpc(produto, saida.fatos_depois, entrada):
            guardas.append(_Guarda("bpc_sem_situacao_do_pedido", ORIENTACAO_FALTA_PEDIDO_BPC))
        if destino == "desqualificado" and _fechamento_futuro_bpc(produto, saida.fatos_depois):
            guardas.append(_Guarda("fechamento_futuro_desqualificado",
                                   _orientacao_fechamento_futuro(_meses_para_65(entrada, saida, agora))))
        if destino in ("desqualificado", "periododegraca") and _gestante_sem_motivo(produto, saida.fatos_depois):
            # Decisão do dono: gestante nunca vai ao Período de Graça nem é desqualificada de imediato (C0450 r9).
            guardas.append(_Guarda("gestante_desqualificada", ORIENTACAO_GESTANTE))
        if (destino == "desqualificado" or etapa == "desqualificado") and any(
                _PROMETE_ANALISE.search(normalizar_texto(m["texto"])) for m in mensagens if m["tipo"] == "texto"):
            guardas.append(_Guarda("promessa_de_analise", ORIENTACAO_PROMESSA_DE_ANALISE))     # leve: refaz uma vez
        if (saida.fatos_depois.get(MARCA_ACIDENTE_CRIANCA) and destino in ("closer", "contratos", "assinatura")
                and _familia(produto) == "auxilio_acidente"):
            guardas.append(_Guarda("crianca_no_auxilio", ORIENTACAO_CRIANCA))
        if (not destino and etapa != "desqualificado" and "desqualificado" not in destinos
                and any(_ANUNCIA_QUE_NAO_SEGUE.search(normalizar_texto(m["texto"])) for m in mensagens if m["tipo"] == "texto")):
            # 1ª resposta (a passagem ainda não é permitida): anunciar que não dá para seguir deixaria o lead sem rumo.
            guardas.append(_Guarda("anunciou_sem_passar",
                                   "Ainda não é hora de encerrar: não diga que não dá para seguir nem que ele não tem "
                                   "direito. Acolha o que ele contou e confirme esse ponto com uma pergunta curta de sim "
                                   "ou não (ex.: se ele disse que é aposentado, confirme se recebe aposentadoria hoje)."))
        elif (not destino and etapa != "desqualificado" and "desqualificado" in destinos
                and any(_ANUNCIA_QUE_NAO_SEGUE.search(normalizar_texto(m["texto"])) for m in mensagens if m["tipo"] == "texto")):
            # Teste com a IA real (28/11): explicou que não dá para seguir e ficou no SDR; na resposta seguinte passou e
            # explicou tudo de novo.
            guardas.append(_Guarda("anunciou_sem_passar",
                                   "Você disse ao lead que não dá para seguir com o pedido, mas não passou para o "
                                   "encerramento. Se o motivo está claro (o lead disse com as palavras dele), marque "
                                   "transferir_para = \"desqualificado\" nesta resposta, com a explicação do motivo. Se "
                                   "ainda precisa confirmar, não diga que não dá para seguir: só confirme, com uma "
                                   "pergunta curta de sim ou não."))
        if destino == "desqualificado" and not _explicou_o_motivo(
                [m["texto"] for m in mensagens if m["tipo"] == "texto"], papeis):
            # Pedido do dono (28/11): ao desqualificar, a IA explica o porquê. Teste com a IA real: só a frase de
            # entrada saía ("não vamos conseguir seguir..."), sem motivo.
            guardas.append(_Guarda("desqualificou_sem_explicar",
                                   "Ao desqualificar, explique o motivo em 1 ou 2 frases simples e acolhedoras, com as "
                                   "palavras do caso (o que o benefício exige e o que faltou no caso dele). Não repita a "
                                   "mensagem de entrada do encerramento (o sistema manda) e não faça pergunta."))
        textos_turno = [m["texto"] for m in mensagens if m["tipo"] == "texto"]
        if desconfia and _faltam_dados_do_escritorio(textos_turno, entrada.conhecimento):
            guardas.append(_Guarda("objecao_sem_dados_do_escritorio",
                                   "O lead desconfia (golpe, se o escritório é real). Mande, num balão, os DADOS DO "
                                   "ESCRITÓRIO (nome, endereço, OAB, CNPJ, site ou Instagram: o que houver), copiados "
                                   "exatamente, depois de acolher em 1 frase; e siga a etapa."))
        # 13/12 (Coelho, lead faf3ce3d): "Segue o link para avaliação ⬇️" com o link do Google no balão seguinte é o
        # link enviado (como texto). A trava mandava "mande a mídia" e a IA refazia mandando a página como vídeo.
        if (not any(m["tipo"] == "midia" for m in mensagens) and resposta.get("ferramenta") != "zapsign"
                and not any(re.search(r"https?://\S", t) for t in textos_turno)
                and any(_disse_que_enviou(t) and (n := normalizar_texto(t))
                        # "o áudio que te mandei" com áudio já no histórico é lembrança, não promessa
                        and not (ja_enviadas and re.search(r"\b(?:audio|video)\b", n)) for t in textos_turno)):
            # Tickets (≈18): "falou que mandou o áudio e ficou perguntando se ele entendeu", "informou que enviou o
            # contrato sem criá-lo", "enviei para o seu e-mail".
            guardas.append(_Guarda("disse_que_enviou",
                                   "Você disse que enviou (ou está enviando) um áudio, vídeo, link, contrato ou e-mail, mas "
                                   "nada foi enviado nesta resposta. Ou mande a mídia do roteiro agora (o link exato), ou "
                                   "tire essa frase. Nunca diga que mandou algo por e-mail."))
        # 19/12: quem pediu outro dia tem o follow-up marcado para ele (pipeline._agendar_followup); prometer o dia vale.
        if not retomada and not saida.contexto.get("combinou_outro_dia") and any(_MARCOU_HORA.search(normalizar_texto(t)) for t in textos_turno):
            guardas.append(_Guarda("hora_de_retomada", ORIENTACAO_HORA_DE_RETOMADA))
        if _prometeu_chamar_outro(textos_turno):
            guardas.append(_Guarda("prometeu_chamar_outro", ORIENTACAO_CHAMAR_OUTRO))     # leve: nunca pausa
        if _registrou_sem_passar(textos_turno, destino, str(resposta.get("ferramenta") or ""),
                                 str(resposta.get("notificacao") or ""), saida.sinais):
            guardas.append(_Guarda("registrou_sem_passar", ORIENTACAO_REGISTROU_SEM_PASSAR))     # leve: nunca pausa
        if _falou_do_canal(textos_turno, entrada.novas, " | ".join(
                [str(prompt or ""), str(conhecimento_texto or ""), str(regras_escritorio or "")]
                + [linha for linha in linhas if "(sistema)" in linha]), saida.sinais):
            guardas.append(_Guarda("falou_do_canal", ORIENTACAO_FALOU_DO_CANAL))     # leve: nunca pausa
        if _apresentou_de_novo(entrada, textos_turno, bool(boas_vindas)):
            guardas.append(_Guarda("apresentou_de_novo", ORIENTACAO_APRESENTOU_DE_NOVO))     # leve: nunca pausa
        if (juntas := _perguntas_juntas(textos_turno, sistema, "zapsign" in acoes)) > 1:
            guardas.append(_Guarda("duas_perguntas",
                                   f"Sua resposta tem {juntas} perguntas. Faça UMA pergunta só, no fim (a mais importante "
                                   "para o roteiro); o resto vira frase afirmativa ou sai. Não confirme com \"..., certo?\" "
                                   "o que o lead disse com clareza."))
        if entrada.modelo_verificador and not erros and not any(g.dura for g in guardas):
            verificacao = await _verificar_repeticao(modelo, entrada, saida, [m["texto"] for m in mensagens
                                                                              if m["tipo"] == "texto"])
            if verificacao is not None and verificacao.duvida_ignorada and _tentativa == 0:
                guardas.append(_Guarda("duvida_ignorada", ORIENTACAO_DUVIDA_IGNORADA.format(
                    duvida=verificacao.duvida_ignorada[:200])))
            if verificacao is not None and not verificacao.repete:
                verificacao = None
            if verificacao is not None and _resumo_novo(entrada, mensagens):
                verificacao = None     # o resumo "Deixa eu confirmar... É isso?" é a confirmação do roteiro, não repetição
            if verificacao is not None and _prova_e_o_anuncio(entrada, verificacao.pergunta, verificacao.prova):
                verificacao = None     # o anúncio "BPC/LOAS negado" não responde se já pediram (Karina, 16/12)
            motivo_do_lead = (catalogo.motivo_de_desqualificar(getattr(produto, "config", {}) or {}, saida.fatos_depois)
                              if verificacao is not None and destino == "desqualificado" else None)
            if motivo_do_lead and _tentativa == 0 and any(
                    f.get("chave") == motivo_do_lead[0] and f.get("fonte", "extrator") != "sistema"
                    for f in saida.fatos_novos):
                # 11/12 (varredura da noite, lead 0fecfe79): "Eu já era aposentada, já" (fato gravado), a IA desqualificou
                # e pediu confirmação; uma trava mandou só confirmar, o verificador mandou não confirmar, e a IA tirou as
                # duas coisas e seguiu a triagem. O lead já disse o motivo: desqualifica, sem pedir confirmação.
                guardas = [g for g in guardas if g.codigo not in ("desqualificou_sem_esperar", "desqualificacao_sem_motivo")]
                guardas.append(_Guarda("confirmacao_desnecessaria", ORIENTACAO_DESQUALIFIQUE_SEM_CONFIRMAR.format(
                    prova=verificacao.prova[:200])))
            elif verificacao is not None and _tentativa == 0:
                repeticao_barrada = True
                orientacao = ORIENTACAO_JA_RESPONDIDA.format(prova=verificacao.prova[:200],
                                                             pergunta=verificacao.pergunta[:200])
                if proxima := (_proximo_passo_do_roteiro(entrada, saida, produto, etapa)
                               or _proxima_pergunta_do_sdr(produto, etapa, saida.fatos_depois, entrada.historico)):
                    # 14/12 (Coelho 7e3b782e): sem saber qual era a próxima, a IA juntou "me diz seu nome" com "na época
                    # do acidente" e perguntou "qual era o seu nome na época do acidente?".
                    orientacao += f" A próxima pergunta é: \"{proxima}\""
                guardas.append(_Guarda("ja_respondida_na_conversa", orientacao))
            elif verificacao is not None:
                antes = mensagens
                mensagens = _sem_a_pergunta(mensagens, verificacao.pergunta)
                # 14/12 (Fernando, 6ef72c88): a repetição só apareceu na 2ª tentativa; a pergunta saiu, sobrou
                # "Entendi." e a conversa parou (sem a pergunta de reserva, que só ia quando a 1ª tinha sido barrada).
                repeticao_barrada = repeticao_barrada or mensagens != antes
            if (_tentativa == 1 and repeticao_barrada and not destino and etapa not in ETAPAS_SEM_PERGUNTA_NO_FIM
                    and not _resposta_pede_algo(mensagens)):
                # A IA tirou a pergunta repetida e não pôs outra: sem pergunta a conversa para. Vai o próximo dado
                # do contrato, a próxima pergunta do roteiro que a IA ainda não fez ou a de reserva.
                if reserva := _pergunta_de_reserva(entrada, saida, "zapsign" in acoes, True, produto, etapa, mensagens):
                    mensagens = mensagens + [{"tipo": "texto", "texto": reserva}]
        novas_marcas += [g.marca for g in guardas if g.marca and g.marca not in novas_marcas]
        saida.reprovacoes.append([{"codigo": "catalogo", "orientacao": e} for e in erros]
                                 + [{"codigo": g.codigo, "orientacao": g.orientacao} for g in guardas])
        tentativas.append(_Tentativa(resposta, mensagens, destino, erros, guardas, dict(saida.contexto["etapa"]), pela_frase))
        if not erros and not guardas:
            break
        motivos = erros + [g.orientacao for g in guardas]
        _guardar_tentativa(saida, "\n".join(textos), motivos)
        correcao = motivos
    _gravar_marca(saida, MARCA_PERGUNTOU, marcas, novas_marcas)
    if faltou_no_aa:
        seguradas = dict(entrada.fatos.get(MARCA_SEGUROU_O_CLOSER) or {})
        _gravar_controle(saida, MARCA_SEGUROU_O_CLOSER,
                         {**seguradas, faltou_no_aa: _inteiro(seguradas.get(faltou_no_aa)) + 1})

    escolhida = tentativas[-1]
    if escolhida.erros:
        # A 2ª reprovou nas travas, mas a 1ª só tinha uma trava leve do motor (que não pausa): fica com a 1ª.
        escolhida = next((t for t in tentativas if not t.erros and not any(g.dura for g in t.guardas)), None)
        if escolhida is None:
            saida.estado_lead, saida.motivo_estado = "pausado", "trava_persistente"
            saida.mensagens = _fixa(entrada, "seguranca")
            saida.eventos.append(_evento("trava_persistente", "erro", "lawchat",
                                         "A IA foi reprovada duas vezes nas travas; conversa passada para a equipe."))
            return saida
    if any(g.dura for g in escolhida.guardas) and len(tentativas) > 1:
        # Trava dura que só apareceu na 2ª tentativa: a IA nunca recebeu a CORRIJA dela (não "insistiu"). Fica com uma
        # tentativa anterior sem erro e sem trava dura (a leve dela não pausa), se houver.
        anteriores = {g.codigo for g in tentativas[-2].guardas if g.dura}
        if not any(g.dura and g.codigo in anteriores for g in escolhida.guardas):
            segura = next((t for t in tentativas[:-1] if not t.erros and not any(g.dura for g in t.guardas)), None)
            if segura is not None:
                escolhida = segura
            else:
                # A 1ª tinha outra trava dura e a 2ª obedeceu à CORRIJA dela; a trava dura nova a IA nunca recebeu:
                # vale como leve (segue com a 2ª e fica registrada). Só pausa o mesmo código duro nas duas.
                escolhida = replace(escolhida, guardas=[replace(g, dura=False) for g in escolhida.guardas])
    if duras := [g for g in escolhida.guardas if g.dura]:
        # Repetiria ao lead um pedido que ele já respondeu (CPF que o sistema conferiu, mesma frase de novo): a resposta
        # não sai e a equipe assume, como no laço do zapsign (_correcao_repetida). Era um laço de 16 turnos.
        codigos = ", ".join(dict.fromkeys(g.codigo for g in duras))
        saida.estado_lead, saida.motivo_estado = "pausado", "pedido_repetido"
        saida.motivo = saida.motivo_estado
        saida.mensagens = _fixa(entrada, "contrato_com_a_equipe" if "zapsign" in acoes else "seguranca")
        saida.eventos.append(_evento(
            "pedido_repetido", "aviso", "lawchat",
            "A IA repetiria ao lead um pedido que ele já respondeu, mesmo depois da correção; conversa passada para a "
            "equipe. Travas: " + codigos, travas=[g.codigo for g in duras]))
        return saida
    for guarda in escolhida.guardas:
        if guarda.codigo in ("midia_desconhecida", "portao_de_fatos", "contrato_sem_confirmacao",
                             "desqualificacao_esquecida") or (
                guarda.codigo == "midia_repetida" and catalogo.sem_midias_repetidas(escolhida.mensagens, ja_enviadas)):
            continue                                    # tratadas abaixo: a parte sai da resposta, com evento próprio
        # Trava leve que a 2ª tentativa não resolveu: segue com a resposta (nunca pausa por isso) e fica registrado.
        saida.eventos.append(_evento("trava_" + guarda.codigo, "aviso", "lawchat", guarda.orientacao, etapa=etapa))
    resposta, mensagens, destino = escolhida.resposta, escolhida.mensagens, escolhida.destino
    mensagens = _sem_o_barrado(entrada, saida, escolhida, tentativas, sistema, "zapsign" in acoes, produto, etapa)
    mensagens = _com_midia_da_1a_tentativa(saida, mensagens, escolhida, tentativas, permitidas, ja_enviadas, etapa)
    if (not destino and etapa in ("sdr", "periododegraca") and not resposta.get("notificacao")
            and any(g.codigo == "sem_pergunta_no_fim" for g in escolhida.guardas)
            and not any("?" in str(t) for t in entrada.novas)
            and _sem_pergunta_no_fim(mensagens, etapa, destino, "", saida.fatos_depois, entrada.novas)
            and (passo := _proximo_passo_do_roteiro(entrada, saida, produto, etapa, mensagens))):
        # 20/12: a IA terminou sem pergunta nas duas tentativas e a conversa parava ali (lead com tudo respondido que
        # nunca era convidado). Vai o próximo passo do roteiro.
        mensagens = list(mensagens) + [{"tipo": "texto", "texto": passo}]
        saida.eventos.append(_evento("proximo_passo_completado", "info", "lawchat",
                                     "A resposta da IA terminou sem pergunta mesmo depois da correção; foi o próximo passo "
                                     "do roteiro.", etapa=etapa, pergunta=passo[:200]))
    if etapa in ("sdr", "periododegraca"):
        mensagens = _sem_preco_sem_pergunta(entrada, saida, mensagens)
    if etapa == "closer" and _familia(produto) == "auxilio_acidente":
        mensagens = _sem_retroativo_de_auxilio_doenca(saida, mensagens)
    if etapa == "closer" and not destino and any(
            g.codigo == "midia_do_roteiro_faltando" and g.orientacao.startswith("Na 1ª resposta do Closer")
            for g in escolhida.guardas):
        mensagens = _com_audio_da_explicacao(entrada, saida, mensagens, permitidas, ja_enviadas)
    persistentes = {g.codigo for g in escolhida.guardas}
    if destino == "desqualificado" and etapa != "desqualificado" and not _gestante_sem_motivo(produto, saida.fatos_depois) \
            and ("promessa_de_analise" in persistentes
                 or persistentes & {"renda_nao_desqualifica", "motivo_trocado", "advogado_negado", "ja_recebe_aa_negado"}
                 or ("desqualificacao_sem_motivo" in persistentes and any(
                _PASSA_PARA_A_EQUIPE.search(normalizar_texto(m["texto"])) for m in mensagens if m["tipo"] == "texto"))):
        # Bateria real (B0384 r2, B0607 r8): a IA insistiu em desqualificar sem motivo do roteiro (ou prometendo uma
        # análise). A 2ª insistência não vale: uma pessoa da equipe olha o caso (ou, sem essa notificação, fica na etapa).
        destino = ""
        resposta = {**resposta, "transferir_para": "",
                    "notificacao": "analise_humana" if "analise_humana" in notificacoes else resposta.get("notificacao")}
        if "analise_humana" in notificacoes:
            mensagens = _texto_da_analise(entrada, mensagens)
        elif persistentes & {"renda_nao_desqualifica", "motivo_trocado", "advogado_negado", "ja_recebe_aa_negado"}:
            mensagens = [m for m in mensagens if m["tipo"] != "texto" or not (
                _NEGATIVA_OU_MOTIVO.search(normalizar_texto(m["texto"]))
                or _DIZ_QUE_JA_RECEBE_AA.search(normalizar_texto(m["texto"]))
                or _DIZ_QUE_TEM_ADVOGADO.search(normalizar_texto(m["texto"])))]                 or [{"tipo": "texto", "texto": TEXTO_SEM_O_BARRADO}]
        saida.eventos.append(_evento("desqualificacao_recusada", "aviso", "lawchat",
                                     "A IA insistiu em desqualificar sem um motivo do roteiro; o lead não foi "
                                     "desqualificado" + (" e a equipe vai olhar o caso." if "analise_humana" in notificacoes
                                                         else "."), etapa=etapa,
                                     travas=sorted(persistentes & {"desqualificacao_sem_motivo", "promessa_de_analise",
                                                                   "renda_nao_desqualifica", "motivo_trocado",
                                                                   "advogado_negado", "ja_recebe_aa_negado"})))
    if destino == "desqualificado" and etapa != "desqualificado" and "desqualificou_sem_esperar" in persistentes:
        # 11/12 (varredura da noite, lead ac531d60): a IA perguntou "...certo?" e desqualificou na mesma resposta duas
        # vezes; a passagem saía e o lead nem chegava a responder. A pergunta vai; a decisão fica para a resposta dele.
        destino = ""
        resposta = {**resposta, "transferir_para": ""}
        saida.eventos.append(_evento("desqualificacao_adiada", "aviso", "lawchat",
                                     "A IA pediu confirmação e desqualificou na mesma resposta: a pergunta foi e o lead "
                                     "só é desqualificado depois de responder.", etapa=etapa))
    if destino == "closer" and "advogado_com_contrato" in persistentes:
        # A IA insistiu em ir ao Closer: o lead tem contrato com outro advogado, a passagem não sai (fica na etapa; a
        # próxima resposta desqualifica pelo roteiro).
        destino = ""
        resposta = {**resposta, "transferir_para": ""}
        mensagens = [m for m in mensagens if m.get("tipo") != "texto" or not re.search(
            r"\b(?:podemos te ajudar|maravilha|vamos seguir|posso te explicar)\b", normalizar_texto(str(m.get("texto") or "")))]
        saida.eventos.append(_evento("closer_barrado_advogado_com_contrato", "aviso", "lawchat",
                                     "O lead assinou contrato com outro advogado para este caso: a IA não foi ao Closer.",
                                     etapa=etapa))
    if destino in ("closer", "contratos") and "outro_escritorio_sem_confirmar" in persistentes:
        # A IA insistiu em seguir sem saber se o outro escritório ainda cuida do pedido: a passagem não sai e vai a
        # pergunta da confirmação (uma vez; a resposta do lead grava tem_advogado_no_caso e tira a marca).
        destino = ""
        resposta = {**resposta, "transferir_para": ""}
        mensagens = _sem_anuncio_de_passagem(mensagens)
        if not _resposta_pede_algo(mensagens):
            mensagens = mensagens + [{"tipo": "texto", "texto": PERGUNTA_OUTRO_ESCRITORIO}]
        saida.eventos.append(_evento("passagem_barrada_outro_escritorio", "aviso", "lawchat",
                                     "O lead contou de um pedido com outro escritório ou advogado e ainda não disse se "
                                     "ele atua: a IA não passou de etapa.", etapa=etapa))
    if destino in ("closer", "contratos") and "servidor_sem_regime" in persistentes:
        # Servidor público sem a resposta do contracheque (INSS ou regime próprio): não vai ao Closer. Com a notificação
        # de análise, a equipe confere; sem ela, fica na etapa com a pergunta.
        destino = ""
        resposta = {**resposta, "transferir_para": "",
                    "notificacao": "analise_humana" if "analise_humana" in notificacoes else resposta.get("notificacao")}
        mensagens = _sem_anuncio_de_passagem(mensagens)
        if "analise_humana" in notificacoes:
            mensagens = _texto_da_analise(entrada, mensagens)
        elif not _resposta_pede_algo(mensagens):
            mensagens = mensagens + [{"tipo": "texto", "texto": "No contracheque, o desconto da previdência era do INSS "
                                                                "ou de um regime próprio (da prefeitura ou do estado)?"}]
        saida.eventos.append(_evento("passagem_barrada_servidor_sem_regime", "aviso", "lawchat",
                                     "Servidor público sem saber se contribuía para o INSS ou para regime próprio: a IA "
                                     "não passou de etapa.", etapa=etapa))
    if destino == "closer" and "closer_com_motivo_de_desqualificar" in persistentes \
            and (motivo_na_passagem := catalogo.motivo_de_desqualificar(getattr(produto, "config", {}) or {},
                                                                       saida.fatos_depois)):
        # 17/12 (Meire 0ccf6ead): com "já recebe o auxílio-acidente" anotado, a trava pediu a confirmação, a IA insistiu
        # e o lead foi ao Closer ("Maravilha! Nós podemos te ajudar"). A passagem não sai: vai a confirmação do motivo.
        chave_motivo = motivo_na_passagem[0]
        ja_confirmou = chave_motivo == "documento_medico" and "desqualificado" in destinos \
            and _sem_documento_ja_confirmado(entrada)
        destino = ""
        resposta = {**resposta, "transferir_para": ""}
        mensagens = _sem_anuncio_de_passagem(mensagens)
        mensagens = [m for m in mensagens if m.get("tipo") != "texto" or "?" not in str(m.get("texto") or "")]
        pergunta_motivo = PERGUNTA_DO_MOTIVO.get(chave_motivo, "é isso mesmo?")
        mensagens = mensagens + [{"tipo": "texto", "texto": "Só pra eu não errar: " + pergunta_motivo}]
        if ja_confirmou:
            # 20/12 (Sousa & Costa 9aeb5b0f): a mesma confirmação já tinha sido respondida; a 2ª vez não muda nada.
            destino = "desqualificado"
            resposta = {**resposta, "transferir_para": "desqualificado"}
            mensagens = [{"tipo": "texto", "texto": EXPLICACAO_SEM_DOCUMENTO}]
        else:
            _gravar_controle(saida, MARCA_DESQ_A_CONFIRMAR, chave_motivo)
        saida.eventos.append(_evento("closer_barrado_motivo_de_desqualificar", "aviso", "lawchat",
                                     "Havia um motivo de desqualificar anotado: a IA não foi ao Closer e "
                                     + ("encerrou, porque o lead já tinha confirmado." if ja_confirmou
                                        else "confirmou o motivo com o lead."), etapa=etapa, motivo=chave_motivo))
    if destino == "closer" and "renda_sem_valor_do_mes" in persistentes:
        destino = ""
        resposta = {**resposta, "transferir_para": ""}
        mensagens = _sem_anuncio_de_passagem(mensagens)
        mensagens = [m for m in mensagens if m.get("tipo") != "texto" or "?" not in str(m.get("texto") or "")]
        mensagens = mensagens + [{"tipo": "texto", "texto": PERGUNTA_RENDA_DO_MES}]
        saida.eventos.append(_evento("closer_barrado_renda_sem_mes", "aviso", "lawchat",
                                     "Renda dita por semana ou por dia, sem o valor do mês: a IA não foi ao Closer e "
                                     "perguntou a renda do mês.", etapa=etapa))
    if destino == "closer" and "closer_sem_ano_do_acidente" in persistentes:
        destino = ""
        resposta = {**resposta, "transferir_para": ""}
        mensagens = _sem_anuncio_de_passagem(mensagens)
        mensagens = [m for m in mensagens if m.get("tipo") != "texto" or "?" not in str(m.get("texto") or "")]
        mensagens = mensagens + [{"tipo": "texto", "texto": PERGUNTA_ANO_DO_ACIDENTE}]
        saida.eventos.append(_evento("closer_adiado_sem_ano", "info", "lawchat",
                                     "Ainda não se sabia nem o ano do acidente: a IA perguntou antes de ir ao Closer.",
                                     etapa=etapa))
    if destino == "closer" and "closer_sem_data_do_periodo" in persistentes \
            and (falta_pg := _falta_no_periodo_de_graca(entrada, saida)):
        destino = ""
        resposta = {**resposta, "transferir_para": ""}
        mensagens = _sem_anuncio_de_passagem(mensagens)
        mensagens = [m for m in mensagens if m.get("tipo") == "texto" and "?" not in str(m.get("texto") or "")]
        mensagens = mensagens + [{"tipo": "texto", "texto": falta_pg}]
        saida.eventos.append(_evento("closer_adiado_periodo_sem_data", "info", "lawchat",
                                     "A IA ia sair do Período de Graça sem uma data que a conta precisa: perguntou antes.",
                                     etapa=etapa, pergunta=falta_pg))
    if destino == "closer" and "closer_sem_perguntar_documento" in persistentes:
        # 17/12 (juiz da noite, Viana 5d2a145e: acidente de 2006 e a IA foi ao Closer mesmo com a CORRIJA): caso antigo
        # (ou escritório que exige documento) sem a resposta do documento médico não passa; vai a pergunta dele.
        destino = ""
        resposta = {**resposta, "transferir_para": ""}
        mensagens = _sem_anuncio_de_passagem(mensagens)
        mensagens = [m for m in mensagens if m.get("tipo") != "texto" or "?" not in str(m.get("texto") or "")]
        mensagens = mensagens + [{"tipo": "texto", "texto": PERGUNTA_DOCUMENTO_MEDICO}]
        saida.eventos.append(_evento("closer_barrado_sem_documento", "aviso", "lawchat",
                                     "Acidente antigo sem a resposta do documento médico: a IA não foi ao Closer e "
                                     "perguntou o documento.", etapa=etapa))
    falta_na_passagem = None
    if destino == "closer" and "falta_antes_do_closer_aa" in persistentes:
        falta_na_passagem = (_falta_antes_do_closer_aa(entrada, saida, etapa, regras) or (None,))[0]
        falta_na_passagem = PERGUNTAS_ANTES_DO_CLOSER_AA.get(falta_na_passagem)
    elif destino == "closer" and "falta_antes_do_closer_bpc" in persistentes:
        falta_na_passagem = _renda_nunca_perguntada_bpc(produto, saida.fatos_depois, entrada)
    if falta_na_passagem:
        destino = ""
        resposta = {**resposta, "transferir_para": ""}
        mensagens = _sem_anuncio_de_passagem(mensagens)
        mensagens = [m for m in mensagens if m.get("tipo") == "texto" and "?" not in str(m.get("texto") or "")]
        mensagens = mensagens + [{"tipo": "texto", "texto": falta_na_passagem}]
        saida.eventos.append(_evento("closer_adiado_falta_pergunta", "info", "lawchat",
                                     "A IA ia ao Closer sem fazer uma pergunta obrigatória do roteiro: ela foi feita antes.",
                                     etapa=etapa, pergunta=falta_na_passagem))
    if destino == "desqualificado" and "periodo_desqualifica_sem_conta" in persistentes \
            and not _ia_ja_disse(entrada, PERGUNTA_REGISTRO_NO_DIA):
        destino = ""
        resposta = {**resposta, "transferir_para": ""}
        mensagens = [{"tipo": "texto", "texto": PERGUNTA_SAIDA_DO_PERIODO if _falta_a_saida_do_emprego(entrada, saida)
                      else PERGUNTA_REGISTRO_NO_DIA}]
        saida.eventos.append(_evento("desqualificacao_adiada_sem_conta", "aviso", "lawchat",
                                     "A IA ia desqualificar no Período de Graça sem a conta das datas: perguntou antes.",
                                     etapa=etapa))
    if destino == "desqualificado" and "desqualificacao_sem_motivo" in persistentes and _documento_a_confirmar(
            entrada, produto, saida, mensagens):
        # 20/12 (Coelho 415a24d8): "Não recebi nada comigo não" virou "não tem documento", a trava mandou confirmar, a IA
        # insistiu e o encerramento saiu. O motivo do documento é confirmado uma vez antes de encerrar.
        destino = ""
        resposta = {**resposta, "transferir_para": ""}
        mensagens = [{"tipo": "texto", "texto": "Só pra eu não errar: " + PERGUNTA_DO_MOTIVO["documento_medico"]}]
        _gravar_controle(saida, MARCA_DESQ_A_CONFIRMAR, "documento_medico")
        saida.eventos.append(_evento("desqualificacao_adiada_documento", "aviso", "lawchat",
                                     "A IA ia desqualificar por falta de documento sem confirmar com o lead: perguntou antes.",
                                     etapa=etapa))
    if not destino and _sem_documento_confirmado(entrada, saida) and "desqualificado" in destinos:
        # 20/12 (Sousa & Costa 9aeb5b0f, Coelho 6355ceb6, Cláudio 977d3b94): "Só pra eu não errar: você não tem nenhum
        # documento...?" / "Não, nem um documento" e a IA seguiu com carteira e advogado (ou confirmou outra vez) para só
        # depois desqualificar pelo mesmo motivo. Confirmado uma vez com clareza, encerra ali.
        destino = "desqualificado"
        resposta = {**resposta, "transferir_para": "desqualificado"}
        mensagens = [m for m in mensagens if m.get("tipo") == "texto" and "?" not in str(m.get("texto") or "")
                     and _NEGATIVA_OU_MOTIVO.search(normalizar_texto(str(m.get("texto") or "")))] \
            or [{"tipo": "texto", "texto": EXPLICACAO_SEM_DOCUMENTO}]
        saida.eventos.append(_evento("passagem_sem_documento_confirmado", "info", "lawchat",
                                     "O lead confirmou que não tem documento médico da época: o motor encerrou sem "
                                     "perguntar de novo.", etapa=etapa))
    if not destino and saida.contexto.get("desqualificacao_no_closer") == "confirmar" \
            and (chave_conf := str(saida.contexto.get("desqualificacao_a_confirmar") or "")) \
            and _pergunta_ignora_a_confirmacao(mensagens, chave_conf):
        # 18/12 (Coelho 045c91de): "Tenho não" ao documento médico (no Coelho desqualifica) e a IA, orientada a confirmar,
        # perguntou da carteira. A pergunta da resposta troca pela confirmação do motivo.
        mensagens = [m for m in mensagens if m.get("tipo") != "texto" or "?" not in str(m.get("texto") or "")]
        mensagens = mensagens + [{"tipo": "texto", "texto": "Só pra eu não errar: "
                                  + PERGUNTA_DO_MOTIVO.get(chave_conf, "é isso mesmo?")}]
        saida.eventos.append(_evento("confirmacao_de_desqualificar_imposta", "aviso", "lawchat",
                                     "O lead disse algo que desqualifica e a IA perguntou outra coisa: a pergunta virou a "
                                     "confirmação do motivo.", etapa=etapa, motivo=chave_conf))
    if "clt_negada" in persistentes:
        mensagens = [{**m, "texto": " ".join(f for f in re.split(r"(?<=[.!?])\s+|\n+", str(m["texto"])) if not _frase_afirma_clt(f))}
                     if m.get("tipo") == "texto" and any(_frase_afirma_clt(f) for f in re.split(
                         r"(?<=[.!?])\s+|\n+", str(m["texto"]))) else m for m in mensagens]
        mensagens = [m for m in mensagens if m.get("tipo") != "texto" or str(m.get("texto") or "").strip()]
    mensagens = _abertura_com_nome(mensagens, sistema)
    if not destino and len([m for m in mensagens if m.get("tipo") == "texto"]) > 1:
        mensagens = [m for m in mensagens if m.get("tipo") != "texto"
                     or normalizar_texto(str(m.get("texto") or "")).strip(" !.") != "maravilha"]
    if destino == "closer" and "causa_nao_confirmada" in persistentes:
        destino = ""
        mensagens = _sem_anuncio_de_passagem(mensagens)
        mensagens = [m for m in mensagens if m.get("tipo") != "texto" or "?" not in str(m.get("texto") or "")]
        if not _ja_perguntou_a_causa(entrada):
            resposta = {**resposta, "transferir_para": ""}
            mensagens = mensagens + [{"tipo": "texto", "texto": PERGUNTA_DA_CAUSA}]
        elif "analise_humana" in notificacoes:
            resposta = {**resposta, "transferir_para": "", "notificacao": "analise_humana"}
            mensagens = _texto_da_analise(entrada, mensagens)
        else:
            resposta = {**resposta, "transferir_para": ""}
            mensagens = mensagens + [{"tipo": "texto", "texto": "Tem mais alguma coisa sobre como esse problema começou que "
                                                                "você queira me contar?"}]
        saida.eventos.append(_evento("closer_barrado_causa_nao_confirmada", "aviso", "lawchat",
                                     "O lead não confirmou acidente nem ligação com o trabalho: a IA não foi ao Closer.",
                                     etapa=etapa))
    if etapa in ("sdr", "closer", "periododegraca") and destino != "desqualificado" \
            and (pergunta_audio := _pendente_do_audio_nao_ouvido(entrada)) \
            and (destino or _pula_a_pendente(mensagens, pergunta_audio)):
        # 18/12 (Fernando 194ba0f9, Meire 5f788b76): o áudio não abriu e a IA foi para a pergunta seguinte (ou mandou os
        # honorários) como se a pendente estivesse respondida.
        destino = ""
        resposta = {**resposta, "transferir_para": ""}
        aviso = "" if _inteiro(entrada.fatos.get(MARCA_AUDIO_NAO_OUVIDO)) else "Não consegui entender o seu áudio. "
        mensagens = [{"tipo": "texto", "texto": aviso + pergunta_audio}]
        saida.eventos.append(_evento("pergunta_pendente_do_audio", "info", "lawchat",
                                     "O áudio do lead não abriu e a IA ia pular a pergunta pendente; ela foi refeita.",
                                     etapa=etapa))
    if saida.contexto.get("combinou_outro_dia") and destino != "desqualificado":
        destino = ""
        resposta = {**resposta, "transferir_para": ""}
        # Sem o áudio da etapa também (Sousa & Costa 6d9055fb: pediu segunda-feira e recebeu a explicação na hora).
        mensagens = [m for m in _sem_as_perguntas(mensagens) if m.get("tipo") == "texto"] \
            or [{"tipo": "texto", "texto": DESPEDIDA_OUTRO_DIA}]
    elif saida.contexto.get("recusou_dados_agora") and not destino:
        mensagens = _sem_pedir_dados(entrada, saida, mensagens, etapa)
    if saida.contexto.get("so_despedida") and destino != "desqualificado":
        destino = ""
        resposta = {**resposta, "transferir_para": ""}
        mensagens = _so_frases_sem_pergunta(mensagens) or [{"tipo": "texto", "texto": DESPEDIDA_DA_ESPERA}]
    if not destino and etapa in ("sdr", "periododegraca") and not saida.contexto.get("so_despedida") \
            and not saida.contexto.get("pausa_temporaria") and (
                _resposta_vazia(mensagens, saida.fatos_depois) or _promete_e_nao_pergunta(entrada, mensagens)):
        proxima = _anuncio_de_novo(entrada) or _proximo_passo_do_roteiro(entrada, saida, produto, etapa, mensagens) \
            or (_proxima_pergunta_do_sdr(produto, etapa, saida.fatos_depois, entrada.historico) if etapa == "sdr" else None) \
            or (PERGUNTA_DA_SAIDA_DO_EMPREGO if etapa == "periododegraca"
                and saida.fatos_depois.get("demissao_ano") in (None, "") else TEXTO_SEM_O_BARRADO)
        mensagens = mensagens + [{"tipo": "texto", "texto": proxima}]
        saida.eventos.append(_evento("resposta_vazia_completada", "info", "lawchat",
                                     "A resposta da IA não tinha conteúdo nem pergunta; foi a próxima pergunta do roteiro.",
                                     etapa=etapa))
    if not destino and "closer" in destinos and not resposta.get("notificacao") and _convidou_e_esta_pronto(entrada, saida, produto, mensagens, etapa):
        destino = "closer"
        resposta = {**resposta, "transferir_para": "closer"}
        saida.eventos.append(_evento("closer_pelo_convite", "info", "lawchat",
                                     "Qualificação completa e o convite para explicar o benefício na resposta: o lead foi "
                                     "para o Closer junto, como manda o roteiro.", etapa=etapa))
    if destino == "closer" and "saida_depois_do_acidente" in persistentes:
        destino = ""
        resposta = {**resposta, "transferir_para": ""}
        saida.eventos.append(_evento("closer_adiado_saida_depois", "info", "lawchat",
                                     "A saída do emprego informada é depois do acidente: a IA não foi ao Closer.", etapa=etapa))
    if destino and destino != "desqualificado" and entrada.novas_antes_da_pergunta:
        # A mensagem do lead saiu antes da última pergunta da IA: não é a resposta dela; a passagem espera.
        destino = ""
        resposta = {**resposta, "transferir_para": ""}
        saida.eventos.append(_evento("passagem_adiada_mensagem_antiga", "info", "lawchat",
                                     "A mensagem do lead foi enviada antes da última pergunta da IA: a passagem de etapa "
                                     "esperou a resposta dele.", etapa=etapa))
    if destino == "periododegraca" and "periodo_de_graca_com_clt" in persistentes:
        # Carteira assinada na data do acidente já confirmada: a passagem ao período de graça não sai.
        destino = ""
        resposta = {**resposta, "transferir_para": ""}
        saida.eventos.append(_evento("periodo_de_graca_evitado", "info", "lawchat",
                                     "O lead estava de carteira assinada na data do acidente: a IA não foi ao período de "
                                     "graça.", etapa=etapa))
    if destino == "closer" and "closer_sem_periodo_de_graca" in persistentes:
        # Sem registro ou desempregado na data do acidente e a IA insistiu no Closer: a passagem não sai (o Período de
        # Graça vem antes).
        destino = ""
        resposta = {**resposta, "transferir_para": ""}
        saida.eventos.append(_evento("closer_sem_periodo_de_graca_evitado", "aviso", "lawchat",
                                     "O lead não estava registrado na data do acidente e a IA ia ao Closer sem o Período "
                                     "de Graça: a passagem não saiu.", etapa=etapa))
    if destino and destino != "desqualificado" and "nao_entendeu" in persistentes:
        # 09/12 (lead real): "Ficou claro como funciona a nossa cobrança?" -> "Não" e a IA seguiu para o contrato. Insistiu
        # mesmo assim: a passagem não sai e a frase que anuncia o próximo passo também não.
        destino = ""
        resposta = {**resposta, "transferir_para": ""}
        mensagens = [m for m in mensagens if m["tipo"] != "texto" or not _ANUNCIA_PROXIMO_PASSO.search(
            normalizar_texto(m["texto"]))] or [{"tipo": "texto", "texto": TEXTO_NAO_ENTENDEU}]
        saida.eventos.append(_evento("passagem_sem_entendimento", "aviso", "lawchat",
                                     "O lead disse que não entendeu e a IA quis seguir para a próxima etapa; a passagem "
                                     "não foi feita.", etapa=etapa))
    if destino == "contratos" and "honorarios_antes_de_contratos" in persistentes:
        # Reteste real (B2020 r16-r17): a IA insistiu em passar para Contratos sem apresentar os honorários. A passagem
        # não sai: o motor apresenta os honorários (o áudio do roteiro ou o card) e pergunta se pode seguir.
        destino = ""
        resposta = {**resposta, "transferir_para": ""}
        mensagens = _texto_dos_honorarios(entrada, permitidas)
        saida.eventos.append(_evento("contratos_sem_honorarios", "aviso", "lawchat",
                                     "A IA quis passar para Contratos sem apresentar os honorários; a passagem não foi "
                                     "feita e os honorários foram apresentados.", etapa=etapa))
    if destino == "periododegraca" and _gestante_sem_motivo(produto, saida.fatos_depois):
        # Salário-Maternidade (C0450 r9): gestante nunca vai ao Período de Graça. A IA insistiu: fica na etapa.
        destino = ""
        resposta = {**resposta, "transferir_para": ""}
        saida.eventos.append(_evento("gestante_fora_do_periodo_de_graca", "info", "lawchat",
                                     "Salário-Maternidade: a IA quis passar uma gestante para o Período de Graça; a "
                                     "troca não foi feita.", etapa=etapa))
    if (not destino and etapa != "desqualificado" and "desqualificado" in destinos
            and saida.fatos_depois.get(MARCA_ACIDENTE_CRIANCA) and _familia(produto) == "auxilio_acidente"):
        # Criança no Auxílio: o motivo é certo e o lead perguntou. Teste com a IA real (28/11): às vezes a IA ignorava e
        # perguntava "Em qual mês?". O motor encerra; sem explicação da IA, entra a explicação fixa.
        destino = "desqualificado"
        resposta = {**resposta, "transferir_para": "desqualificado"}
        textos = [m for m in mensagens if m["tipo"] == "texto"
                  and "?" not in m["texto"] and not _SAUDACAO.match(normalizar_texto(m["texto"]))]
        if not any(re.search(r"\b(?:trabalh|contribu|segurad|inss)\w*", normalizar_texto(m["texto"])) for m in textos):
            mensagens = list(mensagens) + formatador.formatar([{"tipo": "texto", "texto": EXPLICACAO_CRIANCA}])
        saida.eventos.append(_evento("passagem_crianca", "info", "lawchat",
                                     "Acidente com criança no Auxílio-Acidente: o motor encerrou com a explicação.",
                                     etapa=etapa))
    elif (not destino and etapa != "desqualificado" and "desqualificado" in destinos
            and _motivo_confirmado(entrada, produto, saida)
            and any(_ANUNCIA_QUE_NAO_SEGUE.search(normalizar_texto(m["texto"])) for m in mensagens if m["tipo"] == "texto")):
        # Teste com a IA real (28/11): com o motivo certo (criança; motivo confirmado pelo lead) a IA explicou que não dá
        # para seguir e ficou na etapa; na resposta seguinte repetia tudo. O motor faz a passagem.
        destino = "desqualificado"
        resposta = {**resposta, "transferir_para": "desqualificado"}
        saida.eventos.append(_evento("passagem_pelo_anuncio", "info", "lawchat",
                                     "A IA explicou que não dá para seguir e não marcou a passagem; o motor passou o "
                                     "lead para o encerramento.", etapa=etapa))
    pedido = str(resposta.get("transferir_para") or "")
    if pedido and pedido not in destinos:
        # Destino fora dos permitidos (para trás, assinatura pela IA, papel inexistente): fica registrado como recusado.
        saida.eventos.append(_evento("destino_recusado", "info", "lawchat",
                                     f"A IA pediu para passar o lead de {etapa} para {pedido}, destino não permitido; "
                                     "a troca não foi feita.", destino=pedido, etapa=etapa))
    destino = _troca_precoce(entrada, saida, destino, papeis, etapa)
    if etapa == "desqualificado" and destino == "sdr" and not _corrigiu_o_motivo(entrada, produto, saida):
        # 14/12 (Coelho ebaa7a00): o lead só confirmou os dados e corrigiu o auxílio-doença (que não é requisito); a IA
        # devolveu ao SDR e o follow-up do SDR voltou a cobrar o lead desqualificado. A volta só vale com um fato do
        # motivo corrigido neste turno.
        saida.eventos.append(_evento("volta_ao_sdr_recusada", "info", "lawchat",
                                     "A IA ia devolver o lead desqualificado ao SDR sem o lead corrigir nada do motivo; "
                                     "o lead ficou no Desqualificado.", etapa=etapa))
        destino = ""
        if "analise_humana" in notificacoes:
            # 19/12 (dono): nas 3 vezes em que a IA quis voltar atrás, em 2 a desqualificação estava errada (Marilu
            # 38364377 e Altanair 289c334c) e o atendimento encerrou calado. Agora uma pessoa olha antes de perder o lead.
            resposta = {**resposta, "transferir_para": "", "notificacao": "analise_humana"}
    if destino == "desqualificado" and _fechamento_futuro_bpc(produto, saida.fatos_depois):
        # BPC com 63 ou 64 anos nunca é desqualificado (fechamento futuro ou caso de pessoa com deficiência): fica com
        # a equipe. Reteste com leads reais de 26/11: a frase do fechamento futuro saía certa, mas o lead ia para
        # Desqualificado.
        destino = ""
        resposta = {**resposta, "transferir_para": "", "notificacao": "analise_humana"}
        saida.eventos.append(_evento("fechamento_futuro", "info", "lawchat",
                                     "BPC com 63 ou 64 anos: a desqualificação virou análise da equipe (fechamento "
                                     "futuro).", etapa=etapa))
    if destino == "desqualificado" and _gestante_sem_motivo(produto, saida.fatos_depois):
        # Salário-Maternidade: gestante nunca é desqualificada de imediato (só com advogado no pedido ou estatutária).
        # A IA recebeu a CORRIJA e insistiu: a desqualificação vira análise da equipe.
        destino = ""
        resposta = {**resposta, "transferir_para": "", "notificacao": "analise_humana"}
        mensagens = _texto_da_analise(entrada, mensagens)      # C0450 r10: a negativa ia junto
        saida.eventos.append(_evento("gestante_nao_desqualifica", "info", "lawchat",
                                     "Salário-Maternidade: a IA quis desqualificar uma gestante sem motivo da lista "
                                     "(advogado no pedido, estatutária); virou análise da equipe.", etapa=etapa))
    vai_ao_closer = destino == "closer" or (etapa == "sdr" and _anuncia_o_closer(
        [m.get("texto", "") for m in mensagens if m.get("tipo") == "texto"], papeis))
    if (vai_ao_closer or _fim_do_sdr_bpc(etapa, destino, saida.fatos_depois)) \
            and (para_equipe := _bpc_para_equipe(produto, saida.fatos_depois)):
        # 14/12 (Karina, teste real): o roteiro manda negado, cortado e renda acima do limite (total até R$ 4 mil) para a
        # equipe, e a IA seguia para o Closer e os honorários. A IA insistiu depois da CORRIJA: vira análise da equipe.
        destino = ""
        resposta = {**resposta, "transferir_para": "", "notificacao": "analise_humana"}
        mensagens = [{"tipo": "texto", "texto": _frase_bpc_para_equipe(produto)}]
        saida.eventos.append(_evento("bpc_para_equipe", "info", "lawchat",
                                     f"BPC ({para_equipe}): pela regra do escritório o caso vai para a equipe, não para o "
                                     "Closer.", motivo=para_equipe, etapa=etapa))
    elif vai_ao_closer and _falta_pedido_bpc(produto, saida.fatos_depois, entrada):
        destino = ""
        resposta = {**resposta, "transferir_para": ""}
        mensagens = [{"tipo": "texto", "texto": PERGUNTA_DO_PEDIDO_BPC}]
        saida.eventos.append(_evento("bpc_sem_situacao_do_pedido", "info", "lawchat",
                                     "A IA ia passar para o Closer sem saber se o BPC já foi pedido; o sistema perguntou.",
                                     etapa=etapa))
    pedido_ao_portao = destino
    destino, mensagens = _portao_de_fatos(entrada, produto, saida, destino, mensagens, papeis, etapa, regras,
                                          ferramentas["calculadora"])
    if _portao_prendeu(entrada, saida, pedido_ao_portao, destino, etapa):
        return saida
    if destino != "desqualificado" and any(g.codigo == "desqualificacao_esquecida" for g in escolhida.guardas):
        # Cat. 20: o lead disse algo que desqualifica o caso, a IA recebeu a correção e insistiu em não desqualificar.
        # Sem travar: a resposta segue, a equipe fica sabendo e o mesmo fato não pede a correção de novo.
        _desqualificacao_insistida(produto, saida, etapa)
    if destino == "desqualificado" and desqualificar_modo(getattr(produto, "config", {})) == "analise_manual":
        # Cat. 19: o escritório prefere que uma pessoa analise antes de negar. Nada de mensagem de negativa ao lead.
        return _desqualificado_em_analise(entrada, saida, etapa)
    if destino and escolhida.pela_frase:
        saida.eventos.append(_evento("troca_pela_frase", "info", "lawchat",
                                     f"A IA escreveu a frase de passagem para {destino} sem marcar transferir_para; "
                                     "o sistema fez a troca pela frase exata.", destino=destino, etapa=etapa, exata=True,
                                     trecho=" ".join(m.get("texto", "") for m in mensagens if m["tipo"] == "texto")[:200]))
    if fora := catalogo.midias_fora_do_roteiro(mensagens, permitidas):
        # Link com o nome de uma mídia do roteiro, mas inventado (08/12: ".../objeção-medodegolpe.mp3"): vai a do roteiro.
        trocas = {u: certa for u in fora if (certa := catalogo.midia_mais_parecida(u, permitidas))
                  and catalogo.normalizar_url(certa) not in ja_enviadas}
        if trocas:
            mensagens = [{**m, "url": trocas[m["url"]], "chave": trocas[m["url"]].rsplit("/", 1)[-1]}
                         if m["tipo"] == "midia" and m.get("url") in trocas else m for m in mensagens]
            saida.eventos.append(_evento("midia_trocada_pela_do_roteiro", "info", "lawchat",
                                         "A IA escreveu errado o link de uma mídia do roteiro; foi a mídia certa.",
                                         trocas={k[-80:]: v[-80:] for k, v in trocas.items()}, etapa=etapa))
            fora = catalogo.midias_fora_do_roteiro(mensagens, permitidas)
    if fora:
        # Link de mídia que não está no roteiro, mesmo depois da CORRIJA: não vai para a Helena (404 calado ou mídia de
        # outro escritório). A parte sai; sem nada além dela, vai a mensagem fixa. Não pausa o lead.
        mensagens = [m for m in mensagens if not (m["tipo"] == "midia" and m.get("url") in fora)]
        saida.eventos.append(_evento("midia_desconhecida", "aviso", "lawchat",
                                     "A IA tentou mandar um link de mídia que não está no roteiro; a parte não foi enviada.",
                                     urls=fora[:5], etapa=etapa))
        if not mensagens:
            mensagens = [{"tipo": "texto", "texto": _texto_fixo(entrada, "seguranca")}]
    if any(g.codigo == "midia_repetida" for g in escolhida.guardas) and (
            sem_repetidas := catalogo.sem_midias_repetidas(mensagens, ja_enviadas)):
        # A IA insistiu em mandar de novo uma mídia que já está no histórico (sem o lead pedir): a mídia sai e o texto
        # segue. Só com a mídia na resposta, ela vai (melhor que deixar o lead sem resposta).
        mensagens = sem_repetidas
        saida.eventos.append(_evento("midia_repetida", "info", "lawchat",
                                     "A IA ia reenviar uma mídia que o lead já recebeu; a mídia não foi enviada de novo.",
                                     etapa=etapa))
    mensagens = _sem_pergunta_ja_respondida(entrada, saida, mensagens, destino, etapa)
    mensagens = _sem_midia_de_outra_situacao(saida, mensagens, sistema, etapa)
    mensagens = _com_midia_do_par(saida, mensagens, sistema, ja_enviadas, etapa)
    mensagens, demais = catalogo.limitar_audios(mensagens)
    alternativos = catalogo.textos_alternativos(entrada.midias_roteiro)
    if (so_texto or entrada.modo_audio == "texto") and (
            audios := [m for m in mensagens if m["tipo"] == "midia" and catalogo.e_audio(m.get("url"))]):
        # Lead com deficiência auditiva (ou que não pode ouvir agora): o áudio do roteiro não vai; o texto dele, se o
        # escritório cadastrou, vai no lugar (o texto da resposta segue).
        trocadas = []
        for m in mensagens:
            if m not in audios:
                trocadas.append(m)
            elif texto_do_audio := alternativos.get(catalogo.normalizar_url(str(m.get("url") or ""))):
                trocadas.append({"tipo": "texto", "texto": texto_do_audio})
        mensagens = trocadas or [{"tipo": "texto", "texto": "Me conta: como posso te ajudar com o seu caso?"}]
        saida.eventos.append(_evento("audio_para_lead_surdo" if so_texto else "audio_em_texto", "info", "lawchat",
                                     "A IA ia mandar áudio a um lead com deficiência auditiva; o áudio não foi enviado."
                                     if so_texto else "O lead não pode ouvir áudio agora; o áudio foi trocado pelo texto.",
                                     urls=[m.get("url") for m in audios][:5], etapa=etapa))
    elif entrada.modo_audio == "junto" and alternativos:
        # O áudio não abriu antes (ou o lead não entendeu): cada áudio vai com o texto dele logo depois.
        com_texto: list[dict[str, Any]] = []
        for m in mensagens:
            com_texto.append(m)
            texto_do_audio = (alternativos.get(catalogo.normalizar_url(str(m.get("url") or "")))
                              if m["tipo"] == "midia" else None)
            if texto_do_audio and not any(texto_do_audio in str(x.get("texto") or "") for x in mensagens):
                com_texto.append({"tipo": "texto", "texto": texto_do_audio})
        mensagens = com_texto
    if demais:
        saida.eventos.append(_evento("audios_demais", "aviso", "lawchat",
                                     f"A IA ia mandar mais de {catalogo.AUDIOS_POR_RESPOSTA} áudios de uma vez; "
                                     "os excedentes não foram enviados.", urls=demais[:5], etapa=etapa))
    saida.contexto["etapa"] = escolhida.contexto
    base_conhecimento.registrar(saida, entrada, resposta.get("base"), etapa)

    mensagens = _so_o_primeiro_nome(mensagens, saida.fatos_depois)
    mensagens = _sem_vocativo_de_quem_recebe(mensagens, saida.fatos_depois)
    mensagens = _sem_oi_no_meio(entrada, mensagens, saida.fatos_depois)
    mensagens = _nome_sem_letra_repetida(mensagens, saida.fatos_depois)
    mensagens = _sem_balao_dobrado(mensagens)
    from app.cerebro.sem_robo import sem_fala_de_robo
    mensagens = sem_fala_de_robo(mensagens)          # 09/12: "Só pra confirmar", "Fico à disposição", Markdown
    mensagens = _sem_midia_de_crianca_para_adulto(produto, saida, mensagens)
    if etapa in ("sdr", "closer", "periododegraca", "contratos", "assinatura"):
        mensagens = _sem_entendi_que_repete(mensagens, saida.fatos_depois, _ultima_resposta_da_ia(entrada.historico))
        mensagens = _sem_entendi_na_abertura(mensagens)
        mensagens = _abertura_do_resumo_sem_repetir(entrada, mensagens)
    if not saida.etapa_depois or saida.etapa_depois == etapa:
        mensagens = _sem_anuncio_antes_da_hora(saida, produto, mensagens, etapa, destinos, papeis)
    mensagens = _sem_eco_de_confirmacao(saida, mensagens, sistema, "zapsign" in acoes)
    mensagens = _sem_balao_de_eco(entrada, saida, mensagens)
    mensagens = _sem_frase_repetida(entrada, saida, mensagens)
    mensagens = _sem_nome_da_epoca(saida, mensagens)
    if etapa in ("sdr", "closer") and saida.fatos_depois.get(MARCA_AINDA_RECEBE_AD):
        mensagens = _sem_retroativo(saida, mensagens)
    mensagens = _resumo_de_um_item(mensagens)
    mensagens = _sem_baloes_ja_enviados(entrada, saida, mensagens, papeis, etapa)
    mensagens = _sem_resumo_repetido_solto(entrada, saida, mensagens, etapa)
    mensagens = _para_na_pergunta_de_permissao(saida, mensagens, etapa)
    mensagens = _com_audio_da_objecao(saida, mensagens, objecao_confianca, ja_enviadas, etapa, entrada.modo_audio)
    mensagens = _com_a_pergunta_retomada(entrada, saida, mensagens, etapa, saida.etapa_depois if saida.etapa_depois != etapa
                                         else "", acoes)
    mensagens = _sem_apresentacao_depois_da_equipe(entrada, mensagens)
    mensagens = _apresentacao_primeiro(entrada, mensagens)
    mensagens = _apresentacao_separada(mensagens)
    if risco_de_terceiro and (TEXTOS_DE_CRISE_APROVADOS or not _risco_a_vida(entrada.novas)):
        # BPC Autismo P30: alguém da família (o filho) fala em se machucar. Mesmo aviso à equipe do risco à vida; o texto
        # fixo com o SAMU e o CVV só com a aprovação do dono (sem ela, vai a resposta acolhedora da IA, sem pergunta).
        sem_pergunta = [m for m in mensagens if m.get("tipo") == "texto" and "?" not in str(m.get("texto") or "")][:1]
        if TEXTOS_DE_CRISE_APROVADOS and not any("188" in str(m.get("texto") or "") for m in mensagens):
            mensagens = sem_pergunta + [{"tipo": "texto", "texto": TEXTO_CVV_TERCEIRO}]
        elif sem_pergunta:
            mensagens = sem_pergunta
        if "analise_humana" in notificacoes:
            resposta = {**resposta, "transferir_para": "", "notificacao": "analise_humana"}
        saida.eventos.append(_evento("risco_a_vida", "critico", "lead",
                                     "O lead contou que alguém da família fala em se machucar ou em morrer: a equipe foi "
                                     "avisada.", etapa=etapa, terceiro=True))
    elif _risco_a_vida(entrada.novas):
        # Análise das conversas reais (29/11): lead falou em tirar a própria vida e recebeu só "seja forte". O CVV vai
        # sempre, a equipe é avisada e a IA para (análise humana), em qualquer produto.
        if not any("188" in str(m.get("texto") or "") for m in mensagens):
            mensagens = [m for m in mensagens if m.get("tipo") == "texto" and "?" not in str(m.get("texto") or "")][:1] + [
                {"tipo": "texto", "texto": TEXTO_CVV}]
        if "analise_humana" in notificacoes:
            resposta = {**resposta, "transferir_para": "", "notificacao": "analise_humana"}
        saida.eventos.append(_evento("risco_a_vida", "critico", "lead",
                                     "O lead falou em tirar a própria vida: a IA mandou o CVV 188 e a equipe foi avisada.",
                                     etapa=etapa))
    elif any(m.get("tipo") == "texto" and _RESPOSTA_COM_CVV.search(normalizar_texto(str(m.get("texto") or "")))
             for m in mensagens):
        # C22/C24 (simulação) e Acidente A01: o risco dito com outras palavras ("quero desaparecer", "melhor eu não
        # existir") escapa da regex; o modelo indicou o CVV pela regra da conversa. A equipe é avisada do mesmo jeito.
        saida.eventos.append(_evento("risco_a_vida", "critico", "lead",
                                     "Possível risco à vida dito com outras palavras: a IA indicou o CVV 188 e a equipe "
                                     "foi avisada.", etapa=etapa, pelo_modelo=True))
    if _perigo_agora(entrada.novas):
        # AA P32: perigo agora (violência). A equipe é chamada (análise humana); o 190 e o Ligue 180 só por texto fixo,
        # com a aprovação do dono.
        if TEXTOS_DE_CRISE_APROVADOS and not any("190" in str(m.get("texto") or "") for m in mensagens):
            mensagens = [m for m in mensagens if m.get("tipo") == "texto" and "?" not in str(m.get("texto") or "")][:1] + [
                {"tipo": "texto", "texto": TEXTO_VIOLENCIA}]
        if "analise_humana" in notificacoes:
            resposta = {**resposta, "transferir_para": "", "notificacao": "analise_humana"}
        saida.eventos.append(_evento("perigo_agora", "critico", "lead",
                                     "O lead disse que está em perigo agora: a equipe foi avisada.", etapa=etapa))
    if do_lead.get("outro_produto"):
        # Anúncio de outro produto ativo do escritório (decisão 1: o motor não troca de produto nem de agente): a IA
        # acolhe e avisa a equipe, sem passar de etapa e sem a mídia do roteiro deste produto.
        destino = ""
        resposta = {**resposta, "transferir_para": "", "ferramenta": ""}
        if any(m.get("tipo") == "midia" for m in mensagens):
            mensagens = [m for m in mensagens if m.get("tipo") != "midia"] or [
                {"tipo": "texto", "texto": _texto_fixo(entrada, "sinal")}]
    if sem_conteudo.get("analise"):
        # 3º lote seguido de texto desconexo (sem fato, sem intenção e sem palavra do produto): uma pessoa da equipe
        # olha, sem a IA interpretar o que foi dito. Nunca silêncio automático (só mídia ou robô ficam com suspeito.py).
        if "analise_humana" in notificacoes:
            destino = ""
            resposta = {**resposta, "transferir_para": "", "notificacao": "analise_humana"}
        saida.eventos.append(_evento("sem_conteudo_seguidas", "aviso", "lead",
                                     f"O lead mandou {sem_conteudo['desconexas']} mensagens seguidas sem nada do caso; "
                                     "a equipe foi chamada para olhar a conversa.", etapa=etapa))
    if (destino == "desqualificado" and etapa != "desqualificado" and "desqualificacao_sem_motivo" in persistentes
            and not _explicou_o_motivo([m["texto"] for m in mensagens if m["tipo"] == "texto"], papeis)
            and not any(_ANUNCIA_QUE_NAO_SEGUE.search(n) or _NEGATIVA_OU_MOTIVO.search(n) for n in (
                normalizar_texto(str(m.get("texto") or "")) for m in mensagens if m.get("tipo") == "texto"))):
        # 14/12 (Fernando 949b179d, BPC): nenhum motivo nos fatos, a trava avisou duas vezes e a IA desqualificou com
        # "Está tudo certo por enquanto." Sem motivo e sem explicação a passagem não sai: fica na etapa.
        destino = ""
        resposta = {**resposta, "transferir_para": ""}
        if not _resposta_pede_algo(mensagens) and (
                reserva := _pergunta_de_reserva(entrada, saida, "zapsign" in acoes, True, produto, etapa, mensagens)):
            mensagens = list(mensagens) + [{"tipo": "texto", "texto": reserva}]
        saida.eventos.append(_evento("desqualificacao_recusada", "aviso", "lawchat",
                                     "A IA insistiu em desqualificar sem motivo nos fatos e sem dizer ao lead que não segue; o lead "
                                     "não foi desqualificado.", etapa=etapa, travas=["desqualificacao_sem_motivo"]))
    if destino == "desqualificado" and saida.fatos_depois.get(MARCA_ACIDENTE_CRIANCA):
        # Criança no Auxílio (teste com a IA real, 28/11): a IA explicou e ainda perguntou "Em qual mês?"; a pergunta
        # segurava a passagem. Na resposta que encerra não cabe pergunta: as frases com "?" saem.
        sem_pergunta = []
        for m in mensagens:
            if m.get("tipo") == "texto" and "?" in str(m.get("texto") or ""):
                texto = "".join(f for f in _FRASE.findall(m["texto"]) if "?" not in f).strip()
                if texto:
                    sem_pergunta.append({**m, "texto": texto})
                continue
            sem_pergunta.append(m)
        if any(m.get("tipo") == "texto" for m in sem_pergunta):
            mensagens = sem_pergunta
    mensagens = _sem_anuncio_orfao(entrada, saida, escolhida.mensagens, mensagens, destino, etapa,
                                   str(resposta.get("ferramenta") or ""), "zapsign" in acoes, produto,
                                   bool(do_lead.get("outro_produto")))
    if not destino and "closer" in destinos and not resposta.get("notificacao") \
            and any(e.get("tipo") == "pergunta_depois_do_recorte" for e in saida.eventos) \
            and _convidou_e_esta_pronto(entrada, saida, produto, mensagens, etapa):
        destino = "closer"                       # o convite entrou só agora, no lugar do que os filtros tiraram
        resposta = {**resposta, "transferir_para": "closer"}
    if entrada.novas_antes_da_pergunta:
        mensagens = _sem_retomar_a_pergunta(entrada, mensagens)
    saida.mensagens = [m if m["tipo"] == "midia" else p for m in mensagens
                       for p in (formatador.formatar([m]) if m["tipo"] == "texto" else [{**m, "espera_s": 2.0}])]
    if destino and destino != "desqualificado" and _LEAD_DESISTIU.search(normalizar_texto(" ".join(entrada.novas))):
        # 11/12 (Elson, lead real): "deixa quieto, vou deixar que ele se vire" e o motor passou para o Closer com
        # "Maravilha! Nesse caso, conseguimos ajudar sim!" logo depois do "se mudar de ideia, estou por aqui".
        saida.eventos.append(_evento("transferencia_segurada_lead_desistiu", "info", "lawchat",
                                     f"Passagem para {destino} segurada: o lead disse que vai deixar para lá.",
                                     destino=destino, etapa=etapa))
        destino = ""
    if ferramentas["calculadora"] or _espera_um_sim(mensagens):
        # Nos papéis de qualificação (os que têm a calculadora) a resposta à pergunta em aberto decide o destino. Nos
        # outros, só quando a pergunta em aberto espera um "sim" ("Podemos iniciar a coleta dos seus dados?"): 28/11, o
        # Closer perguntou e passou no mesmo turno, e o Contratos já pediu o nome completo sem o lead responder. A
        # primeira pergunta do destino escrita pela própria IA ("seu nome completo?") não espera sim e não se segura.
        destino = _segurar_transferencia(entrada, saida, destino, mensagens, papeis, etapa)
    adiada = str(entrada.fatos.get(MARCA_ADIADA) or "")
    if (not destino and adiada and adiada in destinos and adiada != "desqualificado"
            and _e_um_sim(normalizar_texto(" ".join(entrada.novas)))
            and not _closer_sem_honorarios(entrada, produto, etapa, adiada, mensagens, permitidas)):
        # A troca ficou esperando o "sim" do lead e ele disse sim, mas a IA não repetiu o destino (lote 2 do teste real,
        # 28/11: a troca sumia e a conversa ficava parada). O motor faz a passagem que ficou combinada.
        destino = adiada
        _gravar_controle(saida, MARCA_ADIADA, "")
        saida.eventos.append(_evento("transferencia_adiada_concluida", "info", "lawchat",
                                     f"O lead disse sim e a passagem para {destino}, que estava esperando, foi feita.",
                                     destino=destino, etapa=etapa))
    if destino and destino != "desqualificado" and _so_texto_de_anuncio(entrada):
        saida.eventos.append(_evento("troca_barrada_anuncio_de_novo", "info", "lawchat",
                                     "O lead mandou de novo o texto do anúncio: a etapa não muda.", destino=destino, etapa=etapa))
        destino = ""
    if destino:
        saida.mensagens = _com_frase_de_troca(saida, saida.mensagens, destino, papeis, etapa, entrada)
    if destino == "closer":
        saida.mensagens = _passagem_com_pergunta(saida, saida.mensagens, produto, etapa)
    saida.mensagens = _pedido_do_proprio(saida, saida.mensagens)
    saida.mensagens = _sem_genero_neutro(entrada, saida, saida.mensagens)
    if destino == "contratos":
        saida.mensagens = _entrada_da_coleta(entrada, saida, saida.mensagens, produto)
    if etapa == "contratos" and not destino:
        saida.mensagens = _coleta_sem_eco(entrada, saida, saida.mensagens)
        saida.mensagens = _email_opcional(saida, saida.mensagens)
    saida.mensagens = _email_como_o_lead_escreveu(saida, saida.mensagens)
    saida.mensagens = _convite_de_avaliacao_com_link(saida, saida.mensagens, getattr(produto, "config", None) or {},
                                                     "desqualificado" in (etapa, destino))
    saida.etapa_depois = destino or etapa
    saida.motivo = f"transferencia:{destino}" if destino else "catalogo"
    ferramenta = resposta.get("ferramenta") or ""
    if ferramenta == "buscar_cep" and not any(re.search(r"\b\d{5}\s*-?\s*\d{3}\b", str(t)) for t in entrada.novas):
        # Reteste real (B0679 r27): buscar_cep com a data de nascimento ("13/07/2020"). Só com um CEP na mensagem.
        ferramenta = ""
        saida.eventos.append(_evento("buscar_cep_sem_cep", "info", "lawchat",
                                     "A IA pediu a busca de CEP sem CEP na mensagem do lead; a busca não foi feita.",
                                     etapa=etapa))
    if not ferramenta and "zapsign" in acoes and not destino and _resumo_aceito(entrada, saida):
        # Lote 1 do teste real (28/11): "tudo bem", "ok", "está certo sim" ao resumo e a IA mostrava o resumo de novo
        # (3 de 15 conversas do Auxílio não fecharam por isso). Resumo mostrado + sim + dados certos = gera o contrato.
        ferramenta = "zapsign"
        saida.mensagens = formatador.formatar([{"tipo": "texto", "texto": AVISO_DE_GERANDO}])
        saida.eventos.append(_evento("contrato_pelo_resumo_aceito", "info", "lawchat",
                                     "O lead confirmou o resumo dos dados e a IA não pediu o contrato; o sistema pediu.",
                                     etapa=etapa))
    if not ferramenta and "zapsign" in acoes and not destino and _correcao_do_contrato_respondida(entrada, saida):
        # 28/11: o sistema pediu o CPF ("Para finalizar seu contrato, preciso confirmar..."), o lead mandou, e a IA só
        # respondeu "Recebi seu CPF, está tudo certo" sem pedir o contrato de novo: o lead ficou sem contrato. Com o dado
        # pedido respondido e os dados agora certos, o motor pede o contrato.
        ferramenta = "zapsign"
        saida.mensagens = formatador.formatar([{"tipo": "texto", "texto": AVISO_DE_GERANDO}])
        saida.eventos.append(_evento("contrato_refeito_pelo_motor", "info", "lawchat",
                                     "O lead respondeu o dado que o contrato pediu e a IA não pediu o contrato de novo; "
                                     "o sistema pediu.", etapa=etapa))
    if ferramenta == "zapsign" and "zapsign" in acoes and not confirmou:
        # Cat. 23: a IA recebeu a CORRIJA (mostrar o resumo e perguntar) e mesmo assim acionou o contrato. Uma tentativa
        # só, sem travar o atendimento: o contrato segue como antes e a equipe fica sabendo pelo evento.
        saida.eventos.append(_evento("contrato_sem_confirmacao", "aviso", "lawchat",
                                     "A IA gerou o contrato sem o lead confirmar o resumo dos dados, mesmo depois da "
                                     "correção; vale conferir os dados do contrato.", etapa=etapa))
    if ferramenta == "zapsign" and "zapsign" in acoes and _resumo_com_pendente(entrada):
        # 11/12 (varredura da noite, lead fa8c3574): o resumo mostrou "Estado civil: pendente", "CPF: pendente" de quem
        # assina, o lead disse "está tudo certo" e o contrato saiu sem esses dados. Com "pendente" no resumo, não gera.
        ferramenta = ""
        ja_avisou = any(normalizar_texto(TEXTO_DO_RESUMO_COM_PENDENTE)[:60] in normalizar_texto(str(m.get("texto") or ""))
                        for m in entrada.historico or [] if m.get("autor") in ("você", "ia"))
        if not ja_avisou and not any(m.get("tipo") == "texto" and "?" in str(m.get("texto") or "")
                                     for m in saida.mensagens):
            # 12/12 (lead 229bedcc): o aviso saiu 3 vezes seguidas. Vai uma vez; depois fica o texto da IA.
            saida.mensagens = formatador.formatar([{"tipo": "texto", "texto": TEXTO_DO_RESUMO_COM_PENDENTE}])
        saida.eventos.append(_evento("contrato_barrado_resumo_pendente", "aviso", "lawchat",
                                     "O resumo dos dados tinha campo pendente: o contrato não foi gerado; a IA pede o "
                                     "que falta.", etapa=etapa))
    repetida = _correcao_repetida(entrada, saida) if ferramenta == "zapsign" and ferramenta in acoes else None
    if ferramenta == "zapsign" and ferramenta in acoes and not repetida:
        saida.motivo = "dados_confirmados"            # o pipeline confere os dados e gera o contrato pela fila
        saida.mensagens = _so_o_aviso_de_gerando(saida, saida.mensagens, etapa)
        if erros_contrato := _erros_do_contrato(entrada, saida):
            # 20/12 (c49c07c0, 5e0389be, 50134432, 8bb0e820, a666271c): "Estamos gerando o seu contrato.", "Agora me passa
            # o seu bairro?" e o pedido do sistema ("Para finalizar seu contrato, preciso confirmar...") saíam juntos. O
            # pedido é do sistema, uma vez só; aqui vai só o motivo.
            # Sim com uma pergunta junto ("Onde fica o escritório?"): a resposta da IA à pergunta fica.
            resposta_a_duvida = _so_frases_sem_pergunta(_sem_frases(
                saida.mensagens, lambda f: bool(re.search(r"\bcontrato\b|\bgerando\b|\bgerar\b", normalizar_texto(f))))) \
                if any("?" in f for f in _falas_ao_resumo(entrada.novas)) else []
            saida.mensagens = resposta_a_duvida + formatador.formatar([{"tipo": "texto", "texto":
                                                    _motivo_do_dado_errado(erros_contrato[0].campo, saida.fatos_depois)
                                                    or TEXTO_FALTA_UM_DETALHE}])
    if etapa == "assinatura" and not saida.intencoes.get("diz_que_assinou") and _DIZ_QUE_ASSINOU.search(
            _fala_de_quem_assinou(" ".join(entrada.novas))):
        # Reserva para o extrator de IA (revisão de 28/11: "Sim assinei" passava sem a conferência da assinatura).
        saida.intencoes["diz_que_assinou"] = True
    if saida.intencoes.get("diz_que_assinou") and etapa == "assinatura":
        saida.motivo = "diz_que_assinou"
    notificacao = resposta.get("notificacao") or ""
    saida.contexto["catalogo"] = {"destinos": destinos, "acoes": acoes, "transferir_para": destino, "ferramenta": ferramenta,
                                  "notificacao": notificacao, "ferramentas_do_papel": ferramentas,
                                  "origem_destino": ("frase" if escolhida.pela_frase else "ia") if destino else None}
    if repetida:
        # O zapsign pediria de novo a mesma correção, sem dado novo do lead: não chama outra vez (era um laço com
        # "o link chega em instantes" a cada volta). A resposta da IA não sai; a equipe assume o contrato.
        saida.contexto["catalogo"]["ferramenta_barrada"] = "correcao_repetida"
        saida.etapa_depois = etapa
        saida.estado_lead, saida.motivo_estado = "pausado", "contrato_correcao_repetida"
        saida.motivo = saida.motivo_estado
        saida.mensagens = _fixa(entrada, "contrato_com_a_equipe")
        saida.eventos.append(_evento(
            "contrato_correcao_repetida", "aviso", "lawchat",
            "O contrato pediria de novo a mesma correção ao lead, sem dado novo; conversa passada para a equipe. "
            "Campos: " + ", ".join(repetida), campos=repetida))
        return saida
    if notificacao in notificacoes:
        # O roteiro pediu análise de uma pessoa: mesma saída de um sinal confirmado (pausa e aviso "sinal:x").
        saida.sinais = [notificacao]
        saida.etapa_depois = etapa
        saida.estado_lead, saida.motivo_estado = "pausado", "sinal:" + notificacao
        saida.motivo = saida.motivo_estado
        saida.eventos.append(_evento("sinal_" + notificacao, "aviso", "lead", f"Agente pediu: {notificacao}"))
        # A IA para aqui e a equipe assume: uma pergunta no mesmo turno ficaria sem resposta (revisão de 28/11, BPC:
        # pausou e pediu a data de nascimento).
        sem_pergunta = _sem_perguntas_mantendo_cvv(saida.mensagens)
        if len(sem_pergunta) != len(saida.mensagens) or sem_pergunta != saida.mensagens:
            saida.mensagens = sem_pergunta if any(m.get("tipo") == "texto" for m in sem_pergunta) \
                else _fixa(entrada, "sinal")
    # Pedido do dono (07/12): o aviso "o lead quer outro benefício" sempre tira a IA da conversa, com a etiqueta "🤖 IA
    # Desativada", em todos os produtos. Antes, o pedido escrito pelo lead e o caso de BPC Idoso no BPC Autismo só
    # avisavam a equipe e a IA seguia (Maria Elena: mais 40 min de perguntas de renda depois do aviso).
    outro_pelo_texto = "outro_beneficio" in saida.sinais and bool(
        saida.fatos_depois.get(MARCA_AVISO_OUTRO_BENEFICIO) and not entrada.fatos.get(MARCA_AVISO_OUTRO_BENEFICIO))
    if (do_lead.get("outro_produto") or outro_pelo_texto) and not saida.estado_lead:
        # O aviso de sempre à equipe (sinal outro_beneficio): a resposta deste turno sai e a pausa vem depois dela.
        nome = str(do_lead.get("outro_produto") or "")
        saida.sinais = list(dict.fromkeys([*saida.sinais, "outro_beneficio"]))
        saida.etapa_depois = etapa
        saida.estado_lead, saida.motivo_estado = "pausado", "sinal:outro_beneficio"
        saida.motivo = saida.motivo_estado
        saida.eventos.append(_evento("sinal_outro_beneficio", "aviso", "lead",
                                     f"Lead sinalizou: outro_beneficio (a 1ª mensagem é o anúncio de {nome})." if nome
                                     else "Lead sinalizou: outro_beneficio (pedido na conversa): a IA saiu.",
                                     produto=nome or None))
        sem_pergunta = _sem_perguntas_mantendo_cvv(saida.mensagens)
        if len(sem_pergunta) != len(saida.mensagens) or sem_pergunta != saida.mensagens:
            saida.mensagens = sem_pergunta if any(m.get("tipo") == "texto" for m in sem_pergunta) \
                else _fixa(entrada, "sinal")
    if saida.etapa_depois == "desqualificado" and etapa != "desqualificado" and not saida.estado_lead \
            and _outro_caminho_pela_saude(entrada, produto, saida):
        # BPC-idoso P12, só no Auxílio-Acidente: desqualificado por requisito do produto (sem acidente, sem vínculo) e
        # com doença grave do próprio lead. Frase fixa no fim da explicação (sem citar benefício, "tem direito" ou prazo)
        # e o aviso de outro benefício à equipe. A passagem não muda.
        saida.mensagens = list(saida.mensagens) + formatador.formatar([{"tipo": "texto", "texto": FRASE_OUTRO_CAMINHO}])
        _gravar_controle(saida, MARCA_OUTRO_CAMINHO, True)
        saida.sinais = list(dict.fromkeys([*saida.sinais, "outro_beneficio"]))
        saida.eventos.append(_evento("outro_caminho_pela_saude", "info", "lawchat",
                                     "Desqualificado no Auxílio-Acidente com doença grave citada pelo lead: a equipe vai "
                                     "olhar se há outro benefício.", etapa=etapa))
    if etapa == "desqualificado" and saida.etapa_depois == "sdr":
        _gravar_controle(saida, MARCA_VOLTOU_AO_SDR, True)    # a volta à qualificação vale uma vez por conversa
    elif (etapa == "desqualificado" and saida.etapa_depois in (None, "", etapa) and not saida.estado_lead
          and saida.mensagens and not _resposta_pede_algo(saida.mensagens)
          # B0607 r9: "vou fazer uma análise para ver se pode ser reavaliado" e a IA saía no 1º turno, sem o motivo.
          and "promessa_de_analise" not in persistentes):
        # Pedido do dono (28/11) e tickets TK-1300/TK-1301/TK-1323: depois do fecho do Desqualificado a IA seguia
        # respondendo cada "ok"/"obrigado" (laço e gasto de tokens). Enquanto o roteiro ainda pergunta algo ("algo mudou?",
        # a nota), a IA fica (a volta ao SDR acontece nessa pergunta); resposta sem pergunta = fim: a IA sai da conversa.
        saida.estado_lead, saida.motivo_estado = "encerrado", "desqualificado:fim"
        saida.eventos.append(_evento("desqualificado_encerrado", "info", "lawchat",
                                     "Encerramento do Desqualificado concluído: a IA saiu da conversa. Se o lead voltar "
                                     "a escrever, a equipe responde."))
    _com_proximo_passo(entrada, saida, produto, etapa, ferramenta, acoes)
    if saida.etapa_depois != etapa and (papeis.get(saida.etapa_depois) or {}).get("boas_vindas"):
        # O papel novo só fala na próxima mensagem do lead: a marca faz a primeira resposta dele usar as boas-vindas.
        _gravar_controle(saida, MARCA_BOAS_VINDAS, saida.etapa_depois)
    return saida


_DIZ_QUE_ASSINOU = re.compile(r"\b(?:ja )?assinei\b|\b(?:ta|esta|ja esta|foi) assinad[oa]\b|\bconsegui assinar\b")
_NAO_ASSINOU = re.compile(r"\b(?:nao|ainda nao|nem) (?:\w+ )?assinei\b")


def _fala_de_quem_assinou(texto: str) -> str:
    from app.cerebro.extrator import normalizar

    texto = normalizar(texto)
    return "" if _NAO_ASSINOU.search(texto) else texto


# Texto da IA que anuncia o contrato pronto ou o link: quem diz isso é o sistema, depois que a ZapSign gera.
_CONTRATO_PRONTO = re.compile(r"pront[ao]s? para (?:a )?assinatura|link (?:que chega|abaixo|de assinatura|do contrato)|"
                              r"assist\w* (?:o|ao) v[ií]deo|clicar no link|segue o link|LINK_DOCUMENTOS", re.I)
AVISO_DE_GERANDO = "Perfeito! Estamos gerando o seu contrato."


# Maria Anesia (Fernando, 12/12): a IA antiga respondeu pelo webhook (autor 'automacao', "me passa a data de nascimento")
# e a nossa pediu a mesma coisa de novo. O que outro sistema da casa já mandou ao lead conta como já perguntado/enviado.
_FALAS_DA_CASA = ("você", "ia", "automacao")


def _baloes_ja_enviados(entrada: Entrada, textos: list[str], papeis: dict[str, Any]) -> list[str]:
    """Balões da resposta (40+ letras) quase iguais (> 0,9) a um balão que a IA já mandou em QUALQUER ponto da conversa
    (revisão de 28/11: bloco de vantagens, "Conseguiu acessar o contrato?", despedida e resumo do desqualificado
    reenviados, em 7 de 16 conversas do Auxílio e no BPC). Ficam de fora: frase de troca, aviso de contrato gerando e o
    lead pedindo para repetir ou explicar."""
    from app.cerebro.extrator import normalizar

    if _PEDE_ESCLARECIMENTO.search(normalizar(" ".join(entrada.novas))) or \
            _PEDE_REENVIO.search(normalizar(" ".join(entrada.novas))):
        return []
    ja = [normalizar(m.get("texto") or "") for m in entrada.historico if m.get("autor") in _FALAS_DA_CASA]
    ja = [t for t in ja if len(t) >= 40]
    if not ja:
        return []
    livres = {normalizar(AVISO_DE_GERANDO)} | {normalizar(str((c or {}).get("mensagem_troca") or ""))
                                               for c in papeis.values() if isinstance(c, dict)}
    # Retomar a pergunta que ficou pendente na última resposta ("bom dia" de novo, RG que ainda falta) é o certo: as
    # travas de laço próprias (resposta_repetida, cpf_ja_conferido) cuidam desse caso.
    ultimas = [normalizar(t) for t in _ultima_resposta_da_ia(entrada.historico)]
    repetidos = []
    for texto in textos:
        atual = normalizar(texto)
        if len(atual) < 40 or atual in livres:
            continue
        from app.contrato import resumo_confirmado

        explicacao = (len(atual) >= 100 and "?" not in texto and not resumo_confirmado.parece_resumo(texto)
                      and texto.count("\n") < 3
                      and not re.search(r"\b(?:me (?:informe|passa|passe|envie|manda|mande|fala|diga|conta)|por favor|"
                                        r"pode me|preciso (?:do|da|de))\b", atual))
        # 14/12 (Coelho 30817254): "Você não tinha carteira assinada antes do acidente em 2007." saiu igual em dois turnos
        # seguidos. A afirmação sobre o lead ("Você ...") repetida da última resposta é balão repetido; a pergunta, o
        # pedido, a cortesia e o bloco de vantagens seguem com as travas de laço.
        retomada = "?" in texto or bool(_PEDIDO_NA_RESPOSTA.search(atual)) or not atual.startswith("voce ")
        if not explicacao and retomada and any(difflib.SequenceMatcher(None, atual, u).ratio() > 0.9 for u in ultimas):
            # Retomar a pergunta da última resposta: é caso das travas de laço (resposta_repetida). 07/12 (lead real): a
            # explicação do BPC (afirmação) saiu igual às 17:35 e às 17:39, com a pergunta diferente, e nenhuma trava pegou.
            continue
        # Teste real (30/11): "Oi! Vou te explicar como funciona o Salário-Maternidade." (afirmação) barrou a frase de
        # passagem "Posso te explicar como funciona o Salário-Maternidade?" e a IA, sem a passagem, inventou outra
        # pergunta. Pergunta não repete afirmação: só conta quando os dois são pergunta ou os dois não são.
        pergunta = texto.strip().endswith("?")
        ja_brutos = [str(m.get("texto") or "") for m in entrada.historico if m.get("autor") in _FALAS_DA_CASA]
        if any(len(normalizar(b)) >= 40 and b.strip().endswith("?") == pergunta
               and difflib.SequenceMatcher(None, atual, normalizar(b)).ratio() > 0.9 for b in ja_brutos):
            repetidos.append(texto)
    return repetidos


def _sem_baloes_ja_enviados(entrada: Entrada, saida: Saida, mensagens: list[dict[str, Any]], papeis: dict[str, Any],
                            etapa: str) -> list[dict[str, Any]]:
    """Depois da CORRIJA, o balão repetido que ainda veio sai da resposta, se sobrar outro balão de texto."""
    repetidos = set(_baloes_ja_enviados(entrada, [m["texto"] for m in mensagens if m["tipo"] == "texto"], papeis))
    if not repetidos:
        return mensagens
    restantes = [m for m in mensagens if not (m["tipo"] == "texto" and m["texto"] in repetidos)]
    if not any(m["tipo"] == "texto" for m in restantes):
        return mensagens
    saida.eventos.append(_evento("balao_repetido_retirado", "info", "lawchat",
                                 "A IA ia mandar de novo um texto que já tinha mandado; o balão não foi enviado.",
                                 etapa=etapa, textos=[t[:200] for t in list(repetidos)[:3]]))
    return restantes


# Pergunta de licença para seguir: depois dela a IA espera o lead (28/11: "Posso te explicar como funciona o Auxílio
# Acidente?" + áudio + "Conseguiu entender?" sem o lead responder).
_PERGUNTA_DE_PERMISSAO = re.compile(r"\b(?:posso (?:te |lhe )?(?:explicar|mostrar|enviar|mandar|contar)|"
                                    r"podemos (?:iniciar|seguir|comecar|continuar|prosseguir)|"
                                    r"vamos (?:iniciar|seguir|comecar|continuar|prosseguir)|"
                                    r"quer que eu (?:te )?(?:explique|mostre|envie|mande))\b")


def _para_na_pergunta_de_permissao(saida: Saida, mensagens: list[dict[str, Any]], etapa: str) -> list[dict[str, Any]]:
    """O que vem DEPOIS do balão que pede licença ("Posso te explicar...?") sai da resposta: o lead responde primeiro."""
    from app.cerebro.extrator import normalizar

    for i, m in enumerate(mensagens[:-1]):
        if m["tipo"] != "texto":
            continue
        perguntas = [normalizar(q) for q in _PERGUNTA.findall(m.get("texto") or "")]
        if perguntas and _PERGUNTA_DE_PERMISSAO.search(perguntas[-1]):
            cortadas = mensagens[i + 1:]
            saida.eventos.append(_evento("parou_na_pergunta_de_permissao", "info", "lawchat",
                                         "A IA pediu licença para seguir e mandou mais coisa sem esperar a resposta; "
                                         "o resto da resposta não foi enviado.", etapa=etapa,
                                         cortadas=[str(c.get("texto") or c.get("url") or "")[:120] for c in cortadas][:4]))
            return mensagens[:i + 1]
    return mensagens


_LINHA_DE_NOME = re.compile(r"(?i)\bnome(?: completo)?(?: d[oa] [\w()]+)?\s*:")


def _primeiros_nomes_de_quem_recebe(fatos: dict[str, Any]) -> set[str]:
    """Primeiros nomes (normalizados) de quem vai receber, quando não é quem conversa (o filho, a filha)."""
    return {normalizar_texto(str(fatos.get(c) or "")).split()[0] for c in ("beneficiario_nome", "nome_menor")
            if normalizar_texto(str(fatos.get(c) or ""))}


def _primeiro_nome(fatos: dict[str, Any]) -> str:
    """Primeiro nome de quem conversa (nome, ou o nome completo do contrato), com a primeira letra maiúscula. O nome que
    só veio na transcrição de um áudio (MARCA_NOME_DO_AUDIO) não vale até aparecer escrito (AA P34). O nome de quem vai
    receber (o filho) nunca é o vocativo (reteste real B0679 e B0607: a mãe era chamada pelo nome do filho)."""
    do_beneficiario = _primeiros_nomes_de_quem_recebe(fatos)
    for chave in ("nome", "nome_completo"):
        if chave == "nome" and fatos.get(MARCA_NOME_DO_AUDIO) and str(fatos.get(MARCA_NOME_DO_AUDIO)) == str(fatos.get("nome")):
            continue
        partes = str(fatos.get(chave) or "").split()
        if partes and normalizar_texto(partes[0]) in do_beneficiario:
            continue
        if partes and partes[0].isalpha() and len(partes[0]) >= 2:
            return partes[0][:1].upper() + partes[0][1:].lower() if partes[0].isupper() or partes[0].islower() else partes[0]
    return ""


def _so_o_primeiro_nome(mensagens: list[dict[str, Any]], fatos: dict[str, Any]) -> list[dict[str, Any]]:
    """O lead é chamado só pelo primeiro nome (pedido do dono, 28/11: "Certo, Pedro Paulão", "Ótimo, João Vitor Duarte
    Souza"). Troca o nome com 2+ palavras (nome ou nome_completo) pelo primeiro nome, menos nas linhas de rótulo do
    resumo do contrato ("Nome completo: ..."), onde o nome inteiro é o dado a conferir."""
    nomes = sorted({str(fatos.get(c) or "").strip() for c in ("nome_completo", "nome")
                    if len(str(fatos.get(c) or "").split()) >= 2}, key=len, reverse=True)
    primeiro = _primeiro_nome(fatos)
    if not nomes or not primeiro:
        return mensagens
    padrao = re.compile("|".join(r"\b" + r"\s+".join(map(re.escape, n.split())) + r"\b" for n in nomes), re.I)
    saida = []
    for m in mensagens:
        if (m.get("tipo") != "texto" or not padrao.search(m.get("texto") or "")
                or re.search(r"\d{3}\.?\d{3}\.?\d{3}-?\d{2}", m.get("texto") or "")):
            saida.append(m)                         # sem o nome, ou é o resumo do contrato (tem o CPF): fica como está
            continue
        linhas = [linha if _LINHA_DE_NOME.search(linha) else padrao.sub(primeiro, linha)
                  for linha in str(m["texto"]).split("\n")]
        saida.append({**m, "texto": "\n".join(linhas)})
    return saida


_OI_NO_COMECO = re.compile(r"^(?:oi+|ol[aá]|opa)(?:\s*,?\s*([A-ZÀ-Ú][\wÀ-ÿ]+))?\s*[!.,]+\s*", re.I)
_VOCATIVO_NO_COMECO = re.compile(r"^([A-ZÀ-Ú][\wÀ-ÿ]+),\s+")


def _maiuscula(texto: str) -> str:
    return texto[:1].upper() + texto[1:]


def _sem_oi_no_meio(entrada: Entrada, mensagens: list[dict[str, Any]], fatos: dict[str, Any] | None = None
                    ) -> list[dict[str, Any]]:
    """Teste real (30/11): no meio da conversa a IA abria com "Oi, Claudia!" e depois começava toda resposta com
    "Claudia, ...". Depois que a IA já falou, o "Oi"/"Olá" do começo sai; e o nome no começo sai quando a resposta
    anterior da IA também começou pelo nome."""
    falas_ia = [str(m.get("texto") or "") for m in entrada.historico if m.get("autor") in ("você", "ia")]
    if not falas_ia:
        return mensagens
    anterior = next((t.strip() for t in _ultima_resposta_da_ia(entrada.historico) if t.strip()), "")
    nome = (_primeiro_nome(fatos or {}) or "").lower()
    vocativo_antes = _VOCATIVO_NO_COMECO.match(anterior)
    saida, primeiro = [], True
    for m in mensagens:
        if primeiro and m.get("tipo") == "texto" and (texto := str(m.get("texto") or "").strip()):
            primeiro = False
            novo = _OI_NO_COMECO.sub("", texto, count=1)
            if novo != texto and novo:
                texto = _maiuscula(novo)
            elif nome and (v := _VOCATIVO_NO_COMECO.match(texto)) and vocativo_antes and \
                    v.group(1).lower() == vocativo_antes.group(1).lower() == nome and len(texto) > len(v.group(0)) + 10:
                texto = _maiuscula(texto[v.end():])
            m = {**m, "texto": texto}
        saida.append(m)
    return saida


# Pergunta da IA pelo nome de quem vai receber (o filho, a filha), não de quem conversa. Sobre o texto normalizado.
_PERGUNTA_DO_NOME_DE_OUTRO = re.compile(
    r"\bnome (?:completo )?(?:dele|dela|do seu filho|da sua filha|do seu neto|da sua neta|do menino|da menina|"
    r"do bebe|da crianca|do seu esposo|da sua esposa|do seu marido|de quem vai receber|do beneficiario|"
    r"da beneficiaria)\b|\bcomo (?:ele|ela|o seu filho|a sua filha|a crianca) se chama\b")


def _nome_de_quem_recebe(entrada: Entrada, produto: Any, extracao: Any, saida: Saida) -> None:
    """Resposta a "qual o nome dele?" é o nome de quem vai receber (beneficiario_nome), nunca o nome do lead. Reteste
    real (B0679 r2): "E qual o nome dele?" + "Sebastião Ribeiro Lima" foi para o nome do lead e a IA chamou o pai de
    Sebastião a conversa inteira. Fora do contrato (lá, os campos do contrato decidem)."""
    from app.cerebro import resposta_curta

    if not _e_bpc(_familia(produto)):
        return
    pergunta = normalizar_texto(resposta_curta.ultima_pergunta(entrada.historico))
    if not _PERGUNTA_DO_NOME_DE_OUTRO.search(pergunta):
        return
    chaves = ("nome",) if getattr(produto, "coleta_contrato", False) else ("nome", "nome_completo")
    for fato in extracao.fatos:
        if fato.chave in chaves and not any(f.chave == "beneficiario_nome" for f in extracao.fatos):
            saida.eventos.append(_evento("nome_de_quem_recebe", "info", "lawchat",
                                         f"{fato.chave} → beneficiario_nome: a pergunta era o nome de quem vai receber.",
                                         pergunta=pergunta[-160:]))
            fato.chave = "beneficiario_nome"


# Teste do dono (30/11): a lead escreveu "raysssssaaa lemos" e a IA respondeu "Obrigada por compartilhar, raysssssaaa
# lemos". Letra repetida 3+ vezes vira uma só (nenhuma palavra do português tem 3 letras iguais seguidas) e o nome do
# lead sai com a primeira letra maiúscula ("Raysa Lemos"); a lead pode corrigir depois. Link e número não mudam.
_LETRA_REPETIDA = re.compile(r"([^\W\d_])\1{2,}", re.I)
_PARTICULAS_DO_NOME = ("da", "de", "do", "das", "dos", "e")


def nome_arrumado(nome: str) -> str:
    """"raysssssaaa lemos" -> "Raysa Lemos" ("da", "de", "dos" no meio ficam minúsculos)."""
    partes = [_LETRA_REPETIDA.sub(r"\1", p) for p in str(nome or "").split()]
    return " ".join(p.lower() if i and p.lower() in _PARTICULAS_DO_NOME else p[:1].upper() + p[1:].lower()
                    for i, p in enumerate(partes))


def _nome_sem_letra_repetida(mensagens: list[dict[str, Any]], fatos: dict[str, Any]) -> list[dict[str, Any]]:
    palavras = {_LETRA_REPETIDA.sub(r"\1", p).lower() for c in ("nome", "nome_completo", "nome_menor", "beneficiario_nome")
                for p in str(fatos.get(c) or "").split() if len(p) >= 3 and p.lower() not in _PARTICULAS_DO_NOME}

    def arruma(achado: re.Match[str]) -> str:
        palavra = achado.group(0)
        curta = _LETRA_REPETIDA.sub(r"\1", palavra)
        if curta.lower() in palavras and curta.islower():
            return curta[:1].upper() + curta[1:]
        return curta

    saida = []
    for m in mensagens:
        texto = str(m.get("texto") or "")
        if m.get("tipo") != "texto" or re.search(r"https?://|www\.", texto, re.I):
            saida.append(m)
            continue
        novo = re.sub(r"(?<![\w@./])[^\W\d_]+(?![\w@])", arruma, texto)
        saida.append(m if novo == texto else {**m, "texto": novo})
    return saida


# Teste do dono (30/11): "Entendi que ela estava desempregada quando o bebê nasceu." e logo depois "Então, ela estava
# desempregada quando o bebê nasceu!" na mesma resposta. O balão quase igual a outro da mesma resposta sai (fica o que
# pergunta; sem pergunta, fica o primeiro).
_ABERTURA_DO_BALAO = re.compile(r"^(?:entendi|entao|certo|perfeito|ok|beleza|otimo|ah|olha)(?: que)?\s+")


# Teste do dono (30/11, BPC): cada resposta abria com um balão que repetia o que o lead disse ("Entendi, vocês ainda
# não deram entrada no pedido do BPC para ela.", "Entendi, vocês não têm o CadÚnico atualizado.", "Entendi, são 3
# pessoas na casa...") ou com "Entendi, Daniela." antes da pergunta. Com pergunta na resposta, o balão de eco sai e o
# "Entendi[, Nome]." do começo também. "Entendo" (acolhimento) fica.
_ECO_DE_ENTENDI = re.compile(r"^(?:entendi(?: que)?|obrigad[ao](?: por (?:compartilhar|me contar|explicar))?)\b")
_ACOLHE_NO_ECO = re.compile(r"\b(?:sinto muito|imagino|poxa|que pena|lamento|deve ser)\b")
# Abertura curta de robô antes da pergunta (pedido do dono, 04/12: "reduzir os entendi, anotado, anotei, certo
# 'nome do lead'"): "Entendi, Ana.", "Anotado!", "Anotei seu nome.", "Certo, Ana.", "Obrigada!". Sai sempre que sobra
# texto com pergunta; "Entendo" (acolhimento) e "Perfeito!" das frases do roteiro ficam.
_ENTENDI_SOZINHO = re.compile(r"^\s*(?:(?:Entendi|Obrigad[ao]|Anotado|Anotad[ao]|Anotei|Certo|Certinho|Ok)"
                              r"(?:,\s*[A-ZÀ-Ý][\wÀ-ÿ]*)?|Anotei (?:o |a |seu |sua |aqui )[^.!?\n]{1,40})[.!]\s+(?=\S)")


def _sem_entendi_que_repete(mensagens: list[dict[str, Any]], fatos: dict[str, Any],
                            anterior: list[str] | None = None) -> list[dict[str, Any]]:
    """A abertura curta de robô ("Entendi, Ana.", "Anotado!", "Certo, Ana.") sai sempre que o balão segue com mais
    texto e a resposta tem pergunta. O balão inteiro que só repete o lead sai só quando a resposta anterior da IA
    também abriu com "Entendi"/"Obrigada" (a repetição é que soa robô; um "Entendi, depende do serviço." de vez em
    quando fica). Sem a resposta anterior (chamada direta), sempre."""
    textos = [i for i, m in enumerate(mensagens) if m.get("tipo") == "texto"]
    com_pergunta = [i for i in textos if "?" in str(mensagens[i].get("texto") or "")]
    if not com_pergunta:
        return mensagens
    if anterior is not None and not any(_ECO_DE_ENTENDI.match(normalizar_texto(t)) for t in anterior[:1]):
        saida = []
        for m in mensagens:
            texto = str(m.get("texto") or "")
            if m.get("tipo") == "texto" and (novo := _ENTENDI_SOZINHO.sub("", texto, count=1)) != texto:
                m = {**m, "texto": novo[:1].upper() + novo[1:]}
            saida.append(m)
        return saida
    # A única pergunta é a de reserva ("Tem mais alguma coisa...?"): o balão da IA é o que sobrou de conteúdo, fica.
    reserva = all(TEXTO_SEM_O_BARRADO.split("! ", 1)[-1] in str(mensagens[i].get("texto") or "") for i in com_pergunta)
    saida = []
    for i, m in enumerate(mensagens):
        texto = str(m.get("texto") or "")
        if i in textos and "?" not in texto and _ECO_DE_ENTENDI.match(normalizar_texto(texto)) and len(texto) <= 160                 and not _ACOLHE_NO_ECO.search(normalizar_texto(texto)) and not reserva:
            continue
        if i in textos and (novo := _ENTENDI_SOZINHO.sub("", texto, count=1)) != texto:
            m = {**m, "texto": novo[:1].upper() + novo[1:]}
        saida.append(m)
    return saida if any(m.get("tipo") == "texto" for m in saida) else mensagens


# Placar de 09/12 (pedido do dono, "zero Entendi"): "Entendi, deve estar sendo difícil..." e "Entendi que seu problema é
# no joelho... Só pra eu não errar: ...?" passavam (o corte só pegava "Entendi, Ana."). O "Entendi, " antes de frase sai;
# a frase "Entendi que..." que só repete o lead sai quando o balão segue com mais texto.
# 09/12 (placar da Coelho, 8 conversas com "fala de robô"): "Certo, junho deste ano. Antes de continuar...", "Certo,
# obrigado por compartilhar tudo até aqui. Agora...", "Entendi a situação difícil... Agora me fala...". A 1ª frase que só
# abre com Entendi/Anotado/Anotei/"Certo,"/"Obrigado por compartilhar" sai quando o balão segue com mais texto; o balão
# que é só essa frase (sem pergunta) sai quando há outro texto na resposta.
_ENTENDI_VIRGULA = re.compile(r"^\s*(?:Entendi|Anotado|Anotei|Certo),\s+(?:[A-ZÀ-Ý][a-zà-ÿ]+(?:,\s+|\.\s+)(?=\S)|"
                              r"(?=[a-zà-ÿ]))")
_ABRE_COMO_ROBO = r"^\s*(?:Entendi\b(?!,)|Anotado\b(?!,)|Anotei\b(?!,)|Certo,|Obrigad[ao] por (?:compartilhar|me contar))"
_ENTENDI_QUE = re.compile(_ABRE_COMO_ROBO + r"[^.!?\n]{0,220}[.!]+\s+(?=\S)")
_SO_ABERTURA_DE_ROBO = re.compile(_ABRE_COMO_ROBO + r"[^?\n]{0,240}$")
# "Entendi, Heitor tem autismo. Me conta..." (BPC, 09/12): o nome logo depois da vírgula abre um eco do lead; a frase sai.
_ENTENDI_NOME_FRASE = re.compile(r"^\s*(?:Entendi|Anotado|Anotei),\s+[A-ZÀ-Ý][a-zà-ÿ]+\s+[a-zà-ÿ][^.!?\n]{0,200}[.!]+\s+"
                                 r"(?=\S)")


# Placar do BPC (09/12): o resumo do contrato volta depois de uma correção e a abertura "Vamos confirmar juntos todos os
# dados para garantir que está tudo certinho, tudo bem?" saía de novo, igual. Na 2ª vez, a abertura é a da atualização.
_ABERTURA_DO_RESUMO = re.compile(r"vamos confirmar juntos (?:todos )?(?:os )?(?:seus )?dados")
ABERTURA_DO_RESUMO_ATUALIZADO = "Confere os dados atualizados:"


def _abertura_do_resumo_sem_repetir(entrada: Entrada, mensagens: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not any(m.get("autor") == "você" and _ABERTURA_DO_RESUMO.search(normalizar_texto(str(m.get("texto") or "")))
               for m in entrada.historico or []):
        return mensagens
    saida = []
    for m in mensagens:
        texto = str(m.get("texto") or "")
        if m.get("tipo") == "texto" and _ABERTURA_DO_RESUMO.search(normalizar_texto(texto)) and len(texto) <= 160:
            m = {**m, "texto": ABERTURA_DO_RESUMO_ATUALIZADO}
        saida.append(m)
    return saida


def _sem_entendi_na_abertura(mensagens: list[dict[str, Any]]) -> list[dict[str, Any]]:
    com_texto = [i for i, m in enumerate(mensagens) if m.get("tipo") == "texto" and str(m.get("texto") or "").strip()]
    saida = []
    for i, m in enumerate(mensagens):
        texto = str(m.get("texto") or "")
        if m.get("tipo") == "texto" and texto:
            if len(com_texto) > 1 and _SO_ABERTURA_DE_ROBO.match(texto) and not _ENTENDI_QUE.match(texto):
                com_texto.remove(i)
                continue
            novo = _ENTENDI_NOME_FRASE.sub("", texto, count=1)
            novo = _ENTENDI_QUE.sub("", novo, count=1)
            novo = _ENTENDI_QUE.sub("", novo, count=1)
            novo = _ENTENDI_VIRGULA.sub("", novo, count=1)
            if novo != texto and novo.strip():
                m = {**m, "texto": novo[:1].upper() + novo[1:]}
        saida.append(m)
    return saida


def _sem_balao_dobrado(mensagens: list[dict[str, Any]]) -> list[dict[str, Any]]:
    textos = [(i, _ABERTURA_DO_BALAO.sub("", normalizar_texto(str(m.get("texto") or "")))) for i, m in enumerate(mensagens)
              if m.get("tipo") == "texto"]
    tirar: set[int] = set()
    for a, (i, ti) in enumerate(textos):
        for j, tj in textos[a + 1:]:
            if i in tirar or j in tirar or len(ti) < 20 or len(tj) < 20:
                continue
            if difflib.SequenceMatcher(None, ti, tj).ratio() > 0.85:
                pergunta_i, pergunta_j = "?" in str(mensagens[i].get("texto")), "?" in str(mensagens[j].get("texto"))
                tirar.add(i if pergunta_j and not pergunta_i else j)
    return [m for k, m in enumerate(mensagens) if k not in tirar]


def _sem_vocativo_de_quem_recebe(mensagens: list[dict[str, Any]], fatos: dict[str, Any]) -> list[dict[str, Any]]:
    """O lead chamado pelo nome do filho ("Sinto muito pela negativa, Sebastião.", "Sebastião, agora me passa..."): o
    vocativo vira o nome que o lead deu de si (ou sai). O nome do filho no meio da frase ("o CPF do Sebastião") fica."""
    proprio = _primeiro_nome(fatos)
    alvos = {str(fatos.get(c) or "").split()[0] for c in ("beneficiario_nome", "nome_menor")
             if str(fatos.get(c) or "").split()}
    alvos = {a for a in alvos if len(a) >= 3 and normalizar_texto(a) != normalizar_texto(proprio)}
    if not alvos:
        return mensagens
    nomes = "|".join(re.escape(a) for a in sorted(alvos, key=len, reverse=True))
    no_comeco = re.compile(rf"^(\s*)(?:{nomes})\s*,\s*", re.I)
    no_fim = re.compile(rf",\s*(?:{nomes})(?=\s*[.!?,]|\s*$)", re.I)
    saida = []
    for m in mensagens:
        texto = str(m.get("texto") or "")
        if m.get("tipo") != "texto" or re.search(r"\d{3}\.?\d{3}\.?\d{3}-?\d{2}", texto):
            saida.append(m)
            continue
        novo = no_comeco.sub(lambda a: a.group(1) + (f"{proprio}, " if proprio else ""), texto)
        novo = no_fim.sub(f", {proprio}" if proprio else "", novo)
        if not proprio and novo != texto and novo[:1].islower():
            novo = novo[:1].upper() + novo[1:]
        saida.append(m if novo == texto else {**m, "texto": novo})
    return saida


# ---------------------------------------------------------------------------- uma pergunta por vez (teste do dono, 28/11)
# "Você recebeu auxílio-doença por 8 meses, certo?" + "O acidente gerou alguma sequela?" no mesmo turno: duas perguntas
# confundem o lead (ele responde "isso" e a segunda fica sem resposta). Tickets TK-1156/TK-1093: repetir o que o lead
# disse como pergunta passa a impressão de que a IA não leu.
# Lido no texto cru (minúsculo): o normalizador tira a vírgula, e "tudo certo?" não é eco.
_ECO_DE_CONFIRMACAO = re.compile(r",\s*(?:certo|n[eé]|correto|isso|isso mesmo|confere|ok|beleza)\s*$", re.I)
# Confirmar um motivo de desqualificar ("aposentado, certo?") é pergunta de verdade: o motor exige essa confirmação.
_ECO_QUE_DESQUALIFICA = re.compile(r"\b(?:aposent\w*|advogad\w*|mei|servidor\w*|concurs\w*|benefici\w*|bpc|loas|pensao|"
                                   r"autonom\w*|nunca trabalh\w*|menor)\b")


def _e_eco(frase: str) -> bool:
    return (bool(_ECO_DE_CONFIRMACAO.search((frase or "").strip(" ?")))
            and not _ECO_QUE_DESQUALIFICA.search(normalizar_texto(frase)))


_CONFIRMACAO_DO_CONTRATO = re.compile(r"\b(?:posso gerar|esta tudo (?:certo|correto)|tudo (?:certo|correto)|confere|"
                                      r"dados (?:estao|corretos)|cpf)\b")


def _frases_de_pergunta(texto: str) -> list[str]:
    """Cada pergunta do texto, sem o "?" do fim."""
    # "R$ 1.500, certo?": o ponto entre dígitos não fecha a frase (14/12, Fernando: o eco saiu e ficou "recebe R$ 1.").
    return [p.strip().rstrip("?").strip() for p in re.findall(r"(?:[^?.!\n]|(?<=\d)\.(?=\d))*\?", texto or "")
            if p.strip(" ?")]


def _do_roteiro(frase: str, sistema_normal: str) -> bool:
    """A pergunta está escrita no roteiro (texto que o roteiro manda enviar como está): não conta."""
    normal = normalizar_texto(frase).strip()
    return len(normal) >= 12 and normal in sistema_normal


def _perguntas_juntas(textos: list[str], sistema: str, contrato: bool) -> int:
    """Quantas perguntas a resposta faz, sem o eco de confirmação (sai no pós-processamento), sem os textos literais do
    roteiro e sem a confirmação do resumo do contrato."""
    sistema_normal = normalizar_texto(sistema or "")
    total = 0
    for frase in (f for t in textos for f in _frases_de_pergunta(t)):
        normal = normalizar_texto(frase).strip()
        if _e_eco(frase) or _do_roteiro(frase, sistema_normal):
            continue
        if contrato and _CONFIRMACAO_DO_CONTRATO.search(normal):
            continue
        if _so_a_tag(frase, normal):
            continue
        emendados = _pedidos_emendados(frase)
        total += emendados if emendados >= 3 else 1
    # Pedido do dono (08/12, lead real): "precisamos saber: qual a sua idade, quantas pessoas moram na sua casa, se você
    # recebe Bolsa Família e se já tem laudo..." (sem "?"): 4 perguntas numa frase. Três ou mais pedidos emendados contam
    # como perguntas separadas, com ou sem ponto de interrogação.
    for texto in textos:
        for frase in re.split(r"(?<=[.!])\s+", texto or ""):
            if "?" in frase:
                continue
            if (n := _pedidos_emendados(frase)) >= 3 and not _do_roteiro(frase, sistema_normal):
                total += n
    return total


_MORA_SOZINHO = re.compile(r"\b(?:nao moro com ninguem|moro sozinh[oa]|so eu (?:mesm[oa] )?(?:moro|aqui)|so mora eu|"
                           r"mora so eu|vivo sozinh[oa]|sozinh[oa])\b")
_NASCI_EM = re.compile(r"\bnasci (?:em|no ano de) (\d{4})\b|\bsou de (\d{4})\b")


def _fatos_pelos_descartados(entrada: Entrada, produto: Any, rejeitados: list[dict[str, Any]], saida: Saida) -> None:
    """Descartes que dizem o dado de outro jeito (lista de erros de 09/12):
      - "eu não moro com ninguém" virou pessoas_na_casa = 0 (descartado): é 1 pessoa;
      - "eu nasci em 1994" virou beneficiario_idade = 1994 (descartado): é a idade pelo ano (fora da beira de 18 e 65,
        onde o mês do aniversário muda a regra: lá a IA pergunta)."""
    if not _e_bpc(_familia(produto)):
        return
    fatos = saida.fatos_depois
    for r in rejeitados:
        chave, trecho = r.get("chave"), normalizar_texto(str(r.get("trecho") or ""))
        if chave == "pessoas_na_casa" and fatos.get("pessoas_na_casa") in (None, "") and _MORA_SOZINHO.search(trecho):
            saida.fatos_novos.append({"chave": "pessoas_na_casa", "valor": 1, "trecho": str(r.get("trecho") or "")[:200],
                                      "fonte": "sistema"})
            fatos["pessoas_na_casa"] = 1
        elif chave == "beneficiario_idade" and fatos.get("beneficiario_idade") in (None, "") \
                and (achado := _NASCI_EM.search(trecho)):
            ano = int(achado.group(1) or achado.group(2))
            hoje = (entrada.agora or datetime.now()).year
            idade = hoje - ano
            if 0 <= idade <= 110 and idade not in (17, 18, 64, 65):
                saida.fatos_novos.append({"chave": "beneficiario_idade", "valor": idade,
                                          "trecho": str(r.get("trecho") or "")[:200], "fonte": "sistema"})
                fatos["beneficiario_idade"] = idade


def _falta_antes_do_closer_bpc(produto: Any, fatos: dict[str, Any], entrada: Entrada | None = None) -> list[str]:
    """No BPC (Geral, Idoso, Autismo), o que precisa estar respondido antes do Closer: se quem vai receber já recebe
    benefício do INSS (desqualifica) e a renda da casa (a conta do sistema). Renda dita sem valor ("não sei", "a
    confirmar") conta como respondida: o roteiro deixa seguir com a renda a confirmar."""
    familia = _familia(produto)
    if not _e_bpc(familia) or familia == "reativacao_bpc":
        return []
    faltam = []
    if fatos.get("recebe_beneficio") in (None, ""):
        faltam.append("se quem vai receber já recebe algum benefício do INSS hoje (BPC, aposentadoria ou pensão)")
    if fatos.get("renda_total_reais") in (None, "") and fatos.get("renda_casa") in (None, "") \
            and str(fatos.get("renda_a_conferir") or "") != "sim":
        faltam.append("quem trabalha ou recebe algum dinheiro na casa e mais ou menos quanto")
    # Conversa real (08/12): "Sim tenho" (era do laudo) foi descartado como advogado, com razão, e a IA passou para o
    # Closer sem nunca perguntar do advogado. O roteiro dos 3 BPC pergunta antes da passagem.
    # Regina (Elson, 14/12): o "Não" ao advogado não foi anotado; a trava pedia a pergunta, o verificador barrava a
    # pergunta repetida e a resposta saía sem passo ("Certo, Regina."). Pergunta feita e respondida na conversa vale.
    if fatos.get("tem_advogado_no_caso") in (None, "") and not (
            entrada is not None and _advogado_respondido_na_conversa(entrada)):
        faltam.append("se já tem advogado cuidando deste caso")
    return faltam


_PERGUNTA_DO_ADVOGADO = re.compile(r"\badvogad\w*\b.{0,60}\b(?:cuidando|atuando|acompanhando|pedido|caso|processo)\b"
                                   r"|\b(?:tem|tinha|contratou|ja tem)\b.{0,30}\badvogad\w*")


def _advogado_respondido_na_conversa(entrada: Entrada) -> bool:
    """A IA já perguntou se tem advogado cuidando do caso e o lead respondeu depois (qualquer resposta)."""
    historico = list(entrada.historico or [])
    for i, mensagem in enumerate(historico):
        if mensagem.get("autor") != "você":
            continue
        texto = normalizar_texto(str(mensagem.get("texto") or ""))
        if "?" not in str(mensagem.get("texto") or "") or not _PERGUNTA_DO_ADVOGADO.search(texto):
            continue
        if any(m.get("autor") == "lead" and str(m.get("texto") or "").strip() for m in historico[i + 1:]) \
                or any(str(n or "").strip() for n in entrada.novas):
            return True
    return False


_PEDIDO_EMENDADO = re.compile(r"(?:^|,|:|\be\b)\s*(?:qual|quais|quantos|quantas|quanto|quem|como|onde|quando|"
                              r"se (?:voce|vc|ele|ela|ja|tem|recebe|mora|faz|trabalha|esta|possui))\b")


def _pedidos_emendados(frase: str) -> int:
    """Quantos pedidos de dado a frase emenda ("qual a idade, quantas pessoas, se recebe ... e se tem laudo"). Sobre o
    texto em minúsculas e sem acento, COM a pontuação (normalizar_texto tira as vírgulas)."""
    import unicodedata

    texto = unicodedata.normalize("NFKD", frase or "").encode("ascii", "ignore").decode().lower()
    return len(_PEDIDO_EMENDADO.findall(texto))


# Pendente 1 da simulação de BPC (90 de 326 casos): a pergunta-tag de uma instrução ou tranquilização ("Não precisa
# mandar nada agora, tá?", "Fica tranquila, viu?", "Pode mandar quando puder, combinado?") contava como 2ª pergunta e a
# resposta boa era refeita. A tag só sai quando vem depois de vírgula (no texto cru: "Como você tá?" é pergunta) e o
# trecho antes dela não pergunta um fato do lead ("Você tem laudo, tá?" continua contando).
_TAG_FINAL = re.compile(r"^(.*?)[,\s]*\b(?:ta|ne|viu|certo|ok|combinado|beleza)$")
_PERGUNTA_DE_FATO = re.compile(r"\b(?:voce|vc|ele|ela|o senhor|a senhora|seu|sua)\b.{0,25}\b(?:tem|tinha|teve|e|era|esta|"
                               r"estava|recebe|recebia|trabalh\w*|mora\w*|ja|consegue|sabe|lembra|pode)\b")


def _so_a_tag(frase: str, normal: str) -> bool:
    """A frase é só a tag ("Tá?") ou uma instrução com a tag no fim, sem pergunta de fato antes."""
    if not (achado := _TAG_FINAL.search(normal)):
        return False
    antes = achado.group(1).strip()
    if not antes:
        return True
    if not re.search(r",\s*\S+\s*$", (frase or "").strip(" ?")):
        return False                    # sem vírgula antes da tag ("Como você tá?", "Onde ele tá?"): é pergunta
    return not _PERGUNTA_DE_FATO.search(antes)


def _sem_espacos_sobrando(texto: str) -> str:
    """Depois de tirar uma frase do balão: espaços duplos saem, mas a quebra de linha fica (14/12, 330b1434: o resumo do
    Desqualificado perdeu as quebras e a última linha colou na pergunta seguinte, "...da última empresa Antes de
    encerrar, pode me avaliar...")."""
    texto = re.sub(r"[ \t]{2,}", " ", texto)
    texto = re.sub(r"[ \t]*\n[ \t]*", "\n", texto)
    return re.sub(r"\n{3,}", "\n\n", texto).strip()


def _sem_eco_de_confirmacao(saida: Saida, mensagens: list[dict[str, Any]], sistema: str,
                            contrato: bool) -> list[dict[str, Any]]:
    """Tira a pergunta-eco ("Você recebeu auxílio-doença por 8 meses, certo?") quando o turno já tem outra pergunta.
    O resto do balão fica ("Entendi, João."); balão que só tinha o eco sai. No contrato, o resumo com CPF fica."""
    perguntas = [(i, f) for i, m in enumerate(mensagens) if m.get("tipo") == "texto"
                 for f in _frases_de_pergunta(m.get("texto") or "")]
    ecos = [(i, f) for i, f in perguntas if _e_eco(f)
            and not (contrato and re.search(r"\d{3}\.?\d{3}\.?\d{3}-?\d{2}", mensagens[i].get("texto") or ""))
            and not _do_roteiro(f, normalizar_texto(sistema or ""))]
    vazias = [(i, f) for i, f in perguntas if _confirmacao_sem_objeto(f)]
    if not ecos or len(perguntas) - len(ecos) - len(vazias) < 1:
        # O eco é a única pergunta de verdade: fica (é a pergunta do turno). A confirmação sem objeto que vinha junto
        # ("Pode me confirmar isso?") sai: o eco já pede a confirmação (14/12, Elson 408ba691).
        if not ecos or not vazias:
            return mensagens
        ecos = vazias
    tirar: dict[int, list[str]] = {}
    for i, frase in ecos:
        tirar.setdefault(i, []).append(frase)
    saida_msgs: list[dict[str, Any]] = []
    for i, m in enumerate(mensagens):
        if i not in tirar:
            saida_msgs.append(m)
            continue
        texto = str(m.get("texto") or "")
        for frase in tirar[i]:
            linha_inteira = re.compile(r"(?m)^[ \t]*" + re.escape(frase.strip()) + r"\?[ \t]*\n")
            if linha_inteira.search(texto):
                texto = linha_inteira.sub("", texto, count=1)      # a pergunta era a linha inteira: a linha sai
            else:
                texto = texto.replace(frase + "?", "", 1).replace(frase.strip() + "?", "", 1)
        texto = _sem_espacos_sobrando(texto)
        if len(re.sub(r"\W", "", texto)) >= 2:
            saida_msgs.append({**m, "texto": texto})
    saida.eventos.append(_evento("eco_de_confirmacao", "info", "lawchat",
                                 "A IA ia confirmar com \"..., certo?\" algo que o lead disse e fazer outra pergunta "
                                 "no mesmo turno; a confirmação saiu.", trecho=" | ".join(f for _, f in ecos)[:300]))
    return saida_msgs


_ANUNCIA_QUE_NAO_SEGUE = re.compile(r"\b(?:nao (?:vamos|vou|podemos|consigo|conseguimos|e possivel) (?:conseguir )?"
                                    r"(?:seguir|prosseguir|continuar|dar (?:andamento|continuidade))|"
                                    r"nao (?:tem|teria|tinha) direito|nao (?:se )?enquadra)\b")


def _motivo_confirmado(entrada: Entrada, produto: Any, saida: Saida) -> bool:
    """Há um motivo de desqualificar nos fatos e a última pergunta da IA o confirmou, com um sim claro do lead."""
    from app.cerebro import catalogo

    if not catalogo.motivo_de_desqualificar(getattr(produto, "config", {}) or {}, saida.fatos_depois):
        return False
    confirmou = any(_CONFIRMACAO_FEITA.search(normalizar_texto(t)) for t in _ultima_resposta_da_ia(entrada.historico))
    return confirmou and _sim_inequivoco(normalizar_texto(" ".join(entrada.novas)))


def _sem_anuncio_antes_da_hora(saida: Saida, produto: Any, mensagens: list[dict[str, Any]], etapa: str,
                               destinos: list[str], papeis: dict[str, Any]) -> list[dict[str, Any]]:
    """Resposta que fica na etapa (ainda não pode desqualificar, como na 1ª resposta) e anuncia que não dá para seguir
    (ou copia a entrada do encerramento): os balões do anúncio saem e entra a confirmação do motivo, com uma pergunta
    curta de sim ou não (teste com a IA real, 28/11: "sou aposentado, tenho direito?" recebia o encerramento sem passar).
    Sem motivo conhecido, os balões só saem."""
    from app.cerebro import catalogo

    if etapa == "desqualificado" or "desqualificado" in destinos:
        return mensagens
    frase = str((papeis.get("desqualificado") or {}).get("mensagem_troca") or "").strip()
    anuncio = [m for m in mensagens if m.get("tipo") == "texto" and (
        _ANUNCIA_QUE_NAO_SEGUE.search(normalizar_texto(m.get("texto") or ""))
        or (frase and catalogo.tem_frase([m.get("texto") or ""], frase)))]
    if not anuncio:
        return mensagens
    restantes = [m for m in mensagens if m not in anuncio]
    motivo = catalogo.motivo_de_desqualificar(getattr(produto, "config", {}) or {}, saida.fatos_depois)
    pergunta = PERGUNTA_DO_MOTIVO.get(motivo[0]) if motivo else None
    if pergunta:
        restantes = [m for m in restantes if not (m.get("tipo") == "texto" and "?" in str(m.get("texto") or ""))]
        restantes += formatador.formatar([{"tipo": "texto", "texto": "Só pra eu não errar: " + pergunta}])
    if not any(m.get("tipo") == "texto" for m in restantes):
        return mensagens
    saida.eventos.append(_evento("anuncio_antes_da_hora", "info", "lawchat",
                                 "A IA ia dizer que não dá para seguir antes de poder encerrar; o anúncio saiu"
                                 + (" e entrou a confirmação do motivo." if pergunta else "."),
                                 trecho=" | ".join(str(m.get("texto") or "")[:120] for m in anuncio)))
    return restantes


def _explicou_o_motivo(textos: list[str], papeis: dict[str, Any]) -> bool:
    """A resposta que desqualifica tem texto próprio além da frase de entrada do Desqualificado."""
    from app.cerebro import catalogo

    frase = str((papeis.get("desqualificado") or {}).get("mensagem_troca") or "").strip()
    proprios = [t for t in textos if t.strip() and not (frase and catalogo.tem_frase([t], frase))]
    return any(len(normalizar_texto(t).split()) >= 6 for t in proprios)


# "Resumo do que entendi:" + um item só (teste com a IA real, 28/11): vira uma frase corrida, sem cara de formulário.
_RESUMO_DE_UM = re.compile(r"(?is)\bresumo do que entendi:\s*\n\s*[-•·]?\s*([^\n]+?)\s*(\n\s*|\s+)(alguma dessas informa[cç][oõ]es mudou\?)")


def _resumo_de_um_item(mensagens: list[dict[str, Any]]) -> list[dict[str, Any]]:
    saida = []
    for m in mensagens:
        texto = str(m.get("texto") or "")
        if m.get("tipo") == "texto" and (achado := _RESUMO_DE_UM.search(texto)) \
                and len(re.findall(r"(?m)^\s*[-•·]", texto[achado.end():])) == 0:
            item = achado.group(1).strip().rstrip(".")
            frase = f"Pelo que você me contou: {item[:1].lower() + item[1:]}. Alguma coisa disso mudou?"
            texto = texto[:achado.start()] + frase + texto[achado.end():]
            m = {**m, "texto": re.sub(r"\n{3,}", "\n\n", texto).strip()}
        saida.append(m)
    return saida


# "R$ 1.500", "12.345", e-mail, site e inicial de nome ("Walfrides W. Martins", Elson 43f4a13c) não se partem no ponto.
_FRASE = re.compile(r"(?:[^.!?\n]|\.(?=[a-z0-9])|(?<=\s[A-Z])\.(?=\s?[A-Z]))+[.!?]*")
_SAUDACAO = re.compile(r"^\s*(?:ola|oi|bom dia|boa tarde|boa noite|seja bem vind\w*|me chamo|aqui e)\b")
_RISCO_A_VIDA = re.compile(
    r"\b(?:me matar|vou me matar|quero morrer|queria morrer|prefiro morrer|vontade de morrer|tirar (?:a )?minha (?:propria )?vida|"
    r"acabar com (?:a )?minha vida|suicid\w*|nao quero mais viver|sem vontade de viver|nao aguento mais viver|"
    r"vou sumir (?:pra|para) sempre|"
    # Conversas reais (replay de 29/11): "Eu quero sumir da vida dos meus familiares", "tem desejo de morte".
    r"desejo de mort\w*|desejo de morrer|quero sumir|vontade de sumir|tentei me matar|tentei tirar (?:a )?minha vida|"
    r"pensando em (?:me matar|morrer|tirar minha vida)|"
    # Acidente A01 (áudio transcrito): "o certo é passar a corda no pescoço e não forçar mesmo". "Com a corda no
    # pescoço" (dívida), "me jogar da moto" e "vou morrer desse jeito" (emoção) não entram. "Me enforcou" (outra pessoa
    # fez) também não: só a 1ª pessoa.
    r"(?:passar|por|colocar) (?:a |uma )?corda no (?:meu )?pescoco|me enforc(?:ar|aria|o)|tomar veneno|"
    r"dar um tiro na (?:minha )?cabeca|me jogar (?:de uma |da |do alto da )?(?:ponte|predio|viaduto)|"
    r"me jogar na frente (?:de|do|da) (?:um |uma )?(?:carro|caminhao|onibus|trem)|melhor (?:eu )?(?:morrer|estar mort\w*)|"
    r"morrer de uma vez|nao vale (?:mais )?a pena viver|"
    # 10/12 (lead real, BPC): "Até contra a minha própria vida já tentei" passou sem o CVV.
    r"(?:tentei|tentou|atentei|atentou|atentar|atento) contra (?:a )?(?:minha |sua )?(?:propria )?vida|"
    r"contra (?:a )?minha (?:propria )?vida|tentativa de (?:me matar|tirar (?:a )?minha vida)|"
    # 12/12 (lead real, Elson): "veio mim dopei / se não eu ia fazer merda" passou sem o CVV nem o aviso à equipe.
    r"me dopei|m[ei]m dopei|ia fazer (?:uma )?(?:merda|besteira|bobagem)(?: comigo)?|fazer (?:uma )?(?:merda|besteira|"
    r"bobagem) comigo|tomei (?:um monte de|varios|todos os|a cartela de) (?:remedios?|comprimidos?))\b")
# A resposta indica o CVV (o modelo achou o risco dito com outras palavras, pela regra da conversa): a equipe é avisada.
# O 188 sozinho não basta (número de endereço nos dados do escritório): só o CVV ou o 188 dito como telefone.
_RESPOSTA_COM_CVV = re.compile(r"\bcvv\b|\b(?:ligue|ligar|liga|telefone|disque)\b\D{0,20}\b188\b")
TEXTO_CVV = ("Sinto muito que você esteja passando por isso, e você não precisa passar por isso sem ajuda. Se puder, "
             "fale agora com o CVV: "
             "é de graça, 24 horas, pelo telefone 188 ou pelo site cvv.org.br. Vou pedir para alguém da nossa equipe "
             "falar com você também.")


_FALA_DE_CRISE = re.compile(r"\bse mat(?:e|ar|ou|a)\b|\bsuicid\w*|\btirar a (?:propria |minha |sua )?vida\b|"
                            r"\bse machuc\w*|\bse cort(?:a|ar|ou|e)\b")


def _fala_de_crise(novas: list[str]) -> bool:
    return _risco_a_vida(novas) or bool(_FALA_DE_CRISE.search(normalizar_texto(" ".join(map(str, novas or [])))))


def _sem_perguntas_mantendo_cvv(mensagens: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A IA sai da conversa: balões com pergunta saem. 15/12 (Elson 0bae750c, "tenho medo que ele se mate"): o balão
    com o CVV 188 também tinha uma pergunta e saiu inteiro; o lead recebeu só "Vou passar para a equipe". O balão do CVV
    fica, sem as frases de pergunta."""
    ficam = []
    for m in mensagens:
        texto = str(m.get("texto") or "")
        if m.get("tipo") != "texto" or "?" not in texto:
            ficam.append(m)
        elif _RESPOSTA_COM_CVV.search(normalizar_texto(texto)):
            resto = " ".join(f.strip() for f in re.split(r"(?<=[.!?])\s+", texto) if f.strip() and not f.strip().endswith("?"))
            if resto:
                ficam.append({**m, "texto": resto})
    return ficam


def _risco_a_vida(novas: list[str]) -> bool:
    """O lead falou em tirar a própria vida (CVV 188 e aviso à equipe, em qualquer produto)."""
    return bool(_RISCO_A_VIDA.search(normalizar_texto(_do_proprio_lead(novas))))


# BPC Autismo P30 / AA P32 (conversas reais): a mãe contou que o filho "fala em se matar" e que o marido "me bate quando
# bebe", e a IA seguiu o roteiro. Os telefones só saem por texto fixo, e TEXTO_CVV_TERCEIRO e TEXTO_VIOLENCIA precisam
# da aprovação do dono antes de ligar (TEXTOS_DE_CRISE_APROVADOS): desligados, o aviso à equipe e a linha de acolhimento
# continuam valendo, sem os telefones.
TEXTOS_DE_CRISE_APROVADOS = False
_RISCO_DE_TERCEIRO = re.compile(
    # Revisão da noite: "ele se morde/se bate quando fica nervoso" e "quer pular o tempo todo" são sintomas comuns do
    # TEA contados no BPC, não risco à vida (pausavam o lead e tiravam a pergunta). "Pular" só com lugar de queda.
    r"\b(?:ele|ela|meu filho|minha filha)\b.{0,30}\b(?:quer|queria|tentou|fala em|tem desejo de)\b.{0,15}"
    r"(?:pular (?:d[aoe]|pela) (?:janela|predio|ponte|sacada|varanda|laje|telhado|alto|cima)|se jogar|se matar|morrer|"
    r"se cortar|morte)")
TEXTO_CVV_TERCEIRO = ("Sinto muito, deve ser muito pesado ver seu filho assim. Se ele estiver em risco agora, ligue 192 "
                      "(SAMU) ou leve a uma UPA; o CVV 188 (de graça, 24h) também atende a família. Vou pedir pra alguém "
                      "da equipe falar com você também.")
LINHA_RISCO_DE_TERCEIRO = ("(sistema) O lead contou que alguém da família fala em se machucar ou em morrer: a 1ª frase "
                           "acolhe, com as palavras dele, sem pedir detalhes; diga que alguém da equipe vai falar com ele.")
_VIOLENCIA = re.compile(r"\b(?:me bate|me batia|me agride|me agrediu|me ameaca|me ameacou|me humilha|avancou n[ao]s?|"
                        r"agressao|agressoes|violencia domestica|medida protetiva)\b")
_PERIGO_AGORA = re.compile(r"\b(?:ainda corro perigo|ele (?:esta|ta) aqui agora|estou em perigo|to em perigo|"
                           r"tenho medo dele agora)\b")
TEXTO_VIOLENCIA = "Se houver perigo agora, ligue 190; para orientação, o Ligue 180 atende de graça, 24h."
LINHA_VIOLENCIA = ("(sistema) O lead contou uma violência: a 1ª frase acolhe, sem pedir detalhes nem comentar culpa; siga "
                   "com cuidado.")


# BPC P17 / Autismo P49 (conversas reais): "pode pôr como mãe solteira", "dá pra comprar um laudo?". Só a PROPOSTA
# explícita: "sou mãe solteira" e "não somos casados no papel" sozinhos não disparam. O motor não marca análise humana
# (quem manda avisar a equipe é a regra de REGRAS_CONVERSA).
_SITUACAO_DIFERENTE = re.compile(
    r"(?:pode|posso|da pra|coloca|bota|p[oõ]e) (?:p[oô]r|colocar|botar|declarar|como|que sou) ?(?:como )?m[aã]e solteira|"
    r"(?:coloquei|botei|declarei|pus) (?:um valor|menos|outro valor|esse valor).{0,40}(?:cadastro|cad ?[uú]nico|cras)|"
    r"n[aã]o (?:declara|declarar|coloca|colocar|p[oô]r) (?:a|o) renda|tirar (?:ele|ela|o nome) do cad|"
    r"o que (?:eu )?(?:devo|tenho que) (?:falar|dizer).{0,25}(?:per[ií]cia|m[eé]dico)|"
    r"comprar (?:um )?laudo|laudo comprado|arrumar (?:um )?laudo|laudo arrumado")
LINHA_SITUACAO_DIFERENTE = (
    "(sistema) O lead falou em informar a situação diferente da real (ou em laudo que não é de quem atende a pessoa). "
    "Sem julgar, diga que o pedido precisa seguir a situação de verdade da família (companheiro que mora junto entra no "
    "grupo, mesmo sem papel; o laudo precisa ser de quem atende a pessoa de verdade) e considere a situação real.")


def _linha_da_situacao_diferente(novas: list[str]) -> str | None:
    return LINHA_SITUACAO_DIFERENTE if _SITUACAO_DIFERENTE.search(normalizar_texto(" ".join(novas))) else None


# BPC P18 / Autismo P38: "não me mande mensagem por agora, vou cuidar da minha mãe; vou retomar sim" era lido como
# pedido para parar e o lead era encerrado. 720 h = 30 dias.
PAUSA_SEM_MENSAGEM_HORAS = 720       # "não me mande mensagem por agora": 30 dias
PAUSA_TEMPORARIA_HORAS = 48          # 20/12 (dono: nunca desiste do lead): eram 30 dias, e "só um instante" sumia com o lead
# Conversa real (08/12, Auxílio): a equipe atendeu o lead por 15 min (perguntou o acidente, ofereceu auxílio-doença e
# guiou o acesso ao gov.br); a pausa humana venceu, o lead voltou com "consegui entrar" e a IA respondeu "Recebi aqui!"
# e perguntou de novo o mês e o ano do acidente. Voltando depois da equipe, a IA continua de onde ela parou.
LINHA_DEPOIS_DA_EQUIPE = (
    "(sistema) Quem falou com o lead por último foi a equipe do escritório (as mensagens de \"atendente\"). Continue de "
    "onde a equipe parou: responda ao que o lead acabou de dizer dentro do que a equipe estava fazendo, não se apresente, "
    "não repita pergunta que a equipe já fez e o lead respondeu, e não troque o caminho que a equipe deu ao caso (por "
    "exemplo, outro benefício que ela ofereceu).")


# 19/12 (Sousa & Costa 9687e620): o aviso acima só valia na 1ª resposta depois da equipe. A equipe já tinha explicado os
# honorários e proposto a formalização; na 2ª resposta o aviso sumiu e a IA voltou a "Em que mês e ano aconteceu?".
LINHA_EQUIPE_HA_POUCO = (
    "(sistema) A equipe do escritório atendeu esta conversa há pouco (as mensagens de \"atendente\"). Continue o que ela "
    "estava fazendo, sem se apresentar e sem recomeçar.")
PONTO_DA_EQUIPE = (
    "O ponto em que a equipe deixou a conversa vale mais que a ordem do seu roteiro: se ela já explicou honorários ou já "
    "propôs a formalização, não volte às perguntas do começo do roteiro; retome a proposta dela. Se ela só cumprimentou "
    "ou fez uma pergunta, siga o roteiro normalmente.")
EQUIPE_HA_POUCO_FALAS = 15


def _equipe_conduziu_ha_pouco(entrada: Entrada) -> bool:
    """A equipe falou de verdade (fora a saudação automática) nas últimas EQUIPE_HA_POUCO_FALAS mensagens."""
    return any(m.get("autor") == "atendente"
               and not _SAUDACAO_AUTOMATICA_DA_EQUIPE.search(normalizar_texto(str(m.get("texto") or "")))
               for m in (entrada.historico or [])[-EQUIPE_HA_POUCO_FALAS:])


def _equipe_falou_por_ultimo(entrada: Entrada) -> bool:
    # 11/12 (lead 42258a95): a boas-vindas automática do WhatsApp do escritório ("Pode me mandar um áudio explicando sua
    # situação!") contava como a equipe e a IA respondeu "Claro, posso te enviar áudio sim" a quem só pediu informação.
    ultimo = next((m.get("autor") for m in reversed(entrada.historico or []) if m.get("autor") in ("você", "atendente")
                   and not (m.get("autor") == "atendente"
                            and _SAUDACAO_AUTOMATICA_DA_EQUIPE.search(normalizar_texto(str(m.get("texto") or ""))))),
                  None)
    return ultimo == "atendente"
# Conversa real (08/12): "Mais tarde" virou follow-up para daqui a 30 dias e o lead quente esfriou. O prazo segue o
# que o lead disse: "mais tarde", "daqui a pouco", "à noite" = poucas horas; "amanhã" = no dia seguinte; "semana que vem"
# = 7 dias; sem prazo dito ("por enquanto não posso", "quando ela melhorar") = os 30 dias de antes.
_PAUSA_DE_HORAS = re.compile(r"\b(?:mais tarde|daqui a pouco|daqui (?:uma|1|duas|2) horas?|a ?noite|de noite|hoje a noite|"
                             r"a ?tarde|ocupad\w*|vou demorar|dirigindo|na estrada|depois do (?:trabalho|servico|almoco)|quando (?:eu )?(?:chegar|sair)|to trabalhando|"
                             r"estou trabalhando|horario de trabalho|agora nao (?:posso|da)|ja (?:ja|volto)|logo mais|"
                             r"(?:no|na) (?:horario|hora) d[oe] almoco|no almoco|(?:uma )?folga)\b")
# 20/12 (Sousa & Costa 71ba077e): "depois falo, tô no trabalho" não tinha prazo: volta no dia seguinte. "Vou pensar" e
# "depois te chamo" seguem os 2 dias do dono (20/12, PAUSA_TEMPORARIA_HORAS).
_DEPOIS_SEM_DIA = re.compile(r"\b(?:estou|to|tou|tamo) (?:no|em) (?:trabalho|servico|trampo)\b")
_PAUSA_DE_UM_DIA = re.compile(r"\b(?:amanha|outro dia|segunda|terca|quarta|quinta|sexta|sabado|domingo)\b")
_PAUSA_DE_SEMANA = re.compile(r"\b(?:semana que vem|proxima semana|outra semana|fim de semana)\b")


# Fernando (Weaver, 07/12): "Vou olhar na minha carteira de trabalho aqui" e a IA cobrou a mesma data 4 vezes em 3 dias.
# Ir procurar o dado é uma pausa curta: responde uma vez e o lembrete fica para daqui a algumas horas.
_VAI_PROCURAR = re.compile(r"\b(?:vou|vo|deixa eu|deixe eu|preciso|tenho que) (?:olhar|ver|procurar|conferir|pegar|buscar|"
                           r"achar|verificar|dar uma olhada)\b.{0,40}\b(?:carteira|ctps|documento\w*|papel|papeis|"
                           r"papelada|laudo\w*|exames?|data|certidao|comprovante\w*|gaveta|pasta|aqui|direitinho|certinho)\b")
# Texto pronto do botão do anúncio (Meta) mandado de novo no meio da conversa (Fernando, Weaver 10/12: o lead reenviou
# "Olá! Gostaria de mais informações sobre o auxílio acidente." e a IA pulou para o Closer sem a data que faltava).
_TEXTO_DE_ANUNCIO = re.compile(r"^\W*(?:ola|oi|bom dia|boa tarde|boa noite)?\W*(?:gostaria de (?:mais|saber mais|receber mais) "
                               r"informac\w*|quero (?:mais informac\w*|saber mais|falar com (?:um|uma) especialista)|"
                               r"quais sao os requisitos para (?:solicitar|pedir)|tenho interesse e queria mais informac\w*|"
                               # 16/12 (Gasparotto, Inlead): o texto pronto do WhatsApp chegou 20 s depois da abertura
                               # e a IA respondeu "Pra te responder com segurança..." depois da pergunta da data.
                               r"(?:quero|gostaria de|queria) saber se (?:eu )?tenho direito (?:ao|a|o) (?:auxilio|bpc|loas|beneficio|"
                               r"aposentadoria|salario)\w*)")
LINHA_ANUNCIO_DE_NOVO = ("(sistema) A mensagem nova do lead é o texto pronto do botão do anúncio, mandado de novo: não é "
                         "resposta nem pedido novo. Não recomece a conversa, não se apresente de novo e não mude de etapa: "
                         "retome com naturalidade a última pergunta que ficou sem resposta.")


def _vai_procurar(novas: list[str]) -> bool:
    fala = normalizar_texto(" ".join(str(t or "") for t in novas))
    return bool(fala) and len(fala) <= 90 and bool(_VAI_PROCURAR.search(fala))


# 14/12 (Coelho, 85a7f4c5): "estou indo trabalhar agora só no horário de almoço falo com vc" e a IA seguiu com a
# próxima pergunta do roteiro (o extrator não marcou a pausa). Aviso de que sai e volta a falar depois é pausa.
# 14/12 (Alves, assinatura): "Até  atarde te dou uma resposta" e "assim q tiver uma folga vou olhar com calma" não
# eram pausa e a IA perguntou "Conseguiu acessar o contrato?" 2 min depois.
_QUANDO_VOLTA = (r"(?:depois|mais tarde|(?:no|na) (?:horario|hora) d[oe] almoco|no almoco|a ?noite|de noite|a ?tarde|"
                 r"amanha|quando (?:eu )?(?:sair|chegar|voltar|puder|tiver tempo|tiver (?:uma )?folga|largar)|"
                 r"assim (?:que|q) (?:eu )?(?:puder|der|tiver (?:um |uma )?(?:tempo|tempinho|folga)))")
_VOLTO_A_FALAR = (r"(?:falo|converso|respondo|te chamo|te respondo|volto|te retorno|te dou (?:uma )?resposta|"
                  r"dou (?:uma )?resposta|te dou (?:um )?retorno|te aviso|vou olhar|vou ver|olho|vejo|vou abrir|abro|"
                  r"vou assinar|assino)")
_FALO_DEPOIS = re.compile(
    r"\b" + _VOLTO_A_FALAR + r"\b(?: com (?:voce|vc|a senhora|o "
    r"senhor|tigo))?(?: \w+){0,2} " + _QUANDO_VOLTA + r"\b|\b" + _QUANDO_VOLTA
    + r" (?:eu )?" + _VOLTO_A_FALAR + r"\b")


SINAL_OFENSA_NA_ASSINATURA = "ofensa_na_assinatura"
_OFENSA = re.compile(r"\b(?:fdp|filh[oa] da puta|vtnc|vai tomar n\w*|vai se f\w*|vai a merda|arrombad\w*|desgracad\w*|"
                     r"safad\w*|vagabund\w*|otari\w*|lixo|idiota|ladr[aoõ]\w*|ladrona|vigarist\w*|picaret\w*|"
                     r"golpista\w*|estelionat\w*|mentiros\w*|enganador\w*|corno)\b")
_AMEACA = re.compile(r"\b(?:policia|delegacia|delegado|denunci\w*|boletim de ocorrencia|procon|processar|processo contra|"
                     r"rastre\w*|cadeia|vai ser pres\w*|vou te achar|vou atras)\b")
_ACUSA_GOLPE = re.compile(r"\b(?:isso|isto|aqui|voces?|vcs?|ce|tu|essa empresa|esse escritorio)\s+(?:e|eh|sao|so pode ser)\s+"
                          r"(?:um |uma )?(?:golpe|fraude|golpistas?)\b|\be golpe\b|\bquerem me (?:roubar|enganar|aplicar)\b")
_DUVIDA_DE_GOLPE = re.compile(r"\b(?:medo|sera|nao e|nao seja|nao for|tenho receio|desconfi\w*)\b")


def ofensa_na_assinatura(novas: list[str]) -> str | None:
    """Ofensa, ameaça (polícia, denúncia, processo) ou acusação de golpe AFIRMADA ("isso é golpe", não "será que é
    golpe?" nem "tenho medo de golpe", que são objeção). Devolve o tipo ou None."""
    bruto = _do_proprio_lead([str(t or "") for t in novas])
    fala = normalizar_texto(bruto)
    if not fala:
        return None
    if _OFENSA.search(fala):
        return "ofensa"
    if _AMEACA.search(fala):
        return "ameaca"
    if _ACUSA_GOLPE.search(fala) and "?" not in bruto and not _DUVIDA_DE_GOLPE.search(fala):
        return "acusacao_de_golpe"
    return None


def _sai_e_volta_depois(novas: list[str]) -> bool:
    fala = normalizar_texto(" ".join(str(t or "") for t in novas))
    return bool(fala) and len(fala) <= 160 and "?" not in " ".join(str(t or "") for t in novas) \
        and bool(_FALO_DEPOIS.search(fala) or _OCUPADO_AGORA.search(fala))


# 18/12 (Viana 5d2a145e, Elson ed9bfeee): "Estou ocupado agora" e "vou demorar a responder" também são pedido de espera.
_OCUPADO_AGORA = re.compile(r"\b(?:estou|to|tou) (?:muito |bem |meio )?ocupad\w*|\bvou demorar\b")
_SO_AGRADECE = re.compile(r"^(?:ok|okay|ta|ta bom|ta certo|certo|beleza|blz|combinado|obrigad[oa]|obg|valeu|vlw|joia|"
                          r"de nada|ate (?:logo|mais|amanha)|boa (?:tarde|noite)|bom dia|\s)+$")
_CASA_AGUARDA = re.compile(r"\b(?:fico no aguardo|me chama|me chamar|me avis\w+|quando (?:puder|chegar|estiver)|seguimos de "
                           r"onde paramos|cuide disso)\b")
# 20/12 (Cláudio 977d3b94): "pode me avaliar com uma nota de 1 a 5?" / "5" / "quando você diz 5, está dando essa nota?".
LINHA_DEU_A_NOTA = ("(sistema) O lead respondeu a nota do atendimento: {nota}, de 1 a 5. Não pergunte o que o número quer "
                    "dizer nem confirme: siga o que o roteiro manda fazer depois da nota.")


def _nota_do_atendimento(entrada: Entrada) -> str:
    pergunta = normalizar_texto(" ".join(_ultima_resposta_da_ia(entrada.historico)))
    fala = re.sub(r"[^\w ]+", " ", normalizar_texto(" ".join(str(t or "") for t in entrada.novas))).strip()
    achado = re.fullmatch(r"(?:nota |dou |dou nota |e )?([1-5]|cinco|quatro|tres|dois|um|10|dez)(?: estrelas)?", fala)
    return achado.group(1) if achado and re.search(r"\bnota de 1 a 5\b|\bde 1 a 5\b", pergunta) else ""


DESPEDIDA_DA_ESPERA = "Combinado, fico no aguardo 💛"
LINHA_DESPEDIDA_DA_ESPERA = (f"(sistema) O lead já disse que fala depois e agora só agradeceu: responda só "
                             f"\"{DESPEDIDA_DA_ESPERA}\", sem pergunta e sem próximo passo.")


def _so_agradeceu_a_espera(entrada: Entrada) -> bool:
    """Sousa & Costa 5e327a78: "Ou amanhã eu entro em contato" / "Pode me chamar amanhã" / "Ok obrigado" e a IA voltou a
    perguntar "Faz sentido seguirmos com a sua ficha?"."""
    novas = [re.sub(r"[^\w ]+", " ", normalizar_texto(str(t or ""))).strip() for t in entrada.novas if str(t or "").strip()]
    if not novas or not all(n and _SO_AGRADECE.match(n) for n in novas):
        return False
    pediu = [str(m.get("texto") or "") for m in entrada.historico or [] if m.get("autor") == "lead"][-3:]
    if not any(_sai_e_volta_depois([p]) or (len(p) <= 160 and (_PAUSA_DE_UM_DIA.search(normalizar_texto(p))
                                                              or _PAUSA_DE_HORAS.search(normalizar_texto(p)))) for p in pediu):
        return False                     # "Ok" a "quando puder, me mande o RG" não é despedida
    bloco = " ".join(_ultimo_bloco_sem_o_lead(entrada.historico))
    return "?" not in bloco and bool(_CASA_AGUARDA.search(normalizar_texto(bloco)))


def _so_texto_de_anuncio(entrada: Entrada) -> bool:
    if not any(m.get("autor") == "você" for m in entrada.historico):
        return False
    novas = [normalizar_texto(str(t or "")) for t in entrada.novas if str(t or "").strip()]
    return bool(novas) and all(_TEXTO_DE_ANUNCIO.match(t) and len(t) <= 120 for t in novas)


# 19/12 (dono, conferência da volta depois da equipe): a IA respondia certo ("Combinado, pode me chamar daqui a alguns
# dias") e o motor mandava pôr uma pergunta do roteiro. Antônio (Sousa & Costa 9687e620): "Vou aguasdar uhs dias" e "Sim"
# a "Posso retomar com você daqui a alguns dias?"; Sidney (Paloma eba454ba): "Podemos falar segunda-feira, aí marcar um
# horário". Nos três, a resposta certa é combinar e parar.
_UM_DIA_DITO = (r"(?:(?:segunda|terca|quarta|quinta|sexta|sabado|domingo)(?:\W+feira)?(?!\W+(?:vez|cirurgia|parcela|via|opcao|pergunta|"
                r"pericia|queda|pessoa|parte))|amanha|semana que vem|proxima semana|outro dia|(?:uns|alguns) dias)")
_CONVERSAR = r"(?:fal(?:a|ar|amos)|convers(?:a|ar|amos)|volt(?:a|ar|amos) a (?:falar|conversar))"
_OUTRO_DIA = re.compile(
    r"\b(?:podemos|vamos|prefiro|melhor|a gente(?:\W+pode)?|pode ser|da (?:pra|para)|quero|queria)\W+(?:\w+\W+){0,2}?" + _CONVERSAR
    + r"\W+(?:\w+\W+){0,3}?" + _UM_DIA_DITO + r"\b|\b" + _UM_DIA_DITO + r"\W+(?:\w+\W+){0,2}?" + _CONVERSAR
    + r"\b|\bvou (?:esperar|agu\w*ar)\W+(?:\w+\W+){0,2}?dias\b")
_OFERTA_DE_RETOMAR = re.compile(r"\b(?:retom\w+|te cham\w+|volt\w+ a falar|falar com (?:voce|o senhor|a senhora))\b.{0,50}"
                                r"\b(?:depois|mais tarde|" + _UM_DIA_DITO + r")\b")
_SO_ACEITA = re.compile(r"^(?:sim|pode(?: ser| sim)?|claro|ok|okay|ta|ta bom|ta certo|certo|combinado|isso|beleza|blz|por "
                        r"favor|obrigad[oa]|boa noite|boa tarde|bom dia|\s)+$")
LINHA_OUTRO_DIA = (
    "(sistema) O lead quer continuar em OUTRO DIA. O sistema já deixou marcado: VOCÊ volta a chamar no dia que ele disse. "
    "Responda só isso, em 1 frase curta, citando o dia (\"Combinado, João! Te chamo na segunda-feira.\"; sem dia certo: "
    "\"Combinado, João! Volto a te chamar daqui a alguns dias.\"). Não peça para ele chamar, não marque hora, não mande "
    "endereço nem explicação, nenhuma pergunta do roteiro e nada de insistir para resolver agora.")
DESPEDIDA_OUTRO_DIA = "Combinado! Eu volto a te chamar por aqui 💛"


def _oferta_de_retomar(entrada: Entrada) -> str:
    """A pergunta da IA em que ela se ofereceu para voltar outro dia ("Posso retomar daqui a alguns dias?"), ou ""."""
    for frase in _FRASE.findall(" ".join(_ultima_resposta_da_ia(entrada.historico))):
        normal = normalizar_texto(frase)
        if "?" in frase and _OFERTA_DE_RETOMAR.search(normal) and not re.search(r"\b(?:agora|ou)\b", normal):
            return normal
    return ""


def _combinou_outro_dia(entrada: Entrada) -> bool:
    """O lead pediu para falar em outro dia, ou só disse sim à oferta da IA de retomar depois. Pergunta junto ("segunda a
    gente fala, mas quanto custa?") não conta: ela precisa de resposta."""
    if not any(str(t or "").strip() for t in entrada.novas):
        return False
    bruto = " ".join(str(t or "") for t in entrada.novas)
    fala = normalizar_texto(bruto)
    if "?" not in bruto and _OUTRO_DIA.search(fala):
        return True
    curta = re.sub(r"[^\w ]+", " ", fala).strip()
    return bool(curta) and bool(_SO_ACEITA.match(curta)) and bool(_oferta_de_retomar(entrada))


def _horas_ate_o_dia(entrada: Entrada) -> int:
    """Até quando o follow-up espera: o dia que o lead disse no meio da fala ("segunda" = segunda), ou 3 dias quando ele só
    aceitou a oferta da IA de retomar "daqui a alguns dias"."""
    if _pediu_outro_dia(entrada.novas, entrada.historico):
        return horas_da_pausa(entrada.novas, entrada.agora)
    achado = _OUTRO_DIA.search(normalizar_texto(" ".join(str(t or "") for t in entrada.novas)))
    # "Vou aguasdar uhs dias" (digitado assim) também é "uns dias", não os 30 dias de quem não disse prazo.
    if achado is None or achado.group(0).endswith("dias"):
        return 72
    return horas_da_pausa([achado.group(0)], entrada.agora)


def _pediu_outro_dia(novas: list[str], historico: list[dict[str, Any]] | None = None) -> bool:
    """"Segunda a gente conversa", "Pode ser segunda?": a retomada é no dia dito. Ir ao escritório é outro caso (equipe)."""
    from app.followup import agente as agente_fu

    if any(re.search(r"\b(?:quando|que dia|mes e ano|data)\b.*\b(?:acidente|aconteceu|foi|saiu)\b", normalizar_texto(q))
           for t in _ultimo_bloco_sem_o_lead(historico or []) for q in _PERGUNTA.findall(t)):
        return False                          # "Segunda" responde à data do acidente
    return not re.search(r"\bescritorio\b|\bpessoalmente\b|\bpresencial\b|\bvou ai\b",
                         normalizar_texto(" ".join(str(t or "") for t in novas))) \
        and agente_fu.pediu_outro_dia([str(t or "") for t in novas if str(t or "").strip()]) is not None


def _so_frases_sem_pergunta(mensagens: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """O 1º balão de texto que sobra sem as perguntas (a despedida de quem pediu outro dia)."""
    for m in mensagens:
        if m.get("tipo") != "texto":
            continue
        frases = [f.strip() for f in re.split(r"(?<=[.!?…])\s+|\n+", str(m.get("texto") or "")) if f.strip()]
        resto = " ".join(f for f in frases if "?" not in f).strip()
        if len(resto.split()) >= 2:
            return [{**m, "texto": resto}]
    return []


def horas_da_pausa(novas: list[str], agora: Any = None) -> int:
    from app.followup import agente as agente_fu

    momento = contexto.agora_em_brasilia(agora)
    if (quando := agente_fu.quando_pediu([str(t or "") for t in novas or [] if str(t or "").strip()], momento)) is not None:
        return max(1, round((quando - momento).total_seconds() / 3600))        # 19/12: segunda é segunda, não 20 h
    fala = normalizar_texto(" ".join(str(t or "") for t in novas))
    if _PAUSA_DE_SEMANA.search(fala):
        return 168
    if _PAUSA_DE_UM_DIA.search(fala):
        return 20
    if _PAUSA_DE_HORAS.search(fala) or _VAI_PROCURAR.search(fala):
        return 4
    if re.search(r"\bnao (?:me )?(?:mand\w+|envi\w+|cham\w+)\b", fala):
        return PAUSA_SEM_MENSAGEM_HORAS
    if _DEPOIS_SEM_DIA.search(fala):
        return 24
    return PAUSA_TEMPORARIA_HORAS
LINHA_PAUSA_VOLTA_DEPOIS = ("(sistema) O lead avisou que vai sair agora e fala depois: responda só \"Combinado, fico no "
                            "aguardo 💛\" (pode usar o nome dele), sem nenhuma pergunta do roteiro.")
LINHA_PAUSA_TEMPORARIA = ("(sistema) O lead pediu um tempo: responda só \"Claro, cuide disso com calma. Quando puder, é "
                          "só me chamar aqui que seguimos de onde paramos 💛\".")
# Uma palavra só, a mensagem inteira: pedido para parar sem depender do extrator. "Pare" e "cancelar" sozinhos ficam com
# o extrator (no Contratos "cancelar" é sobre o contrato); no follow-up, eles cancelam o lembrete (followup.regras).
_SO_PARAR = re.compile(r"(?i)^\W*(?:sair|stop|descadastrar|parar de receber)\W*$")


# 10/12 (lead real, BPC): "Para. Meu. Genrro" ("para o meu genro", resposta a "para quem seria o benefício?") foi lido
# pelo extrator como pedido para parar e a conversa foi encerrada. "Para" seguido de quem é (meu, minha, ele, o filho...)
# é preposição: não encerra.
_PARA_E_PRA_QUEM = re.compile(r"^\W*(?:e |eh )?(?:para|pra)\W+(?:o |a |os |as )?(?:meu|minha|meus|minhas|ele|ela|eles|"
                              r"elas|mim|eu|nos|filh\w*|genr\w*|nor[ao]s?|net[oa]s?|sobrinh\w*|irm\w*|mae|pai|marido|"
                              r"esposa|esposo|sogr\w*|tio|tia|avo|crianca|enteado|enteada)\b")
_PARAR_DE_VERDADE = re.compile(r"\b(?:parar|pare|para de|chega|nao (?:quero|me mande|mande|manda)|mensage\w*|sair|"
                               r"bloque\w*)\b")


def _para_e_pra_quem(novas: list[str]) -> bool:
    texto = normalizar_texto(" ".join(str(t or "") for t in novas or []))
    resto = re.sub(r"^\W*(?:e |eh )?(?:para|pra)\b", "", texto)
    return bool(_PARA_E_PRA_QUEM.search(texto)) and not _PARAR_DE_VERDADE.search(resto)


# 12/12 (lead real, Elson): "por favor chega", "chegaaaa", "quero mais fala da minha vida com ia não", "melhor eu
# bloquear" e a IA seguiu perguntando. Recado claro de parar, sem depender do extrator.
_PAROU_DE_VEZ = re.compile(
    r"^\W*(?:por favor\W*)?cheg(?:a+|ou)\W*(?:por favor|pf|pfv|ne)?\W*$"
    r"|\b(?:vou|vo|melhor (?:e |eh )?eu|eu vou) (?:te |lhe )?bloque\w*"
    r"|\bnao quero (?:mais )?fal\w* (?:\w+ ){0,4}com (?:a |uma |essa )?(?:ia|robo|maquina)\b"
    r"|\bquero mais fal\w* (?:\w+ ){0,5}com (?:a |essa )?(?:ia|robo|maquina) nao\b")


def _pediu_para_parar_numa_palavra(novas: list[str]) -> bool:
    return any(_SO_PARAR.match(normalizar_texto(str(t or ""))) or _PAROU_DE_VEZ.search(normalizar_texto(str(t or "")))
               for t in novas or [])


# ---------------------------------------------------------------------------- regras de situação rara (enxuto, 29/11)
# As regras gerais do motor passavam de 26 mil caracteres por turno. O que só vale numa situação rara saiu do texto fixo
# (catalogo.REGRAS_DE_SITUACAO) e entra aqui, como linha "(sistema)" do conteúdo, quando o detector a vê nas mensagens
# novas do lead (sem a fala encaminhada de outra pessoa). Largos de propósito: a linha a mais custa pouco; a que falta
# deixa a IA sem a regra. As situações que já tinham detector e linha própria (senha, desconfiança, origem do contato,
# violência, risco de terceiro, situação diferente da real, pausa, áudio que não abriu ou não pode ouvir, presencial)
# continuam pelas linhas delas.
_SITUACOES: tuple[tuple[str, re.Pattern[str]], ...] = (
    # 14/12 (Coelho 2c303ea4): "ficou no hospital 20 dias até falece" (o acidentado) não era visto como luto.
    ("luto", re.compile(r"\b(?:luto|falec\w*|morreu|morreram|obito|velorio|enterro|"
                        r"perdi (?:o |a )?(?:meu|minha) (?:pai|mae|marido|esposo|esposa|filh\w*|irm\w*|av[oa]\w*|"
                        r"companheir\w*|net[oa]\w*))\b")),
    # 07/12 (lead real): "bebo há muitos anos, uso drogas, não consigo parar" e "preciso é de ajuda"; a IA mandou o
    # vídeo de vendas e pediu nomes.
    ("dependencia_e_pedido_de_ajuda", re.compile(
        r"\b(?:bebo|bebendo|bebida|alcool\w*|cachaca|droga\w*|crack|cocaina|maconha|vici\w*|dependen\w* quimic\w*|"
        r"nao consigo parar|recaida|caps ad|preciso (?:e )?de ajuda(?! (?:com|pra|para|no|na) (?:o |a )?"
        r"(?:beneficio|bpc|loas|pedido|inss|processo|contrato)))\b")),
    # 15/12 (Fabrício, lead real): "até para o hospital eu vou de ambulância", dito ao reclamar que está sem renda, casou
    # com "hospital" solto e a IA respondeu "Cuida de você primeiro" no meio dos honorários. Crise é estar lá AGORA.
    ("crise_de_saude", re.compile(r"\b(?:(?:to|estou|ta|esta|tamo|estamos|ele ta|ela ta|ele esta|ela esta) (?:aqui )?"
                                  r"(?:no|na|internad\w* (?:no|na)) (?:hospital|uti|pronto socorro|upa)|"
                                  r"(?:to|estou|ta|esta|ele ta|ela ta|ele esta|ela esta) internad\w*|"
                                  r"em crise|passando mal|(?:to|estou) no medico|cirurgia (?:hoje|agora|amanha)|"
                                  r"posto de saude)\b")),
    ("outro_assunto", re.compile(r"\b(?:emprestim\w*|consignad\w*|cartao de credito|credito|dpvat|seguro de vida|"
                                 r"indenizac\w*|fgts|danos morais|trabalhist\w*|rescisao|divorcio|guarda d\w+|"
                                 r"pensao alimenticia|inventario|usucapiao|auxilio aluguel|cesta basica|ciptea|prefeitura|"
                                 r"revisao|desconto\w*|outro beneficio|outra causa|outro processo|auxilio doenca|"
                                 r"aposentadoria por|seguro desemprego)\b")),
    ("pensao_e_beneficio_da_casa", re.compile(r"\b(?:pensao|pensionista|(?:meu|minha|o|a) (?:filh\w*|marido|esposo|"
                                              r"esposa|mae|pai|irm\w*|companheir\w*) (?:ja )?(?:recebe|tem) (?:o |a |um |uma )?"
                                              r"(?:bpc|loas|beneficio|aposentadoria|auxilio))\b")),
    # "Doutora" sozinho é vocativo ("Doutora boa tarde", bateria real B0607/B2927/B0428: a IA se reapresentava): só
    # conta a pergunta ("é a doutora?", "a doutora mesmo?", "falo com a doutora?").
    ("identidade", re.compile(r"\b(?:(?:e|eh|sera que e) (?:a |o )(?:doutor\w*|dra|dr)\b|(?:doutor\w*|dra|dr) (?:mesmo|de verdade)|"
                              r"advogad[oa] (?:mesmo|de verdade)|(?:falar|fala|falo|falando) com (?:o |a )?"
                              r"(?:advogad\w*|doutor\w*|dr|dra|responsavel)|voce e (?:advogad\w*|a doutora|o doutor)|"
                              r"quem (?:e|fala|esta falando|ta falando)|com quem (?:eu )?(?:falo|to falando|estou falando)|"
                              r"robo|inteligencia artificial|pessoa de verdade|do inss|do governo|da prefeitura|"
                              r"conhece (?:o|a)|onde fica|endereco do escritorio|pessoalmente|presencial|outro escritorio|"
                              r"meu nome (?:ai|aparece)|como sabe meu nome)\b")),
    ("golpe_e_dinheiro", re.compile(r"\b(?:pix|deposit\w*|corrente|https?|link|doac\w*|dinheiro|caixa tem|agencia|"
                                    r"conta (?:corrente|poupanca)|me ajuda com|me empresta|passando fome|"
                                    r"nao tenho o que comer)\b")),
    ("contratou_outro", re.compile(r"\b(?:paguei|me cobraram|cobrou|cobraram|taxa|contratei|contratamos|outro advogado|"
                                   r"outra advogada|advogad\w* (?:sumiu|nao responde|nao retorna|nao me responde)|"
                                   r"deu entrada por mim|deram entrada|fizeram o pedido)\b")),
    ("pedido_em_andamento", re.compile(r"\b(?:dei entrada|ja pedi|ja fiz o pedido|em analise|em andamento|protocolo|"
                                       r"meu pedido|o pedido (?:foi|ta|esta)|negad\w*|indeferid\w*|aguardando o inss)\b")),
    ("insulto", re.compile(r"\b(?:golpista\w*|ladr\w*|safad\w*|vagabund\w*|lixo|picaret\w*|bando de|mentiros\w*|"
                           r"enganador\w*|palhacada|vtnc|vai tomar|fdp|merda|porra|caralho|idiota|estelionat\w*)\b")),
    ("elogio", re.compile(r"\b(?:linda|lindo|gata|gatinha|gostosa|bonita|princesa|casa comigo|namora\w*|sua voz|"
                          r"te amo|meu amor|delicia|solteira)\b")),
    ("recusa_e_adiamento", re.compile(r"\b(?:nao quero|nao tenho interesse|nao me interessa|deus (?:vai|prove|proveu)|"
                                      r"minha religiao|ja resolvi|nao preciso mais|vou pensar|depois eu (?:vejo|falo|"
                                      r"te chamo|respondo)|mais tarde|outro dia|vou ver com|falar com (?:meu|minha)|"
                                      r"ver com (?:meu|minha)|desisti|deixa pra la|nao vou (?:querer|fazer))\b")),
    ("pericia_e_laudo", re.compile(r"\b(?:pericia\w*|perito|alta|laudo\w*|medic[oa]s?|exame\w*|clinica|consulta|"
                                   r"vai dar certo|da certo|garant\w*|tem certeza)\b")),
    ("escrita", re.compile(r"\b(?:desculp\w* (?:a |pela )?(?:minha )?(?:escrita|letra|portugues)|escrevo (?:mal|errado)|"
                           r"nao sei escrever|hola|gracias|usted|senora|quiero|necesito|tengo|mi hijo|mi hija)\b")),
    ("demora", re.compile(r"\b(?:desculp\w* (?:a|pela) demora|perdao (?:a|pela) demora|demorei|so vi agora|"
                          r"nao vi a mensagem|sumi)\b")),
    ("espera", re.compile(r"\b(?:estou ouvindo|to ouvindo|vou ouvir|um momento|so um momento|perai|pera ai|"
                          r"ja te mando|ja mando|aguarda|espera ai|vou procurar|vou pegar)\b")),
)
# Resposta curta (a mensagem inteira): "sim", "isso", "não", "o que?", ou só emoji.
_SITUACAO_RESPOSTA_CURTA = re.compile(r"^(?:s|n|sim|nao|isso|isso ai|isso mesmo|ok|aham|uhum|claro|pode|tenho|"
                                      r"nao tenho|o que|como assim|q|oq)$")
# Quem fala por outra pessoa vale a conversa toda (o WhatsApp da titular é pedido antes do contrato): o detector lê também
# o que o lead escreveu antes.
_FALA_POR_OUTRO = re.compile(r"\b(?:(?:pra|para|por|pela|pelo|da|do|de) (?:a |o )?(?:minha|meu) (?:mae|pai|filh\w*|"
                             r"marido|esposo|esposa|sogr\w*|irm\w*|av[oa]|vo|net[oa]\w*|sobrinh\w*|tia|tio|cunhad\w*|"
                             r"genro|nora|companheir\w*|enteado\w*)|na verdade (?:sou eu|e (?:pra|para) mim)|"
                             r"numero d(?:ela|ele)|outro numero|(?:ela|ele) nao tem (?:whats|zap|celular))\b")
_MIDIA_MANDADA = re.compile(r"\[O lead enviou (?:uma imagem|um v[ií]deo|o documento|um documento|um arquivo|uma foto)",
                            re.I)
_DOCUMENTO_DO_BPC = re.compile(r"\b(?:laudo\w*|exame\w*|receita\w*|relatorio\w*|cid|documento\w*|cadunico|cad unico)\b")


_LINK_NO_TEXTO = re.compile(r"\bhttps?\s*\S*|\bwww\s*\S*|\blink\b")
_FALA_DE_GOLPE = re.compile(r"\b(?:auxilio|beneficio|receb\w*|liberad\w*|saque|sacar|valor|reais|cadastr\w*|gov|governo|"
                            r"inss|bolsa|caixa|premio|ganhe|ganhou|clique|clica|resgat\w*|pix)\b")


def _so_link_solto(texto: str) -> bool:
    """O golpe só casou pelo link e o resto da mensagem não fala de dinheiro, auxílio ou cadastro (B0156 r1: "[LINK]"
    sozinho na abertura levava o bloco de golpe; a base manda tratar como link sem texto)."""
    sem_link = _LINK_NO_TEXTO.sub(" ", texto or "")
    return not dict(_SITUACOES)["golpe_e_dinheiro"].search(sem_link) and not _FALA_DE_GOLPE.search(sem_link)


_FALA_DE_ALCOOL_OU_DROGA = re.compile(r"\b(?:bebo|bebendo|beber|bebida\w*|alcool\w*|cachac\w*|pinga|cerveja\w*|droga\w*|"
                                      r"crack|cocaina|maconha|vici\w*|dependen\w* quimic\w*|caps ad)\b")
_CRISE_DE_NOVO = re.compile(r"\b(?:nao consigo parar|socorro|recai\w*|tive uma recaida|vou me matar|me ajuda pelo amor)\b")


# Opção do agente "bpc_para_equipe" (Karina, 14/12, confirmado pelo dono): {"pedido": ["negado", "cortado"],
# "renda_por_pessoa_acima": 1000, "renda_total_ate": 4000, "perguntar_pedido": true, "frase": "..."}. Esses casos vão
# para a equipe em vez do Closer; com perguntar_pedido, o Closer só vem depois de saber a situação do pedido.
PERGUNTA_DO_PEDIDO_BPC = "E vocês já chegaram a pedir esse BPC no INSS antes, ou seria o primeiro pedido?"
ORIENTACAO_FALTA_PEDIDO_BPC = ("Antes de passar para o fechamento, falta saber a situação do pedido. Deixe transferir_para "
                               "vazio e pergunte só: \"" + PERGUNTA_DO_PEDIDO_BPC + "\"")
FRASE_BPC_PARA_EQUIPE = ("Pelo que você me contou, vale a nossa equipe olhar o caso com atenção para definir o melhor "
                         "caminho. Vou pedir para falarem com você por aqui, tá bom?")


# Simulação Karina (16/12): o anúncio é "BPC/LOAS negado" e a IA abria com "Sinto muito... quando o BPC do Enzo foi
# negado?" para quem nunca tinha pedido. O texto do anúncio não é a história do lead.
_FALA_DE_NEGADO = re.compile(r"\b(?:negad[oa]s?|negaram|negativa|indeferid\w*|cortad[oa]|cortaram|o nao voces ja tem)\b")
_LEAD_FALOU_DE_NEGADO = re.compile(r"\b(?:negad\w*|negaram|negou|negativa|indefer\w*|recusad\w*|cortad\w*|cortaram|"
                                   r"cortou|suspens\w*)\b")
ORIENTACAO_SUPOS_NEGADO = ("O lead ainda não disse que teve pedido negado ou cortado: o texto do anúncio não é a história "
                           "dele. Não fale em negativa nem pergunte quando foi negado; se a situação do pedido ainda "
                           "não foi respondida, pergunte só: \"" + PERGUNTA_DO_PEDIDO_BPC + "\"; senão, siga o roteiro.")


def _lead_falou_de_negado(entrada: Entrada) -> bool:
    """O lead contou negativa ou corte com as próprias palavras (o texto pronto do anúncio não conta)."""
    falas = [str(m.get("texto") or "") for m in entrada.historico if m.get("autor") == "lead"] + list(entrada.novas)
    sem_anuncio = re.sub(r"especialista em [^.!?]{0,30}\b(?:negad|cortad)\w*", " ", normalizar_texto(" ".join(falas)))
    return bool(_LEAD_FALOU_DE_NEGADO.search(sem_anuncio))


def _supoe_negado(entrada: Entrada, saida: Saida, textos_ia: list[str]) -> bool:
    if not _FALA_DE_NEGADO.search(normalizar_texto(" ".join(textos_ia))):
        return False
    if str(saida.fatos_depois.get("pedido_bpc") or "").lower() in ("negado", "cortado"):
        return False
    return not _lead_falou_de_negado(entrada)


def _prova_e_o_anuncio(entrada: Entrada, pergunta: str, prova: str) -> bool:
    """Simulação Karina (16/12, 2ª rodada): o verificador de repetição tomava o texto do anúncio ("BPC/LOAS negado")
    como resposta a "já pediram antes ou é o primeiro pedido?" e barrava a pergunta que a trava do anúncio manda
    fazer; as duas travas brigavam e a resposta era refeita duas vezes."""
    return (bool(_PERGUNTOU_DO_PEDIDO.search(normalizar_texto(pergunta or "")))
            and bool(_LEAD_FALOU_DE_NEGADO.search(normalizar_texto(prova or "")))
            and not _lead_falou_de_negado(entrada))


# Simulação Karina (16/12): depois de desqualificar pela pensão por morte da criança (regra do escritório), o
# Desqualificado disse "fui definitiva demais ao dizer que a pensão impede o pedido".
_VOLTA_ATRAS = re.compile(r"\b(?:fui (?:muito |um pouco )?definitiv\w*|preciso (?:te )?corrigir|corrigir o que (?:te )?"
                          r"(?:falei|disse)|me enganei|falei errado|retifico)\b")
ORIENTACAO_NAO_VOLTA_ATRAS = ("A desqualificação já foi decidida pela regra do escritório: não volte atrás, não diga que "
                              "errou nem reabra a análise. Responda a dúvida do lead em 1 ou 2 frases gentis, sem "
                              "perguntar dados do caso, e siga o encerramento.")


def _opcao_bpc_para_equipe(produto: Any) -> dict[str, Any]:
    from app.cerebro import catalogo

    config = getattr(produto, "config", {}) or {}
    if not catalogo.e_bpc(_familia(produto)):
        return {}
    opcao = _opcao_do_agente(config, "bpc_para_equipe")
    return opcao if isinstance(opcao, dict) else {}


def _numero(valor: Any) -> float | None:
    try:
        return float(str(valor).replace(".", "").replace(",", ".")) if str(valor or "").strip() else None
    except ValueError:
        return None


MARCA_PEDIDO_NEGADO_OU_CORTADO = "_pedido_bpc_negado_ou_cortado"


def _lembrar_pedido_negado(entrada: Entrada, saida: Saida) -> None:
    valor = str(saida.fatos_depois.get("pedido_bpc") or "").strip().lower()
    if valor in ("negado", "cortado") and entrada.fatos.get(MARCA_PEDIDO_NEGADO_OU_CORTADO) != valor:
        _gravar_controle(saida, MARCA_PEDIDO_NEGADO_OU_CORTADO, valor)


def _fim_do_sdr_bpc(etapa: str, destino: str, fatos: dict[str, Any]) -> bool:
    """O SDR do BPC já perguntou a última coisa (advogado: não) e a IA não passou: a regra da equipe vale aqui também.
    14/12 (Karina a5101c07): BPC cortado, advogado "não" e a IA ficou no SDR com "Tem mais alguma coisa...?"."""
    return etapa == "sdr" and destino in ("", "sdr") and str(fatos.get("tem_advogado_no_caso") or "") == "nao"


def _bpc_para_equipe(produto: Any, fatos: dict[str, Any]) -> str | None:
    """Motivo pelo qual o lead do BPC vai para a equipe pela regra do escritório, ou None."""
    opcao = _opcao_bpc_para_equipe(produto)
    if not opcao:
        return None
    pedido = str(fatos.get("pedido_bpc") or "").strip().lower()
    if pedido in ("na_justica", "em_analise") and fatos.get(MARCA_PEDIDO_NEGADO_OU_CORTADO):
        # 14/12 (Karina a5101c07): "recebi 13 anos, cortou na perícia" e depois o recurso virou "na_justica" por cima: o
        # caso é de BPC cortado (o recurso é a continuação dele) e vai para a equipe pela regra do escritório.
        pedido = str(fatos.get(MARCA_PEDIDO_NEGADO_OU_CORTADO)).strip().lower()
    if pedido and pedido in [str(p).lower() for p in opcao.get("pedido") or []]:
        return f"pedido {pedido}"
    if str(fatos.get("recebe_beneficio") or "").strip().lower() == "bolsa_familia":
        return None                                   # Bolsa Família: a renda está atendida
    total, pessoas = _numero(fatos.get("renda_total_reais")), _numero(fatos.get("pessoas_na_casa"))
    acima, ate = _numero(opcao.get("renda_por_pessoa_acima")), _numero(opcao.get("renda_total_ate"))
    if total is None or not pessoas or acima is None:
        return None
    gastos = _numero(fatos.get("gastos_condicao_reais")) or 0.0
    if (total - gastos) / pessoas > acima and (ate is None or total <= ate):
        return "renda acima do limite"
    return None


def _anuncia_o_closer(textos: list[str], papeis: dict[str, Any]) -> bool:
    """A resposta traz a frase de entrada do Closer ("Maravilha! Nesse caso, conseguimos ajudar sim!") sem passar: no
    teste real da Elisa (14/12) a IA a escreveu no SDR e passou só no turno seguinte."""
    from app.cerebro import catalogo

    cfg = papeis.get("closer") if isinstance(papeis.get("closer"), dict) else {}
    frase = str(cfg.get("mensagem_troca") or "").strip()
    return bool(frase) and catalogo.tem_frase(textos, frase)


_PERGUNTOU_DO_PEDIDO = re.compile(r"primeiro pedido|chegaram a (?:pedir|fazer)|ja (?:pediram|fizeram) (?:o |esse |algum )?"
                                  r"(?:pedido|bpc)")


def _falta_pedido_bpc(produto: Any, fatos: dict[str, Any], entrada: Entrada | None = None) -> bool:
    opcao = _opcao_bpc_para_equipe(produto)
    if not opcao.get("perguntar_pedido") or str(fatos.get("pedido_bpc") or "").strip():
        return False
    if entrada is not None:
        # Simulação Karina (16/12): "A gente ainda não fez o pedido não" não virou fato e o sistema perguntou de novo
        # "já pediram antes ou é o primeiro pedido?". Pergunta feita e respondida pelo lead depois: não falta mais.
        conversa = list(entrada.historico) + [{"autor": "lead", "texto": t} for t in entrada.novas]
        perguntou = next((i for i, m in enumerate(conversa) if m.get("autor") in _FALAS_DA_CASA
                          and _PERGUNTOU_DO_PEDIDO.search(normalizar_texto(str(m.get("texto") or "")))), None)
        if perguntou is not None and any(m.get("autor") == "lead" for m in conversa[perguntou + 1:]):
            return False
    return True


def _frase_bpc_para_equipe(produto: Any) -> str:
    return str(_opcao_bpc_para_equipe(produto).get("frase") or FRASE_BPC_PARA_EQUIPE)


def _orientacao_bpc_para_equipe(produto: Any, motivo: str) -> str:
    return (f"Pela regra do escritório este caso ({motivo}) não vai para o fechamento: vai para a equipe. Deixe "
            "transferir_para vazio, marque notificacao = \"analise_humana\", não fale de honorários nem diga "
            f"\"Maravilha\", e envie só: \"{_frase_bpc_para_equipe(produto)}\"")


_ROTULO_DO_PEDIDO_BPC = {"primeiro": "primeiro pedido (nunca pediram)", "negado": "pedido negado pelo INSS",
                         "cortado": "BPC que recebia e foi cortado", "em_analise": "pedido em análise no INSS",
                         "na_justica": "pedido do BPC na Justiça"}


def _linha_do_pedido_bpc(produto: Any, saida: Saida, etapa: str) -> str | None:
    """14/12 (Karina, 95 conversas reais): a IA ignorava "foi negado", "cortaram", "já dei entrada" e seguia como
    primeiro pedido ("Maravilha!", "em vez de esperar uma negativa"). Com a situação do pedido nos fatos, a linha vai
    em todo turno do SDR e do Closer do BPC, para o roteiro seguir o caminho certo."""
    from app.cerebro import catalogo

    if etapa not in ("sdr", "closer") or not catalogo.e_bpc(_familia(produto)):
        return None
    tipo = str(saida.fatos_depois.get("pedido_bpc") or "").strip().lower()
    if tipo not in _ROTULO_DO_PEDIDO_BPC:
        return None
    quando = str(saida.fatos_depois.get("pedido_bpc_quando") or "").strip()
    texto = f"(sistema) SITUAÇÃO DO PEDIDO NO INSS: {_ROTULO_DO_PEDIDO_BPC[tipo]}"
    texto += f" (quando: {quando})." if quando else "."
    if tipo != "primeiro":
        texto += (" Siga o que o roteiro manda para esse caso; não trate como primeiro pedido nem diga \"em vez de "
                  "esperar uma negativa\".")
    return texto


def _linhas_de_situacao(entrada: Entrada, produto: Any, etapa: str) -> list[str]:
    """As linhas "(sistema)" das regras de situação rara que valem neste turno (catalogo.REGRAS_DE_SITUACAO), com o
    texto editado no painel (situacao_<chave>) e as variáveis do escritório trocadas (a linha sem valor sai)."""
    from app.cerebro import catalogo
    from app.cerebro.extrator import _FALA_ENCAMINHADA

    familia = _familia(produto)
    brutas = [str(t or "") for t in _novas_do_modelo(entrada)]
    texto = normalizar_texto(_do_proprio_lead(brutas))
    achadas = [chave for chave, padrao in _SITUACOES if padrao.search(texto)]
    if "golpe_e_dinheiro" in achadas and _so_link_solto(texto):
        achadas.remove("golpe_e_dinheiro")
    if catalogo.e_bpc(familia) and "pedido_em_andamento" in achadas:
        achadas[achadas.index("pedido_em_andamento")] = "pedido_em_andamento_bpc"
    if familia == "auxilio_acidente" and "pensao_e_beneficio_da_casa" in achadas:
        # 10/12 (dono): no Auxílio a pensão não muda nada; a situação mandava perguntar o tipo (pergunta do BPC).
        achadas.remove("pensao_e_beneficio_da_casa")
    if any(_SITUACAO_RESPOSTA_CURTA.match(normalizar_texto(t)) or not normalizar_texto(t)
           for t in brutas if t.strip() and not t.lstrip().startswith("[")):
        achadas.append("respostas_curtas")
    anteriores = [str(m.get("texto") or "") for m in entrada.historico or [] if m.get("autor") == "lead"]
    if _FALA_POR_OUTRO.search(texto) or _FALA_POR_OUTRO.search(normalizar_texto(_do_proprio_lead(anteriores))):
        achadas.append("fala_por_outro")
        if familia == "auxilio_acidente":
            achadas.append("fala_por_outro_aa")
    elif familia == "auxilio_acidente" and (entrada.fatos or {}).get("acidentado_nome"):
        achadas += ["fala_por_outro", "fala_por_outro_aa"]
    if catalogo.e_bpc(familia) and (_DOCUMENTO_DO_BPC.search(texto) or any(_MIDIA_MANDADA.search(t) for t in brutas)):
        achadas.append("laudo_bpc")
    if any(_MIDIA_MANDADA.search(t) for t in brutas):
        achadas.append("documento_recebido")
    if entrada.novas_de_audio or _audio_nao_ouvido(entrada):
        achadas.append("audio_do_lead")
    if any(_FALA_ENCAMINHADA.search(t) for t in brutas):
        achadas.append("fala_encaminhada")
    if "dependencia_e_pedido_de_ajuda" in achadas and not _CRISE_DE_NOVO.search(texto) and any(
            re.search(r"\bcaps ?ad\b", normalizar_texto(str(m.get("texto") or "")))
            for m in entrada.historico or [] if m.get("autor") in ("você", "ia")):
        # 11/12 (varredura da noite, lead adcda53e): "drogas" na 2ª mensagem repetiu o acolhimento e a mesma pergunta
        # ("quer continuar agora ou prefere depois?"). O acolhimento com o CAPS AD já foi: segue o roteiro.
        achadas.remove("dependencia_e_pedido_de_ajuda")
    if "dependencia_e_pedido_de_ajuda" in achadas and not _FALA_DE_ALCOOL_OU_DROGA.search(
            texto + " " + normalizar_texto(_do_proprio_lead(anteriores))):
        # 14/12 (Fernando d5c160cd): "Preciso de ajuda" de quem contou esquizofrenia e HIV, sem falar de álcool nem de
        # droga, recebeu o CAPS AD ("atende quem quer parar"). A situação de dependência só vale com essa fala.
        achadas.remove("dependencia_e_pedido_de_ajuda")
    if not achadas:
        return []
    config = getattr(produto, "config", None) or {}
    textos = catalogo.regras_sistema_do_config(config)
    valores = catalogo.valores_das_variaveis(entrada.agente, entrada.escritorio, entrada.honorarios, config)
    linhas = []
    for chave in dict.fromkeys(achadas):
        regra = catalogo.preencher_variaveis(catalogo.texto_do_bloco(f"situacao_{chave}", textos), valores)[0].strip()
        if regra:
            linhas.append("(sistema) " + regra)
    return linhas


# Sessão BPc (v3): a lead respondia "ok", "tá bom", um emoji, um número solto ou "sim" a uma pergunta de "ou", e a IA
# reagia com "Que bom!"/"Combinado!" e seguia como se fosse resposta. A linha entra quando a ÚLTIMA mensagem do lead é
# curta e não responde à pergunta pendente. Ano ou data logo depois de pergunta de "quando" (e número a pergunta de
# idade, quantidade, valor ou documento) é resposta; número que o extrator gravou como fato também.
ORIENTACAO_SAIDA_DEPOIS_DO_ACIDENTE = (
    "A saída do emprego de carteira assinada que o lead informou ({saida}) é DEPOIS do acidente ({acidente}): ela não conta "
    "para o período de graça. Não diga que ele estava protegido pelo INSS e não passe para o Closer. Pergunte uma vez: "
    "\"E antes do acidente, você chegou a trabalhar de carteira assinada?\" Deixe transferir_para vazio.")


def _ano(valor: Any) -> int | None:
    achado = re.search(r"(19|20)\d{2}", str(valor or ""))
    return int(achado.group(0)) if achado else None


_ANUNCIO_DE_PASSAGEM = re.compile(r"\b(?:podemos te ajudar|maravilha|vamos seguir|posso te explicar|vamos avancar|"
                                  r"formalizacao)\b")


def _sem_anuncio_de_passagem(mensagens: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [m for m in mensagens if m.get("tipo") != "texto" or not (
        _ANUNCIO_DE_PASSAGEM.search(normalizar_texto(str(m.get("texto") or "")))
        or _ANUNCIA_PROXIMO_PASSO.search(normalizar_texto(str(m.get("texto") or ""))))]


def _saida_depois_do_acidente(fatos: dict[str, Any]) -> bool:
    if str(fatos.get("vinculo_na_data") or "") == "clt":
        # 14/12 (Alves dac3e249): carteira assinada NA DATA do acidente; a saída de 2024 é desse mesmo emprego. A trava
        # segurou a passagem ao Closer por 40 minutos (ecos sem pergunta).
        return False
    saida, acidente = _ano(fatos.get("demissao_ano")), _ano(fatos.get("acidente_ano"))
    return bool(saida and acidente and saida > acidente)


LINHA_CLT_NO_PERIODO = ("O lead estava de carteira assinada na data do acidente (já está na ficha): o período de graça "
                        "acabou. Não pergunte de saída do emprego, seguro-desemprego nem data de novo: com tudo certo, "
                        "passe para o Closer nesta resposta (transferir_para \"closer\").")
LINHA_ANTES_DA_PERGUNTA = ("(sistema) A mensagem nova do lead foi enviada ANTES da sua última pergunta (ele ainda não "
                           "tinha lido): ela NÃO responde a essa pergunta. Responda em 1 frase só ao que ele trouxe de "
                           "novo, se trouxe, e espere a resposta da sua última pergunta. NÃO repita essa pergunta nem "
                           "com outras palavras (ele acabou de recebê-la). Não avance o roteiro nem passe de etapa.")
LINHA_SEM_RESPOSTA = ("(sistema) A última mensagem não responde à pergunta: não reaja com \"Que bom!\" ou \"Combinado!\"; "
                      "se for número solto, pergunte uma vez o que quer dizer; senão, refaça a pergunta pendente em sim "
                      "ou não.")
_SO_RECONHECE = frozenset({"ok", "okay", "ok ok", "ta", "ta bom", "ta bem", "tabom", "blz", "beleza", "certo", "entendi",
                           "combinado", "hum", "hmm", "ah", "ata", "ah ta", "humm", "entendo", "tudo bem"})
_PERGUNTA_DE_NUMERO = re.compile(r"\b(?:quando|que ano|qual ano|em que ano|data|mes|dia|idade|anos|quantos|quantas|"
                                 r"quanto|valor|renda|numero|cpf|rg|cep|telefone|nis|ganha|recebe)\b")
_LICENCA_AMPLA = re.compile(r"^(?:posso|podemos|pode ser|vamos|tudo bem|combinado|quer que|gostaria|"
                                    r"ficou alguma duvida|alguma duvida|faz sentido)\b|\bposso te\b")
# Teste real do dono (07/12, Auxílio-Acidente, Closer): "Conseguiu entender certinho as condições dos honorários?" ->
# "Entendi" -> a IA perguntou de novo "você conseguiu entender..., sim ou não?". Pergunta que quer saber se o lead
# entendeu ou concorda: "entendi", "ok", "certo", "tá bom" são o sim.
_PERGUNTA_DE_ENTENDIMENTO = re.compile(r"\b(?:conseguiu entender|consegue entender|deu (?:pra|para) entender|entendeu|"
                                       r"ficou claro|esta claro|tudo claro|ficou alguma duvida|faz sentido|"
                                       r"fariam? diferenca|tudo certo|ficou tudo certo|ficou entendido)\b")
ORIENTACAO_JA_RESPONDEU = ("O lead já respondeu à sua pergunta (\"{fala}\" é o sim: entendeu ou concorda). Não pergunte "
                           "de novo nem peça sim ou não: siga para o próximo passo do roteiro.")
# 09/12 (lead real, Closer): "Ficou claro pra você como funciona a nossa forma de cobrança?" -> "Não" -> "Entendi,
# Cristiano. Vamos seguir com a formalização então." e o contrato. "Não" a uma pergunta de entendimento (fora "ficou
# alguma dúvida?", em que "não" é o sim) segura a passagem: a IA explica de novo, mais simples.
_PERGUNTA_SE_ENTENDEU = re.compile(r"\b(?:conseguiu entender|consegue entender|deu (?:pra|para) entender|entendeu|"
                                   r"ficou claro|esta claro|tudo claro|faz sentido|ficou entendido)\b")
_NAO_ENTENDI = re.compile(r"^(?:nao|n|nn|num entendi|mediano|mais ou menos|mais o menos|nem tanto|nem muito|ainda nao|tenho duvidas?|"
                          r"fiquei com duvidas?)\b|\bnao (?:entendi|ficou|consegui entender|entendo|compreendi|muito)\b")
_ENTENDEU_MESMO = re.compile(r"\b(?:nao tenho duvida|sem duvida|entendi sim|entendi tudo|(?<!nao )ficou sim|"
                             r"(?<!nao )ficou claro|(?<!nao )esta tudo certo|(?<!nao )tudo certo)\b"
                             r"|^nao (?:ta |esta )?tudo certo\b")
_ANUNCIA_PROXIMO_PASSO = re.compile(r"\b(?:vamos seguir|seguir com a formalizacao|vamos (?:para|pra) (?:a )?(?:formalizacao|"
                                    r"contrato)|pra comecar|para comecar|me passa o nome completo|estamos gerando)\b")
LINHA_NAO_ENTENDEU = ("(sistema) O lead respondeu que NÃO entendeu (ou ficou com dúvida). Não siga para o próximo passo: "
                      "explique de novo o mesmo ponto em palavras mais simples, em 2 ou 3 frases curtas, e pergunte "
                      "qual parte ficou confusa.")
ORIENTACAO_NAO_ENTENDEU = ("O lead disse que não entendeu. Não passe para a próxima etapa nem anuncie o próximo passo: "
                           "explique de novo em palavras mais simples e pergunte qual parte ficou confusa. Deixe "
                           "transferir_para vazio.")
TEXTO_NAO_ENTENDEU = "Sem problema, vou explicar de outro jeito. Qual parte ficou confusa pra você?"


def _nao_entendeu(entrada: Entrada) -> bool:
    """A última pergunta da IA perguntava se o lead entendeu e ele respondeu que não."""
    novas = [str(t) for t in entrada.novas or [] if str(t).strip() and not str(t).lstrip().startswith("[")]
    pergunta = normalizar_texto(_ultima_pergunta(entrada.historico or []) or "")
    if not novas or not _PERGUNTA_SE_ENTENDEU.search(pergunta):
        return False
    fala = normalizar_texto(" ".join(novas))
    return bool(_NAO_ENTENDI.search(fala)) and not _ENTENDEU_MESMO.search(fala)


def _reconheceu_entendimento(entrada: Entrada) -> str | None:
    """A última fala do lead é um "entendi"/"ok"/"sim" a uma pergunta de entendimento ou de concordância: devolve a fala."""
    novas = [str(t) for t in entrada.novas or [] if str(t).strip() and not str(t).lstrip().startswith("[")]
    pergunta = normalizar_texto(_ultima_pergunta(entrada.historico or []) or "")
    if not novas or not _PERGUNTA_DE_ENTENDIMENTO.search(pergunta):
        return None
    from app.cerebro import resposta_curta

    norma = normalizar_texto(novas[-1])
    simples = re.sub(r"\b(?:sim|entendi|entendido|ok|certo|claro|ta|bom|beleza|perfeito|tudo|bem|consegui|faz|fariam?|"
                     r"sentido|isso|obrigad[ao]|valeu|show|otimo)\b", " ", norma).strip()
    if norma in _SO_RECONHECE or (norma and not simples) or (resposta_curta.sim_nao(norma, novas[-1]) or ("",))[0] == "sim":
        return novas[-1].strip()[:40]
    return None


def _linha_sem_resposta(entrada: Entrada, saida: Saida) -> str | None:
    """LINHA_SEM_RESPOSTA quando a última mensagem nova do lead é curta e não responde à última pergunta da IA."""
    novas = [str(t) for t in entrada.novas or [] if str(t).strip()]
    pergunta = _ultima_pergunta(entrada.historico or [])
    if not novas or not pergunta or novas[-1].lstrip().startswith("["):
        return None
    ultima, pergunta_n = novas[-1].strip(), normalizar_texto(pergunta)
    norma = normalizar_texto(ultima)
    if not norma:                                           # só emoji
        if _EMOJI_DE_RESPOSTA.search(ultima) and " ou " not in f" {pergunta_n} ":
            return None                                     # 👍 a pergunta de sim ou não é o "sim" (respostas_curtas)
        return LINHA_SEM_RESPOSTA
    if norma in _SO_RECONHECE:
        return None if (_LICENCA_AMPLA.search(pergunta_n) or _PERGUNTA_DE_ENTENDIMENTO.search(pergunta_n)) \
            else LINHA_SEM_RESPOSTA
    if re.fullmatch(r"\d{1,4}", norma.replace(" ", "")):
        if _PERGUNTA_DE_NUMERO.search(pergunta_n) or any(
                f.get("fonte", "extrator") != "sistema" for f in saida.fatos_novos):
            return None                                     # ano depois de "quando", idade, quantidade: é resposta
        return LINHA_SEM_RESPOSTA
    if norma in ("sim", "s", "isso", "pode ser", "aham", "uhum") and re.search(r"\bou\b", pergunta_n) \
            and not re.search(r"\bou nao\b", pergunta_n):
        return LINHA_SEM_RESPOSTA                           # "sim" a "é X ou Y?": não escolha por ele
    return None


def _do_proprio_lead(novas: list[str]) -> str:
    """O lote sem o que outra pessoa falou no áudio ou na mensagem encaminhada (BPC Autismo A01): os detectores de risco
    e de desconfiança não leem a fala de outro escritório ou clínica como se fosse do lead."""
    from app.cerebro.extrator import sem_fala_encaminhada

    return " ".join(sem_fala_encaminhada(t) for t in novas or [])


def _risco_de_terceiro(novas: list[str]) -> bool:
    return bool(_RISCO_DE_TERCEIRO.search(normalizar_texto(_do_proprio_lead(novas))))


def _violencia(novas: list[str]) -> bool:
    return bool(_VIOLENCIA.search(normalizar_texto(_do_proprio_lead(novas))))


def _perigo_agora(novas: list[str]) -> bool:
    return bool(_PERIGO_AGORA.search(normalizar_texto(_do_proprio_lead(novas))))


def _avisar_violencia(entrada: Entrada, saida: Saida, etapa: str) -> str | None:
    """Violência contada pelo lead: a linha de acolhimento (dono, 14/12: sem aviso nem sinal à equipe)."""
    if not (_violencia(entrada.novas) or _perigo_agora(entrada.novas)):
        return None
    return LINHA_VIOLENCIA


# Outro benefício pedido com as palavras do lead e que o extrator e o auditor não levantaram (piloto real, B0392: "não é
# BPC, é auxílio acidente" 4 vezes sem sinal). Só avisa a equipe, uma vez por conversa, sem pausar: o roteiro do produto
# conduz o caso (diz que o escritório também cuida disso, faz até 3 perguntas e passa para a análise da equipe). Quando o
# extrator e o auditor confirmam o outro_beneficio, a pausa de sempre continua (o turno nem chega aqui).
MARCA_AVISO_OUTRO_BENEFICIO = "_aviso_outro_beneficio"


def _turno_de_outro_beneficio(entrada: Entrada, produto: Any, saida: Saida) -> bool:
    """O turno traz outro benefício: o sinal outro_beneficio (extrator ou texto do lead), a marca do aviso ou o pedido
    escrito pelo lead. A mídia do roteiro deste produto (vídeo inicial) não é cobrada (B0384 R1)."""
    return bool("outro_beneficio" in (saida.sinais or [])
                or (saida.fatos_depois.get(MARCA_AVISO_OUTRO_BENEFICIO) and not entrada.fatos.get(MARCA_AVISO_OUTRO_BENEFICIO))
                or _pede_outro_beneficio(entrada.novas, _familia(produto)))


def _avisar_outro_beneficio_pelo_texto(entrada: Entrada, produto: Any, saida: Saida, etapa: str) -> None:
    if (entrada.fatos.get(MARCA_AVISO_OUTRO_BENEFICIO) or "outro_beneficio" in saida.sinais
            or "outro_beneficio" not in produto.sinais_do_papel(etapa)
            or not _pede_outro_beneficio(entrada.novas, _familia(produto))):
        return
    _gravar_controle(saida, MARCA_AVISO_OUTRO_BENEFICIO, True)
    saida.sinais = list(dict.fromkeys([*saida.sinais, "outro_beneficio"]))
    # O aviso à equipe (e a pausa da IA, com a etiqueta) sai no fim do turno, junto do outro_produto (_catalogo).


_EMOCAO_DO_LEAD = re.compile(
    r"\b(?:to feliz|tou feliz|estou feliz|fiquei feliz|muito feliz|feliz demais|que alegria|alegria|gracas a deus|"
    # "vai ajudar muito" sozinho é resposta a "fariam diferença?", não emoção (cenário sc03): fica de fora.
    r"gloria a deus|aliviad\w*|emocionad\w*|chorando|chorei|to com medo|"
    r"tenho medo|estou com medo|preocupad\w*|desesperad\w*|to triste|estou triste|angustiad\w*|nao aguento mais|"
    # Replay das conversas reais (29/11): "Fico com medo", "estou apavorada", "estou com muito medo do INSS cortar".
    # "Medo de barulho" (sintoma da criança) fica de fora: só o medo de quem fala.
    r"(?:fico|estou|to|tou|ando|vivo) (?:com )?(?:muito )?medo|apavorad\w*|minha preocupacao|"
    # BPC Idoso P04 (conversas reais): luto e aperto financeiro passavam direto para o roteiro. "Perdi meu documento"
    # não é emoção.
    r"luto|faleceu|falecid\w*|morreu|assassinad\w*|veio a obito|"
    r"perdi (?:meu|minha)(?!\s+(?:documento|carteira|rg|cpf|senha|celular|telefone|numero|cartao|laudo|chip)\b)|"
    r"nao tenho condic\w*|nao consigo (?:pagar|arcar)|estou com dificuldade)\b")
_ACOLHE = re.compile(r"\b(?:que bom|que alegria|que maravilha|que otimo|que lindo|fico (?:muito )?feliz|feliz (?:por|em|de|com)|"
                     r"imagino|entendo|sinto muito|faz toda a diferenca|calma|fica tranquil\w*|pode ficar tranquil\w*|"
                     r"conte comigo|estou aqui|estamos aqui|com certeza|que noticia|parabens|alivio)\b")
_EMOJI_DE_CARINHO = re.compile("[💗❤️🥰😊🙏💕🤗✨]")


def _emocao_ignorada(novas: list[str], textos: list[str]) -> str | None:
    """O lead mostrou emoção (teste do dono, 29/11: "aí to feliz, vou conseguir comprar as roupinhas dele, vai me ajudar
    muito" e a IA mandou a lista de vantagens sem uma palavra sobre isso) e a 1ª frase da resposta não acolhe. Leve:
    a IA refaz uma vez; se insistir, segue. Devolve o trecho da emoção."""
    achado = _EMOCAO_DO_LEAD.search(normalizar_texto(" ".join(novas)))
    if not achado or not textos:
        return None
    primeira = next((f for t in textos for f in _FRASE.findall(t) if f.strip()), "")
    inicio = " ".join(textos)[:200]
    if _ACOLHE.search(normalizar_texto(primeira)) or _EMOJI_DE_CARINHO.search(inicio):
        return None
    return achado.group(0)


_SE_APRESENTA = re.compile(r"\b(?:sou (?:a|o)|me chamo|aqui (?:e|quem fala e) (?:a|o))\b")


# 09/12 (Coelho): a equipe atendia o lead (áudios, perguntas) e a IA, ao voltar, mandou o vídeo inicial e "Olá! Me chamo
# Laura, do escritório..." como se a conversa começasse ali. Com a equipe já tendo falado com o lead, a apresentação e o
# vídeo inicial saem; o resto da resposta segue.
_SAUDACAO_AUTOMATICA_DA_EQUIPE = re.compile(r"prazer (?:em )?conversar com voce|seja bem.?vind|recebemos sua mensagem|"
                                            r"obrigad[ao] pelo contato")
_VIDEO_INICIAL = re.compile(r"video[\s_-]*inicial")


def _equipe_ja_falou(entrada: Entrada) -> bool:
    lead_falou = False
    for m in entrada.historico or []:
        if m.get("autor") == "lead":
            lead_falou = True
        elif m.get("autor") == "atendente" and lead_falou \
                and not _SAUDACAO_AUTOMATICA_DA_EQUIPE.search(normalizar_texto(str(m.get("texto") or ""))):
            return True
    return False


def _sem_apresentacao_depois_da_equipe(entrada: Entrada, mensagens: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not _equipe_ja_falou(entrada):
        return mensagens
    from app.cerebro import catalogo

    videos = {catalogo.normalizar_url(str(v.get("url") if isinstance(v, dict) else v))
              for k, v in (entrada.midias_roteiro or {}).items() if _VIDEO_INICIAL.search(normalizar_texto(str(k)))}
    saida = []
    for m in mensagens:
        if m.get("tipo") == "midia":
            url = str(m.get("url") or "")
            if catalogo.normalizar_url(url) in videos or _VIDEO_INICIAL.search(normalizar_texto(url)):
                continue
        elif m.get("tipo") == "texto":
            frases = _FRASE.findall(str(m.get("texto") or ""))
            restantes = [f for f in frases if not (_SE_APRESENTA.search(normalizar_texto(f))
                                                   or (_SAUDACAO.match(normalizar_texto(f)) and len(f.strip()) <= 20))]
            if len(restantes) != len(frases):
                texto = " ".join(f.strip() for f in restantes).strip()
                if not texto:
                    continue
                m = {**m, "texto": texto[:1].upper() + texto[1:]}
        saida.append(m)
    return saida if any(m.get("tipo") == "texto" for m in saida) else mensagens


_CONTINUA_APRESENTACAO = re.compile(r"\b(?:perguntas|perguntinhas|iniciar\w* (?:o )?(?:seu )?atendimento|entender (?:melhor )?(?:o )?(?:seu )?caso)\b")
_SO_RECEBI = re.compile(r"^(?:ok |certo |oi |ola )?(?:recebi|recebido|vi)(?: aqui)?(?: (?:o|a|seu|sua) (?:video|foto|imagem|documento|audio))?"
                        r"(?: (?:sim|obrigad[oa]))?$")


def _corta_apresentacao(texto: str) -> tuple[str, str, str] | None:
    """(antes, apresentação, depois) do balão que traz "Olá! Sou a Emma, do escritório X. Vou te fazer algumas
    perguntas..."; None quando ele não se apresenta."""
    texto = re.sub(r";\s+([a-zà-ú])(?=[^.!?;]*\?)", lambda m: ". " + m.group(1).upper(), texto)     # "...da X; seria para você?"
    texto = re.sub(r"([^\w\s.,;:!?*\"'()-])\s+(?=[A-ZÀ-Ú][^.!?]*\?)", r"\1\n", texto)     # "...do escritório X 😊 O benefício seria...?"
    frases = _FRASE.findall(texto)
    n = next((k for k, f in enumerate(frases) if _SE_APRESENTA.search(normalizar_texto(f)) and "?" not in f), None)
    if n is None:
        return None
    ini = n - 1 if n and _SAUDACAO.match(normalizar_texto(frases[n - 1])) and len(frases[n - 1].strip()) <= 25 else n
    if not _SAUDACAO.match(normalizar_texto(frases[ini])) or _SAUDACAO.match(normalizar_texto(frases[0])) and ini:
        return None                               # "Olá! Sou da equipe. Me chamo Juliana...": já abre com a saudação
    fim = n + 1
    while fim < len(frases) and re.search(r"\b(?:dr|dra|sr|sra|adv|prof)\.$", frases[fim - 1].strip(), re.I):
        fim += 1
    if fim < len(frases) and "?" not in frases[fim] and _CONTINUA_APRESENTACAO.search(normalizar_texto(frases[fim])):
        fim += 1
    pos, marcos = 0, []
    for f in frases:
        pos = texto.index(f, pos)
        marcos.append(pos)
        pos += len(f)
    marcos.append(pos)
    if "?" in texto[marcos[ini]:marcos[fim]]:
        return None
    inicio = marcos[ini] + (re.match(r"[^\w]*", texto[marcos[ini]:]).end())          # o emoji da frase de antes fica com ela
    return texto[:inicio].strip(), texto[inicio:marcos[fim]].strip(), texto[marcos[fim]:].strip()


def _apresentacao_primeiro(entrada: Entrada, mensagens: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """16/12 (Elson ff2dd857): "Quem decide é o INSS..." saiu antes de "Olá! Sou a Emma...". Na 1ª resposta, o balão
    da saudação com a apresentação vai antes dos outros textos (a mídia de abertura fica onde está).

    19/12 (dono, Elson 969c15e9 e Karina e7796cf9): a ordem é vídeo, apresentação num balão, a resposta ao que o lead
    perguntou em outro e a pergunta do roteiro por último. "Recebi aqui!" sozinho sobrava depois da pergunta: sai."""
    if any(m.get("autor") == "você" for m in entrada.historico or []):
        return mensagens
    textos = [n for n, m in enumerate(mensagens) if m.get("tipo") == "texto" and str(m.get("texto") or "").strip()]
    alvo, partes = next(((n, c) for n in textos if (c := _corta_apresentacao(str(mensagens[n]["texto"])))), (None, None))
    if alvo is None or (alvo == textos[0] and not partes[0]):
        return mensagens
    antes, apresentacao, depois = partes
    base = mensagens[alvo]
    resposta = [m for n, m in enumerate(mensagens) if textos[0] <= n < alvo] + ([{**base, "texto": antes}] if antes else [])
    resposta = [m for m in resposta if m.get("tipo") != "texto"
                or not _SO_RECEBI.match(normalizar_texto(str(m["texto"])).strip(" !."))]
    return [*mensagens[:textos[0]], {**base, "texto": apresentacao}, *resposta,
            *([{**base, "texto": depois}] if depois else []), *mensagens[alvo + 1:]]


def _apresentacao_separada(mensagens: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A apresentação vai sozinha no balão, e o resto num balão só (pedido do dono, 29/11):
    "Oi! Sou a Bia, assessora da Sousa & Costa Advogados." | "Para iniciarmos seu atendimento, preciso fazer algumas
    perguntinhas. Você está grávida?". Só no primeiro texto da resposta, quando ele começa com a saudação e a
    apresentação; as linhas do resto viram uma só se todas fecham frase (lista de documentos continua em linhas)."""
    i = next((n for n, m in enumerate(mensagens) if m.get("tipo") == "texto"), None)
    if i is None:
        return mensagens
    texto = str(mensagens[i].get("texto") or "")
    frases = [f for f in _FRASE.findall(texto)]
    corte = 0
    for n, frase in enumerate(frases[:2]):
        if _SE_APRESENTA.search(normalizar_texto(frase)):
            corte = n + 1
            break
    if not corte or not _SAUDACAO.match(normalizar_texto(frases[0])):
        return mensagens
    while corte < len(frases) and re.search(r"\b(?:dr|dra|sr|sra|adv|prof)\.$", frases[corte - 1].strip(), re.I):
        corte += 1                       # "Sou a Dra. Ana, do escritório…": o ponto da abreviação não fecha a frase
    apresentacao = " ".join(f.strip() for f in frases[:corte])
    resto = texto[texto.index(frases[corte - 1]) + len(frases[corte - 1]):].strip()
    if not resto:
        return mensagens
    linhas = [l.strip() for l in resto.splitlines() if l.strip()]
    if all(re.search(r"[.!?…]$", l) for l in linhas):
        resto = " ".join(linhas)
    return mensagens[:i] + [{**mensagens[i], "texto": apresentacao}, {**mensagens[i], "texto": resto}] + mensagens[i + 1:]


_LINHA_DE_LISTA = re.compile(r"(?m)^\s*(?:[-•·*✅✔️☑️❌📍📧📞]|\d+[.)]|[^\n:]{1,30}:)")


def _abertura_ja_dita(linha: str, ja: str) -> bool:
    """Linha de texto corrido (sem marca de lista, sem pergunta, número ou link) que a IA já mandou igual antes."""
    normal = normalizar_texto(linha).strip()
    if len(normal) < 25 or _LINHA_DE_LISTA.search(linha) or "?" in linha or re.search(r"\d|https?://", linha):
        return False
    return normal in ja


# 14/12 (Coelho 7e3b782e): "E qual era o seu nome na época do acidente?" (a IA misturou a pergunta do nome com a da
# profissão na época). Nome não tem "época": vira a pergunta do nome.
_NOME_DA_EPOCA = re.compile(r"\bnome\b[^?.!]{0,40}\b(?:na|da) epoca\b|\b(?:na|da) epoca\b[^?.!]{0,40}\bnome\b")


def _sem_nome_da_epoca(saida: Saida, mensagens: list[dict[str, Any]]) -> list[dict[str, Any]]:
    novas, trocou = [], False
    for m in mensagens:
        texto = str(m.get("texto") or "")
        if m.get("tipo") == "texto" and _NOME_DA_EPOCA.search(normalizar_texto(texto)):
            frases = _FRASE.findall(texto)
            ficam = [f for f in frases if not _NOME_DA_EPOCA.search(normalizar_texto(f))]
            novo = ("".join(ficam).strip() + " Antes de continuar, me diz seu nome?").strip()
            novas.append({**m, "texto": novo})
            trocou = True
        else:
            novas.append(m)
    if trocou:
        saida.eventos.append(_evento("nome_da_epoca_corrigido", "info", "lawchat",
                                     "A IA perguntou o nome \"na época do acidente\"; virou a pergunta do nome."))
    return novas


def _sem_frase_repetida(entrada: Entrada, saida: Saida, mensagens: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Tira a frase afirmativa que a IA já mandou igual antes na conversa (teste do dono, 28/11: "Sei que não é a
    resposta que você esperava." duas vezes no Desqualificado). Perguntas, links e números ficam (podem ser a retomada
    certa); balão que fica vazio sai, desde que sobre outro texto."""
    ja = " | ".join(normalizar_texto(str(m.get("texto") or "")) for m in entrada.historico
                    if m.get("autor") not in ("lead",))
    if not ja:
        return mensagens
    baloes = [normalizar_texto(str(m.get("texto") or "")) for m in mensagens if m.get("tipo") == "texto"]
    if baloes and all(b and b in ja for b in baloes):
        return mensagens                    # a resposta inteira repete: é laço, quem cuida é a trava resposta_repetida
    tiradas: list[str] = []
    novas: list[dict[str, Any]] = []
    for m in mensagens:
        texto = str(m.get("texto") or "")
        if m.get("tipo") == "texto" and _LINHA_DE_LISTA.search(texto):
            # Listas e resumos de dados ("Nome: ...") ficam como estão; só a linha de abertura, sem marca de lista, que
            # já foi dita sai (conferência de 13/12, Coelho 6d3b2a25: "Quero te mostrar, de forma bem simples..." saiu
            # sozinho num turno e de novo, junto com as vantagens ✅, no seguinte).
            linhas = texto.split("\n")
            ficam_linhas = [l for l in linhas if not _abertura_ja_dita(l, ja)]
            if len(ficam_linhas) != len(linhas) and any(l.strip() for l in ficam_linhas):
                tiradas.extend(l.strip() for l in linhas if l not in ficam_linhas)
                novas.append({**m, "texto": "\n".join(ficam_linhas).strip()})
            else:
                novas.append(m)
            continue
        if m.get("tipo") != "texto":
            novas.append(m)                 # mídia: fica como está
            continue
        ficam = []
        antes = len(tiradas)
        for frase in _FRASE.findall(texto.replace("\n", " \n")):
            palavras = normalizar_texto(frase).split()
            if ("?" in frase or re.search(r"\d|https?://", frase)
                    or _PEDIDO_NA_RESPOSTA.search(normalizar_texto(frase))):   # retomar um pedido ("me informe o RG") é certo
                ficam.append(frase)
                continue
            # A frase inteira, ou ela sem 1-2 palavras de abertura ("Entendo, sei que não é a resposta..."), já foi dita.
            corte = next((k for k in range(0, 3) if len(" ".join(palavras[k:])) >= 25
                          and " ".join(palavras[k:]) in ja), None)
            if corte is None:
                ficam.append(frase)
                continue
            tiradas.append(frase.strip())
            inicio = frase.strip().split()[:corte]
            # Fica a abertura só quando ela é uma fala solta ("Entendo, ..."); "Sobre o débito automático, vou
            # confirmar..." cortado deixava "Sobre o." no balão (Paloma ffe1e44f, 16/12).
            if corte and re.search(r"[,;:!.]$", inicio[-1]):
                abertura = " ".join(inicio).rstrip(",;: ")
                ficam.append(" " + abertura + ".")
        resto = "".join(ficam).strip()
        if resto and len(tiradas) > antes and _sobra_quebrada(resto, saida.fatos_depois):
            resto = ""                      # B3014 r33 / B0749 r22: sobrava "Adriana." ou "Perfeito, Maria. Então."
        if resto:
            novas.append({**m, "texto": resto} if resto != texto.strip() else m)
        elif not tiradas:
            novas.append(m)
    if not tiradas or not any(m.get("tipo") == "texto" for m in novas):
        return mensagens
    saida.eventos.append(_evento("frase_repetida_retirada", "info", "lawchat",
                                 "A IA ia repetir uma frase que já tinha dito na conversa; a frase saiu.",
                                 trecho=" | ".join(tiradas)[:300]))
    return novas


# ---------------------------------------------------------------------------- desconfiança (golpe) → dados do escritório
# Teste do dono (28/11): "eu to achando que isso é golpe" e a IA respondeu "posso garantir que aqui não tem golpe", sem
# endereço, OAB nem CNPJ. Pedido do dono: em quase toda objeção de confiança, mandar os dados do escritório (todos os
# produtos). Tickets TK-1059, TK-1088, TK-1147, TK-1156, TK-1165, TK-1595, TK-1723.
_DESCONFIANCA = re.compile(
    r"\b(?:golpe\w*|golpista\w*|fraude\w*|picaret\w*|falso|falsa|fake|desconfi\w*|nao confio|confiavel|confiaveis|"
    r"e verdade (?:isso|mesmo|tudo|o que)|sera que e verdade|isso e real|existe mesmo|voces existem|como (?:eu )?(?:sei|vou saber) que|"
    r"(?:sao|e) advogad\w* mesmo|tem oab|qual (?:e )?(?:a )?oab|numero da oab|"
    # "Trabalho numa loja virtual sem CNPJ" (reteste real C0458 R5) não é desconfiança: só o pedido do CNPJ.
    r"(?:qual|tem|tem o|qual e o|qual o|me passa o|manda o|numero do) cnpj|cnpj d[eoa]s? (?:escritorio|voces)|onde fica\w*|onde (?:e|sao) "
    r"(?:o escritorio|voces)|endereco do escritorio|qual (?:e )?o endereco|de onde (?:e|sao) voces|quem (?:sao|e) voces|"
    r"medo de cair|ja cai em|me enganar|enganad\w*|(?:esta|estao|estava|ta|tao) (?:me )?enrolando|me enrolar|"
    # Replay das conversas reais (29/11): "isso é verdade, não é um truque?", "de onde vocês são", "posso confiar?",
    # "vou fazer uma checagem na OAB".
    r"truque|de onde voces sao|posso confiar|da pra confiar|checagem na oab|consultar (?:a|na) oab|"
    r"isso e verdade|se e verdade|e serio isso|"
    # BPC P20 / P08 / Autismo P28 (conversas reais): "vcs são da onde?", "qual seu endereço", "há quanto tempo vocês
    # atuam?", "meu esposo é desconfiado". Fora: "não são de graça?" e "só de manhã?" (falso positivo).
    r"(?:voces|vcs|vc|voce)\s+(?:sao|e|eh)\s+d[ae]\s*h?onde|d[ae]\s*h?onde\s+(?:voce|vc|vcs|voces)\s+(?:e|eh|sao)|"
    r"qual (?:o )?seu endereco|endereco de voces|quantos anos (?:de )?(?:profissao|experiencia|atuacao|mercado)|"
    r"ha quanto tempo voces (?:atuam|trabalham|existem)|(?:e|sao) advogad\w* (?:do|de) inss|so confio pessoalmente|"
    r"voces sao de longe|(?:meu|minha) (?:marido|esposo|esposa|mae|familia)\b.{0,15}\bdesconfiad\w*|"
    # Teste do dono (12/12, Paloma): "meu marido falou que vocês são do presídio" passava e a IA respondeu sem os dados
    # do escritório. Alguém de fora dizendo o que "vocês são" é desconfiança.
    r"(?:falou|falaram|disse|disseram|acha|acham|achou|pensou|pensa|ouvi|ouviu) (?:que|qui|q) (?:voces|vcs|vc|voce|isso|esse "
    r"(?:numero|contato|zap)) (?:sao|e|eh)|(?:sao|e) (?:do|da) (?:presidio|cadeia|penitenciaria|policia))\b")
# "É verdade?" sozinho (a mensagem inteira) também é desconfiança.
_DESCONFIANCA_CURTA = re.compile(r"^\s*(?:mas |e |sera que )?(?:isso )?e verdade\s*\??\s*$")
# A lead mandou uma senha no chat (replay de 29/11: "Senha 157429"; "essa é a senha do meu INSS"). BPC P12/P13/P29
# (conversas reais): "Ceci123#" mandado sozinho depois de "você tem acesso ao gov.br?" passava, e a senha ia ao modelo,
# ao extrator e ao contexto do turno. A detecção roda no texto CRU: normalizar_texto apaga "#", "@", "!".
# (a) a senha depois da palavra ("Senha: Ab12#", "senha do gov 157429"); o token precisa de dígito ou símbolo, para não
#     casar com "senha errada", "senha do gov", "esqueci a senha".
_SENHA_DEPOIS = re.compile(r"(?i)\b(?:senha|clave|contrase[nñ]a)\b(?:\s+(?:[eé]|eh|do|da|de|meu|minha|gov(?:\.br)?|"
                           r"inss|aplicativo|app)\b)*\s*[:=\-]?\s*(?=\S*[\d#@!$%&*])(\S{4,})")
# (b) o token antes da palavra ("157429 é a senha", "Ceci123# essa é a senha").
_SENHA_ANTES = re.compile(r"(?i)(?<!\S)(\S*\d{2,}\S*)\s+(?:a |[eé] a |essa [eé] a |eh a )?senha\b")
# Frase que diz que uma senha foi mandada (o token pode estar na mensagem de antes).
_ESSA_E_A_SENHA = re.compile(r"\b(?:essa|esta|aqui) (?:e|eh) (?:a )?(?:minha )?senha\b")
# (c) token isolado: contexto de acesso nas 2 mensagens anteriores.
_CONTEXTO_DE_ACESSO = re.compile(r"\b(?:senha|gov ?br|gov|meu inss|login|acesso|acessar)\b")
_TOKEN_SENHA = re.compile(r"^(?=\S*[a-zA-Z])(?=\S*\d)\S{6,20}$")
_NAO_E_SENHA = re.compile(r"(?i)^(?:\S+@\S+\.\S+|https?://\S+|www\.\S+|[a-z]{2}-?\d{5,}[\dx]?|\d[\d.\-/]*)$")
# (d) oferta de mandar a senha; (e) fala de senha sem senha nenhuma (não mascaram nada).
_OFERTA_DE_SENHA = re.compile(r"\b(?:mando|mandar|passo|passar|envio|enviar|te dou|lhe mando|te mando|dou)\b.{0,20}\bsenha\b")
_FALOU_DE_SENHA = re.compile(r"\b(?:minha senha|a senha (?:do |da |de )?(?:gov\w*|inss|meu inss|aplicativo|app)|"
                             r"senha do (?:meu )?inss|senha do gov\w*|senha (?:do|de) ano passado|esqueci (?:a |minha )?senha)\b")
_CODIGO_DE_VERIFICACAO = re.compile(r"\b(?:codigo de verificacao|duas etapas|verificacao em duas)\b")
MASCARA_SENHA = "[SENHA OMITIDA]"
LINHA_SENHA = ("(sistema) O lead mandou uma senha no chat. Diga, com cuidado, que não precisa mandar senha por aqui e "
               "que é bom trocá-la depois, por segurança. Nunca repita a senha nem peça outra; depois siga a etapa.")
LINHA_OFERTA_DE_SENHA = ("(sistema) Diga que não precisa mandar senha por aqui, nem agora nem depois: o escritório nunca "
                         "pede senha.")
LINHA_FALOU_DE_SENHA = ("(sistema) O lead falou de senha ou código. Não peça nem aceite senha ou código por aqui; se ele "
                        "perguntar se pode usar uma senha: \"Não precisa de senha por aqui, viu? Esse detalhe o escritório "
                        "vê com você quando cuidar do caso.\"")


_DISSE_QUE_ENVIOU = re.compile(
    r"\b(?:(?:ja )?(?:te )?(?:enviei|mandei)|acabei de (?:te )?(?:enviar|mandar)|segue (?:o|a|abaixo)|"
    r"(?:estou|to|vou) (?:te )?(?:enviando|mandando) (?:agora )?(?:o|a|um|uma)|enviado para o seu e ?mail|"
    r"(?:mandei|enviei) (?:no|para o|pro) (?:seu )?e ?mail)\b.{0,40}\b(?:audio|video|link|contrato|documento|pdf|"
    r"e ?mail|arquivo|mensagem de voz)\b")
_NEGA_O_ENVIO = {"nao", "nunca", "nem"}


def _disse_que_enviou(texto: str) -> bool:
    """A resposta diz que enviou algo, sem negar (pendente 2: "ainda não te mandei nenhum documento" e "eu nem mandei o
    contrato" disparavam a trava). A negação conta nas até 3 palavras antes do achado e na mesma oração do texto cru:
    em "Não, eu já te enviei o link" o "Não," responde outra coisa e a trava vale."""
    normal = normalizar_texto(texto)
    # Oração de cada palavra do texto normalizado (vírgula, ponto, ! ? ; : e quebra de linha separam).
    oracao = [i for i, parte in enumerate(re.split(r"[,.;:!?\n]+", texto or "")) for _ in normalizar_texto(parte).split()]
    palavras = normal.split()
    if len(oracao) != len(palavras):
        oracao = [0] * len(palavras)    # não deveria acontecer; sem o mapa, vale a janela de 3 palavras
    pos = 0
    while achado := _DISSE_QUE_ENVIOU.search(normal, pos):
        i = len(normal[:achado.start()].split())
        antes = [p for j, p in enumerate(palavras[max(0, i - 3):i], start=max(0, i - 3))
                 if i >= len(oracao) or oracao[j] == oracao[i]]
        if not _NEGA_O_ENVIO & set(antes):
            return True
        pos = achado.start() + 1        # o achado negado pode cobrir outro logo depois ("nem mandei..., já te mandei")
    return False


_FALA_DO_ESCRITORIO = re.compile(r"\b(?:escritorio|nosso endereco|nossa sede|estamos (?:na|no|em)|ficamos (?:na|no|em))\b")


def _endereco_do_lead_como_escritorio(textos: list[str], fatos: dict[str, Any], conhecimento: dict[str, Any] | None) -> bool:
    """A frase que fala do escritório traz a rua do lead (fato do contrato) que não está nos DADOS DO ESCRITÓRIO."""
    rua = normalizar_texto(str(fatos.get("endereco") or ""))
    if len(rua) < 6:
        return False
    dados = normalizar_texto(str((conhecimento or {}).get("dados_escritorio") or ""))
    if rua in dados:
        return False                        # o lead mora na mesma rua do escritório: nada a fazer
    for frase in (f for t in textos for f in re.split(r"(?<=[.!?\n])", t or "")):
        normal = normalizar_texto(frase)
        if _FALA_DO_ESCRITORIO.search(normal) and rua in normal:
            return True
    return False


MARCA_SEM_EMAIL = "_sem_email"
MARCA_ACIDENTE_CRIANCA = "_acidente_de_crianca"
# Tickets TK-1116, TK-1432, TK-1111 e o dono (28/11): "meu filho teve o acidente com 7 anos" e a IA seguiu para o
# Período de Graça e até para o contrato. Criança não trabalhava: não tem qualidade de segurado.
ORIENTACAO_CRIANCA = ("O acidente foi com uma criança (sem trabalho na época): no Auxílio-Acidente ela não tinha "
                      "qualidade de segurado. Não siga para o Closer, o Período de Graça nem o contrato. Acolha, explique "
                      "com cuidado que este benefício exige que a pessoa trabalhasse na época e encerre pelo roteiro de "
                      "quem não tinha vínculo (transferir_para \"desqualificado\"), sem prometer outro benefício.")
EXPLICACAO_CRIANCA = ("Como era uma criança e ainda não trabalhava na época do acidente, não estava coberta pelo INSS, e o "
                      "auxílio-acidente é só para quem trabalhava e contribuía naquela época.")
_CRIANCA = re.compile(
    r"\b(?:eu|ele|ela|meu filho|minha filha|o menino|a menina|meu neto|minha neta|meu sobrinho|minha sobrinha|"
    r"o bebe|a crianca)\s+(?:so\s+)?(?:tinha|tava com|estava com|com)\s+(\d{1,2})\s+anos\b"
    # "eu tinha 12 anos de empresa" é tempo de trabalho, não idade.
    r"(?!\s+de\s+(?:empresa|casa|servico|trabalho|carteira|registro|firma|contribuic\w*|inss))|"
    r"\b(?:meu filho|minha filha|meu neto|minha neta|meu sobrinho|minha sobrinha|menino|menina|crianca)\s+de\s+"
    r"(\d{1,2})\s+anos\b|"
    r"\bquando (?:eu |ele |ela )?(?:era|tinha sido) (?:crianca|pequen[oa]|bebe|novinh[oa])\b|"
    r"\b(?:eu )?era crianca\b.{0,20}\b(?:tinha (\d{1,2}) anos|nao trabalhava)\b|"
    r"\b(?:filho|filha|neto|neta|sobrinho|sobrinha|menino|menina|crianca)\b.{0,60}\bquando tinha (\d{1,2}) anos\b|"
    r"\b(?:com|aos) (\d{1,2}) anos (?:de idade )?(?:ele|ela|meu filho|minha filha) (?:caiu|se machucou|sofreu|quebrou|foi)")
# AA P15 (conversas reais): "meu filho tinha 10 anos quando comecei a trabalhar" marcava criança e encerrava o caso do
# próprio lead. Filho, neto ou sobrinho com a idade só marcam com um verbo de acidente perto (uns 60 caracteres). O
# "acidente" do próprio lead ("quando sofri o acidente", "meu acidente") não conta.
_PARENTE_COM_IDADE = re.compile(r"\b(?:filh[oa]|net[oa]|sobrinh[oa])\b")
_VERBO_DE_ACIDENTE = re.compile(r"\b(?:caiu|se machucou|quebrou|atropelad\w*|acidente)\b")
_ACIDENTE_DO_LEAD = re.compile(r"\b(?:sofri|tive|meu|eu)\b(?:\s+\w+){0,2}\s*$")


def _verbo_de_acidente_perto(texto: str, inicio: int, fim: int) -> bool:
    janela_inicio = max(0, inicio - 60)
    for verbo in _VERBO_DE_ACIDENTE.finditer(texto[janela_inicio:fim + 60]):
        if verbo.group(0) != "acidente":
            return True
        if not _ACIDENTE_DO_LEAD.search(texto[janela_inicio:janela_inicio + verbo.start()][-20:]):
            return True
    return False


def _acidente_de_crianca(novas: list[str]) -> bool:
    """O lead conta que quem sofreu o acidente era criança (menos de 14 anos, idade mínima de aprendiz)."""
    texto = normalizar_texto(" ".join(novas or []))
    for m in _CRIANCA.finditer(texto):
        idades = [int(g) for g in m.groups() if g]
        if idades and idades[0] >= 14:
            continue
        if _PARENTE_COM_IDADE.search(m.group(0)) and idades and not _verbo_de_acidente_perto(texto, m.start(), m.end()):
            continue
        return True
    return False


# AA P15: a marca da criança cai quando os fatos mostram que o acidente do pedido é de quem trabalhava (o lead contou
# também o acidente da infância, ou trocou de acidente).
VINCULOS_QUE_TIRAM_A_CRIANCA = ("clt", "mei_autonomo_ci", "rural", "desempregado", "empregado_sem_registro")
_TRABALHO_NO_ACIDENTE = re.compile(r"\b(?:trabalh\w*|servico|firma|empresa|obra|patrao)\b")
LINHA_INFANCIA_NAO_CONTA = "O acidente da infância não conta para este benefício; siga com o acidente de {ano}."


# 11/12 (dono, lead da Coelho: "sofri um acidente de trabalho quando tinha 14 anos"): a idade do PRÓPRIO lead no
# acidente. Menos de 14 = não existe registro (a marca da criança não cai nem com "ajudava na roça"); de 14 a 17, a IA
# confirma se naquela idade ele já era registrado em carteira antes de seguir.
MARCA_IDADE_NO_ACIDENTE = "_idade_no_acidente"
LINHA_MENOR_DE_IDADE = ("O lead tinha {idade} anos no acidente: é raro ter carteira tão novo. Na pergunta da carteira, "
                        "confirme a idade junto (\"Com {idade} anos você já era registrado(a) em carteira, CLT ou menor "
                        "aprendiz?\"). Só siga com um \"sim\" claro; sem registro, desqualifica; não sabe, \"Análise da "
                        "equipe\".")
_IDADE_DO_LEAD = re.compile(
    r"\b(?:quando (?:eu )?tinha|eu tinha|eu tava com|eu estava com|eu era de menor,? (?:com|tinha))\s+(\d{1,2})\s+anos\b"
    r"(?!\s+de\s+(?:empresa|casa|servico|trabalho|carteira|registro|firma|contribuic\w*|inss|idade\s+(?:o|a)\s))|"
    r"\b(?:com|aos) (\d{1,2}) anos,? (?:de idade,? )?(?:eu )?(?:sofri|me acidentei|cai|cortei|quebrei|me machuquei|perdi)\b")


def _idade_do_lead_no_acidente(novas: list[str]) -> int | None:
    """Idade do próprio lead no acidente, quando ele conta ("quando eu tinha 14 anos", "aos 12 anos sofri")."""
    texto = normalizar_texto(" ".join(novas or []))
    for m in _IDADE_DO_LEAD.finditer(texto):
        if _PARENTE_COM_IDADE.search(texto[max(0, m.start() - 40):m.start()]):
            continue                                     # "meu filho... quando tinha 7 anos": é o acidente de outro
        idade = int(next(g for g in m.groups() if g))
        if idade < 18:
            return idade
    return None


def _crianca_nao_vale(entrada: "Entrada", saida: "Saida") -> bool:
    """A marca da criança deixa de valer: vínculo de trabalho na data do acidente, trabalho dito na descrição do acidente
    ou o ano do acidente corrigido pelo extrator. Com a idade do próprio lead abaixo de 14 só a troca de acidente vale."""
    fatos = saida.fatos_depois
    idade = fatos.get(MARCA_IDADE_NO_ACIDENTE)
    if isinstance(idade, int) and idade < 14:
        antes = entrada.fatos.get("acidente_ano")
        if _acidente_de_crianca(getattr(entrada, "novas", None) or []):
            return False        # 923ba16d: "Era criança tinha 7 anos" mudou o ano (1993 -> 1992): é o mesmo acidente
        return antes not in (None, "") and any(
            f.get("chave") == "acidente_ano" and f.get("fonte", "extrator") != "sistema" and str(f.get("valor")) != str(antes)
            for f in saida.fatos_novos)
    if str(fatos.get("vinculo_na_data") or "") in VINCULOS_QUE_TIRAM_A_CRIANCA:
        return True
    if _TRABALHO_NO_ACIDENTE.search(normalizar_texto(str(fatos.get("acidente_descricao") or ""))):
        return True
    antes = entrada.fatos.get("acidente_ano")
    return bool(entrada.fatos.get(MARCA_ACIDENTE_CRIANCA)) and antes not in (None, "") and any(
        f.get("chave") == "acidente_ano" and f.get("fonte", "extrator") != "sistema" and str(f.get("valor")) != str(antes)
        for f in saida.fatos_novos)


# Outro benefício pedido com as palavras do lead (piloto real, B0392, num BPC: "Gostaria de saber mais do auxílio
# acidente", "Não é BPC, é auxílio acidente mesmo", "Mas eu quero saber do auxílio acidente"). Só o pedido: a pergunta
# "vocês trabalham com auxílio-reclusão?" (outro assunto, a IA responde) e contar que recebe ou recebeu ficam de fora.
_BENEFICIOS_PELO_NOME = (("auxilio_acidente", r"auxilio (?:do )?acidente"), ("auxilio_doenca", r"auxilio doenca"),
                         ("salario_maternidade", r"salario maternidade"), ("pensao", r"pensao por morte"),
                         ("reclusao", r"auxilio reclusao"), ("bpc", r"bpc|loas"))
_QUER = r"\b(?:quero|queria|gostaria|preciso|vim (?:ver|saber)|consigo)\b"
_VOCES_FAZEM = re.compile(r"\b(?:voces|vcs|vc|voce) (?:fazem|faz|trabalham|trabalha|atendem|atende|mexem|mexe|cuidam)\b")
_CONTA_QUE_RECEBE = re.compile(r"\b(?:recebo|recebi|recebe|recebia|recebeu|ja tive|tive|atrapalh\w*|cort\w*|"
                               r"perd\w*)\b")
_NAO_E_BPC = re.compile(r"\b(?:nao (?:e|eh|seria|quero|queria|vou querer)|nem) (?:o |do |de |no |saber do |ver do |"
                        r"seguir com o |falar do )?(?:bpc|loas)\b|\bnao (?:o )?(?:bpc|loas)\b|\b(?:bpc|loas) nao\b")


def _pede_outro_beneficio(novas: list[str], familia: str) -> bool:
    proprio = "bpc" if _e_bpc(familia) else familia
    if not familia or familia in ("previdenciario", "pedido_em_analise"):   # no Pedido em Análise todo benefício é o caso
        return False
    for frase in (normalizar_texto(f) for f in re.split(r"[.!?\n/;]+", _do_proprio_lead(list(novas or [])))):
        for chave, nome in _BENEFICIOS_PELO_NOME:
            if chave == proprio or not re.search(rf"\b(?:{nome})\b", frase):
                continue
            if proprio == "bpc" and _NAO_E_BPC.search(frase):
                return True
            antes = frase[:re.search(rf"\b(?:{nome})\b", frase).start()]
            if re.search(_QUER, antes) and not _CONTA_QUE_RECEBE.search(frase) and not _VOCES_FAZEM.search(frase):
                return True
    return False


# Closer do BPC: o lead recusa o BPC ("não quero BPC", "não é BPC") e a resposta segue vendendo (✅, honorários,
# contrato) sem acionar a análise da equipe (piloto real, B0392, rodadas 26 a 28).
_VENDE_O_BPC = re.compile(r"\b(?:honorari\w*|contrato|assinatura|salario minimo|renda fixa|atrasados|so paga)\b")
ORIENTACAO_NAO_QUER_BPC = ("O lead não quer o BPC. Não siga com o BPC: diga em 1 frase que a equipe vai ver o pedido "
                           "dele e acione a análise da equipe.")


def _segue_vendendo_bpc(entrada: Entrada, textos: list[str], notificacao: str) -> bool:
    if notificacao == "analise_humana" or not _NAO_E_BPC.search(normalizar_texto(_do_proprio_lead(list(entrada.novas or [])))):
        return False
    return any("✅" in t or _VENDE_O_BPC.search(normalizar_texto(t)) for t in textos)


def _familia(produto: Any) -> str:
    from app.cerebro import catalogo

    return catalogo.familia_do_produto(getattr(produto, "config", {}) or {})


def _e_bpc(familia: str) -> bool:
    """BPC novo e BPC Suspenso (reativacao_bpc): renda, CadÚnico, grupo familiar e beneficiário valem nos dois. Teste
    de 100 cenários (06/12): a reativação ficava sem as travas de renda e de "já respondido" da Rota B (pedido novo)."""
    return familia.startswith("bpc") or familia == "reativacao_bpc"


# "Como conseguiram meu contato?" (AA P30, BPC P29, Autismo P36, conversas reais): a IA inventava "você se cadastrou no
# nosso site" ou "uma amiga indicou". A linha diz como a conversa começou, pelo 1º autor da conversa e pelo anúncio.
_COMO_ACHOU_MEU_CONTATO = re.compile(
    r"como (?:conseguiram|conseguiu|acharam|achou|pegaram|pegou) (?:o )?meu (?:contato|numero)|"
    r"quem (?:te|lhe|passou|que passou) ?(?:passou )?(?:o )?meu (?:contato|numero)|"
    r"de onde (?:tiraram|pegaram|tirou|pegou) (?:o )?meu (?:contato|numero)")


def _linha_da_origem(entrada: Entrada, produto: Any, saida: Saida) -> str | None:
    """A linha (sistema) de como a conversa começou, quando o lead pergunta como conseguimos o contato dele."""
    from app.cerebro import entrada_do_lead

    if not _COMO_ACHOU_MEU_CONTATO.search(normalizar_texto(" ".join(entrada.novas))):
        return None
    antigas = list(getattr(entrada.comeco_conversa, "antigas", None) or [])
    conversa = [m for m in antigas + list(entrada.historico) if str(m.get("texto") or "").strip()]
    primeira = conversa[0] if conversa else None
    pelo_lead = primeira is None or primeira.get("autor") == "lead"
    anuncio = False
    if pelo_lead:
        if primeira is None:
            anuncio = bool((saida.contexto.get("entrada_do_lead") or {}).get("anuncio"))
        else:
            grupos = entrada_do_lead.grupos_do_anuncio(getattr(produto, "config", None) or {}, _familia(produto))
            anuncio = bool(entrada_do_lead.tirar_anuncio(str(primeira.get("texto") or ""), grupos).trecho)
    beneficio = getattr(produto, "beneficio", None) or "o benefício"
    linha = ("(sistema) A conversa começou " + ("pelo lead: diga \"Você chamou a gente aqui no WhatsApp\"" if pelo_lead
                                                else "pelo escritório: diga que é o retorno de um contato com o escritório "
                                                     "sobre o benefício"))
    if anuncio:
        linha += f"; a 1ª mensagem foi o texto do anúncio: pode dizer que ele chegou pela mensagem do anúncio sobre {beneficio}"
    return linha + "."


# AA P34 / BPC P01 (conversas reais): fato que desqualifica lido só na descrição de uma imagem ou PDF (a carta do INSS
# com "aposentadoria por invalidez" de outra pessoa) não vale sem o lead confirmar (extrator.so_da_imagem).
LINHA_SO_DA_IMAGEM = ("(sistema) Pela imagem parece que {rotulo}: confirme com o lead numa pergunta curta antes de usar "
                      "(\"Pela foto, a saída foi em julho de 2020, é isso?\").")
LINHA_AUDIO_DE_NOVO = "(sistema) Peça só para mandar o áudio de novo, sem pedir para escrever."
_ROTULO_DA_IMAGEM = {"aposentado": "a pessoa é aposentada", "tem_advogado_no_caso": "já tem advogado no caso",
                     "demissao_mes": "o mês da saída do emprego é {valor}", "demissao_ano": "a saída do emprego foi em {valor}",
                     "vinculo_na_data": "a situação de trabalho na época era {valor}",
                     "recebe_beneficio": "a pessoa já recebe um benefício ({valor})"}


def _linhas_so_da_imagem(saida: Saida) -> list[str]:
    linhas: list[str] = []
    for rejeitado in saida.fatos_rejeitados or []:
        if rejeitado.get("motivo") != "so_da_imagem":
            continue
        chave, valor = str(rejeitado.get("chave") or ""), rejeitado.get("valor")
        rotulo = _ROTULO_DA_IMAGEM.get(chave, chave.replace("_", " ") + ": {valor}").format(valor=valor)
        if (linha := LINHA_SO_DA_IMAGEM.format(rotulo=rotulo)) not in linhas:
            linhas.append(linha)
    return linhas


_AUDIO_NAO_OUVIDO = "enviou um áudio que não foi possível ouvir"


def _audio_nao_ouvido(entrada: Entrada) -> bool:
    return any(_AUDIO_NAO_OUVIDO in str(t) for t in entrada.novas)


# Dono (12/12, Fernando: lead do anúncio cuja 1ª mensagem foi um áudio de 1 s sem transcrição): o começo da conversa
# que não dá para ler (áudio não ouvido, mensagem que não abre, vazia) vira a abertura padrão do roteiro, em qualquer
# cliente. Sem isso a IA respondia "não consegui ouvir seu áudio" a quem nem tinha falado nada ainda.
_SEM_LEITURA = re.compile(r"enviou um audio que nao foi possivel ouvir|nao foi possivel transcrever|tipo da mensagem enviada "
                          r"pelo contato nao e suportado|^\(?mensagem vazia\)?$|nao foi possivel abrir|nao e possivel assistir")
LINHA_ABERTURA_SEM_LEITURA = ("(sistema) É o começo da conversa e a primeira mensagem do lead não pôde ser lida (áudio ou "
                              "mídia que não abriu): faça a abertura do roteiro normalmente, como para um lead que acabou "
                              "de chegar (mídia de abertura, apresentação e a primeira pergunta). Não comente o áudio, não "
                              "peça para repetir e ignore a orientação de áudio não ouvido desta mensagem.")


def _comeco_sem_leitura(entrada: Entrada) -> bool:
    if any(m.get("autor") in ("você", "atendente") for m in entrada.historico):
        return False
    novas = [normalizar_texto(str(t or "")) for t in entrada.novas if str(t or "").strip()]
    return bool(novas) and all(_SEM_LEITURA.search(t) for t in novas)


# C02 (59 + 14 conversas reais) e Acidente A04: o lead que só fala por áudio mandava o 2º e o 3º áudio que não abriam e
# recebia a mesma resposta. Contador de lotes seguidos com áudio não ouvido (zera quando chega outra coisa); no 2º, a
# equipe é avisada sem tirar a IA (alguém pode ouvir no chat) e, daí em diante, a IA só refaz a pergunta.
MARCA_AUDIO_NAO_OUVIDO = "_audio_nao_ouvido_seguidos"
LINHA_AUDIO_NAO_OUVIDO_DE_NOVO = "(sistema) Refaça só a pergunta pendente, com opções curtas, sem falar do áudio."


def _audios_nao_ouvidos_seguidos(entrada: Entrada, saida: Saida, etapa: str) -> int:
    """Grava MARCA_AUDIO_NAO_OUVIDO e devolve quantos lotes seguidos (este incluído) trouxeram só áudio não ouvido."""
    antes = _inteiro(entrada.fatos.get(MARCA_AUDIO_NAO_OUVIDO))
    outra_coisa = any(str(t).strip() and _AUDIO_NAO_OUVIDO not in str(t) for t in entrada.novas)
    if outra_coisa or not _audio_nao_ouvido(entrada):
        if antes:
            _gravar_controle(saida, MARCA_AUDIO_NAO_OUVIDO, 0)
        return 0
    seguidos = antes + 1
    _gravar_controle(saida, MARCA_AUDIO_NAO_OUVIDO, seguidos)
    return seguidos


# Só a frase inequívoca (sem "minha vista", "não enxergo": no Auxílio-Acidente isso costuma ser a sequela).
# 14/12 (dono): frases de quem diz que ELE MESMO não sabe ler. Valem sem o extrator; nunca as de outra pessoa ("meu
# filho não sabe ler" é fato do caso no BPC). As de "pra mim" já são da primeira pessoa (sem a trava do sujeito).
_NAO_LE_PRA_MIM = re.compile(r"\bquem le (?:as mensagens |isso |tudo )?(?:pra|para) mim\b|"
                             r"\b(?:que|e quem) le (?:as mensagens |isso |tudo )?(?:pra|para) mim\b")
_NAO_LE_EU = re.compile(
    r"\bnao (?:sei|consigo|aprendi a) ler\b(?! (?:agora|ainda|isso|esse|essa|ingles|pdf|arquivo|(?:o|a|os|as) "
    r"(?:pdf|arquivo|contrato|laudo|documento|mensage|foto|link|print)))|"
    r"\bnao leio\b(?! (?:ingles|agora|ainda|o |a ))|\banalfabet\w*|\bmal sei ler\b|\bsei ler (?:muito )?pouco\b|"
    r"\bpouco sei ler\b|\bleio (?:muito )?mal\b|\b(?:tenho |com )?dificuldade (?:pra|para|de) ler\b|"
    r"\bnao (?:conheco|entendo|sei) (?:nada de |nada das |as )?letras?\b|\bescrita eu nao entendo\b|"
    r"\bnao entendo (?:o que (?:ta|esta|vc escreve|voce escreve)|o que esta escrito|o que ta escrito|escrita)\b|"
    r"\bso sei (?:assinar|escrever) (?:o |meu )?nome\b|\bnao sei (?:ler nem |ler e nem )?escrever\b")
# Sujeito que é outra pessoa, logo antes da frase ("meu filho ... não sabe ler", "ela é analfabeta").
_OUTRA_PESSOA = re.compile(
    r"\b(?:meu|minha|meus|minhas|o|a|seu|sua|nosso|nossa) (?:filh|mae|pai|esposa|esposo|marido|net|crianc|menin|irm|av|"
    r"sogr|tia|tio|sobrinh|cunhad|genro|nora|enteado|enteada|companheir|bebe)\w*|\b(?:ele|ela|eles|elas|laudo)\b")


def _nao_le_de_quem_fala(texto: str) -> str | None:
    """Trecho (texto já normalizado) em que quem escreve diz que ele mesmo não sabe ler; ignora outra pessoa."""
    if achado := _NAO_LE_PRA_MIM.search(texto):
        return texto[max(0, achado.start() - 40):achado.end() + 40]
    for achado in _NAO_LE_EU.finditer(texto):
        antes = re.split(r"[.!?,;\n]| mas | porem ", texto[max(0, achado.start() - 45):achado.start()])[-1]
        if _OUTRA_PESSOA.search(antes) and not re.search(r"\beu\b", antes):
            continue                                       # "meu filho não sabe ler": fato do caso, não do lead
        return texto[max(0, achado.start() - 40):achado.end() + 40]
    return None


def _nao_sabe_ler_pela_fala(entrada: Entrada) -> str | None:
    """Trecho em que o lead, nas mensagens novas, diz com todas as letras que não sabe ler (ou None)."""
    return _nao_le_de_quem_fala(normalizar_texto(_do_proprio_lead(entrada.novas)))


def _so_outra_pessoa_nao_le(entrada: Entrada) -> bool:
    """O lote fala de leitura só de outra pessoa ("meu filho não sabe ler"), sem o lead dizer que ele não lê."""
    texto = normalizar_texto(_do_proprio_lead(entrada.novas))
    return bool(re.search(r"\b(?:sabe|sabem|consegue|conseguem|aprendeu) ler\b|analfabet|\ble\b", texto)
                and _OUTRA_PESSOA.search(texto)) and not _nao_le_de_quem_fala(texto)


def _nao_sabe_ler(entrada: Entrada, saida: Saida) -> bool:
    """O lead disse (agora ou antes) que não sabe ler, ou o sinal nao_sabe_ler veio neste lote."""
    if "nao_sabe_ler" in (saida.sinais or []):
        return True
    falas = list(entrada.novas) + [str(m.get("texto") or "") for m in entrada.historico if m.get("autor") == "lead"]
    return bool(_NAO_SABE_LER.search(normalizar_texto(" ".join(falas))))


# AA P34: o nome que só apareceu na transcrição de um áudio ("Meu nome é Carla" virava "Carlos") não vai para o
# cumprimento até aparecer escrito ou no nome do perfil.
MARCA_NOME_DO_AUDIO = "_nome_so_do_audio"


def _nome_so_do_audio(entrada: Entrada, saida: Saida) -> None:
    from app.cerebro.extrator import normalizar

    if not entrada.novas_de_audio and not saida.fatos_depois.get(MARCA_NOME_DO_AUDIO):
        return
    escritas = [normalizar(str(t)) for t in entrada.novas if str(t) not in entrada.novas_de_audio]
    faladas = [normalizar(str(t)) for t in entrada.novas_de_audio]
    nome = next((f for f in saida.fatos_novos if f.get("chave") == "nome" and f.get("fonte", "extrator") != "sistema"), None)
    marcado = str(saida.fatos_depois.get(MARCA_NOME_DO_AUDIO) or "")
    if nome is not None:
        trecho = normalizar(str(nome.get("trecho") or nome.get("valor") or ""))
        so_falado = bool(trecho) and any(trecho in t for t in faladas) and not any(trecho in t for t in escritas)
        perfil = normalizar(str(entrada.fatos_sistema.get("nome") or ""))
        primeiro = (normalizar(str(nome.get("valor") or "")).split() or [""])[0]
        if so_falado and not (primeiro and primeiro in perfil.split()):
            _gravar_controle(saida, MARCA_NOME_DO_AUDIO, str(nome.get("valor") or ""))
            return
    elif marcado:
        primeiro = (normalizar(marcado).split() or [""])[0]
        if not (primeiro and any(re.search(rf"\b{re.escape(primeiro)}\b", t) for t in escritas)):
            return
    if marcado:
        _gravar_controle(saida, MARCA_NOME_DO_AUDIO, "")


FRASE_OUTRO_CAMINHO = "Pelo que você contou da sua saúde, a equipe também vai olhar se existe outro caminho pra você."
MARCA_OUTRO_CAMINHO = "_outro_caminho_pela_saude"
# Doença grave do próprio lead (BPC-idoso P12, conversas reais: "não foi acidente, tive um AVC" saía só com a negativa).
# Amputação só por doença: a do acidente é a própria sequela.
_DOENCA_GRAVE = re.compile(
    r"\b(?:avc|derrame|tumor\w*|cancer|aneurisma|paralisi\w*|paralitic\w*|cegueira|ceg[oa])\b|"
    r"\bamput\w*(?=.{0,40}\b(?:diabet\w*|doenca|trombose|infecc?\w*|gangrena|circulacao)\b)|"
    r"\b(?:diabet\w*|doenca|trombose|infecc?\w*|gangrena|circulacao)\b.{0,40}\bamput\w*")
# Doença de um parente ("minha mãe teve câncer") não conta: o parente até 30 caracteres antes.
_PARENTE_ANTES = re.compile(r"\b(?:mae|pai|filh[oa]s?|marido|esposa|espos[oa]|irmaos?|irmas?|avos?|tio|tia|sogr[oa]|"
                            r"prim[oa]|net[oa]|cunhad[oa]|companheir[oa]|namorad[oa]|genro|nora|padrasto|madrasta|"
                            r"vizinh[oa])\b")


def _outro_caminho_pela_saude(entrada: "Entrada", produto: Any, saida: "Saida") -> bool:
    """Desqualificado no Auxílio-Acidente por requisito do produto (sem acidente ou sem vínculo na época; nunca por
    aposentado, advogado ou quem já recebe o auxílio-acidente) e o lead citou uma doença grave dele mesmo."""
    from app.cerebro import catalogo

    if _familia(produto) != "auxilio_acidente" or saida.fatos_depois.get(MARCA_OUTRO_CAMINHO):
        return False
    motivo = catalogo.motivo_de_desqualificar(getattr(produto, "config", {}) or {}, saida.fatos_depois)
    if motivo and tuple(motivo) != ("vinculo_na_data", "nunca_trabalhou"):
        return False
    if any(normalizar_texto(FRASE_OUTRO_CAMINHO) in normalizar_texto(str(m.get("texto") or ""))
           for m in [*entrada.historico, *saida.mensagens]):
        return False
    falas = [str(m.get("texto") or "") for m in entrada.historico if m.get("autor") == "lead"] + list(entrada.novas)
    texto = normalizar_texto(" ".join(falas))
    return any(not _PARENTE_ANTES.search(texto[max(0, d.start() - 30):d.start()]) for d in _DOENCA_GRAVE.finditer(texto))


# Servidor público: a decisão é do código (extrator._servidor_pelo_regime); a IA só faz a pergunta, com estas palavras.
# AA P41: a pergunta cita também o regime militar (o militar das Forças Armadas, da PM e dos bombeiros militares tem
# sistema próprio; quem prestou serviço militar e depois teve carteira, não). Ser militar nunca desqualifica sozinho.
LINHA_PERGUNTA_DO_REGIME = (
    "O lead trabalha ou trabalhava no serviço público (prefeitura, estado, concurso, contrato ou como militar) e ainda "
    "não disse para onde ia o desconto da previdência. Não desqualifique: contratado e servidor de cidade "
    "sem regime próprio contribuem para o INSS (decisão do dono, 10/12: cargo comissionado ou de confiança na data do "
    "acidente desqualifica no Auxílio-Acidente). Responda ao que ele disse e pergunte uma vez, com estas palavras: \"No "
    "seu contracheque, o desconto da previdência era do INSS ou de um regime próprio (militar, da prefeitura ou do "
    "estado)?\"")
_MILITAR = re.compile(r"\b(?:exercito|marinha|aeronautica|quartel|servico militar|policia militar|pm|brigada militar|"
                      r"bombeiros?(?! civil))\b")
FAMILIAS_COM_VINCULO = ("auxilio_acidente", "salario_maternidade", "previdenciario")


def _falou_de_militar(entrada: "Entrada", saida: "Saida", produto: Any) -> bool:
    """O lead falou do serviço militar (exército, PM, bombeiro militar) nas famílias com vínculo (nunca no BPC), e a
    pergunta do regime ainda não foi feita nem respondida."""
    from app.cerebro.extrator import PERGUNTA_DO_REGIME, normalizar

    if _familia(produto) not in FAMILIAS_COM_VINCULO or not _MILITAR.search(normalizar(" ".join(entrada.novas))):
        return False
    if PERGUNTA_DO_REGIME.search(normalizar(" ".join(_ultima_resposta_da_ia(entrada.historico)))):
        return False                          # o lead está respondendo à pergunta do contracheque
    fatos = saida.fatos_depois
    return str(fatos.get("vinculo_na_data") or "") != "servidor_estatutario" and str(
        fatos.get("categoria") or "") != "estatutaria"


LINHA_REGIME_NAO_SABE = (
    "O lead não sabe se o desconto era do INSS ou de um instituto próprio. Não desqualifique e não pergunte de novo: "
    "diga que a equipe vai conferir isso com ele e peça a análise da equipe (notificacao \"analise_humana\").")
MARCA_SEM_RESPOSTA = "_campos_sem_resposta"
# Campos que não são obrigatórios no contrato: "não tenho"/"não sei" vale como resposta (rótulo para a linha do sistema).
_CAMPOS_OPCIONAIS = {
    # Do titular adulto (B0749, B2020): "não sei a naturalidade/filiação" fica pendente na 1ª vez (antes da data de
    # nascimento: "cidade onde nasceu" é a naturalidade).
    "naturalidade": (re.compile(r"\bnaturalidade\b|\bcidade (?:onde|em que) (?:\w+ )?nasceu\b"), "naturalidade"),
    "filiacao": (re.compile(r"\bfiliacao\b|\bnome (?:completo )?d[oa] (?:pai|mae)\b"), "filiação"),
    "nacionalidade": (re.compile(r"\bnacionalidade\b"), "nacionalidade"),
    "email": (re.compile(r"\be ?mail\b"), "e-mail"),
    "rg": (re.compile(r"\b(?:rg|identidade)\b"), "RG"),
    "data_nascimento": (re.compile(r"\b(?:nascimento|nasceu)\b"), "data de nascimento"),
    "telefone_contrato": (re.compile(r"\btelefone\b"), "outro telefone"),
    "complemento": (re.compile(r"\bcomplemento\b"), "complemento"),
}
_NAO_TEM = re.compile(r"^(?:(?:ja )?(?:falei|disse) (?:que )?)?(?:nao|n|nem|sem|nunca)\b|\bnao (?:sei|tenho|lembro|uso|"
                      r"estou com|to com|tenho como)\b")


def _campo_sem_resposta_agora(entrada: Entrada) -> str | None:
    """A última pergunta da IA pediu um campo opcional e o lead respondeu que não tem ou não sabe."""
    from app.cerebro import resposta_curta

    pergunta = normalizar_texto(resposta_curta.ultima_pergunta(entrada.historico))
    cru = " ".join(entrada.novas)
    resposta = normalizar_texto(cru)
    if not resposta or len(resposta.split()) > 12 or "@" in cru or re.search(r"\d{4,}", cru):
        return None
    if not _NAO_TEM.search(resposta):
        return None
    return next((c for c, (padrao, _) in _CAMPOS_OPCIONAIS.items() if padrao.search(pergunta)), None)


def _sem_email_agora(entrada: Entrada) -> bool:
    """Compatível com os testes de 28/11: a última pergunta pediu o e-mail e o lead disse que não tem."""
    return _campo_sem_resposta_agora(entrada) == "email"


_TRECHO_DE_GOLPE = re.compile(r"\b(?:golpe\w*|enganad\w*|desconfi\w*|confiavel|confianca|fraude\w*|e seguro)\b")


def _sem_objecao_de_golpe(busca: Any, entrada: Entrada, saida: Saida) -> None:
    """A busca vetorial trouxe a objeção de golpe sem o lead desconfiar (reteste real C0458 R5: "loja virtual sem CNPJ"
    puxou "Tenho medo de golpe: já me mostraram CNPJ" e a IA respondeu "Entendo o seu receio..."). Sem desconfiança
    dita, o trecho de golpe/confiança sai da busca deste turno (antes de numerar os trechos)."""
    trechos = list(getattr(busca, "trechos", None) or [])
    if not trechos or _lead_desconfia(entrada.novas):
        return
    ficam = [t for t in trechos if not _TRECHO_DE_GOLPE.search(normalizar_texto(
        f"{getattr(t, 'titulo', '') or ''} {getattr(t, 'documento', '') or ''}"))]
    if len(ficam) == len(trechos):
        return
    try:
        busca.trechos = ficam
    except (AttributeError, TypeError):
        return
    saida.eventos.append(_evento("objecao_de_golpe_fora", "info", "lawchat",
                                 "A busca trouxe a objeção de golpe sem o lead desconfiar; o trecho não foi usado.",
                                 tirados=len(trechos) - len(ficam)))


# Frase explícita de engano (o lead não queria falar com o escritório). "Fui enganado", "se não me engano", "me enganei"
# (na data) e "não foi engano" NÃO são engano.
_ENGANO_EXPLICITO = re.compile(
    r"\b(?:foi|e|era|isso e|so)\s+(?:um\s+)?engano\b|\bpor engano\b|^\s*engano\s*$|\bengano meu\b|"
    r"\b(?:numero|contato|pessoa|conversa|mensagem|lugar)\s+errad[oa]\b|"
    r"\b(?:cliquei|apertei|mandei|enviei|liguei|digitei|toquei)\s+(?:no\s+|na\s+|o\s+|a\s+)?(?:\w+\s+)?errad[oa]\b|"
    r"\b(?:cliquei|apertei|mandei|enviei|liguei|toquei)\b.{0,25}\bsem querer\b|\bsem querer\b.{0,25}\b(?:cliquei|apertei|mandei|enviei)\b|"
    r"\bnao (?:procurei|chamei|pedi nada|solicitei|entrei em contato|mandei mensagem)\b")
_ENGANO_NEGADO = re.compile(r"\bnao (?:foi|e|era)\s+(?:um\s+)?(?:por\s+)?engano\b")


def engano_explicito(novas: list[str]) -> bool:
    """O lead disse com todas as letras que foi engano (texto do próprio lead, sem acento e em minúsculas)."""
    for fala in novas or []:
        texto = normalizar_texto(_do_proprio_lead([fala]))
        if texto and _ENGANO_EXPLICITO.search(texto) and not _ENGANO_NEGADO.search(texto):
            return True
    return False


def _lead_desconfia(novas: list[str]) -> bool:
    texto = normalizar_texto(_do_proprio_lead(novas))
    curta = any(_DESCONFIANCA_CURTA.match(normalizar_texto(_do_proprio_lead([t]))) for t in novas or [])
    return bool(texto) and (bool(_DESCONFIANCA.search(texto)) or curta) \
        and not re.search(r"\bfoi engano\b|\bpor engano\b", texto)


def _tokens_de_senha(mensagens: list[str], anteriores: list[str] = ()) -> list[list[str]]:
    """Os tokens de senha de cada mensagem (texto cru), pelos casos (a), (b) e (c). `anteriores`: o que veio antes do
    lote (as últimas mensagens da conversa, de qualquer autor), para o contexto do token isolado."""
    achados: list[list[str]] = []
    for i, texto in enumerate(mensagens):
        texto = str(texto or "")
        tokens: list[str] = []
        for achado in _SENHA_DEPOIS.finditer(texto):
            token = achado.group(1).rstrip(".,;:!?)")
            # Depois da palavra "senha", só número também é senha ("Senha 157429"); e-mail e link não.
            if len(token) >= 4 and re.search(r"[\d#@!$%&*]", token) and not re.match(r"(?i)\S+@\S+\.\S+$|https?://|www\.",
                                                                                     token):
                tokens.append(token)
        # "meu CPF 123.456.789-00 e a senha 1234": o CPF (ou um telefone) antes de "e a senha" não é a senha.
        tokens += [a.group(1) for a in _SENHA_ANTES.finditer(texto)
                   if not re.fullmatch(r"\d{2,3}", a.group(1))
                   and not (re.fullmatch(r"[\d.\-/()+]+", a.group(1)) and len(re.sub(r"\D", "", a.group(1))) >= 10)]
        palavra = texto.strip().rstrip(".!")
        if not tokens and _TOKEN_SENHA.match(palavra) and not _NAO_E_SENHA.match(palavra):
            antes = (list(anteriores) + [str(m or "") for m in mensagens[:i]])[-2:]
            depois = str(mensagens[i + 1]) if i + 1 < len(mensagens) else ""
            depois_do_cpf = bool(antes) and len(re.sub(r"\D", "", antes[-1])) == 11 and not re.search(r"[a-zA-Z]", antes[-1])
            if (any(_CONTEXTO_DE_ACESSO.search(normalizar_texto(a)) for a in antes) or depois_do_cpf
                    or _ESSA_E_A_SENHA.search(normalizar_texto(depois))):
                tokens.append(palavra)
        achados.append(list(dict.fromkeys(t for t in tokens if t)))
    return achados


def _mascarar(texto: str, tokens: list[str]) -> str:
    for token in sorted(tokens, key=len, reverse=True):
        texto = texto.replace(token, MASCARA_SENHA)
    return texto


def _lead_mandou_senha(novas: list[str], historico: list[dict[str, Any]] | None = None) -> bool:
    """A lead mandou uma senha no chat (gov.br, Meu INSS): a IA avisa que não precisa e nunca repete. Também quando a
    senha já foi mascarada (MASCARA_SENHA) ou quando o lead diz "essa é a senha"."""
    anteriores = [str(m.get("texto") or "") for m in (historico or [])[-2:]]
    if any(_tokens_de_senha(list(novas or []), anteriores)):
        return True
    texto = " ".join(str(t or "") for t in novas or [])
    return MASCARA_SENHA in texto or bool(_ESSA_E_A_SENHA.search(normalizar_texto(texto)))


def _sem_senha(entrada: Entrada, saida: Saida) -> Entrada:
    """Senha mandada no chat (casos a, b, c) vira MASCARA_SENHA nas mensagens novas, nas originais (as do modelo da
    etapa) e nas falas do lead no histórico, antes do extrator: nada dela vai ao modelo, ao extrator, ao contexto do
    turno, aos eventos ou a um fato. Guarda em saida.contexto["senha"] o que o lead fez com senha neste lote."""
    historico = [dict(m) for m in entrada.historico]
    trocou = False
    for n, m in enumerate(historico):
        if m.get("autor") != "lead":
            continue
        anteriores = [str(x.get("texto") or "") for x in historico[max(0, n - 2):n]]
        tokens = _tokens_de_senha([str(m.get("texto") or "")], anteriores)[0]
        if tokens:
            m["texto"], trocou = _mascarar(str(m.get("texto") or ""), tokens), True
    anteriores = [str(m.get("texto") or "") for m in entrada.historico[-2:]]
    cruas = list(entrada.novas_do_modelo) if entrada.novas_do_modelo is not None else list(entrada.novas)
    tokens = [t for lista in _tokens_de_senha(cruas, anteriores) + _tokens_de_senha(list(entrada.novas), anteriores)
              for t in lista]
    normal = normalizar_texto(" ".join(cruas))
    if not tokens and _ESSA_E_A_SENHA.search(normal):
        # "essa é a senha" logo depois de um token mandado sozinho no lote anterior: o token do histórico sai também.
        ultima = next((m for m in reversed(historico) if m.get("autor") == "lead"), None)
        palavra = str((ultima or {}).get("texto") or "").strip().rstrip(".!")
        if ultima is not None and _TOKEN_SENHA.match(palavra) and not _NAO_E_SENHA.match(palavra):
            ultima["texto"], trocou = _mascarar(str(ultima["texto"]), [palavra]), True
    saida.contexto["senha"] = {"mandou": bool(tokens) or bool(_ESSA_E_A_SENHA.search(normal)),
                               "oferta": bool(_OFERTA_DE_SENHA.search(normal)),
                               "falou": bool(_FALOU_DE_SENHA.search(normal)),
                               "codigo": bool(_CODIGO_DE_VERIFICACAO.search(normal))}
    if not tokens and not trocou:
        return entrada
    if tokens:
        saida.eventos.append(_evento("senha_no_chat", "aviso", "lead",
                                     "O lead mandou uma senha no chat; ela foi omitida antes de ir à IA e ao registro do "
                                     "turno."))
    return replace(entrada, historico=historico, novas=[_mascarar(str(t), tokens) for t in entrada.novas],
                   novas_do_modelo=None if entrada.novas_do_modelo is None
                   else [_mascarar(str(t), tokens) for t in entrada.novas_do_modelo])


# Dado bancário mandado no chat (SM P38 / Autismo P35, conversas reais: "minha agência 1234 conta 56789-0", chave PIX
# aleatória para "receber o auxílio"): sai antes de tudo, como a senha. O CPF fica (o contrato precisa dele).
MASCARA_BANCARIA = "[DADO BANCÁRIO OMITIDO]"
_DADO_BANCARIO = re.compile(r"ag[eê]ncia\s*:?\s*\d{3,5}.{0,20}?conta\s*(?:corrente|poupan[cç]a)?\s*:?\s*[\d-]{4,}"
                            r"|\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)


def mascarar_dado_bancario(texto: str) -> str:
    return _DADO_BANCARIO.sub(MASCARA_BANCARIA, texto)


def _sem_dado_bancario(entrada: Entrada, saida: Saida) -> Entrada:
    """Agência e conta, e chave PIX aleatória, viram MASCARA_BANCARIA nas mensagens novas, nas originais e nas falas do
    lead no histórico: nada disso chega ao modelo, ao extrator, ao contexto do turno nem aos eventos."""
    cruas = list(entrada.novas) + list(entrada.novas_do_modelo or [])
    no_historico = any(m.get("autor") == "lead" and _DADO_BANCARIO.search(str(m.get("texto") or ""))
                       for m in entrada.historico)
    if not no_historico and not any(_DADO_BANCARIO.search(str(t)) for t in cruas):
        return entrada
    if any(_DADO_BANCARIO.search(str(t)) for t in cruas):
        saida.eventos.append(_evento("dado_bancario_no_chat", "info", "lead",
                                     "O lead mandou dado bancário no chat; ele foi omitido antes de ir à IA e ao registro."))
    historico = [{**m, "texto": mascarar_dado_bancario(str(m.get("texto") or ""))} if m.get("autor") == "lead" else m
                 for m in entrada.historico]
    return replace(entrada, historico=historico, novas=[mascarar_dado_bancario(str(t)) for t in entrada.novas],
                   novas_do_modelo=None if entrada.novas_do_modelo is None
                   else [mascarar_dado_bancario(str(t)) for t in entrada.novas_do_modelo])


def _linha_da_senha(saida: Saida, acoes: list[str]) -> str | None:
    """A linha (sistema) da senha: mandou (mascarada) > ofereceu mandar > falou de senha ou de código (o código de
    verificação e as duas etapas não contam nos papéis com o contrato: ali é o código da assinatura)."""
    senha = saida.contexto.get("senha") or {}
    if senha.get("mandou"):
        return LINHA_SENHA
    if senha.get("oferta"):
        return LINHA_OFERTA_DE_SENHA
    if senha.get("falou") or (senha.get("codigo") and "zapsign" not in acoes):
        return LINHA_FALOU_DE_SENHA
    return None


_OBJECAO_DE_CONFIANCA = re.compile(r"\b(?:golpe|engan\w*|confian\w*|fraude|seguranca|desconfi\w*)\b")


def _tem_audio_de_pedido_hoje(entrada: Entrada, produto: Any) -> bool:
    """A objeção "pede áudio / quer ouvir a voz" tem áudio hoje? Os produtos v2 guardam o marcador ([[audio:Objeção - Me
    enviar um áudio]]), não o link: sem olhar o marcador, "manda um áudio" pausava o lead em vez de mandar o áudio."""
    from app.cerebro import catalogo

    for o in ((getattr(produto, "config", None) or {}).get("conhecimento") or {}).get("objecoes") or []:
        titulo = normalizar_texto(str((o or {}).get("objecao") or "")) if isinstance(o, dict) else ""
        if (re.search(r"\baudio\b|\bvoz\b", titulo) and not re.search(r"\brobo\b", titulo)
                and catalogo.urls_de_midia(_com_midias(entrada, str(o.get("resposta") or "")))):
            return True
    return False


def _objecao_de_confianca(config: dict[str, Any] | None) -> tuple[str | None, str] | None:
    """A objeção do escritório para o medo de golpe (conhecimento.objecoes): (link do áudio ou None, resposta)."""
    from app.cerebro import catalogo

    for o in ((config or {}).get("conhecimento") or {}).get("objecoes") or []:
        if not isinstance(o, dict) or not _OBJECAO_DE_CONFIANCA.search(normalizar_texto(str(o.get("objecao") or ""))):
            continue
        resposta = str(o.get("resposta") or "").strip()
        if not resposta:
            continue
        links = sorted(catalogo.urls_de_midia(resposta))
        link = next((u for u in re.findall(r"https?://\S+", resposta) if catalogo.normalizar_url(u) in links), None)
        return link, resposta[:1200]
    return None


# Objeções do roteiro (pedido do dono, 09/12: "garantir que a IA sempre envia os áudios certos de objeção, para todos os
# produtos"). Cada uma: o que o lead diz (texto normalizado) e como a objeção se chama no conhecimento do produto. Na
# ordem: a 1ª que casa vale (uma objeção por turno). O medo de golpe usa o detector de desconfiança (_lead_desconfia).
_OBJECOES_DO_LEAD: tuple[tuple[str, re.Pattern[str] | None, re.Pattern[str]], ...] = (
    ("golpe", None, _OBJECAO_DE_CONFIANCA),
    ("robo", re.compile(r"\brobo\b|\bvoce e (?:uma )?(?:ia|maquina|inteligencia artificial)\b|\bpessoa de verdade\b|"
                        r"\be gente de verdade\b|\bfalando com (?:um )?(?:robo|maquina)\b"), re.compile(r"\brobo\b")),
    ("audio", re.compile(r"\b(?:manda|mande|envia|envie|me manda|me mande|grava|grave)\w* (?:um |uma )?(?:audio|mensagem de "
                         r"voz)\b|\bouvir (?:a )?(?:sua|tua) voz\b|\bpor audio\b|\bfala(?:r)? por audio\b"),
     re.compile(r"\baudio\b|\bvoz\b")),
    ("outro_advogado", re.compile(r"\boutro advogado\b.{0,40}\b(?:barato|menos|cobra)\w*|\bmais barato\b|\bcobra(?:m)? "
                                  r"menos\b"), re.compile(r"\boutro advogado\b|\bbarato\b")),
    ("caro", re.compile(r"\b(?:muito |ta |esta |e )?caro\b|\bnao (?:consigo|tenho como|vou conseguir|tenho condicoes de) "
                        r"pagar\b|\bsem dinheiro (?:pra|para) pagar\b"), re.compile(r"\bcaro\b|\bpagar\b")),
    ("desistir", re.compile(r"\b(?:vou|quero|acho que vou) desistir\b|\bdesisti\b|\bdesisto\b"), re.compile(r"\bdesist")),
    ("pensar", re.compile(r"\b(?:vou|preciso|deixa eu|deixe eu|vou ter que|tenho que) pensar\b|\bvou (?:ver|conversar|falar) "
                          r"com (?:meu|minha) (?:marido|esposa|esposo|mulher|familia|filh[oa]|mae|pai)\b"),
     re.compile(r"\bpensar\b")),
    ("demora", re.compile(r"\b(?:demora|demoram|demorar|demorando) (?:muito|demais|anos|uma eternidade)\b|\bmuito demorad\w*|"
                          r"\bperder (?:meu )?tempo\b"), re.compile(r"\bdemora")),
    # 14/12 (teste do Luna, Karina): "já dei entrada sozinha pelo Meu INSS" (pedido em análise) levou o áudio de "já
    # tentei e negaram". Dar entrada ou pedir não é ter sido negado: só "negaram", "negado", "indeferido" e "já tentei".
    ("negaram", re.compile(r"\b(?:ja )?(?:me )?negaram\b|\bfoi negad\w*|\bindeferid\w*|\bja tentei "
                           r"(?:no |pelo )?(?:inss|beneficio|antes|sozinh)"), re.compile(r"\bneg(?:ad\w*|aram|ou)\b")),
    ("sem_tempo", re.compile(r"\bnao tenho tempo\b|\bsem tempo (?:agora|pra isso|para isso)\b|\bto sem tempo\b"),
     re.compile(r"\bnao tenho tempo\b|\btempo agora\b")),
    # 17/12 (dono, Sousa & Costa 2f4801c8): "onde fica o escritório?" levou o texto da base (CNPJ, OAB, site) e não o
    # áudio da distância/localização.
    ("distancia", re.compile(r"\bpresencial\w*\b|\bpessoalmente\b|\bir (?:ai|ate ai|no escritorio|ao escritorio)\b|"
                             r"\bonde fica\w*\b|\bonde (?:e|sao) (?:o escritorio|voces)\b|\bendereco do escritorio\b|"
                             r"\bqual (?:e )?o endereco\b|\bonde voces (?:ficam|atendem)\b|"
                             r"\b(?:muito|fica|e muito) longe\b|\bsao de onde\b|\bnao (?:e|sao) da minha cidade\b"),
     re.compile(r"\bdistancia\b|\bpresencial\b|\bonline\b")),
    ("inseguro", re.compile(r"\binsegur[oa]\b|\b(?:to|estou|fico) com (?:um pouco de )?medo\b"), re.compile(r"\binsegur")),
    ("nao_poder_trabalhar", re.compile(r"\b(?:vou|vai|preciso|tenho que|teria que) (?:ter que )?parar de trabalhar\b|"
                                       r"\bnao (?:vou|posso) (?:mais )?trabalhar\b|\bperder (?:o |meu )?(?:emprego|trabalho)\b"),
     re.compile(r"\btrabalhar\b")),
)


# 09/12 (Auxílio, 2 leads): "Onde fica o escritório de vc?" levou o áudio de "medo de golpe" e "Entendo totalmente o seu
# receio". Pergunta só de lugar recebe o endereço (LINHA_DESCONFIANCA segue valendo); o áudio de golpe fica para quem
# fala de golpe, confiança, OAB, verdade...
_PERGUNTA_DE_LUGAR = re.compile(
    r"onde fica\w*|onde (?:e|sao) (?:o escritorio|voces)|endereco(?: do escritorio| de voces)?|qual (?:e )?o endereco|"
    r"de onde (?:e|sao) voces|(?:voces|vcs|vc|voce)\s+(?:sao|e|eh)\s+d[ae]\s*h?onde|d[ae]\s*h?onde\s+(?:voce|vc|vcs|voces)\s+"
    r"(?:e|eh|sao)|qual (?:o )?seu endereco|voces sao de longe|sao daqui|(?:da|de) (?:qual )?cidade")


ORIENTACAO_ENDERECO = (
    "O lead perguntou onde fica o escritório. Responda numa frase curta só com o endereço (rua, número, bairro e cidade) "
    "e, se houver, como é o atendimento (online ou presencial). Nunca cole CNPJ, OAB, nomes dos sócios, site ou "
    "Instagram, e não repita nesta resposta os honorários ou o que já foi explicado.")


def _so_pergunta_de_lugar(fala: str) -> bool:
    return bool(_PERGUNTA_DE_LUGAR.search(fala)) and not _DESCONFIANCA.search(_PERGUNTA_DE_LUGAR.sub(" ", fala))


_OBJECAO_PRECISA_DO_ASSUNTO = {
    "caro": re.compile(r"\b(?:advogad\w*|honorari\w*|voces|vcs|cobra\w*|escritorio|porcentagem|por cento|contrato|"
                       r"servico de voces|pagar (?:voces|vcs|o advogado|a advogada)|valor (?:de|do) (?:voces|servico))\b"),
    "demora": re.compile(r"\b(?:inss|processo|beneficio|bpc|loas|pedido|aposentad\w*|auxilio|justica|advogad\w*|voces|vcs|"
                         r"resultado|sair o)\b"),
}


def _objecao_do_lead(entrada: Entrada, produto: Any, etapa: str,
                     desconfia: bool) -> tuple[str | None, str, str] | None:
    """A objeção que o lead trouxe agora e a resposta do escritório, com o áudio de hoje: (link ou None, resposta,
    título). None se o lead não trouxe objeção do roteiro ou o produto não tem resposta para ela."""
    from app import conhecimento as base
    from app.cerebro import catalogo

    if etapa in ("desqualificado", "contrato_assinado"):
        return None
    objecoes = [o for o in ((getattr(produto, "config", None) or {}).get("conhecimento") or {}).get("objecoes") or []
                if isinstance(o, dict) and str(o.get("resposta") or "").strip()
                and base.serve_para(base.papeis_validos(o.get("papeis")), etapa)]
    if not objecoes:
        return None
    fala = normalizar_texto(_do_proprio_lead(entrada.novas))
    for chave, do_lead, do_titulo in _OBJECOES_DO_LEAD:
        if not (((desconfia and not _so_pergunta_de_lugar(fala)) if chave == "golpe"
                 else bool(fala and do_lead and do_lead.search(fala)))):
            continue
        if (etapa in ("sdr", "periododegraca") and chave in _OBJECAO_PRECISA_DO_ASSUNTO
                and not _OBJECAO_PRECISA_DO_ASSUNTO[chave].search(fala)):
            # 12/12 (varredura, leads 7e706c98 e bf2f9c24): "caro" dos remédios e "demora muito" da fila do SUS viraram o
            # áudio de "está caro" e o de "demora" do escritório. A objeção é sobre o escritório ou o INSS.
            continue
        if chave == "negaram" and str(entrada.fatos.get("pedido_bpc") or "") in ("primeiro", "em_analise", "na_justica"):
            continue                              # pedido que não foi negado nunca leva o áudio de "já negaram"
        for o in objecoes:
            titulo = normalizar_texto(str(o.get("objecao") or ""))
            if not do_titulo.search(titulo) or (chave == "audio" and re.search(r"\brobo\b", titulo)):
                continue
            resposta = _com_midias(entrada, str(o.get("resposta") or "").strip())
            links = catalogo.urls_de_midia(resposta)
            link = next((u for u in re.findall(r"https?://\S+", resposta)
                         if catalogo.normalizar_url(catalogo._PONTUACAO_FINAL.sub("", u)) in links), None)
            if link:
                link = catalogo._PONTUACAO_FINAL.sub("", link)
            resposta = catalogo.sem_marcadores_de_midia(resposta)
            return link, resposta[:1200], str(o.get("objecao") or "").strip()[:120]
        return None                               # o lead trouxe a objeção, mas o produto não tem resposta para ela
    return None


def _objecao_de_confianca(config: dict[str, Any] | None) -> tuple[str | None, str] | None:
    """Compatível com os testes antigos: a objeção de golpe de uma config com o link já no texto."""
    class _P:
        pass
    produto = _P()
    produto.config = config or {}
    entrada = Entrada(escritorio="", agente="", etapa="closer", novas=[])
    achado = _objecao_do_lead(entrada, produto, "closer", True)
    return (achado[0], achado[1]) if achado else None


def _com_audio_da_objecao(saida: Saida, mensagens: list[dict[str, Any]], objecao: tuple[Any, ...] | None,
                          ja_enviadas: set[str], etapa: str, modo_audio: str = "") -> list[dict[str, Any]]:
    """O lead trouxe uma objeção do roteiro e a resposta saiu sem o áudio dela (que ainda não foi na conversa): o áudio
    vai primeiro, como a objeção manda (teste do dono, 29/11; todas as objeções desde 09/12). Lead que não pode ouvir
    agora (modo texto): nada muda."""
    from app.cerebro import catalogo

    if not objecao or not objecao[0] or modo_audio == "texto" or any(m.get("tipo") == "midia" for m in mensagens):
        return mensagens
    url = objecao[0]
    if catalogo.normalizar_url(url) in ja_enviadas:
        return mensagens
    titulo = objecao[2] if len(objecao) > 2 else "medo de golpe"
    saida.eventos.append(_evento("audio_da_objecao_inserido", "info", "lawchat",
                                 f"O lead trouxe a objeção \"{titulo}\" e a IA não mandou o áudio do escritório; o "
                                 "sistema mandou.", url=url, etapa=etapa, objecao=titulo))
    return [{"tipo": "midia", "url": url, "chave": url.rsplit("/", 1)[-1]}] + mensagens


ETAPAS_SEM_PERGUNTA_NO_FIM = ("desqualificado", "assinatura", "contrato_assinado")


# Simulação de BPC (C21, 28 casos) e Maternidade A12/A07: "assim que eu terminar a consulta eu dou o retorno", "ela tá
# no médico", "quando minha filha chega ela fala com você" e "segunda conversamos" recebiam a cobrança da pergunta.
# "Agora não" fica de fora: costuma ser resposta a um fato ("agora não tenho advogado", "não trabalho agora").
_VAI_FAZER_DEPOIS = re.compile(
    r"\b(?:depois|mais tarde|amanha|outra hora|semana que vem|vou ver|vou pensar|vou olhar|"
    r"quando (?:eu |ela |ele )?(?:tiver|chegar|puder|conseguir|voltar)|te (?:chamo|aviso|mando)|"
    r"quando (?:\w+ ){0,2}(?:chega|chegar|voltar)|(?:te )?dou (?:o )?retorno|te retorno|"
    r"assim que (?:eu |ela |ele )?(?:terminar|chegar|puder|sair|voltar|conseguir)|daqui (?:a )?pouco|"
    r"(?:a|na) hora que (?:eu |ela |ele )?(?:chegar|puder)|ja ja|so um (?:instante|minuto|momento)|"
    r"(?:to|tou|estou|ta|esta) (?:no|na|indo pr[oa]) (?:medico|consulta|trabalho|hospital|posto)|"
    r"(?:ela|ele) nao (?:se encontra|esta|ta) (?:em casa|aqui)|"
    r"(?:segunda|amanha|depois) (?:a gente )?(?:conversa|fala)\w*|conversamos (?:depois|segunda|amanha))\b"
    r"|" + _FALO_DEPOIS.pattern)
# Despedida na ÚLTIMA mensagem do lote (inteira, normalizada): "fica com Deus", "obrigada, boa noite", "até amanhã".
# "Boa noite", "boa tarde" e "bom dia" sozinhos costumam ser cumprimento: só valem depois de obrigado, ok, tá ou
# combinado. As até 3 palavras do fim ("até amanhã, dona Maria") não podem trazer assunto ("..., tenho uma dúvida").
_ANTES_DA_DESPEDIDA = r"^(?:(?:ok|ta|certo|combinado|beleza|sim|amem|obrigad[oa]|muito obrigad[oa]|valeu|obg)\s*)*"
_FIM_DA_DESPEDIDA = (r"(?!(?:\s+\w+){0,2}\s+(?:tenho|tem|quero|queria|preciso|duvida|pergunt\w*|sobre|mas|porem|como|"
                     r"quanto|qual|quando|onde)\b)(?:\s+\w+){0,3}$")
_DESPEDIDA = re.compile(
    _ANTES_DA_DESPEDIDA + r"(?:fica com deus|fique com deus|vai com deus|deus (?:te |lhe )?abencoe|bom descanso|"
    r"ate (?:amanha|mais|logo|segunda|depois|breve)|tchau|um abraco|abracos?|beijos?|bjs)" + _FIM_DA_DESPEDIDA + "|"
    + _ANTES_DA_DESPEDIDA + r"(?:obrigad\w*|ok|ta|combinado)\s+(?:boa noite|boa tarde|bom dia)" + _FIM_DA_DESPEDIDA)


def _se_despediu(novas: list[str]) -> bool:
    """A última mensagem do lote é uma despedida e o lote não traz pergunta (pergunta do lead pede resposta)."""
    textos = [str(t) for t in novas if str(t).strip()]
    if not textos or any("?" in t for t in textos):
        return False
    return bool(_DESPEDIDA.search(normalizar_texto(textos[-1])))


def _sem_pergunta_no_fim(mensagens: list[dict[str, Any]], etapa: str, destino: str, ferramenta: str,
                         fatos: dict[str, Any], novas: list[str] = ()) -> bool:
    """Toda resposta termina com uma pergunta que puxa o lead para o próximo passo (pedido do dono, 29/11, todos os
    produtos). Fora: passagem para outro papel (a frase de entrada dele já pergunta), encerramento (desqualificado),
    assinatura e contrato assinado, o contrato sendo gerado (ZapSign), a resposta só de mídia e o lead que avisou que
    faz depois ("mando amanhã", "vou ver", "tô no médico") ou se despediu ("fica com Deus", "obrigada, boa noite";
    decisão 7 do dono): aí a resposta curta, sem cobrar, é o certo. Leve: refaz uma vez."""
    if destino or etapa in ETAPAS_SEM_PERGUNTA_NO_FIM or ferramenta == "zapsign" or fatos.get(MARCA_ACIDENTE_CRIANCA):
        return False
    if _VAI_FAZER_DEPOIS.search(normalizar_texto(" ".join(novas))) or _se_despediu(list(novas)):
        return False
    textos = [str(m.get("texto") or "").strip() for m in mensagens if m.get("tipo") == "texto"]
    if not any(textos) or (mensagens and mensagens[-1].get("tipo") == "midia"):
        return False      # termina num áudio/vídeo do roteiro ("Escuta:" + áudio): a mídia fecha a resposta
    # Pedido também puxa o próximo passo ("Agora me informe o seu RG.", "me passe o seu CEP"): vale como pergunta. O
    # convite para o lead agir também ("Se o CPF estiver errado, é só me avisar.", "fico no aguardo").
    return not (_resposta_pede_algo(mensagens) or any(_CONVITE.search(normalizar_texto(t)) for t in textos))


def _com_proximo_passo(entrada: Entrada, saida: Saida, produto: Any, etapa: str, ferramenta: str,
                       acoes: list[str]) -> None:
    """20/12: a trava sem_pergunta_no_fim refaz uma vez; se a IA insistia (ou o motor segurava a passagem), a resposta saía
    só com "Já tenho a data do acidente.", "Tudo bem não ter certeza sobre o seguro-desemprego.", "Maravilha!" e o lead
    ficava sem ter o que responder (Coelho ac7715db e 45f5c908, Cleyton 20875120, Elson ed9bfeee, Sousa & Costa 3bf9fb92;
    em 14/12, Fernando 0561e63d seis vezes). Última rede: entra a próxima pergunta do roteiro que ainda NÃO foi feita.
    Sem pergunta nova para fazer, a resposta fica como está (nunca repete nem usa pergunta de enchimento)."""
    if saida.etapa_depois != etapa or saida.estado_lead or ferramenta or entrada.novas_antes_da_pergunta \
            or saida.intencoes.get("pausa_temporaria") or saida.intencoes.get("recusou") \
            or any(saida.contexto.get(c) for c in ("so_despedida", "pausa_temporaria", "combinou_outro_dia",
                                                   "recusou_dados_agora")) \
            or any(e.get("tipo") in ("risco_a_vida", "perigo_agora") for e in saida.eventos) \
            or not _sem_pergunta_no_fim(saida.mensagens, etapa, "", "", saida.fatos_depois, entrada.novas):
        return
    fala = normalizar_texto(" ".join(str(t or "") for t in entrada.novas))
    bloco = " ".join(_ultimo_bloco_sem_o_lead(entrada.historico))
    if _LEAD_DESISTIU.search(fala) or _DESPEDIDA_DA_CASA.search(normalizar_texto(" ".join(
            [bloco] + [str(m.get("texto") or "") for m in saida.mensagens if m.get("tipo") == "texto"]))):
        return
    pergunta = ""
    if etapa == "sdr":
        pergunta = _proxima_pergunta_do_sdr(produto, etapa, saida.fatos_depois, entrada.historico) or ""
    elif etapa == "periododegraca" and _familia(produto) == "auxilio_acidente":
        pergunta = _falta_no_periodo_de_graca(entrada, saida) or ""
    elif etapa == "contratos" and "zapsign" in acoes:
        pergunta = _pergunta_de_reserva(entrada, saida, True, True, produto, etapa, saida.mensagens)
    if not pergunta:
        return
    saida.mensagens = list(saida.mensagens) + formatador.formatar([{"tipo": "texto", "texto": pergunta}])
    saida.eventos.append(_evento("proximo_passo_incluido", "info", "lawchat",
                                 "A resposta terminava sem pergunta e a conversa ia parar: foi a próxima pergunta do "
                                 "roteiro.", etapa=etapa, pergunta=pergunta[:200]))


# A IA (ou a equipe) já tinha se despedido, ou a resposta é uma despedida: não cabe pergunta do roteiro.
_DESPEDIDA_DA_CASA = re.compile(r"\b(?:boa noite|quando quiser|quando puder|se quiser (?:retomar|continuar)|se precisar|"
                                r"fico (?:a disposicao|no aguardo|por aqui)|a equipe (?:vai|precisa)|nossa equipe|"
                                r"retornamos por aqui|por nada)\b")
_CONVITE = re.compile(r"\b(?:e so me (?:avisar|chamar|falar|mandar|dizer)|me (?:avisa|avise|chama|chame)|fico no aguardo|"
                      r"aguardo (?:o seu|a sua|seu|sua|o|a) |qualquer duvida(?:,)? (?:e so|me))\b")


_UM_MOMENTO = re.compile(r"\b(?:so um momento|um momento|um minuto|pera ?ai|perai|ja (?:te )?mando)\b")
# Hora ou dia de retomada que a IA marcou sem a linha "(sistema) Retomada agendada" (AA P01 / BPC P18: "te chamo amanhã
# às 9h" e ninguém chamava). Sobre o texto normalizado.
_MARCOU_HORA = re.compile(
    r"\b(?:te chamo|chamo voce|te chamarei|vou te chamar|te retorno|retorno (?:a|com) voce|te mando mensagem|volto a "
    r"falar|entro em contato|te procuro|te ligo|vou te ligar|falo com voce)\b.{0,40}?\b(?:\d{1,2} ?(?:h|horas)\b|"
    r"\d{1,2} \d{2}\b|amanha|segunda|terca|quarta|quinta|sexta|sabado|domingo|semana que vem)")
ORIENTACAO_HORA_DE_RETOMADA = ("Não marque dia nem hora para retomar ou ligar (ninguém agendou): diga \"Combinado! Fico "
                               "no aguardo por aqui\" e, se faltar algo, a próxima pergunta.")


def _com_a_pergunta_retomada(entrada: Entrada, saida: Saida, mensagens: list[dict[str, Any]], etapa: str,
                             destino: str, acoes: list[str]) -> list[dict[str, Any]]:
    """O lead trouxe uma objeção ou pergunta e a resposta ficou sem pergunta nenhuma (teste do dono, 29/11: depois do
    "é golpe?" foram só o acolhimento e os dados, e a conversa parou). A pergunta pendente da resposta anterior volta
    no fim. Fora: passagem de papel, contrato sendo gerado, assinatura e encerramento."""
    if destino or etapa in ("desqualificado", "assinatura", "contrato_assinado") or "zapsign" in acoes:
        return mensagens
    if any("?" in str(m.get("texto") or "") for m in mensagens if m.get("tipo") == "texto"):
        return mensagens
    if not _lead_desconfia(entrada.novas):
        # Só a desconfiança: uma pergunta qualquer do lead pode já ter respondido a pendente ("sim, mas posso mandar
        # amanhã?"), e repetir a pergunta respondida era laço (cenário sc03).
        return mensagens
    novas = [t for t in entrada.novas if str(t).strip()]
    if novas and _UM_MOMENTO.search(normalizar_texto(str(novas[-1]))):
        # SM P24: "só um momento", "peraí", "já te mando" depois da desconfiança: o lead vai buscar algo; a resposta é
        # "Claro, fico no aguardo 😊", sem pergunta nova.
        return mensagens
    anteriores = [f.strip() for t in _ultima_resposta_da_ia(entrada.historico) for f in _FRASE.findall(t) if "?" in f]
    if not anteriores:
        return mensagens
    pergunta = anteriores[-1]
    saida.eventos.append(_evento("pergunta_retomada", "info", "lawchat",
                                 "A resposta à objeção ficou sem pergunta; o sistema retomou a pergunta pendente.",
                                 pergunta=pergunta[:200], etapa=etapa))
    return mensagens + [{"tipo": "texto", "texto": pergunta}]


LINHA_DESCONFIANCA = (
    "(sistema) O lead desconfia (medo de golpe, quer saber se o escritório é real, onde fica ou quem são os advogados). "
    "Acolha em 1 frase, sem um \"pode confiar\" vazio; mande num balão os DADOS DO ESCRITÓRIO (nome, endereço, OAB, "
    "CNPJ, site ou Instagram: o que houver, copiado exatamente) e, se estiverem lá, a prova social: tempo de atuação, "
    "link das avaliações no Google, Instagram e que atende o Brasil todo online (nunca invente número de anos ou de "
    "clientes; nunca ofereça ligação ou chamada de vídeo; se o lead pedir vídeo, o aviso à equipe já sai pelo sinal "
    "quer_videochamada); se o roteiro tiver áudio para essa objeção (golpe, "
    "desconfiança, distância), mande-o; lembre, se o roteiro disser, que nada é pago antes; depois siga a etapa.")


def _faltam_dados_do_escritorio(textos: list[str], conhecimento: dict[str, Any] | None) -> bool:
    """Há dados do escritório com número (OAB, CNPJ, CEP, telefone) e a resposta não traz nenhum deles."""
    dados = str((conhecimento or {}).get("dados_escritorio") or "")
    numeros = {re.sub(r"\D", "", n) for n in re.findall(r"\d[\d./-]{3,}\d", dados)}
    numeros = {n for n in numeros if len(n) >= 4}
    if not numeros:
        return False
    resposta = re.sub(r"\D", "", " ".join(textos))
    return not any(n in resposta for n in numeros)


# Salário mínimo de referência das faixas do BPC (roteiros: até R$ 810,50 por pessoa qualifica; até R$ 1.000 depende
# dos gastos). Lote 1 do teste real (28/11): 3 de 6 conversas do BPC Autismo foram para a equipe com renda que qualificava.
BPC_FAIXA_QUALIFICA = 810.50
BPC_FAIXA_GASTOS = 1000.00


def _renda_por_pessoa_bpc(produto: Any, fatos: dict[str, Any]) -> float | None:
    from app.cerebro import catalogo

    familia = catalogo.familia_do_produto(getattr(produto, "config", {}) or {})
    if not _e_bpc(familia):
        return None
    # BPC Suspenso: a conta de renda é só da Rota B (pedido novo). Na Rota A (recebia e foi cortado) não há pergunta de
    # renda, e a linha de faixa ou a trava renda_bpc_qualifica atrapalhavam (100 cenários, rodada 2, 06/12).
    if familia == "reativacao_bpc" and str(fatos.get("situacao_bpc") or "") not in ("nunca_recebeu", "negado"):
        return None
    try:
        renda, pessoas = float(fatos.get("renda_total_reais")), int(fatos.get("pessoas_na_casa"))
    except (TypeError, ValueError):
        return None
    return renda / pessoas if pessoas > 0 else None


SALARIO_MINIMO_REAIS = 1621
# Fala da IA sobre limite, faixa ou conta da renda: nunca vai ao lead (a conta é interna do sistema).
_FALA_DE_LIMITE = re.compile(
    r"\b(?:acima|abaixo|passa|passou|ultrapass\w*|fora|dentro|perto) (?:do|de|desse|deste|da|dessa) "
    r"(?:limite|teto|faixa|permitido)\b|\bum pouco acima\b|\bfica acima\b|\blimite (?:do|para o|de) (?:bpc|loas)\b"
    r"|\blimite de renda\b|\bper capita\b|\bnao se enquadra\w*\b|\b(?:ficou|fica|esta|e) (?:um pouco |muito )?alta\b")
# O lead perguntou da regra ("qual o limite de renda?", "quanto pode ganhar?"): explicar a regra geral pode.
_LEAD_PERGUNTOU_DO_LIMITE = re.compile(r"\b(?:limite|teto|quanto (?:pode|posso|podemos|da para) ganhar|renda maxima)\b")

# Quem tem renda, como o lead responde à pergunta "quem trabalha ou recebe algum dinheiro?" (texto normalizado).
_SO_UMA_RENDA = re.compile(
    r"^(?:eu|eu so|so eu|somente eu|apenas eu|eu mesm[oa]|so eu mesm[oa])$"
    r"|\b(?:somente|so|apenas|soh) (?:eu|a minha|minha|o meu|meu|ele|ela)\b"
    r"|\b(?:somente|so|apenas|soh) (?:o |a )?(?:meu |minha )?(?:pai|mae|marido|esposa|esposo|companheir[oa]|padrasto|"
    r"madrasta|irmao|irma)\b"
    r"|\bso (?:ele|ela)\b|\bninguem mais\b|\bmais ninguem\b|\bso eu (?:trabalho|tenho renda|recebo)\b")
_SEM_RENDA = re.compile(r"^(?:ninguem|nenhum|nenhuma|ninguem trabalha|ninguem tem renda|ninguem recebe|nao temos renda|"
                        r"nao tem renda|ninguem tem|sem renda|nada)$")
# Fala mais nova que traz outra renda depois do "só eu" ("esqueci, meu marido ganha 800", "o pai dele também").
_OUTRA_RENDA = re.compile(r"\b(?:tambem|esqueci|alem|outr[oa]s?|mais (?:o|a|um|uma)|marido|esposa|esposo|companheir[oa]|"
                          r"pai|mae|padrasto|madrasta|irmao|irma|filho|filha|avo|tio|tia)\b")
_NUMERO_SOLTO = re.compile(r"\d")
# Valor que não dá para usar sozinho: semana, dia, faixa, "depende", mais de uma renda ou programa social junto.
_VALOR_INCERTO = re.compile(r"\b(?:semana\w*|semanal|dia|diari\w*|hora|entre|depende|varia\w*|bolsa|auxilio|beneficio|"
                            r"pensao|mais|e o|e a|cada)\b")
_CENTENAS = {"cem": 100, "cento": 100, "duzentos": 200, "trezentos": 300, "quatrocentos": 400, "quinhentos": 500,
             "seiscentos": 600, "setecentos": 700, "oitocentos": 800, "novecentos": 900}
_QUANTOS = {"um": 1, "uma": 1, "dois": 2, "duas": 2, "tres": 3, "quatro": 4, "1": 1, "2": 2, "3": 3, "4": 4}


def _sem_acento(texto: str) -> str:
    import unicodedata

    return unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode().lower().strip()


def valor_da_renda(texto: str) -> int | None:
    """Reais por mês de UMA fala de renda ("1200", "R$ 1.200,00", "mil e duzentos", "1,2 mil", "um salário", "meio
    salário", "nada"). None quando não dá para ter certeza (semana, dia, faixa, dois valores, programa social)."""
    bruto = _sem_acento(texto)
    if not bruto:
        return None
    limpo = re.sub(r"\b(?:uns|umas|cerca de|mais ou menos|aproximadamente|quase|reais|real|por mes|mensal|ao mes|no mes|"
                   r"liquido|bruto|so|somente|apenas|de)\b|r\$", " ", bruto)
    limpo = re.sub(r"\s+", " ", limpo).strip(" .!")
    # Centavos ditos com espaço (07/12, lead real: "2984 00", "2456 32"): vira "2984,00", nunca 298400.
    limpo = re.sub(r"^(\d{1,3}(?:\.\d{3})+|\d{3,})\s(\d{2})$", r"\1,\2", limpo)
    palavras = normalizar_texto(limpo)
    if _VALOR_INCERTO.search(palavras) or len(re.findall(r"\d+(?:[.,]\d+)*", limpo)) > 1:
        return None
    if _SEM_RENDA.match(palavras) or palavras in ("zero", "0", "nao temos", "nao tenho renda"):
        return 0
    if achado := re.fullmatch(r"(?:(\w+) )?salarios?(?: minimos?)?", palavras):
        quantos = achado.group(1)
        if quantos == "meio":
            return SALARIO_MINIMO_REAIS // 2
        if quantos is None or quantos in _QUANTOS:
            return SALARIO_MINIMO_REAIS * _QUANTOS.get(quantos or "um", 1)
        return None
    if achado := re.fullmatch(r"(?:(um|dois|tres) )?mil(?: e (\w+))?", palavras):
        centena = achado.group(2)
        if centena and centena not in _CENTENAS:
            return None
        return 1000 * _QUANTOS.get(achado.group(1) or "um", 1) + _CENTENAS.get(centena or "", 0)
    if achado := re.fullmatch(r"(\d+)(?:[.,](\d))? ?(?:mil|k)", limpo):
        return int(achado.group(1)) * 1000 + int(achado.group(2) or 0) * 100
    if achado := re.fullmatch(r"(\d{1,3}(?:\.\d{3})+|\d+)(?:,\d{1,2})?", limpo.replace(" ", "")):
        return int(achado.group(1).replace(".", ""))
    return None


MARCA_RENDA_DO_SISTEMA = "_renda_total_do_sistema"
# Renda dita sem um valor que dê para somar ("eu e meu marido", "1200 e 800" sem a soma do extrator): a IA não faz conta.
LINHA_RENDA_SEM_CONTA = ("(sistema) A conta da renda é feita pelo sistema e ainda não existe: não faça conta, não fale "
                         "de limite nem de faixa. Se faltar, pergunte quanto cada pessoa que tem renda recebe por mês.")
# 14/12 (Fernando, 6d4ce473): a IA disse que o filho casado e a família dele "não entram no grupo familiar" e depois
# perguntou quanto o filho e a nora ganham e passou o caso "com a renda do seu filho e da nora".
LINHA_SO_RENDA_DO_GRUPO = ("(sistema) Só entra na renda quem é do grupo familiar e mora junto (quem vai receber, cônjuge "
                           "ou companheiro, pais, madrasta ou padrasto, irmãos, filhos e enteados solteiros, menores "
                           "tutelados). Quem mora junto mas não é do grupo (moradores_fora_do_grupo nos dados) "
                           "não tem a renda perguntada nem contada.")
# 14/12 (949b179d): "1:8067" virou renda de R$ 18.067. Valor ilegível: a IA pergunta de novo, sem sugerir valor.
LINHA_VALOR_ILEGIVEL = ("(sistema) O valor que o lead escreveu não dá para ler com certeza (número com \":\" ou formato "
                        "estranho): não use esse número nem faça conta. Pergunte de novo, numa frase curta, quanto é por "
                        "mês, sem sugerir nenhum valor.")
# Faixa que qualifica e a IA pergunta gastos (07/12, 2º erro do mesmo lead): a pergunta sai, segue para o advogado.
_PERGUNTA_DE_GASTOS = re.compile(r"\b(?:gastos?|despesas?|custos?)\b")
_PERGUNTA_COM_QUEM_MORA = re.compile(r"\bmora(?:m)? com (?:voce|vc)\b.*\b(?:mae|pai|pais)\b|\bcom quem (?:ele|ela|eles|"
                                     r"elas|a crianca|o menino|a menina) mora")
_MORA_COM_QUEM_FALA = re.compile(r"^(?:mora |moram )?(?:comigo|aqui(?: em casa| comigo)?|com a gente|com nos|com eu|"
                                 r"sim comigo|e comigo|eles moram comigo|ele mora comigo|ela mora comigo)$")
_MORA_COM_OS_PAIS = re.compile(r"\bcom (?:a |o |os )?(?:mae|pai|pais)\b|^(?:a mae|o pai|os pais|mae|pai)(?: dele| dela)?$")


def _crianca_mora_com_pela_resposta(entrada: Entrada, saida: Saida) -> None:
    """Resposta curta a "Ele mora com você ou com a mãe/o pai?" grava crianca_mora_com (07/12: "comigo" virou
    moradores_fora_do_grupo e a criança que mora com o tio foi para o contrato)."""
    if saida.fatos_depois.get("crianca_mora_com") or str(saida.fatos_depois.get("beneficiario_relacao") or "") in (
            "filho", "proprio"):
        return
    if not _PERGUNTA_COM_QUEM_MORA.search(normalizar_texto(" ".join(_ultimo_bloco_sem_o_lead(entrada.historico)))):
        return
    resposta = normalizar_texto(" ".join(entrada.novas))
    valor = "quem_fala" if _MORA_COM_QUEM_FALA.match(resposta) else "mae_pai" if _MORA_COM_OS_PAIS.search(resposta) \
        else None
    if not valor:
        return
    if valor == "quem_fala":
        # "comigo" não é morador fora do grupo: é com quem a criança mora.
        saida.fatos_novos[:] = [f for f in saida.fatos_novos if not (
            f.get("chave") == "moradores_fora_do_grupo" and normalizar_texto(str(f.get("valor"))) == "comigo")]
        if normalizar_texto(str(saida.fatos_depois.get("moradores_fora_do_grupo") or "")) == "comigo":
            saida.fatos_depois.pop("moradores_fora_do_grupo", None)
    saida.fatos_novos.append({"chave": "crianca_mora_com", "valor": valor, "trecho": " ".join(entrada.novas).strip(),
                              "fonte": "extrator"})
    saida.fatos_depois["crianca_mora_com"] = valor


_SO_HIV_OU_DEPENDENCIA = re.compile(r"\b(?:hiv|aids|soropositiv\w*|alcool\w*|dependen\w*|drog\w*|crack|cocaina|"
                                    r"maconha|vici\w*|bebida|caps ad)\b")
_OUTRA_CONDICAO = re.compile(r"\b(?:autis\w*|tea|tdah|tod|down|deficien\w*|paralisia|epilep\w*|cegueira|cego|surd\w*|"
                             r"esquizofren\w*|bipolar|depress\w*|intelectual|sindrome|cancer|avc|amput\w*|cadeirante)\b")
LINHA_ADULTO_SO_HIV_OU_DEPENDENCIA = (
    "(sistema) Decisão do escritório: este produto é para crianças e adolescentes com autismo, TDAH e TOD; adulto cuja "
    "condição é só dependência química e/ou HIV não segue. Se ainda não perguntou nesta conversa, pergunte UMA vez, antes "
    "de encerrar: \"Além disso, ele(a) tem alguma outra condição de saúde, como depressão, problema psiquiátrico ou "
    "físico?\" (com outra condição, siga a qualificação). Se o lead pediu ajuda (vício ou crise), acolha antes e diga "
    "que o CAPS AD, pelo SUS, atende de graça. Depois explique com carinho, sem \"não garante\" nem \"não se enquadra\": "
    "\"o nosso trabalho é focado em crianças e adolescentes com autismo, TDAH e TOD, então não conseguimos seguir com "
    "esse caso\", e acione o Desqualificado.")


# Auditoria de 10/12 (BPC Autismo, 3 leads adultos de 38, 43 e 41 anos): a IA perguntou "e na escola?", pediu laudo
# "das terapeutas ou da escola" e mandou o áudio "como funciona o BPC para a criança" para quem pedia para si.
LINHA_BENEFICIARIO_ADULTO = ("(sistema) Quem vai receber é ADULTO (18 anos ou mais). Não pergunte de escola, professora "
                             "nem terapeutas da escola, e não fale \"a criança\": pergunte como a condição atrapalha o dia "
                             "a dia, o trabalho e a vida em casa; laudo e relatório são do médico ou do CAPS. Não mande "
                             "áudio ou vídeo feito para criança.")


def _beneficiario_adulto_no_bpc_infantil(produto: Any, fatos: dict[str, Any]) -> bool:
    from app.contrato.dados import idade_do_titular

    if _familia(produto) != "bpc_infantil":
        return False
    idade = idade_do_titular(fatos)
    if idade is not None:
        return idade >= 18
    return normalizar_texto(str(fatos.get("beneficiario_relacao") or "")) in (
        "proprio", "propria", "eu", "o proprio", "a propria", "eu mesmo", "eu mesma")


_MIDIA_DE_CRIANCA = re.compile(r"crianca|infantil|seu-filho|filho-a|para-o-seu-filho|bebe")


# 12/12 (Elson e Coelho, produção): a IA mandou "Claro, vou mandar um áudio que explica…" + áudio + "Conseguiu entender?";
# o filtro de mídia tirou o áudio (já enviado, ou de criança para adulto), o de repetição tirou a pergunta, e o lead
# recebeu só o anúncio, sem nada depois. Sobre o texto normalizado.
_ANUNCIO_DE_MIDIA = re.compile(
    r"\b(?:vou (?:te |lhe )?(?:mandar|enviar|explicar|mostrar|contar)|(?:te |lhe )?(?:mando|envio) (?:um|o|uma|a) "
    r"(?:audio|video)|segue (?:o|um|a|uma) (?:audio|video)|escuta (?:so|aqui|esse|este|com atencao)|"
    r"(?:da|de) uma (?:olhada|escutada|ouvida)|olha so|vamos la)\b")
_PERGUNTA_SOBRE_MIDIA = re.compile(
    r"\b(?:conseguiu (?:ouvir|escutar|entender|ver|assistir|abrir)|deu (?:pra|para) (?:ouvir|entender|ver)|"
    r"ficou claro|ouviu o audio|viu o video)\b")


def _sem_anuncio_orfao(entrada: Entrada, saida: "Saida", original: list[dict[str, Any]], mensagens: list[dict[str, Any]],
                       destino: str, etapa: str, ferramenta: str, contrato: bool, produto: Any,
                       outro_produto: bool) -> list[dict[str, Any]]:
    """Depois de todos os filtros: (1) se a mídia da resposta saiu, saem também o anúncio dela ("vou mandar um áudio",
    "escuta só") e a pergunta sobre ela ("conseguiu entender?"); (2) se o recorte deixou a resposta sem nada que puxe o
    próximo passo, vai a próxima pergunta do roteiro (a mesma reserva do recorte da trava). Só age quando algum filtro
    tirou parte do que a IA escreveu; despedida, "faço depois", luto, crise, passagem e contrato ficam como estão."""
    if any(e.get("tipo") in ("midia_desconhecida", "midia_de_outra_situacao") for e in saida.eventos):
        # Link inventado ou de outra situação: já tem tratamento próprio (a parte sai, ou a mensagem fixa).
        return mensagens
    midia_antes = [m for m in original if m.get("tipo") == "midia"]
    midia_depois = [m for m in mensagens if m.get("tipo") == "midia"]
    tirou_midia = bool(midia_antes) and not midia_depois
    if tirou_midia:
        def _da_midia(texto: str) -> bool:
            normal = normalizar_texto(texto)
            # O anúncio sai só sem pergunta junto ("Então vamos lá: qual a idade dele?" fica).
            return bool(_PERGUNTA_SOBRE_MIDIA.search(normal) or ("?" not in texto and _ANUNCIO_DE_MIDIA.search(normal)))
        sem_anuncio = [m for m in mensagens if not (m.get("tipo") == "texto" and _da_midia(str(m.get("texto") or "")))]
        if len(sem_anuncio) != len(mensagens):
            saida.eventos.append(_evento("anuncio_sem_midia_retirado", "info", "lawchat",
                                         "A mídia da resposta não foi enviada; o anúncio dela e a pergunta sobre ela "
                                         "também saíram.", etapa=etapa))
            mensagens = sem_anuncio
    textos_antes = [str(m.get("texto") or "") for m in original if m.get("tipo") == "texto"]
    textos_depois = [str(m.get("texto") or "") for m in mensagens if m.get("tipo") == "texto"]
    recortou = tirou_midia or len(textos_depois) < len(textos_antes) or (
        any("?" in t for t in textos_antes) and not any("?" in t for t in textos_depois))
    if not recortou or outro_produto or entrada.novas_antes_da_pergunta or midia_depois or _na_crise(entrada, saida):
        return mensagens
    if mensagens and not _sem_pergunta_no_fim(mensagens, etapa, destino, ferramenta, saida.fatos_depois, entrada.novas):
        return mensagens
    if not mensagens and (destino or etapa in ETAPAS_SEM_PERGUNTA_NO_FIM or ferramenta == "zapsign"):
        return mensagens
    pergunta = _pergunta_de_reserva(entrada, saida, contrato, bool(mensagens), produto, etapa, mensagens)
    if not pergunta:
        novas = " ".join(re.findall(r"\w+", normalizar_texto(" ".join(map(str, entrada.novas or [])))))
        if mensagens or _se_despediu(list(entrada.novas or [])) or _SO_AGRADECEU.fullmatch(novas) \
                or _recusou_ou_vai_pensar(entrada):
            return mensagens
        # Sem próximo passo e sem texto nenhum: a resposta da IA como veio (como em _sem_o_barrado), nunca o silêncio.
        return [m for m in original if m.get("tipo") == "texto"]
    saida.eventos.append(_evento("pergunta_depois_do_recorte", "info", "lawchat",
                                 "Os filtros tiraram a mídia ou a pergunta da resposta e ela ficou sem o próximo passo; "
                                 "foi a próxima pergunta do roteiro.", pergunta=pergunta[:200], etapa=etapa))
    return mensagens + [{"tipo": "texto", "texto": pergunta}]


ORIENTACAO_MIDIA_DE_CRIANCA = (
    "Quem vai receber o benefício é adulto: o áudio ou vídeo que você escolheu é feito para criança e não vai. Nesta "
    "resposta não mande mídia: explique em texto curto (2 ou 3 frases), falando do adulto, e termine com a pergunta do "
    "roteiro.")


def _e_midia_de_crianca(m: dict[str, Any]) -> bool:
    url = str(m.get("url") or "")
    return m.get("tipo") == "midia" and bool(_MIDIA_DE_CRIANCA.search(
        normalizar_texto(url).replace(" ", "-") + " " + url.lower()))


def _sem_midia_de_crianca_para_adulto(produto: Any, saida: "Saida", mensagens: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not _beneficiario_adulto_no_bpc_infantil(produto, saida.fatos_depois):
        return mensagens
    ficam = [m for m in mensagens if not _e_midia_de_crianca(m)]
    if len(ficam) == len(mensagens) or not any(m.get("tipo") == "texto" for m in ficam):
        return mensagens                       # sem outro texto, a mídia fica (melhor que a resposta vazia)
    saida.eventos.append(_evento("midia_de_crianca_para_adulto", "info", "lawchat",
                                 "Áudio ou vídeo feito para criança não foi enviado: quem vai receber é adulto."))
    return ficam


def _adulto_so_hiv_ou_dependencia(produto: Any, fatos: dict[str, Any]) -> bool:
    """Decisão do dono (07/12, Maria Elena: filho de 48 anos com HIV e alcoolismo): no BPC do Autismo/TDAH/TOD, adulto
    (18+) cuja condição é só dependência química e/ou HIV é desqualificado. Criança ou adolescente com HIV segue."""
    from app.contrato.dados import idade_do_titular

    if _familia(produto) != "bpc_infantil":
        return False
    idade = idade_do_titular(fatos)
    # 10/12 (lead real, contrato assinado): o lead pede para si mesmo e a idade não ficou anotada (respondeu a cidade).
    # Quem pede o BPC para si é adulto: a regra vale sem a idade.
    para_si = normalizar_texto(str(fatos.get("beneficiario_relacao") or "")) in (
        "proprio", "propria", "eu", "o proprio", "a propria", "eu mesmo", "eu mesma")
    if (idade is None and not para_si) or (idade is not None and idade < 18):
        return False
    condicao = normalizar_texto(str(fatos.get("condicao_saude") or ""))
    return bool(_SO_HIV_OU_DEPENDENCIA.search(condicao)) and not _OUTRA_CONDICAO.search(condicao)


def _crianca_longe_dos_pais(fatos: dict[str, Any]) -> bool:
    """Quem vai receber é criança e não mora com a mãe nem com o pai (decisão de 30/11: guarda sem adoção desqualifica;
    o roteiro manda para a análise da equipe)."""
    from app.contrato.dados import idade_do_titular

    if str(fatos.get("crianca_mora_com") or "") not in ("quem_fala", "outro"):
        return False
    if str(fatos.get("beneficiario_relacao") or "") in ("filho", "proprio"):
        return False
    if str(fatos.get("guarda_com_quem_fala") or "") == "sim":
        return False                        # decisão do dono (07/12): quem tem a guarda é o responsável e segue normal
    idade = idade_do_titular(fatos)
    return idade is None or idade < 18


_PERGUNTA_DA_GUARDA = re.compile(r"\bguarda\b")
_GUARDA_E_MINHA = re.compile(r"^(?:eu|sou eu|e eu|eh eu|eu mesm[oa]|eu tenho|tenho|tenho sim|sim eu|sim tenho|e minha|"
                             r"minha|comigo|esta comigo|ta comigo|eu que tenho|sou eu que tenho)$")
_GUARDA_DOS_PAIS = re.compile(r"\b(?:mae|pai|pais)\b")
LINHA_GUARDA_DE_QUEM_FALA = ("(sistema) Quem conversa tem a guarda da criança: é o responsável legal. Siga a triagem "
                             "normal e, qualificado, passe para o Closer (quem tem a guarda assina o contrato). Não mande "
                             "para a equipe só porque a criança não mora com a mãe ou o pai.")


def _guarda_pela_resposta(entrada: Entrada, saida: Saida) -> None:
    """Decisão do dono (07/12, lead real: tio com a guarda do sobrinho de 16 anos, a IA fez a triagem inteira e mandou
    para a equipe): a resposta "Eu" a "quem tem a guarda?" grava guarda_com_quem_fala = sim; "a mãe"/"o pai" = nao."""
    if saida.fatos_depois.get("guarda_com_quem_fala"):
        return
    if not _PERGUNTA_DA_GUARDA.search(normalizar_texto(" ".join(_ultimo_bloco_sem_o_lead(entrada.historico)))):
        return
    resposta = normalizar_texto(" ".join(entrada.novas))
    valor = "sim" if _GUARDA_E_MINHA.match(resposta) else "nao" if _GUARDA_DOS_PAIS.search(resposta) else None
    if valor:
        saida.fatos_novos.append({"chave": "guarda_com_quem_fala", "valor": valor,
                                  "trecho": " ".join(entrada.novas).strip(), "fonte": "extrator"})
        saida.fatos_depois["guarda_com_quem_fala"] = valor


# Teste do dono (07/12, BPC do sobrinho com TDAH): "como o TDAH afeta o dia a dia?" -> "isso atrapalha muito o
# desenvolvimento dele"; "ele tem dificuldade na escola, fica agressivo...?" -> "Muita dificuldade, não assimila as
# instruções"; e a IA perguntou pela 3ª vez "Ele tem muita dificuldade na escola por causa do TDAH?". A limitação só virou
# fato no "Sim". O lead estressa e pode parar de responder. Resposta que descreve a dificuldade já é o "sim".
_PERGUNTA_DA_LIMITACAO = re.compile(r"\b(?:afeta\w*|atrapalha\w*|dificuldade\w*|dia a dia|rotina|limita\w*|agressiv\w*|"
                                    r"para quiet\w*|obedece\w*|consegue|desenvolvimento|comportamento)\b")
_RESPOSTA_DE_LIMITACAO = re.compile(r"\b(?:atrapalha\w*|dificuldade\w*|dificil|nao consegue|nao assimila|nao aprende|"
                                    r"nao entende|nao fala|nao obedece|nao para|agressiv\w*|prejudica\w*|afeta\w*|"
                                    r"limita\w*|crises?|depende de|precisa de ajuda|muito|bastante|demais|sim)\b")
_RESPOSTA_SEM_LIMITACAO = re.compile(r"^(?:nao|nada|nenhum\w*|normal\w*|tranquil\w*|nao tem|nao muito)$|\bnao (?:atrapalha|afeta|limita)\b"
                                     r"|\bnenhuma dificuldade\b|\b(?:vive|leva uma vida) normal\b")


def _limitacao_pela_resposta(entrada: Entrada, saida: Saida) -> None:
    """BPC: a resposta que descreve a dificuldade do dia a dia grava sequela = sim (a limitação), para a IA não perguntar
    a mesma coisa de novo com outras palavras."""
    if saida.fatos_depois.get("sequela") not in (None, "", "nao_sabe"):
        return
    if not _PERGUNTA_DA_LIMITACAO.search(normalizar_texto(" ".join(_ultimo_bloco_sem_o_lead(entrada.historico)))):
        return
    resposta = normalizar_texto(" ".join(entrada.novas))
    if not resposta or _RESPOSTA_SEM_LIMITACAO.search(resposta) or not _RESPOSTA_DE_LIMITACAO.search(resposta):
        return
    saida.fatos_novos.append({"chave": "sequela", "valor": "sim", "trecho": " ".join(entrada.novas).strip()[:200],
                              "fonte": "extrator"})
    saida.fatos_depois["sequela"] = "sim"


# Lead real (Coelho, 16/12): "Você tem algum documento médico desse acidente?" -> "Foi há quase 30 anos / Não tenho
# mais" e o extrator não gravou documento_medico; a trava de desqualificar não viu o "não" e o contrato saiu.
_PERGUNTOU_DOCUMENTO_MEDICO = re.compile(r"\b(?:documento|laudo|atestado|exame|prontuario|relatorio)s?\b.{0,40}"
                                         r"\b(?:medic|acidente|epoca|hospital)|\bdocumento medico\b")
_NAO_TEM_DOCUMENTO = re.compile(r"^(?:nao|n|nada|nenhum\w*)\b|\bnao (?:tenho|tem|possuo|guardei|ficou)\b|\bperdi\b|"
                                r"\bjoguei fora\b|\bnenhum (?:documento|papel|laudo)\b|\bnao fui (?:ao|no|a) "
                                r"(?:medico|hospital|posto)\b")
_TALVEZ_TENHA_DOCUMENTO = re.compile(r"\bnao sei\b|\bvou (?:procurar|ver|olhar|atras)\b|\bhospital (?:tem|deve)\b|"
                                     r"\bacho que (?:tenho|tem)\b|\bpreciso (?:ver|procurar)\b|\btalvez\b|\bsim\b|"
                                     r"(?<!nao )\btenho (?:sim|o|a|um|uma|os|as)\b")


# 17/12 (Elson 4d5e789b, BPC): "seiscentos e cinquenta por semana" (uns R$ 2.800 por mês para 2 pessoas), a IA perguntou
# quantas diárias, o lead disse "Sim" e o caso foi ao Closer e à ficha sem a renda do mês.
_RENDA_SEM_MES = re.compile(r"\b(?:semana\w*|semanal|diaria\w*|por dia|diario|quinzena\w*|quinzenal|por hora)\b")
PERGUNTA_RENDA_DO_MES = "Somando tudo, quanto entra de renda na casa por mês, mais ou menos?"
ORIENTACAO_RENDA_DO_MES = (
    "A renda da casa foi dita por semana, por dia ou por diária e ainda não há o valor do mês. Não passe para o Closer: "
    "pergunte, curto, quanto entra por mês somando tudo (pode ser aproximado).")
# 17/12 (Coelho e63db815): o lead mandou só a foto do corte ("Não é um documento, laudo...") e a IA disse "Recebi aqui
# os documentos médicos" (no Coelho, sem documento o caso não segue).
_DIZ_RECEBEU_DOCUMENTO = re.compile(r"\brecebi (?:aqui )?(?:os |o |seus |seu |sua |suas |a |as )?(?:documento\w*|laudo\w*|"
                                    r"atestado\w*|exame\w*|relatorio\w*|receita\w*|prontuario\w*)")
_E_DOCUMENTO = re.compile(r"\blead enviou (?:o|um) documento|\b(?:laudo|atestado|receita|relatorio|exame|prontuario|"
                          r"raio|ressonancia|tomografia|cat)\b")
ORIENTACAO_NAO_RECEBEU_DOCUMENTO = (
    "Você disse que recebeu documentos médicos, mas o lead não mandou nenhum documento (uma foto de ferimento ou de "
    "lugar não é documento). Não diga que recebeu documento; se o roteiro pede, pergunte se ele tem algum documento "
    "médico da época do acidente.")


def _diz_que_recebeu_documento(entrada: Entrada, textos: list[str]) -> bool:
    if not any(_DIZ_RECEBEU_DOCUMENTO.search(normalizar_texto(t)) for t in textos):
        return False
    mandados = [normalizar_texto(str(m.get("texto") or "")) for m in entrada.historico or [] if m.get("autor") == "lead"]
    mandados += [normalizar_texto(str(t or "")) for t in entrada.novas or []]
    for fala in mandados:
        if "lead enviou" not in fala:
            continue
        if "nao e um documento" in fala or "nao e documento" in fala:
            continue
        if _E_DOCUMENTO.search(fala):
            return False
    return True


PERGUNTA_DOCUMENTO_MEDICO = ("Você tem algum documento médico da época do acidente, como atestado, exame, raio-x ou "
                             "ficha do hospital ou posto?")
ORIENTACAO_PERGUNTE_DOCUMENTO = (
    "Antes de passar para o Closer, falta saber se existe algum documento médico da época do acidente (atestado, "
    "exame, raio-x, laudo, ficha do hospital ou posto), que decide este caso. Não passe agora e não diga que pode "
    "ajudar: deixe transferir_para vazio e pergunte só isso, curto.")


# 19/12 (dono): "podemos te ajudar" sem saber nem o ano do acidente (Sousa & Costa 59f42a85, Elson fee66997, Viana 737f994e).
# Sem o ano não dá para aplicar a regra do acidente antigo. Não exclui ninguém: pergunta uma vez; o mês não importa; se o
# lead não souber, segue. O que ele já disse na conversa ("outubro de 2024", "tá com três anos") vale.
PERGUNTA_ANO_DO_ACIDENTE = ("Você lembra pelo menos o ano em que isso aconteceu? Se não lembrar, me diz mais ou menos há "
                            "quantos anos foi.")
ORIENTACAO_PERGUNTE_O_ANO = (
    "Ainda não se sabe nem o ano do acidente (ou de quando o problema começou). Não passe para o Closer e não diga que pode "
    f"ajudar: deixe transferir_para vazio e pergunte só isso: \"{PERGUNTA_ANO_DO_ACIDENTE}\"")
_UM_NUMERO = r"(?:\d{1,2}|um|uma|dois|duas|tres|quatro|cinco|seis|sete|oito|nove|dez|doze|quinze|vinte|trinta)"
# "Uns 19, 20 anos", "uns 5 ou 6 anos", "de 10 a 12 anos": dois números também dizem o tempo (roteiro sc02, 19/12).
_NUMERO_DITO = rf"{_UM_NUMERO}(?: (?:ou |a |pra |para )?{_UM_NUMERO})?"
_TEMPO_DITO = re.compile(
    rf"\b(?:19[5-9]\d|20[0-3]\d)\b|\b\d{{1,2}}/\d{{1,2}}/\d{{2}}\b|\b(?:ha|faz|tem|ta com|uns|umas|mais de|quase|a) (?:uns |umas |mais de |quase )?"
    rf"{_NUMERO_DITO} (?:anos?|mes(?:es)?|dias?|semanas?)\b|\b{_NUMERO_DITO} (?:anos?|mes(?:es)?|dias?|semanas?) atras\b|"
    r"\b(?:ano|mes|semana) passad[oa]\b|\b(?:esse|este|nesse|neste) (?:ano|mes)\b|\b(?:hoje|ontem|anteontem)\b")


def _falta_o_ano_do_acidente(entrada: Entrada, saida: Saida) -> bool:
    fatos = saida.fatos_depois
    if fatos.get("acidente_ano") not in (None, "") or fatos.get("acidente_quando_incerto") == "sim":
        return False
    alvo = normalizar_texto(PERGUNTA_ANO_DO_ACIDENTE)[:40]
    if any(m.get("autor") != "lead" and alvo in normalizar_texto(str(m.get("texto") or "")) for m in entrada.historico or []):
        return False                              # uma vez só: se ele não soube, o caso segue
    falas = [str(m.get("texto") or "") for m in entrada.historico or [] if m.get("autor") == "lead"] + list(entrada.novas or [])
    return not any(_TEMPO_DITO.search(normalizar_texto(f)) for f in falas if "lead enviou" not in normalizar_texto(f))


# Dono, 19/12: "o mês é importante só no Período de Graça, aí de fato precisamos desse dado". Marisete 78811c13, Vandre
# c44b8e3b e Reinaldo 7d5323ac: a IA disse "vou confirmar seu vínculo" e, sem perguntar nada, "Maravilha! Nós podemos te
# ajudar". Antes do Closer: a saída do último emprego (mês e ano), o mês que faltar e o seguro-desemprego. Cada pergunta
# uma vez só: quem não sabe segue o roteiro.
PERGUNTA_SAIDA_DO_PERIODO = ("Qual foi a última vez que você trabalhou de carteira assinada antes do acidente? Me diz o mês e "
                             "o ano, pode ser aproximado.")
PERGUNTA_MES_DA_SAIDA = "Você lembra mais ou menos em que mês de {ano} saiu desse emprego?"
PERGUNTA_MES_DO_ACIDENTE = "E o acidente, você lembra mais ou menos em que mês de {ano} foi?"
PERGUNTA_SEGURO_DO_PERIODO = "Depois que saiu desse emprego, você recebeu seguro-desemprego?"
ORIENTACAO_DATA_DO_PERIODO = (
    "No Período de Graça a conta precisa das datas e falta uma. Não passe para o Closer nem diga que dá para ajudar: deixe "
    "transferir_para vazio e pergunte só isso: \"{pergunta}\"")
_PERGUNTOU_A_SAIDA = re.compile(
    r"\bultim[ao] (?:vez|emprego)\b.{0,60}\bcarteira\b|"
    r"\b(?:quando|que mes|que ano|mes e (?:o )?ano|quanto tempo)\b.{0,50}\b(?:saiu|saida|tinha saido|demitid\w*|demissao)\b")
_NAO_LEMBRA_O_MES = re.compile(r"\bso (?:me )?(?:lembro|sei)\b.{0,12}\bano\b|\bnao (?:me )?(?:lembro|sei|recordo)\b.{0,20}\bmes\b|"
                               r"\bmes\b.{0,20}\bnao (?:me )?(?:lembro|sei|recordo)\b")
_DISSE_TEMPO_SEM_CARTEIRA = re.compile(
    rf"\b{_NUMERO_DITO} (?:mes(?:es)?|anos?|dias?|semanas?)\b.{{0,25}}\b(?:sem carteira|desempregad\w*|sem registro|parad[oa]|"
    rf"(?:tinha|havia) saido|que (?:eu )?sai|antes do acidente)\b|\b(?:desempregad\w*|(?:tinha|havia) saido|sem carteira)\b"
    rf".{{0,30}}\b(?:ha|fazia|uns|tinha) (?:uns )?{_NUMERO_DITO} (?:mes(?:es)?|anos?|dias?|semanas?)\b")


_PERGUNTOU_SE_TEVE_CARTEIRA = re.compile(r"\bantes do acidente\b.{0,60}\btrabalh\w* de carteira\b|"
                                         r"\btrabalh\w* de carteira\b.{0,40}\bantes do acidente\b")


def _negou_carteira_antes(entrada: Entrada) -> bool:
    conversa = [(m.get("autor"), str(m.get("texto") or "")) for m in entrada.historico or []]
    conversa += [("lead", str(t)) for t in entrada.novas or []]
    for i, (autor, texto) in enumerate(conversa):
        if autor == "lead" or not any(_PERGUNTOU_SE_TEVE_CARTEIRA.search(normalizar_texto(q)) for q in _PERGUNTA.findall(texto)):
            continue
        resposta = next((normalizar_texto(t) for a, t in conversa[i + 1:] if a == "lead" and t.strip()), "")
        if re.match(r"(?:nao|nunca|n)\b(?! (?:me )?(?:lembro|sei|recordo))", resposta):
            return True
    return False


def _falta_no_periodo_de_graca(entrada: Entrada, saida: Saida) -> str | None:
    """A pergunta que a conta do período de graça ainda precisa e a IA não fez, ou None."""
    from app.cerebro import auxilio_acidente as aa

    fatos = saida.fatos_depois
    vinculo = str(fatos.get("vinculo_na_data") or "")
    if vinculo == "clt" or _segurado_especial(entrada, saida):
        return None
    if str(fatos.get("auxilio_doenca") or "") == "sim" and vinculo != "mei_autonomo_ci":
        return None                               # o INSS pagou por este acidente: o roteiro dispensa as datas
    perguntas = [normalizar_texto(p) for m in entrada.historico or [] if m.get("autor") != "lead"
                 for p in _PERGUNTA.findall(str(m.get("texto") or ""))]
    falas = " | ".join(_so_a_fala_do_lead(t) for t in
                       [m.get("texto") for m in entrada.historico or [] if m.get("autor") == "lead"] + list(entrada.novas or []))

    def ja_perguntou(*padroes: str, menos: str = r"(?!)") -> bool:
        return any(all(re.search(p, q) for p in padroes) and not re.search(menos, q) for q in perguntas)

    ano_saida, ano_acidente = _ano(fatos.get("demissao_ano")), _ano(fatos.get("acidente_ano"))
    sabe_o_tempo = fatos.get("demissao_meses_antes_do_acidente") not in (None, "") \
        or str(fatos.get("demissao_ha_muitos_anos") or "") == "sim" or bool(_DISSE_TEMPO_SEM_CARTEIRA.search(falas))
    if not sabe_o_tempo and not ano_saida:
        # 19/12 (Cleyton aa0d7a99): "antes do acidente, você chegou a trabalhar de carteira assinada?" -> "Em outro serviço
        # sim". É pergunta de sim ou não, não a da data: só encerra o assunto quando o lead diz que nunca teve carteira.
        if any(_PERGUNTOU_A_SAIDA.search(q) for q in perguntas) or fatos.get(MARCA_SEM_CARTEIRA_ANTES) \
                or _negou_carteira_antes(entrada):
            return None
        return PERGUNTA_SAIDA_DO_PERIODO
    if not sabe_o_tempo and ano_acidente and 0 <= ano_acidente - ano_saida <= 3:
        if fatos.get("demissao_mes") in (None, "") \
                and not ja_perguntou(r"\bmes\b", menos=r"\bmes e (?:o )?ano\b|\bacidente\b|\bpor mes\b"):
            return PERGUNTA_MES_DA_SAIDA.format(ano=ano_saida)
        if fatos.get("acidente_mes") in (None, "") and not _NAO_LEMBRA_O_MES.search(falas) \
                and not ja_perguntou(r"\bmes\b", r"\bacidente\b", menos=r"\bmes e (?:o )?ano\b"):
            return PERGUNTA_MES_DO_ACIDENTE.format(ano=ano_acidente)
    if fatos.get("seguro_desemprego") in (None, "") and not ja_perguntou(r"\bseguro desemprego\b|\bparcelas do governo\b"):
        try:
            conta = aa.calcular_periodo_graca({c: fatos.get(c) for c in (
                "acidente_mes", "acidente_ano", "demissao_mes", "demissao_ano", "demissao_meses_antes_do_acidente",
                "demissao_ha_muitos_anos", "dez_anos_contribuicao") if fatos.get(c) not in (None, "")})
        except (TypeError, ValueError):
            return None
        if "seguro_desemprego" in conta.faltam:
            return PERGUNTA_SEGURO_DO_PERIODO
    return None


# Leitura de 1.756 leads (13 a 19/12): de 192 passagens ao Closer no Auxílio, 17 sem a pergunta da sequela, 16 sem a do
# advogado e 22 sem a do documento. Quem passa pelo Período de Graça (78811c13, 624976e1, 4594bcc7) ou pela trilha rural
# (edf710b4, 63a9d6c1) pulava a do advogado. Só segura o que NUNCA foi perguntado nem contado: pergunta feita e respondida
# de qualquer jeito não volta, e a resposta não exclui ninguém aqui (quem desqualifica são as regras do motivo).
PERGUNTAS_ANTES_DO_CLOSER_AA = {
    "sequela": "O acidente deixou alguma sequela ou limitação, mesmo que leve, como dor, perda de força ou de movimento?",
    "documento_medico": PERGUNTA_DOCUMENTO_MEDICO,
    "vinculo_na_data": "Na época do acidente, você trabalhava de carteira assinada?",
    "tem_advogado_no_caso": "Você já tem algum advogado cuidando do pedido de auxílio-acidente?",
}
MARCA_SEGUROU_O_CLOSER = "_segurou_o_closer"      # {pergunta: vezes}: nenhuma segura a passagem mais de 2 vezes
_JA_SEGURAM_O_CLOSER = {
    "closer_com_motivo_de_desqualificar", "closer_sem_perguntar_documento", "closer_sem_ano_do_acidente",
    "closer_sem_data_do_periodo", "closer_sem_periodo_de_graca", "causa_nao_confirmada", "doenca_sem_acidente",
    "outro_escritorio_sem_confirmar", "advogado_com_contrato", "servidor_sem_regime", "saida_depois_do_acidente",
    "nao_entendeu", "portao_de_fatos"}
_ASSUNTO_ANTES_DO_CLOSER = {
    "sequela": re.compile(r"\b(?:sequela\w*|limita\w*|dor|dores|doi|doendo|incomoda\w*|atrapalha\w*|dificuldade\w*|"
                          r"perd\w+ (?:a |de |o )?(?:forca|movimento\w*))\b"),
    "documento_medico": re.compile(r"\b(?:documento\w*|laudo\w*|atestado\w*|exame\w*|prontuario\w*|raio ?x|receita\w*)\b"),
    "vinculo_na_data": re.compile(r"\b(?:carteira|clt|registrad\w*|fichad\w*|(?:com|sem) registro)\b"),
    "tem_advogado_no_caso": re.compile(r"\ba[dv]?[ei]?vogad\w*\b|\boutro escritorio\b"),
}
_SERVIDOR_NA_FALA = re.compile(r"\b(?:funcionari[oa]|servidor[a]?) public[oa]\b|\b(?:trabalh\w+|motorista|concursad[oa]) "
                               r"(?:\w+ ){0,2}(?:prefeitura|(?:pro|pelo) estado)\b")
_DOCUMENTO_QUE_NAO_E_MEDICO = re.compile(r"\b(?:rural|roca|pesca|produtor|pronaf|sindicato|cpf|rg|certidao)\b")
# O que o lead contou sem ninguém perguntar. "Sequela" solta não vale: está no texto pronto do anúncio (c9e8db83).
_CONTOU_ANTES_DO_CLOSER = {
    "sequela": re.compile(r"\b(?:dor|dores|doi|doendo|incomoda\w*|atrapalha\w*|dificuldade\w*|manc\w*|pinos?|placas?|"
                          r"parafusos?|haste|protese|amput\w*|atrofi\w*|nao consigo|travad\w*|inchad\w*|dormente|dormencia|hern\w*|"
                          r"nao (?:dobr|mex|fech|abr|estic|estir|levant|sint|pis|and|vira|gira)\w*|so (?:dobr|mex|abr|levant)\w*|"
                          r"(?:tenho|fiquei|possuo|ficaram) (?:\w+ ){0,3}sequelas?|"
                          r"perdi (?:\w+ ){0,3}(?:forca|movimento\w*|dedos?|visao|audicao)|(?:sem|pouca) forca)\b"),
    "documento_medico": re.compile(r"\b(?:laudo\w*|atestado\w*|raio ?x|exames?|prontuario\w*|ressonancia|tomografia|"
                                   r"ultrass\w+|(?:documentos?|registros?|papeis|papel|ficha) (?:\w+ ){0,2}"
                                   r"(?:medic[oa]s?|hospital|cirurgia|internacao))\b"),
    "vinculo_na_data": re.compile(r"\b(?:carteira assinada|(?:na|minha) carteira(?! de (?:motorista|habilitacao))|"
                                  r"registrad\w*|fichad\w*|clt|mei|autonom\w*|por conta propria|"
                                  r"bico|avuls\w*|informal|sem registro|desempregad\w*|roca|rural|lavoura)\b"),
    "tem_advogado_no_caso": re.compile(r"\badvogad\w* nao\b(?! (?:me |te )?(?:responde|retorna|deu|da|fez|quis|falou|atende))"),
}


def _ja_tratou_antes_do_closer(chave: str, entrada: Entrada) -> bool:
    """O assunto já foi perguntado e respondido (qualquer resposta) ou o lead já contou sozinho."""
    padrao = _ASSUNTO_ANTES_DO_CLOSER[chave]
    historico = list(entrada.historico or [])
    for i, m in enumerate(historico):
        if m.get("autor") == "lead":
            continue
        texto = str(m.get("texto") or "")
        if chave == "documento_medico" and _DOCUMENTO_QUE_NAO_E_MEDICO.search(normalizar_texto(texto)):
            continue                              # a pergunta da prova rural não é a do documento médico
        for q in _PERGUNTA.findall(texto):
            if not padrao.search(normalizar_texto(q)):
                continue
            if any(str(t or "").strip() for t in entrada.novas or []) or any(
                    x.get("autor") == "lead" and str(x.get("texto") or "").strip() for x in historico[i + 1:]):
                return True
    falas = [_so_a_fala_do_lead(m.get("texto")) for m in historico if m.get("autor") == "lead"]
    falas += [_so_a_fala_do_lead(t) for t in entrada.novas or []]
    if chave == "tem_advogado_no_caso" and any(_SEM_ADVOGADO.search(f) for f in falas):
        return True
    if chave == "documento_medico" and _lead_mandou_documento_medico(entrada):
        return True
    return any(_CONTOU_ANTES_DO_CLOSER[chave].search(f) for f in falas)


def _falta_antes_do_closer_aa(entrada: Entrada, saida: Saida, etapa: str, regras: Any = None) -> list[str]:
    """As perguntas obrigatórias do Auxílio-Acidente que ninguém fez nem o lead contou, na ordem do roteiro."""
    seguradas = entrada.fatos.get(MARCA_SEGUROU_O_CLOSER) or {}
    faltam = []
    for chave in PERGUNTAS_ANTES_DO_CLOSER_AA:
        if saida.fatos_depois.get(chave) not in (None, "") or _inteiro(seguradas.get(chave)) >= 2:
            continue
        if chave == "vinculo_na_data" and (etapa != "sdr" or _segurado_especial(entrada, saida)):
            continue                              # no Período de Graça e no rural o vínculo já foi tratado
        if chave == "vinculo_na_data" and _SERVIDOR_NA_FALA.search(" | ".join(
                _so_a_fala_do_lead(t) for t in [m.get("texto") for m in entrada.historico or []
                                                if m.get("autor") == "lead"] + list(entrada.novas or []))):
            continue                              # servidor (0ccf6ead, motorista da prefeitura): a pergunta é a do regime
        if chave == "tem_advogado_no_caso" and getattr(regras, "perguntar_advogado", True) is False:
            continue
        if not _ja_tratou_antes_do_closer(chave, entrada):
            faltam.append(chave)
    return faltam


def _orientacao_falta_aa(faltam: list[str]) -> str:
    texto = ("Falta uma pergunta obrigatória do roteiro que ainda não foi feita. Não passe para o Closer nem diga que pode "
             "ajudar: responda antes, em 1 frase, se o lead perguntou algo, deixe transferir_para vazio e pergunte só isto: "
             f"\"{PERGUNTAS_ANTES_DO_CLOSER_AA[faltam[0]]}\" Qualquer resposta serve: não pergunte de novo depois.")
    if len(faltam) > 1:
        texto += (" Nas próximas respostas, uma por vez, faltam também: "
                  + " ".join(PERGUNTAS_ANTES_DO_CLOSER_AA[c] for c in faltam[1:]))
    return texto


def _renda_nunca_perguntada_bpc(produto: Any, fatos: dict[str, Any], entrada: Entrada) -> str | None:
    """BPC: a IA insistiu no Closer sem a renda da casa, que a conversa nunca perguntou (Elson 1fa52db2 e 8b3b1eae).
    Perguntada e sem valor, segue "a confirmar" como antes; caso que vai para a equipe não ganha a pergunta."""
    if str(fatos.get("renda_a_conferir") or "") == "sim" or _bpc_para_equipe(produto, fatos) \
            or _falta_pedido_bpc(produto, fatos, entrada):
        return None
    chaves, pergunta = next(x for x in _PROXIMAS_DO_SDR["bpc"] if x[0][0] == "renda_total_reais")
    if any(fatos.get(c) not in (None, "") for c in chaves) or _ia_ja_perguntou(chaves[0], entrada.historico):
        return None
    if _inteiro(fatos.get("pessoas_na_casa")) < 2:      # mora sozinha (8b3b1eae): "dessas pessoas" não cabe
        return "E de renda, entra algum dinheiro por mês na casa hoje? Mais ou menos quanto?"
    return pergunta


PERGUNTA_REGISTRO_NO_DIA = "Só pra eu não errar: no dia do acidente você estava registrado com carteira assinada?"


def _ia_ja_disse(entrada: Entrada, frase: str) -> bool:
    alvo = normalizar_texto(frase)[:50]
    return any(alvo in normalizar_texto(str(m.get("texto") or "")) for m in entrada.historico or []
               if m.get("autor") != "lead")


def _falta_a_saida_do_emprego(entrada: Entrada, saida: Saida) -> bool:
    return str(saida.fatos_depois.get("vinculo_na_data") or "") != "clt" \
        and _falta_no_periodo_de_graca(entrada, saida) == PERGUNTA_SAIDA_DO_PERIODO


def _periodo_sem_conta(entrada: Entrada, produto: Any, saida: Saida, regras: Any) -> str | None:
    """20/12: 4 das 12 desqualificações no Período de Graça saíram sem a conta das datas. Cleyton 38364377 tinha carteira
    assinada na data ("você não estava coberta"; "Como não?") e Paloma 1c9a9980 disse que já teve carteira e ninguém
    perguntou quando. Sem motivo anotado e sem data de saída, a conta não existe: pergunta uma vez."""
    from app.cerebro import catalogo

    fatos = saida.fatos_depois
    if fatos.get(MARCA_SEM_CARTEIRA_ANTES) or str(fatos.get("ja_foi_clt") or "") == "nao" \
            or catalogo.motivo_de_desqualificar(getattr(produto, "config", {}) or {}, fatos) \
            or contexto.cobertura_na_data_do_acidente(fatos, regras):
        return None
    if str(fatos.get("vinculo_na_data") or "") == "clt":
        if _lead_disse_sem_registro(entrada):
            return None
        return ("O lead estava de carteira assinada na data do acidente (está na ficha): o período de graça não se aplica e "
                "isso não desqualifica. Não diga que ele não estava coberto: siga o roteiro e passe para o Closer.")
    if _falta_a_saida_do_emprego(entrada, saida):
        return ("Ninguém perguntou quando foi a última carteira assinada antes do acidente: sem essa data não há conta e não "
                "dá para dizer que ele não estava coberto. Não desqualifique: deixe transferir_para vazio e pergunte só "
                f"isso: \"{PERGUNTA_SAIDA_DO_PERIODO}\"")
    return None


# "documentação médica" também (1a05ccba); documento rural, do contrato ou de outro advogado, não.
_CITA_O_DOCUMENTO_MEDICO = re.compile(r"^(?=.*\b(?:medic[oa]s?|epoca|hospital|laudo|atestado|exame)\b).*"
                                     r"\b(?:sem|nao (?:tem|ter|possui|ha)|falta|faltam)\b.{0,40}\b(?:document\w*|laudo|atestado|exame)\b")


def _documento_a_confirmar(entrada: Entrada, produto: Any, saida: Saida, mensagens: list[dict[str, Any]]) -> bool:
    """A IA encerra por falta de documento médico, e o lead não confirmou isso: motivo anotado agora, ou nenhum motivo
    anotado e a resposta cita o documento."""
    from app.cerebro import catalogo

    if _familia(produto) != "auxilio_acidente":
        return False
    motivo = catalogo.motivo_de_desqualificar(getattr(produto, "config", {}) or {}, saida.fatos_depois)
    pelo_documento = motivo[0] == "documento_medico" if motivo else any(
        _CITA_O_DOCUMENTO_MEDICO.search(normalizar_texto(str(m.get("texto") or ""))) for m in mensagens)
    return pelo_documento and not _ia_ja_disse(entrada, PERGUNTA_DO_MOTIVO["documento_medico"])


def catalogo_sem_documento_desqualifica(produto: Any, saida: Saida) -> bool:
    from app.cerebro import catalogo

    return catalogo.sem_documento_desqualifica(getattr(produto, "config", {}) or {}, saida.fatos_depois)


def _nome_completo_pelo_nome(saida: Saida) -> None:
    """17/12 (Fabrício 50134432): "meu nome completo é Marcelo Antunes Ribeiro" ficou só em nome e o contrato pediu o
    nome completo de novo. Nome com 3 palavras ou mais vale como nome completo quando este ainda não existe."""
    if saida.fatos_depois.get("nome_completo") not in (None, ""):
        return
    nome = str(saida.fatos_depois.get("nome") or "").strip()
    palavras = [p for p in nome.split() if re.fullmatch(r"[^\W\d_]+", p)]
    if len(palavras) < 3 or len(palavras) != len(nome.split()):
        return
    saida.fatos_novos.append({"chave": "nome_completo", "valor": nome, "trecho": nome, "fonte": "extrator"})
    saida.fatos_depois["nome_completo"] = nome


# Dono, 17/12 (Sousa & Costa, Fernando 681e4c0d): "já dei entrada na aposentadoria, fiz uma perícia, estou só esperando
# sair" e "cancelaram o meu benefício para passar para a aposentadoria" não gravavam nada e a IA seguiu o Auxílio-Acidente.
_APOSENTADORIA_PEDIDA = re.compile(
    r"\b(?:dei|demos|deu|dou) entrada (?:\w+ ){0,3}aposentadoria\b|\b(?:ja )?pedi (?:a |minha )?aposentadoria\b|"
    r"\besperando (?:sair|liberar|sai|a resposta|o resultado)\b.{0,25}\baposentadoria\b|"
    r"\baposentadoria\b.{0,15}\b(?:em analise|em andamento|pra sair|para sair|vai sair|saindo)\b|"
    r"\b(?:passar|converter|transformar|virar)\w* (?:\w+ ){0,2}(?:pra|para|em) (?:a |minha )?aposentadoria\b|"
    r"\bpericia d[ao] (?:minha )?aposentadoria\b")
_APOSENTADORIA_NAO_PEDIDA = re.compile(r"\b(?:negad\w*|indeferid\w*|nunca|ainda nao|nao (?:dei|pedi|fiz))\b|"
                                       r"aposentadoria d[ao] (?:minha |meu )?(?:mae|pai|esposa|esposo|marido|mulher|"
                                       r"filh\w*|sogr\w*|av[oó]\w*)\b")


# 17/12 (noite, juiz): "botei com o devogado já faz quase dois anos" (Coelho 09205053), "Acidente foi feito invalidez
# ele advgdo fez" (Coelho 883d2e0d) e "Advogada sumiu" (Meire 1ae8603d) não gravavam advogado nem aposentadoria e a IA
# seguiu a triagem (e os follow-ups) por dias. O motor grava o fato; o SDR confirma uma vez e desqualifica.
_ADVOGADO_NA_FALA = re.compile(
    r"\b(?:botei|coloquei|entrei|dei entrada|to|estou|ja estou|tenho|contratei|peguei|procurei|passei)\b.{0,20}"
    r"\b(?:com |pro |para o |pra |pelo |pela )?(?:um |uma |o |a |meu |minha )?(?:a[dv]?[ei]?vogad|devogad)\w*|"
    r"\b(?:meu|minha|o|a) (?:a[dv]?[ei]?vogad|devogad)\w* (?:falou|disse|fez|ta|esta|entrou|sumiu|desapareceu|"
    r"nao responde|cuida|pegou|botou|colocou)\b|\b(?:a[dv]?[ei]?vogad|devogad|advgd)\w* (?:fez|faz|que fez)\b|"
    r"\bele (?:a[dv]?[ei]?vogad|advgd)\w* fez\b|\b(?:a[dv]?[ei]?vogad|advgd|devogad)\w* sumiu\b")
_SEM_ADVOGADO = re.compile(r"\b(?:nao|nunca|sem)\b.{0,12}\b(?:tenho|tive|tem|peguei|contratei)?\s*(?:um |uma |o |a )?"
                           r"(?:a[dv]?[ei]?vogad|devogad)\w*")
_INVALIDEZ_NA_FALA = re.compile(r"\b(?:aposentad\w*|aposentei|aposentadoria|aposento|encostad\w*|sai|saiu|fez|feito|"
                                r"recebo|ganhei|consegui|\d{4})\b.{0,25}\binvalidez\b|\binvalidez\b.{0,25}\b(?:fez|feito|"
                                r"saiu|recebo|desde|ganhei|consegui|aposent\w*)\b")
_INVALIDEZ_FUTURA = re.compile(r"\b(?:quero|queria|vou|vai|pedir|pedindo|batalhando|tentando|lutando|entrar|dar entrada|"
                               r"pretendo|gostaria|me aposentar|aposentar por)\b.{0,25}\binvalidez\b")
_PERGUNTOU_CARTEIRA = re.compile(r"\b(?:carteira assinada|registrad[oa]|clt|fichad[oa])\b")
_TAVA_REGISTRADO = re.compile(r"\b(?:es)?tav[ao] (?:\w+ )?(?:registrad[oa]|fichad[oa]|de carteira assinada)\b")
_SIM_COM_EMPRESA = re.compile(r"^sim\b.{0,60}\b(?:empresa|firma|registrad\w*|carteira|fichad\w*|clt|pela|na)\b")
_SIM_MAS_SEM_REGISTRO = re.compile(r"\b(?:nao|sem registro|sem carteira|mei|autonom\w*|bico|informal|por conta)\b")


def _so_a_fala_do_lead(texto: Any) -> str:
    """O que o lead disse mesmo, sem a descrição da foto, o documento lido nem a fala encaminhada de outra pessoa
    (18/12: a carta "aposentadoria por invalidez" numa foto gravava aposentado = sim pela fala)."""
    from app.cerebro.extrator import sem_conteudo_de_midia, sem_fala_encaminhada

    return normalizar_texto(sem_fala_encaminhada(sem_conteudo_de_midia(str(texto or ""))))


def _advogado_pela_fala(entrada: Entrada, saida: Saida) -> None:
    if saida.fatos_depois.get("tem_advogado_no_caso") not in (None, ""):
        return
    for texto in entrada.novas or []:
        fala = _so_a_fala_do_lead(texto)
        if _ADVOGADO_NA_FALA.search(fala) and not _SEM_ADVOGADO.search(fala):
            saida.fatos_novos.append({"chave": "tem_advogado_no_caso", "valor": "sim",
                                      "trecho": str(texto).strip()[:200], "fonte": "extrator"})
            saida.fatos_depois["tem_advogado_no_caso"] = "sim"
            return


def _invalidez_pela_fala(entrada: Entrada, saida: Saida) -> None:
    if saida.fatos_depois.get("aposentado") not in (None, ""):
        return
    for texto in entrada.novas or []:
        fala = _so_a_fala_do_lead(texto)
        if _INVALIDEZ_NA_FALA.search(fala) and not _INVALIDEZ_FUTURA.search(fala):
            saida.fatos_novos.append({"chave": "aposentado", "valor": "sim",
                                      "trecho": str(texto).strip()[:200], "fonte": "extrator"})
            saida.fatos_depois["aposentado"] = "sim"
            return


def _clt_pelo_sim(entrada: Entrada, saida: Saida) -> None:
    """ "Sim pela empresa f t segurança" à pergunta da carteira assinada não gravava o vínculo (Cleyton 38364377): o lead
    foi ao Período de Graça e desqualificado com CLT na data do acidente."""
    if saida.fatos_depois.get("vinculo_na_data") not in (None, ""):
        return
    for texto in entrada.novas or []:
        # 18/12 (Renata dc56b891): "Tavo registrado na carteira", dito duas vezes, e a IA perguntou da carteira.
        # Só a frase curta: num relato longo ("em 2021 não estava registrado, no outro tava") quem lê é o extrator.
        if _TAVA_REGISTRADO.search(fala := normalizar_texto(texto or "")) and len(fala) <= 60 and not _SIM_MAS_SEM_REGISTRO.search(fala) \
                and not (re.search(r"\b(?:antes|depois|tinha saido)\b", fala) or "?" in str(texto)):
            saida.fatos_novos.append({"chave": "vinculo_na_data", "valor": "clt", "trecho": str(texto).strip()[:200],
                                      "fonte": "extrator"})
            saida.fatos_depois["vinculo_na_data"] = "clt"
            return
    if not _PERGUNTOU_CARTEIRA.search(normalizar_texto(" ".join(_ultimo_bloco_sem_o_lead(entrada.historico)))):
        return
    primeira = normalizar_texto(next((t for t in entrada.novas or [] if str(t).strip()), "") or "")
    if _SIM_COM_EMPRESA.search(primeira) and not _SIM_MAS_SEM_REGISTRO.search(primeira):
        saida.fatos_novos.append({"chave": "vinculo_na_data", "valor": "clt", "trecho": primeira[:200],
                                  "fonte": "extrator"})
        saida.fatos_depois["vinculo_na_data"] = "clt"


# 20/12 (18 leads em 7 dias, 5 deles com a conversa vinda do n8n): "amputei o pé", "não estou aguentando subir a escada",
# "não posso pegar peso", "sinto muita dor e manco" e a IA, o lembrete ou a reserva do motor perguntavam "o acidente deixou
# alguma sequela ou limitação?". Só a limitação de HOJE dita com clareza; a dor do dia do acidente não conta.
_ESFORCO = (r"(?:sub\w*|desc\w*|and\w*|corr\w*|trabalh\w*|peg\w*|carreg\w*|abaix\w*|agach\w*|agax\w*|dobr\w*|fech\w*|abr\w* a mao|"
            r"levant\w*|mex(?:er|o|e|endo)|mov\w*|exerc\w*|ficar (?:muito tempo )?(?:em pe|de pe|sentad\w*)|peso|escada|esforco|"
            r"fazer (?:(?:minh\w*|meu\w*|as|o) )?(?:atividade\w*|servico|trabalho|esforco|forca|nada))")
_LIMITACAO_DE_HOJE = re.compile(
    r"\bamput\w*|\b(?:fiquei|ficou|fico|tenho|tive|deixou)\b(?: \w+){0,4} (?:sequela|limitac)\w*|"
    r"\bnao (?:\w+ )?(?:consigo|consegue|aguento|aguenta|posso|pode|(?:estou|to|tou|esta|ta) (?:aguentando|conseguindo))\b(?: \w+){0,3}? "
    + _ESFORCO + r"\b|\bnao (?:\w+ )?(?:dobro|dobra|fecho|fecha|mexo|mexe|estico|estica)\b|"
    r"\b(?:sinto|sente|continuo com|continua com|vivo com|fiquei com)\b(?: \w+){0,3} (?:dor|dores|dormencia|formigamento|inchaco)\b|"
    r"\b(?:ainda|hoje|ate hoje|hoje em dia|sempre)\b(?: \w+){0,4} (?:doi|doe|doendo|manco|manca|mancando|incha|inchad\w*|trava)\b|"
    r"\b(?:ando|fiquei|anda|ficou) mancando\b")
_SEM_LIMITACAO_HOJE = re.compile(
    r"\b(?:nao|sem|nenhuma?|nunca)\b(?: \w+){0,3} (?:sequela|limitac)\w*|\bnao (?:sinto|sente|tenho)\b(?: \w+){0,3} (?:dor|dores|nada)\b|"
    r"\b(?:fiquei|estou|to|tou|ficou) (?:100|cem|bem|bom|boa|normal|curad\w*|recuperad\w*)\b|\brecuperei (?:bem|total\w*)\b")


# O texto pronto do anúncio não é relato: com ele só, a pergunta da sequela ainda é feita uma vez.
_SEQUELA_DO_ANUNCIO = re.compile(r"\bsofri um acidente e fiquei com sequelas permanentes\b")


def _sequela_pela_fala(entrada: Entrada, saida: Saida) -> None:
    if saida.fatos_depois.get("sequela") not in (None, "", "nao_sabe"):
        return
    falas = [str(m.get("texto") or "") for m in (entrada.historico or [])[-40:] if m.get("autor") == "lead"] \
        + [str(t or "") for t in entrada.novas or []]
    ditas = [(_SEQUELA_DO_ANUNCIO.sub(" ", _so_a_fala_do_lead(t)), t) for t in falas]
    if any(_SEM_LIMITACAO_HOJE.search(fala) for fala, _ in ditas):
        return                              # disse que não ficou nada (ou falou dos dois): a pergunta decide
    for fala, texto in reversed(ditas):
        if "?" not in texto and (achado := _LIMITACAO_DE_HOJE.search(fala)):
            saida.fatos_novos.append({"chave": "sequela", "valor": "sim", "trecho": texto.strip()[:200] or achado.group(0),
                                      "fonte": "extrator"})
            saida.fatos_depois["sequela"] = "sim"
            return


def _aposentadoria_pedida_pela_fala(entrada: Entrada, saida: Saida) -> None:
    """Auxílio-Acidente: o lead diz que já deu entrada na própria aposentadoria e espera sair: aposentadoria_pedida = sim
    (desqualifica depois de confirmar, como "aposentado")."""
    if saida.fatos_depois.get("aposentadoria_pedida") not in (None, ""):
        return
    for texto in entrada.novas or []:
        fala = _so_a_fala_do_lead(texto)
        if _APOSENTADORIA_PEDIDA.search(fala) and not _APOSENTADORIA_NAO_PEDIDA.search(fala):
            saida.fatos_novos.append({"chave": "aposentadoria_pedida", "valor": "sim",
                                      "trecho": str(texto).strip()[:200], "fonte": "extrator"})
            saida.fatos_depois["aposentadoria_pedida"] = "sim"
            return


# 17/12 (noite, Viana 9523c02f, acidente de 2004): "Poxa, da época não. / Tenho atual / Uma ressonância" virou
# documento_medico = sim (o exame de hoje) e a IA disse "mesmo sem documento da época, dá para seguir".
_DA_EPOCA_NAO = re.compile(r"\b(?:da|daquela|na) epoca\b.{0,15}\bnao\b|\bnao\b.{0,25}\b(?:da|daquela) epoca\b|"
                           r"\bso (?:tenho )?(?:os? |as? |um |uma )?(?:atua\w*|recente\w*|de agora|de hoje)\b")


_SO_TENHO_HOJE = re.compile(r"\b(?:hoje|agora|atualmente) (?:eu )?so tenho\b|\bso tenho (?:\w+ ){0,3}(?:de hoje|atual|recente)\b")


def _tira_fato_novo(saida: Saida, chave: str) -> None:
    saida.fatos_novos[:] = [f for f in saida.fatos_novos if str(f.get("chave") or "") != chave]
    saida.fatos_depois.pop(chave, None)


def _documento_so_de_hoje(saida: Saida) -> None:
    """19/12 (Gasparotto a0db253d, acidente de 1993): "Hoje só tenho ultrassom" virou documento_medico = sim e o caso foi
    ao contrato. Exame de hoje não é o da época: o dado fica em aberto e a pergunta é feita antes do Closer."""
    novo = next((f for f in saida.fatos_novos if f.get("chave") == "documento_medico" and f.get("valor") == "sim"), None)
    if novo is not None and _SO_TENHO_HOJE.search(normalizar_texto(str(novo.get("trecho") or ""))):
        _tira_fato_novo(saida, "documento_medico")


# 15/12 (Elson 43f4a13c, Viana 5d2a145e): "Fraturei a perna" e "Fraturei a clavícula" viraram sequela = sim; a pergunta da
# sequela, que decide o caso, nunca foi feita e o lead foi ao contrato. Contar a fratura não é contar o que ficou dela.
_SO_A_FRATURA = re.compile(r"^(?:eu |ele |ela |que |e |ai |ja )*(?:fraturei|fraturou|quebrei|quebrou|trinquei|trincou|torci|"
                           r"torceu|machuquei|machucou)\b")
_O_QUE_FICOU = re.compile(r"\b(?:fic\w+|sequela\w*|limita\w*|hoje|ainda|nunca mais|tort\w*|curt\w*|cirurgia\w*|operei)\b")


def _sequela_so_da_fratura(entrada: Entrada, saida: Saida) -> None:
    if any(_ASSUNTO_ANTES_DO_CLOSER["sequela"].search(normalizar_texto(q))
           for t in _ultimo_bloco_sem_o_lead(entrada.historico) for q in _PERGUNTA.findall(t)):
        return                                    # responde à pergunta da sequela: tirar o fato faria a IA repetir
    if any(_CONTOU_ANTES_DO_CLOSER["sequela"].search(_so_a_fala_do_lead(t)) for t in entrada.novas or []):
        return                                    # o trecho é só a fratura, mas o resto da fala conta o que ficou (8ad730d9)
    novo = next((f for f in saida.fatos_novos if f.get("chave") == "sequela" and f.get("valor") == "sim"), None)
    trecho = normalizar_texto(str((novo or {}).get("trecho") or ""))
    if novo is not None and _SO_A_FRATURA.search(trecho) and not _O_QUE_FICOU.search(trecho) \
            and not _CONTOU_ANTES_DO_CLOSER["sequela"].search(trecho):
        _tira_fato_novo(saida, "sequela")


_NOME_E_MES = frozenset("janeiro fevereiro marco abril maio junho julho agosto setembro outubro novembro dezembro".split())


def _nome_que_e_mes(entrada: Entrada, saida: Saida) -> None:
    """19/12 (Sousa & Costa 55dc33e0): "2017 / Marco / Março*" à data do acidente virou o nome do lead."""
    novo = next((f for f in saida.fatos_novos if f.get("chave") == "nome"), None)
    if novo is None or normalizar_texto(str(novo.get("valor") or "")) not in _NOME_E_MES:
        return
    if not re.search(r"\b(?:nome|chama)\b", normalizar_texto(" ".join(_ultimo_bloco_sem_o_lead(entrada.historico)))):
        _tira_fato_novo(saida, "nome")


# 19/12 (Claudio Murilo 2a069e09): "Não era registrado" e a IA disse "Como você estava de carteira assinada quando o
# acidente aconteceu, o seu vínculo com o INSS estava ativo".
_AFIRMA_CLT = re.compile(r"\bvoce (?:estava|era|trabalhava|tinha)(?: \w+)? (?:de carteira|carteira assinada|registrad[oa]|"
                         r"com carteira)\b")
_NEGOU_REGISTRO = re.compile(r"\bnao (?:era|estava|fui|tava) (?:mais )?(?:registrad\w*|fichad\w*|de carteira)")
ORIENTACAO_CLT_NEGADA = (
    "O lead disse que NÃO era registrado na época do acidente. Não afirme que ele estava de carteira assinada nem que o "
    "vínculo com o INSS estava ativo. Siga pelo que ele disse.")


def _frase_afirma_clt(frase: str) -> bool:
    return "?" not in frase and bool(_AFIRMA_CLT.search(normalizar_texto(frase)))


def _afirma_clt_negada(entrada: Entrada, textos: list[str]) -> bool:
    falas = [str(m.get("texto") or "") for m in entrada.historico or [] if m.get("autor") == "lead"] + list(entrada.novas or [])
    return any(_NEGOU_REGISTRO.search(normalizar_texto(f)) for f in falas) and any(
        _frase_afirma_clt(f) for t in textos for f in re.split(r"(?<=[.!?])\s+|\n+", t or ""))


def _documento_medico_pela_resposta(entrada: Entrada, saida: Saida) -> None:
    """Auxílio-Acidente: "não"/"não tenho mais" logo depois da pergunta do documento médico grava documento_medico = nao.
    "Da época não, tenho atual" também é nao (o documento que conta é o da época), mesmo com o sim do extrator."""
    if not _PERGUNTOU_DOCUMENTO_MEDICO.search(normalizar_texto(" ".join(_ultimo_bloco_sem_o_lead(entrada.historico)))):
        return
    falas = [normalizar_texto(t or "").strip() for t in entrada.novas or []]
    if any(_DA_EPOCA_NAO.search(f) for f in falas) and saida.fatos_depois.get("documento_medico") != "nao":
        saida.fatos_novos = [f for f in saida.fatos_novos if str(f.get("chave") or "") != "documento_medico"]
        saida.fatos_novos.append({"chave": "documento_medico", "valor": "nao",
                                  "trecho": " ".join(entrada.novas).strip()[:200], "fonte": "extrator"})
        saida.fatos_depois["documento_medico"] = "nao"
        return
    if saida.fatos_depois.get("documento_medico") not in (None, ""):
        return
    resposta = " ".join(falas)
    if not resposta or _TALVEZ_TENHA_DOCUMENTO.search(resposta) \
            or not any(_NAO_TEM_DOCUMENTO.search(f) for f in falas):
        return
    saida.fatos_novos.append({"chave": "documento_medico", "valor": "nao",
                              "trecho": " ".join(entrada.novas).strip()[:200], "fonte": "extrator"})
    saida.fatos_depois["documento_medico"] = "nao"


EXPLICACAO_SEM_DOCUMENTO = (
    "Para esse pedido, é preciso comprovar a lesão com algum documento médico da época do acidente. Como você confirmou "
    "que não tem nenhum, não consigo avançar por aqui agora. Se encontrar ou conseguir o prontuário no hospital, é só me "
    "chamar.")
_CONFIRMACAO_DO_DOCUMENTO = re.compile(r"\bvoce nao tem nenhum documento medico da epoca\b")


# Coelho 2a069e09: "Não" / "Só os parafusos no tornozelo" / "No hospital creio que sim". Quem foi operado ou internado tem
# prontuário: a conversa segue para a IA tratar disso, sem encerrar na hora.
_SINAL_DE_PRONTUARIO = re.compile(r"\b(?:parafus\w*|pinos?|placas?|hastes?|ma(?:s|is) (?:eu |ja |so )?(?:tenho|tem|posso|fiz|vou|"
                                  r"olho|vejo|consigo|procuro|peco|operei|fui|da))\b")
_FOI_INTERNADO = re.compile(r"\b(?:cirurgia\w*|operei|operad\w*|internad\w*|os?pital|clinica|medicina|so (?:os?|as?|tenho))\b")


def _sem_documento_confirmado(entrada: Entrada, saida: Saida) -> bool:
    """A última pergunta foi a confirmação do documento médico, o lead repetiu que não tem (sem "talvez", "vou procurar"
    nem "o hospital deve ter") e o motivo continua valendo neste turno."""
    if saida.contexto.get("desqualificacao_no_closer") != "confirmou" \
            or str(entrada.fatos.get(MARCA_DESQ_A_CONFIRMAR) or "") != "documento_medico" \
            or str(saida.fatos_depois.get("documento_medico") or "") != "nao":
        return False
    if not _CONFIRMACAO_DO_DOCUMENTO.search(normalizar_texto(" ".join(_ultimo_bloco_sem_o_lead(entrada.historico)))):
        return False
    falas = [_so_a_fala_do_lead(t).strip() for t in entrada.novas or []]
    junto = " ".join(falas)
    return any(_NAO_TEM_DOCUMENTO.search(f) for f in falas) and not _TALVEZ_TENHA_DOCUMENTO.search(junto) \
        and not _SINAL_DE_PRONTUARIO.search(junto) and not _FOI_INTERNADO.search(junto) \
        and not re.search(r"\b(?:posso|vou|da para|consigo|tentar|conseguir|pedir|buscar|ir la|mas tenho|so tenho|"
                          r"hospital|hps|upa|posto|santa casa|prontuario)\b", junto) \
        and "?" not in " ".join(str(t or "") for t in entrada.novas or [])


def _sem_documento_ja_confirmado(entrada: Entrada) -> bool:
    """A confirmação do documento já foi feita antes na conversa e o lead repetiu que não tem."""
    perguntou = False
    falas: list[str] = []
    for m in entrada.historico or []:
        texto = str(m.get("texto") or "")
        if m.get("autor") != "lead":
            if perguntou and falas:
                break
            perguntou = perguntou or bool(_CONFIRMACAO_DO_DOCUMENTO.search(normalizar_texto(texto)))
        elif perguntou:
            falas.append(_so_a_fala_do_lead(texto).strip())
    return any(_NAO_TEM_DOCUMENTO.search(f) for f in falas) and not _TALVEZ_TENHA_DOCUMENTO.search(" ".join(falas)) \
        and not _SINAL_DE_PRONTUARIO.search(" ".join(falas))


def _acha_que_tem_documento(entrada: Entrada) -> bool:
    """20/12 (Meire 334144cb): "Você tem algum exame, laudo ou prontuário?" / "Tenho que procurar. Mas creio que tenho" e
    a trava do Closer fez a mesma pergunta. Quem acha que tem respondeu que tem."""
    perguntou = False
    for m in [*(entrada.historico or []), *({"autor": "lead", "texto": t} for t in entrada.novas or [])]:
        texto = normalizar_texto(str(m.get("texto") or ""))
        if m.get("autor") != "lead":
            perguntou = "?" in str(m.get("texto") or "") and bool(_PERGUNTOU_DOCUMENTO_MEDICO.search(texto))
        elif perguntou and re.search(r"\b(?:creio|acho|acredito) que (?:eu )?(?:ainda )?(?:tenho|tem|sim)\b(?! direito)|"
                                     r"\bdevo ter\b", texto):
            return True
    return False


_FRASE_PROIBIDA_BPC = re.compile(r"\bnao garante\w*\b|\bsozinh[oa]s? nao\b|\bpor si sos?\b|\bnao (?:e|seria|conta como) "
                                 r"(?:uma )?deficiencia\b|\bnao se enquadra\w*\b|\bnao da direito\b")
# 07/12 (lead real): a abertura saiu "O benefcio seria para o seu filho(a), para voc ou para outra pessoa da famlia?"
# (í, ê e o emoji sumiram na saída do modelo). Palavra comum com a letra acentuada faltando: a IA reescreve.
from app.cerebro.sem_robo import _SEM_ACENTO as _CONSERTADAS_NO_ENVIO  # noqa: E402
_PALAVRA_SEM_ACENTO = re.compile(
    r"\b(?:voc|vocs|benefcios?|famlias?|tambm|informa(?:es|o)|nmeros?|endereo|sade|mdic[oa]s?|salrios?|"
    r"perodo|crianas?|condi(?:es|o)|ningum|percias?|documentao|mnimo|lmite|anlise)\b", re.I)


_PERGUNTA_DE_RENDA = re.compile(r"\b(?:renda\w*|trabalha\w*|ganha\w*|dinheiro|salario|quanto (?:cada|voce|ele|ela|"
                                r"recebe|recebem|ganha)|recebe\w* (?:algum |por mes|quanto))\b")
_FALA_DE_RENDA_DO_LEAD = re.compile(r"\b(?:trabalh\w*|recebo|recebe|recebemos|ganho|ganha|ganhamos|renda|salario|"
                                    r"dinheiro|biscate|bico)\b")
_SO_PROGRAMA_SOCIAL = re.compile(
    r"^(?:(?:so|somente|apenas|eu|a gente|nos|recebo|recebemos|tem|temos|o|a|so o|so a)\s+)*"
    r"(?:bolsa familia|bolsa|auxilio gas|vale gas|pe de meia|mais infancia)"
    r"(?:\s+e\s+(?:o |a )?(?:bolsa familia|auxilio gas|vale gas|pe de meia))?(?:\s+(?:so|mesmo|apenas))?$")


def _falas_com_a_pergunta(entrada: Entrada) -> tuple[list[str], list[str]]:
    """As falas do lead (as 12 últimas mensagens do histórico e o lote novo), cada uma com o bloco da IA logo antes dela
    (a pergunta a que ela responde)."""
    falas: list[str] = []
    perguntas: list[str] = []
    bloco: list[str] = []
    anterior_era_lead = False
    for m in (entrada.historico or [])[-12:]:
        if m.get("autor") == "lead":
            falas.append(str(m.get("texto") or ""))
            perguntas.append(" ".join(bloco))
            anterior_era_lead = True
        else:
            if anterior_era_lead:
                bloco = []                   # novo bloco da IA depois de uma fala do lead
            bloco.append(str(m.get("texto") or ""))
            anterior_era_lead = False
    ultimo = " ".join(_ultimo_bloco_sem_o_lead(entrada.historico))
    for t in entrada.novas:
        falas.append(str(t or ""))
        perguntas.append(ultimo)
    return falas, perguntas


# Renda de várias pessoas numa fala só (09/12, lead real): "Minha mãe recebe um salário mínimo / Minha filha recebe
# pensão alimentícia, 800 reais mais ou menos / E eu trabalho, meu salário sujo é 1900" — o sistema não somou, depois um
# "1000" solto (resposta a "tem mais algum adulto na casa?") virou a renda total e o caso foi para o Closer com uns
# R$ 1.400 por pessoa. Aqui o código soma quando cada parte diz quem e quanto; na dúvida não soma.
_PARTE_DE_RENDA = re.compile(r"\b(?:recebe\w*|recebo|ganh\w*|trabalh\w*|salario|aposent\w*|pensao|renda|tira|bico|"
                             r"biscate)\b")
_SALARIOS_DITOS = re.compile(r"\b(meio|um|1|dois|2|tres|3)?\s*salarios? minimos?\b|\b(meio|um|1|dois|2|tres|3) salarios?\b")


def _valor_da_parte(parte: str) -> float | None:
    """O valor de UMA parte da lista ("minha mãe recebe um salário mínimo" → 1621; "800 reais mais ou menos" → 800)."""
    normal = normalizar_texto(parte)
    if _VALOR_INCERTO.search(re.sub(r"\b(?:pensao|mais ou menos|beneficio)\b", " ", normal)):
        return None
    valores = valores_em_reais(parte)
    salarios = _SALARIOS_DITOS.findall(normal)
    if salarios and not valores and len(salarios) == 1:
        quantos = next((q for q in salarios[0] if q), "um")
        return SALARIO_MINIMO_REAIS / 2 if quantos == "meio" else SALARIO_MINIMO_REAIS * _QUANTOS.get(quantos, 1)
    if len(valores) == 1 and not salarios:
        return valores[0]
    return None


_A_MESMA_PESSOA = re.compile(r"^(?:e |mas |so que |porque |pois )?(?:ele|ela)\b")
_OUTRA_RENDA_DITA = re.compile(r"\b(?:tambem|mais|alem|outr[oa]s?|fora)\b")


def renda_listada(fala: str) -> float | None:
    """Soma de uma fala que lista a renda de duas ou mais pessoas, cada parte com um valor. None se alguma parte que
    fala de renda vier sem valor claro, se houver programa social ou gente de fora do grupo."""
    from app.cerebro.extrator import _PROGRAMA_SOCIAL

    normal = normalizar_texto(fala)
    if _PROGRAMA_SOCIAL.search(normal) or _FORA_DO_GRUPO.search(normal):
        return None
    # "Minha filha recebe pensão alimentícia, 800 reais" fica numa parte só (a vírgula não separa).
    partes = [p for p in re.split(r"\n+|[;.](?!\d)|,? e (?=(?:eu|minha|meu|ele|ela|o pai|a mae|o marido|a esposa)\b)",
                                  str(fala or "")) if p.strip()]
    valores: list[float] = []
    repetida = False
    for parte in partes:
        normal_parte = normalizar_texto(parte)
        tem_valor = bool(valores_em_reais(parte) or _SALARIOS_DITOS.search(normal_parte))
        if not _PARTE_DE_RENDA.search(normal_parte) and not tem_valor:
            continue
        if not tem_valor:
            return None                      # alguém tem renda e o valor não veio: não soma no escuro
        valor = _valor_da_parte(parte)
        if valor is None:
            return None
        if valores and _A_MESMA_PESSOA.match(normal_parte) and not _OUTRA_RENDA_DITA.search(normal_parte):
            # 14/12 (Fernando, 6ef72c88): "Um salário mínimo do meu esposo / Ele trabalhou por 30 anos para receber um
            # salário mínimo" virou 3.242 (a mesma renda contada duas vezes). "Ele/ela" com o mesmo valor é a mesma
            # renda dita de novo; com outro valor, não dá para saber: não soma.
            if valor != valores[-1]:
                return None
            repetida = True
            continue
        valores.append(valor)
    if len(valores) >= 2:
        return round(sum(valores), 2)
    return round(valores[0], 2) if repetida and valores else None


def _renda_listada_pela_fala(entrada: Entrada, produto: Any, saida: Saida) -> None:
    """Grava a soma da renda listada (resposta a uma pergunta de renda). E segura a renda total do sistema contra um
    número solto que o extrator tirou de uma fala que não era sobre renda."""
    if not _e_bpc(_familia(produto)):
        return
    fatos = saida.fatos_depois
    pergunta = normalizar_texto(" ".join(_ultimo_bloco_sem_o_lead(entrada.historico)))
    fala = "\n".join(str(t or "") for t in entrada.novas)
    normal = normalizar_texto(fala)
    responde_renda = bool(_PERGUNTA_DE_RENDA.search(pergunta) or _FALA_DE_RENDA_DO_LEAD.search(normal))
    antes = entrada.fatos.get("renda_total_reais")
    do_sistema = entrada.fatos.get(MARCA_RENDA_DO_SISTEMA)
    do_extrator = [f for f in saida.fatos_novos if f.get("chave") == "renda_total_reais" and f.get("fonte") != "sistema"]
    if do_extrator and not responde_renda and antes not in (None, "") and do_sistema not in (None, "") \
            and str(antes) == str(do_sistema):
        saida.fatos_novos[:] = [f for f in saida.fatos_novos if f not in do_extrator]
        fatos["renda_total_reais"] = antes
        saida.eventos.append(_evento("renda_solta_ignorada", "info", "lawchat",
                                     "Um número solto, fora de uma resposta de renda, não trocou a renda que o sistema "
                                     "somou.", valor=do_extrator[-1].get("valor"), mantida=antes))
        return
    if not responde_renda:
        return
    soma = renda_listada(fala)
    if soma is None:
        return
    total = int(round(soma))
    saida.fatos_novos[:] = [f for f in saida.fatos_novos if f.get("chave") != "renda_total_reais"]
    saida.fatos_novos.append({"chave": "renda_total_reais", "valor": total, "trecho": fala.strip()[:300],
                              "fonte": "sistema"})
    fatos["renda_total_reais"] = total
    _gravar_controle(saida, MARCA_RENDA_DO_SISTEMA, total)


def _renda_total_pela_fala(entrada: Entrada, produto: Any, saida: Saida) -> None:
    """A conta da renda do BPC nunca fica com o modelo (pedido do dono, 07/12: "nunca errar conta de renda"). O extrator
    anotava só renda_casa ("1200") e sem renda_total_reais a conta do sistema não saía; o modelo dividia sozinho e
    errava ("um pouco acima do limite" para R$ 400 por pessoa). Aqui o código grava renda_total_reais quando há UMA
    renda (ou nenhuma) e o valor é claro; número errado nunca: na dúvida não grava (fica para o extrator e a IA pergunta).
      - "só eu", "eu", "só o pai dele", "só ele" + um valor → esse valor; "ninguém trabalha" / "nada" → 0;
      - outra renda contada depois do "só eu" → apaga o valor que o próprio sistema gravou (não soma no escuro);
      - correção ("na verdade é 2000") → o valor novo;
      - programa social, semana/dia, faixa, dois valores, quem fala fora do grupo (tio, avó) → não grava."""
    from app.cerebro.extrator import _PROGRAMA_SOCIAL

    fatos = saida.fatos_depois
    if not _e_bpc(_familia(produto)):
        return
    atual = fatos.get("renda_total_reais")
    do_sistema = fatos.get(MARCA_RENDA_DO_SISTEMA)
    extrator_agora = any(f.get("chave") == "renda_total_reais" and f.get("fonte") != "sistema" for f in saida.fatos_novos)
    if extrator_agora:
        return                              # o extrator somou neste turno: vale a soma dele
    falas, perguntas = _falas_com_a_pergunta(entrada)
    normais = [normalizar_texto(f) for f in falas]
    # A fala vale como resposta de renda quando respondia a uma pergunta de renda ou fala de renda ("só eu trabalho").
    de_renda = [bool(_PERGUNTA_DE_RENDA.search(normalizar_texto(p)) or _FALA_DE_RENDA_DO_LEAD.search(f))
                for p, f in zip(perguntas, [normalizar_texto(x) for x in falas])]
    # 08/12 (lead real, Bolsa Família): "Só Bolsa família" à pergunta de renda é renda que conta zero (o roteiro manda
    # qualificar sem perguntar gastos); a IA perguntou gastos duas vezes.
    if atual in (None, "") and any(r and _SO_PROGRAMA_SOCIAL.match(f) for f, r in zip(normais, de_renda)):
        saida.fatos_novos.append({"chave": "renda_total_reais", "valor": 0, "trecho": "(só programa social)",
                                  "fonte": "sistema"})
        fatos["renda_total_reais"] = 0
        _gravar_controle(saida, MARCA_RENDA_DO_SISTEMA, 0)
        return
    if any(_PROGRAMA_SOCIAL.search(f) for f in normais):
        return
    if (fatos.get("moradores_fora_do_grupo") or str(fatos.get("beneficiario_relacao") or "") == "outro"
            or any(_FORA_DO_GRUPO.search(f) for f in normais)):
        return
    # A última fala que diz quem tem renda; o que veio depois dela não pode trazer outra renda. Só vale a fala que
    # respondia a uma pergunta de renda (08/12, lead real: "Ninguém" a "quem mais mora com você?" virou renda zero e o
    # caso foi para o Closer sem a renda nem o benefício perguntados).
    indice = max((i for i, f in enumerate(normais)
                  if de_renda[i] and (_SO_UMA_RENDA.search(f) or _SEM_RENDA.match(f))), default=None)
    if indice is None and str(fatos.get("pessoas_na_casa")) != "1":
        return
    depois = normais[indice + 1:] if indice is not None else []
    if any(_OUTRA_RENDA.search(f) and (_NUMERO_SOLTO.search(f) or "tambem" in f) for f in depois):
        if do_sistema not in (None, "") and str(atual) == str(do_sistema):
            # O sistema tinha gravado só uma renda e o lead contou outra: a conta velha sai (o extrator ou a IA somam).
            saida.fatos_novos.append({"chave": "renda_total_reais", "valor": "", "trecho": "(outra renda contada depois)",
                                      "fonte": "sistema"})
            fatos.pop("renda_total_reais", None)
        return
    sem_renda = indice is not None and _SEM_RENDA.match(normais[indice])
    valor = 0 if sem_renda and valor_da_renda(str(fatos.get("renda_casa") or "nada")) in (0, None) \
        else valor_da_renda(str(fatos.get("renda_casa") or ""))
    if valor is None or not 0 <= valor <= 200000:
        return
    if atual not in (None, ""):
        if float(atual) == float(valor):
            return
        # Já havia renda total: só troca a que o próprio sistema gravou ou quando a fala nova traz o valor ("na verdade
        # é 2000"). A soma do extrator de várias rendas não é trocada por um valor só.
        novo_na_fala = any(str(valor) in re.sub(r"\D", "", f) for f in entrada.novas) if valor else False
        if not (do_sistema not in (None, "") and str(atual) == str(do_sistema)) and not novo_na_fala:
            return
    saida.fatos_novos.append({"chave": "renda_total_reais", "valor": valor, "trecho": str(fatos.get("renda_casa") or ""),
                              "fonte": "sistema"})
    fatos["renda_total_reais"] = valor
    _gravar_controle(saida, MARCA_RENDA_DO_SISTEMA, valor)


# ------------------------------------------------------------------ renda junta e o que falta (decisão do dono, 07/12)
# Lead real (Maria Elena, Elson): "salário meu e da minha neta é de 2984 00", depois "2984 00 esta é nossa renda
# mensal", "digitei errado, é 3984 00" e "a minha é 2456 32" — e a IA pediu "separadamente" duas vezes e depois o valor
# da neta. Regra do dono: o total que o lead disse vale; quando ele diz uma das partes, o sistema faz total − parte e a
# IA só confirma ("Então a sua neta recebe uns R$ 1.527,68 por mês, certo?").
MARCA_RENDA_JUNTA = "_renda_junta_dita"
MARCA_PARTE_DA_RENDA = "_renda_parte_dita"
_FALA_DE_TOTAL = re.compile(
    r"\b(?:nossa renda|renda (?:da casa|de todos|total|nossa|junta)|no total|tudo junto|juntando|somando|soma|"
    r"somad[oa]s?|nos dois juntos|a gente ganha|nos ganhamos|ganhamos)\b"
    r"|\b(?:salario|renda|dinheiro)s? (?:meu|minha|nosso|nossa) e (?:d[oa] |o |a )?(?:minh[ao]|meu|seu|sua|del[ea])\b")
_CORRECAO_DE_VALOR = re.compile(r"\b(?:digitei errado|escrevi errado|errei|na verdade|corrigindo|desculpa,? (?:e|eh)|"
                                r"me enganei|o certo e)\b")
_FALA_DE_PARTE = re.compile(r"^(?:a |o )?(?:minha|meu|dela|dele|da minha \w+|do meu \w+|eu (?:ganho|recebo)|"
                            r"ela (?:ganha|recebe)|ele (?:ganha|recebe))\b")
_PERGUNTA_DE_VALOR = re.compile(r"\bquanto (?:ela|ele|sua|seu|a sua|o seu|voce|vc|cada um|cada uma)?\s*\w*\s*"
                                r"(?:recebe|ganha|tira)\b|\bseparad\w*\b|\bde cada um\b")
# "1:8067" (949b179d) não é valor: número colado a ":" fica de fora.
_REAIS = re.compile(r"(?<![\d.,:])(\d{1,3}(?:\.\d{3})+|\d+)(?:(?:,|\s)(\d{2}))?(?![\d:])"
                    r"(?!\s*(?:anos?|pessoas?|meses|mes|filhos?|dias?|horas?)\b)")


def valores_em_reais(texto: str) -> list[float]:
    """Valores em reais numa fala, com centavos ditos de qualquer jeito: "2984 00", "2.456,32", "de2984 00", "1621".
    Números pequenos (idade, pessoas da casa) ficam de fora (menos de 50)."""
    valores = []
    for inteiro, centavos in _REAIS.findall(re.sub(r"(?i)r\$", " ", str(texto or ""))):
        valor = int(inteiro.replace(".", "")) + (int(centavos) / 100 if centavos else 0)
        if valor >= 50:
            valores.append(round(valor, 2))
    return valores


def _reais(valor: float) -> str:
    return f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _renda_junta(entrada: Entrada, produto: Any, saida: Saida) -> None:
    """Grava o total que o lead disse (MARCA_RENDA_JUNTA) e a parte de uma pessoa (MARCA_PARTE_DA_RENDA). O total vira
    renda_total_reais só quando é seguro (ninguém de fora do grupo, sem programa social na fala); a dedução vale sempre."""
    from app.cerebro.extrator import _PROGRAMA_SOCIAL

    if not _e_bpc(_familia(produto)):
        return
    fala = " ".join(entrada.novas)
    normal = normalizar_texto(fala)
    valores = valores_em_reais(fala)
    if len(valores) != 1:
        return
    valor = valores[0]
    total_antes = entrada.fatos.get(MARCA_RENDA_JUNTA)
    pergunta = normalizar_texto(" ".join(_ultimo_bloco_sem_o_lead(entrada.historico)))
    e_total = bool(_FALA_DE_TOTAL.search(normal)) or (total_antes not in (None, "") and _CORRECAO_DE_VALOR.search(normal)
                                                       and not _FALA_DE_PARTE.search(normal))
    if e_total:
        _gravar_controle(saida, MARCA_RENDA_JUNTA, valor)
        saida.fatos_depois[MARCA_RENDA_JUNTA] = valor
        if total_antes not in (None, "") and float(total_antes) != valor:
            _gravar_controle(saida, MARCA_PARTE_DA_RENDA, "")      # total novo: a parte antiga não vale mais
            saida.fatos_depois.pop(MARCA_PARTE_DA_RENDA, None)
        fatos = saida.fatos_depois
        seguro = (not _PROGRAMA_SOCIAL.search(normal) and not fatos.get("moradores_fora_do_grupo")
                  and not _FORA_DO_GRUPO.search(normal)
                  and not any(f.get("chave") == "renda_total_reais" and f.get("fonte") != "sistema"
                              for f in saida.fatos_novos))
        if seguro:
            saida.fatos_novos.append({"chave": "renda_total_reais", "valor": int(round(valor)), "trecho": fala.strip(),
                                      "fonte": "sistema"})
            fatos["renda_total_reais"] = int(round(valor))
            _gravar_controle(saida, MARCA_RENDA_DO_SISTEMA, int(round(valor)))
        return
    if total_antes in (None, "") or valor >= float(total_antes):
        return
    if _FALA_DE_PARTE.search(normal) or _PERGUNTA_DE_VALOR.search(pergunta):
        _gravar_controle(saida, MARCA_PARTE_DA_RENDA, valor)
        saida.fatos_depois[MARCA_PARTE_DA_RENDA] = valor


def _linha_da_renda_que_falta(produto: Any, fatos: dict[str, Any]) -> str | None:
    if not _e_bpc(_familia(produto)):
        return None
    total, parte = fatos.get(MARCA_RENDA_JUNTA), fatos.get(MARCA_PARTE_DA_RENDA)
    if total in (None, ""):
        return None
    if parte in (None, ""):
        return (f"(sistema) O lead já disse que a renda junta é R$ {_reais(float(total))} por mês: esse total vale. Não "
                "peça a renda \"separadamente\" de novo; se precisar, pergunte UMA vez só a parte de uma das pessoas.")
    resto = round(float(total) - float(parte), 2)
    return (f"(sistema) Conta do sistema: renda junta R$ {_reais(float(total))} − parte informada R$ "
            f"{_reais(float(parte))} = R$ {_reais(resto)} da outra pessoa. Não pergunte esse valor: confirme numa frase "
            f"(\"Então [a outra pessoa] recebe uns R$ {_reais(resto)} por mês, certo?\") e siga o roteiro.")


def _pede_renda_que_ja_tem(fatos: dict[str, Any], textos: list[str]) -> bool:
    """A IA pede um valor que o sistema já deduziu (ou o total "separadamente" de novo, quando a parte já veio)."""
    if fatos.get(MARCA_RENDA_JUNTA) in (None, "") or fatos.get(MARCA_PARTE_DA_RENDA) in (None, ""):
        return False
    return any(_PERGUNTA_DE_VALOR.search(normalizar_texto(q)) for t in textos for q in _PERGUNTA.findall(t or ""))


# Troca de quem vai receber (mesmo lead, 20:48): "Eu tenho 69 anos e sou auditiva… estou em cadeira de rodas" — o
# extrator gravou beneficiario_idade = 69, mas beneficiario_relacao ficou "filho" e a família/renda saíram erradas.
_IDADE_DE_QUEM_FALA = re.compile(r"\beu (?:tenho|to com|estou com|fiz|vou fazer) (\d{1,3}) anos\b")


def _beneficiario_proprio_pela_fala(entrada: Entrada, produto: Any, saida: Saida) -> None:
    if not _e_bpc(_familia(produto)):
        return
    fatos = saida.fatos_depois
    achado = _IDADE_DE_QUEM_FALA.search(normalizar_texto(" ".join(entrada.novas)))
    if not achado or str(fatos.get("beneficiario_relacao") or "") == "proprio":
        return
    if str(fatos.get("beneficiario_idade") or "") != achado.group(1):
        return                               # a idade de quem fala não virou a do beneficiário: segue o caso de antes
    saida.fatos_novos.append({"chave": "beneficiario_relacao", "valor": "proprio", "trecho": achado.group(0),
                              "fonte": "sistema"})
    fatos["beneficiario_relacao"] = "proprio"


# Auditoria do Fernando (12/12, a88ac842): "Moro sozinha" (três vezes) e a IA seguiu perguntando "Quem mora na mesma
# casa que você?". Quem vai receber é o próprio lead e ele diz que mora só: o grupo é de 1 pessoa.
_MORA_SOZINHO_DO_LEAD = re.compile(r"\b(?:moro|vivo|fico|to morando|estou morando)\s+(?:so|sozinh[oa])\b|\bmoro so eu\b|"
                           r"\bso eu (?:moro|mesm[oa])\b|\bmoro sem ninguem\b")


def _mora_sozinho_pela_fala(entrada: Entrada, produto: Any, saida: Saida) -> None:
    if not _e_bpc(_familia(produto)) or saida.fatos_depois.get("pessoas_na_casa") not in (None, ""):
        return
    if str(saida.fatos_depois.get("beneficiario_relacao") or "") != "proprio":
        return
    achado = _MORA_SOZINHO_DO_LEAD.search(normalizar_texto(" ".join(entrada.novas)))
    if not achado:
        return
    saida.fatos_novos.append({"chave": "pessoas_na_casa", "valor": 1, "trecho": achado.group(0), "fonte": "sistema"})
    saida.fatos_depois["pessoas_na_casa"] = 1


_NAO_RECEBE_NADA = re.compile(r"\b(?:nem|nao) recebo (?:mais )?(?:nada|nenhum\w*)\b")
_SO_BOLSA_FAMILIA = re.compile(r"^(?:nao )?(?:so|somente|apenas)(?: \w+){0,2} bolsa familia\b")


def _sem_beneficio_pela_fala(entrada: Entrada, produto: Any, saida: Saida) -> None:
    """20/12 (Elson 1ab12e81 e fb00810e, BPC para a própria pessoa): "Não trabalho nem recebo nada" e "Não, só bolsa
    família" já dizem que não há benefício do INSS, e a trava do Closer mandou perguntar de novo. Só quando quem conversa é
    quem vai receber: o "não recebo nada" da mãe não fala do filho."""
    if not _e_bpc(_familia(produto)) or saida.fatos_depois.get("recebe_beneficio") not in (None, "") \
            or str(saida.fatos_depois.get("beneficiario_relacao") or "") != "proprio":
        return
    pergunta = normalizar_texto(" ".join(_ultimo_bloco_sem_o_lead(entrada.historico)))
    for texto in entrada.novas or []:
        fala = _so_a_fala_do_lead(texto).strip()
        if len(fala) > 120 or "?" in str(texto) or re.search(r"\b(?:pensao|aposentad\w*|auxilio|bpc|loas)\b", fala):
            continue                        # "não recebo nada, só a pensão": quem lê é o extrator ou a pergunta
        so_bolsa = _SO_BOLSA_FAMILIA.search(fala) and re.search(r"\b(?:beneficio|renda|recebe|dinheiro)\b", pergunta)
        if not so_bolsa and not _NAO_RECEBE_NADA.search(fala):
            continue
        valor = "bolsa_familia" if so_bolsa else "nenhum"
        saida.fatos_novos.append({"chave": "recebe_beneficio", "valor": valor, "trecho": str(texto).strip()[:200],
                                  "fonte": "extrator"})
        saida.fatos_depois["recebe_beneficio"] = valor
        return


_RUA_COM_NUMERO = re.compile(r"^\W*(?:rua|r\.|av\.?|avenida|travessa|tv\.?|praca|praça|alameda)\s+[^\W\d_][^\d\n]{1,40}?[\s,]+"
                             r"(?:n[º°o.]*\s*)?(\d{1,5})(?!\d)(?!\s+d[eo]\b)([^\d\n]{0,40})$", re.I)
_COMPLEMENTO_NA_LINHA = re.compile(r"\b(?:quadra|qd|lote|lt|bloco|bl|apto|apt|ap|casa|km|fundos)\b")


def _numero_junto_da_rua(entrada: Entrada, saida: Saida) -> None:
    """20/12 (Sousa & Costa 59f42a85): "Rua maragogi 190 Canaa" e, uma hora depois, "Agora me passa o número da sua casa?".
    Rua, um número só e mais nada de endereço na linha: o número é o da casa."""
    if any(saida.fatos_depois.get(c) not in (None, "") for c in ("numero_casa",)) or entrada.etapa not in ("closer", "contratos"):
        return
    for texto in entrada.novas or []:
        if achado := _RUA_COM_NUMERO.match(str(texto or "")):
            # "Rua SC 024" (Elson 0b4a93bd): sigla com número é o nome da rua.
            if _COMPLEMENTO_NA_LINHA.search(linha := normalizar_texto(str(texto))) \
                    or re.match(r"\W*\w+\.? +[a-z]{1,2} +0*\d+\b", linha) or re.search(r"\d+ (?:anos?|mes\w*|andar)\b", linha):
                continue
            saida.fatos_novos.append({"chave": "numero_casa", "valor": achado.group(1), "trecho": str(texto).strip()[:200],
                                      "fonte": "extrator"})
            saida.fatos_depois["numero_casa"] = achado.group(1)
            return


# Apresentação (lead real 9e498383, 07/12): na 1ª resposta a IA trocou a abertura do roteiro por um acolhimento e não
# disse o nome dela nem o do escritório. Vale para todos os produtos do catálogo.
def _apresentacao_faltando(entrada: Entrada, textos: list[str], outro_produto: bool, etapa: str = "sdr",
                           sistema: str = "") -> str | None:
    if outro_produto or etapa != "sdr" or any(m.get("autor") in ("você", "atendente") for m in entrada.historico):
        return None
    nome = normalizar_texto(str(entrada.agente or ""))
    # Só cobra quando o roteiro do SDR tem a apresentação com o nome da atendente (todo produto do catálogo tem).
    if not nome or nome not in normalizar_texto(sistema) or nome in normalizar_texto(" ".join(textos)):
        return None
    return ("É a primeira resposta da conversa: comece pela abertura do roteiro, com o seu nome e o do escritório (o texto "
            "de apresentação). Se o lead contou algo difícil, acolha em 1 frase junto da abertura, não no lugar dela. "
            # Leila (Fernando, 12/12): a 1ª mensagem trazia idade, TAG, sem renda e sem benefício; a correção virou a
            # abertura de quem não contou nada ("para você ou para alguém da família?").
            "Só ACRESCENTE a apresentação: mantenha o resto da sua resposta (o que já usou do que o lead contou e a "
            "pergunta que faltava). Nunca pergunte o que a mensagem dele já disse (para quem é, idade, condição, renda).")


# Teste do dono (07/12, TDAH de 16 anos): a IA perguntou do dia a dia 3 vezes ("como afeta o dia a dia…", "ele tem
# dificuldade na escola, fica agressivo…?", "ele tem muita dificuldade na escola por causa do TDAH?"). O roteiro deixa
# perguntar uma vez e, se a resposta vier vaga, mais uma. Respondidas as duas, a 3ª é barrada e a IA segue (laudo).
_PERGUNTA_DO_DIA_A_DIA = re.compile(r"\b(?:dia a dia|rotina|afeta|dificuldades?|na escola|agressiv\w*|obedece\w*|"
                                    r"para quiet\w*|comportamento|crises?|sono|se alimentar|tomar banho|se vestir)\b")
# A pergunta da 2.1 ("tem alguma condição de saúde… que dificulte o dia a dia?") e a do laudo não são a do dia a dia.
_NAO_E_DO_DIA_A_DIA = re.compile(r"\b(?:condicao de saude|alguma condicao|laudo|relatorio|diagnostico\w*\?)")


def _e_pergunta_do_dia_a_dia(pergunta: str) -> bool:
    normal = normalizar_texto(pergunta)
    return bool(_PERGUNTA_DO_DIA_A_DIA.search(normal)) and not _NAO_E_DO_DIA_A_DIA.search(normal)


def _dia_a_dia_perguntado_demais(entrada: Entrada, produto: Any, textos: list[str]) -> str | None:
    if not _e_bpc(_familia(produto)):
        return None
    if not any(_e_pergunta_do_dia_a_dia(q) for t in textos for q in _PERGUNTA.findall(t or "")):
        return None
    respondidas, ia_perguntou = 0, False
    for mensagem in entrada.historico or []:
        texto = str(mensagem.get("texto") or "")
        if mensagem.get("autor") == "você":
            ia_perguntou = any(_e_pergunta_do_dia_a_dia(q) for q in _PERGUNTA.findall(texto))
        elif mensagem.get("autor") == "lead" and ia_perguntou and texto.strip():
            respondidas += 1
            ia_perguntou = False
    if ia_perguntou and any(t.strip() for t in entrada.novas):
        respondidas += 1                     # a resposta do lead chega agora, neste turno
    if respondidas < 1:
        return None
    # Decisão do dono (07/12): "não é uma regra para insistir: o que ele falar continua, e a análise vê". Qualquer
    # resposta sobre o dia a dia (mesmo vaga, "atrapalha muito") basta; não há segunda pergunta.
    return ("O lead já contou como a condição afeta o dia a dia, e o que ele disse basta (mesmo que seja pouco): não "
            "pergunte disso de novo nem peça exemplos. Acolha em poucas palavras, sem repetir o acolhimento anterior, e "
            "siga para a próxima pergunta do roteiro (o laudo).")


# Mesmo lead (Maria Elena, 07/12, 18:38): "E a cuidadora recebe algum dinheiro por mês?" — a cuidadora estava em
# moradores_fora_do_grupo. Quem não entra no grupo não tem a renda perguntada.
_PESSOA_FORA_DO_GRUPO = re.compile(r"\b(cuidador\w*|bab[aá]s?|empregad\w*|diarist\w*|net[oa]s?|av[oó]s?|vov[oó]s?|tios?|tias?|"
                                   r"sobrinh\w*|prim[oa]s?|cunhad\w*|sogr[oa]s?|genros?|noras?|inquilin\w*|amig[oa]s?)\b")
_PERGUNTA_DE_RENDA = re.compile(r"\b(?:recebe\w*|ganha\w*|renda|salario|trabalha\w*|dinheiro|valor)\b")


def _renda_de_quem_nao_e_do_grupo(produto: Any, fatos: dict[str, Any], textos: list[str]) -> str | None:
    if not _e_bpc(_familia(produto)):
        return None
    fora = {m.group(1)[:5] for m in _PESSOA_FORA_DO_GRUPO.finditer(normalizar_texto(str(fatos.get("moradores_fora_do_grupo") or "")))}
    if not fora:
        return None
    for t in textos:
        for q in _PERGUNTA.findall(t or ""):
            normal = normalizar_texto(q)
            if _PERGUNTA_DE_RENDA.search(normal) and any(m.group(1)[:5] in fora for m in _PESSOA_FORA_DO_GRUPO.finditer(normal)):
                return ("Quem não entra no grupo familiar (veja moradores fora do grupo) não tem a renda perguntada: tire "
                        "essa pergunta e siga com a próxima do roteiro.")
    return None


# Mesmo lead: a renda foi perguntada 6 vezes (total, correção, parte, "valor exato", "separadamente"…). O roteiro: sem
# valor claro, reformule uma vez e siga com a renda "a confirmar". Depois de 3 rodadas respondidas, a 4ª é barrada.
_PERGUNTA_DE_RENDA_DA_IA = re.compile(r"\b(?:quanto (?:\w+ )?(?:recebe|ganha|tira)\w*|renda|valor exato|separadament\w*|"
                                      r"salario)\b")


# 14/12 (e3d0435a): o lead disse "não faço ideia" dos gastos e a IA perguntou "esses gastos dão uns R$ 100 por mês?".
# Valor de renda ou gasto que a IA põe na pergunta tem de ter vindo do lead ou da conta do sistema; inventado, não.
_VALOR_NA_PERGUNTA = re.compile(r"(?:r\$\s*|\b(?:uns|umas|uns r|cerca de|em torno de|perto de|tipo)\s+)(\d[\d.]*)")
_PERGUNTA_DE_VALOR_DA_IA = re.compile(r"\b(?:gast\w*|renda|receb\w*|ganh\w*|salario|por mes|da(?:o)?|fica\w*|seria\w*)\b")
ORIENTACAO_VALOR_SUGERIDO = ("Não sugira valor ao lead (\"dá uns R$ 100?\"): o valor de renda ou de gasto vem só dele. "
                             "Pergunte de novo, sem número, ou, se ele já disse que não sabe, aceite e siga o roteiro.")


def _numeros_do_texto(texto: str) -> set[str]:
    """Os números de um texto, com o milhar e os centavos juntados ("1.527,68" e "3 00" viram "1527" e "300")."""
    junto = re.sub(r"(?<=\d)[ .](?=\d{2,3}\b)", "", str(texto or ""))
    return {n.lstrip("0") or "0" for n in re.findall(r"\d+", re.sub(r",\d{1,2}\b", "", junto))}


def _valor_sugerido_ao_lead(entrada: Entrada, produto: Any, textos: list[str], fontes_do_sistema: str) -> bool:
    if not _e_bpc(_familia(produto)):
        return False
    do_lead = " ".join([str(m.get("texto") or "") for m in entrada.historico or [] if m.get("autor") == "lead"]
                       + [str(t or "") for t in entrada.novas])
    conhecidos = _numeros_do_texto(do_lead) | _numeros_do_texto(fontes_do_sistema)
    for t in textos:
        for q in _PERGUNTA.findall(t or ""):
            baixo = q.lower()
            if not _PERGUNTA_DE_VALOR_DA_IA.search(normalizar_texto(q)):
                continue
            for achado in _VALOR_NA_PERGUNTA.finditer(baixo):
                numero = re.sub(r"\D", "", achado.group(1).split(",")[0]).lstrip("0")
                if len(numero) >= 2 and numero not in conhecidos:
                    return True
    return False


def _renda_perguntada_demais(entrada: Entrada, produto: Any, textos: list[str]) -> str | None:
    if not _e_bpc(_familia(produto)):
        return None
    if not any(_PERGUNTA_DE_RENDA_DA_IA.search(normalizar_texto(q)) for t in textos for q in _PERGUNTA.findall(t or "")):
        return None
    respondidas, ia_perguntou = 0, False
    for mensagem in entrada.historico or []:
        texto = str(mensagem.get("texto") or "")
        if mensagem.get("autor") == "você":
            ia_perguntou = any(_PERGUNTA_DE_RENDA_DA_IA.search(normalizar_texto(q)) for q in _PERGUNTA.findall(texto))
        elif mensagem.get("autor") == "lead" and ia_perguntou and texto.strip():
            respondidas += 1
            ia_perguntou = False
    if ia_perguntou and any(t.strip() for t in entrada.novas):
        respondidas += 1
    if respondidas < 3:
        return None
    return ("A renda já foi perguntada várias vezes e o lead já respondeu: não pergunte de novo nem peça valor exato. "
            "Siga com a renda \"a confirmar\" (a equipe confere depois) e faça a próxima pergunta do roteiro (o advogado).")


# Lead real (07/12, ansiedade, Elson): a IA foi direto da condição para "Quantas pessoas moram na mesma casa?" sem
# perguntar a idade nem se já recebe algum benefício (o roteiro pergunta antes). Antes do grupo familiar, os dois vêm.
_IDADE_PERGUNTADA = re.compile(r"\b(?:idade|quantos anos|data de nascimento|nasceu)\b")
_BENEFICIO_PERGUNTADO = re.compile(r"\b(?:recebe algum beneficio|ja recebe|beneficio do inss|bpc ou pensao|aposentadoria ou pensao)\b")


# Varredura de 12/12 (Elson, 26fa782f): "Esse valor da pra mim / Sair pessado" e a IA respondeu "Que bom que o valor
# cabe no seu orçamento!" (o laboratório repetiu o erro mesmo com a regra de fechamento no prompt).
_PRECO_PESADO = re.compile(r"\b(?:pesad[oa]|pessad[oa]|car[oa]|caro demais|muito caro|nao da pra mim|nao da para mim|"
                           r"nao cabe|nao tenho como pagar|alto demais|muito alto|salgad[oa])\b")
_COMEMORA_O_PRECO = re.compile(r"\b(?:que bom que|cabe no (?:seu )?orcamento|fico feliz (?:que|em saber)|otimo que o valor)\b")
ORIENTACAO_PRECO_AO_CONTRARIO = ("O lead disse que o valor ficou pesado ou caro: é OBJEÇÃO, não concordância. Não diga "
                                 "\"que bom\" nem \"cabe no orçamento\". Pergunte com cuidado se o valor ficou pesado e "
                                 "responda pela objeção de honorários do roteiro (só paga se o benefício sair, sai do que "
                                 "ele receber, nada antes); não peça dado do contrato nesta resposta.")


def _preco_lido_ao_contrario(novas: list[str], textos: list[str]) -> bool:
    return bool(_PRECO_PESADO.search(normalizar_texto(" ".join(novas or [])))
                and _COMEMORA_O_PRECO.search(normalizar_texto(" ".join(textos or []))))


def _grupo_antes_da_hora(entrada: Entrada, produto: Any, fatos: dict[str, Any], textos: list[str]) -> str | None:
    if not _e_bpc(_familia(produto)) or _familia(produto) == "reativacao_bpc":
        return None
    if not any(_PERGUNTA_DO_GRUPO.search(normalizar_texto(t)) for t in textos):
        return None
    perguntas_da_ia = normalizar_texto(" ".join(str(m.get("texto") or "") for m in entrada.historico or []
                                                if m.get("autor") == "você"))
    falta = []
    if fatos.get("beneficiario_idade") in (None, "") and not _IDADE_PERGUNTADA.search(perguntas_da_ia):
        falta.append("a idade de quem vai receber")
    if fatos.get("recebe_beneficio") in (None, "") and not _BENEFICIO_PERGUNTADO.search(perguntas_da_ia):
        falta.append("se quem vai receber já recebe algum benefício do INSS")
    if not falta:
        return None
    return ("Antes de perguntar quem mora na casa, o roteiro pergunta " + " e ".join(falta) + ". Tire a pergunta do grupo "
            "familiar (e o áudio dele) e faça agora só a primeira que falta, uma pergunta só.")


_DIZ_CRIANCA = re.compile(r"\bcrianc\w*\b")


def _crianca_dito_a_adulto(produto: Any, fatos: dict[str, Any], textos: list[str]) -> str | None:
    """Beneficiário adulto chamado de "criança" (07/12: "Qual o nome da criança?" a quem falava do filho de 48 anos)."""
    from app.contrato.dados import idade_do_titular

    if not _e_bpc(_familia(produto)):
        return None
    idade = idade_do_titular(fatos)
    if idade is None or idade < 18 or not any(_DIZ_CRIANCA.search(normalizar_texto(t)) for t in textos):
        return None
    return (f"Quem vai receber é adulto ({idade} anos): não diga \"criança\". Fale \"ele\", \"ela\" ou o nome, e siga a "
            "mesma resposta.")


def _faixa_da_renda_bpc(produto: Any, fatos: dict[str, Any]) -> str | None:
    por_pessoa = _renda_por_pessoa_bpc(produto, fatos)
    if por_pessoa is None:
        return None
    return "qualifica" if por_pessoa <= BPC_FAIXA_QUALIFICA else "gastos" if por_pessoa <= BPC_FAIXA_GASTOS else "acima"


# Interino (BPC P06/P05, conversas reais), até o dono decidir a regra única: com aposentadoria ou pensão de outro
# morador acima de 1 salário mínimo (ou de quem não é idoso nem PcD), pensão alimentícia ou só o valor líquido de um
# consignado, a conta "acima"/"gastos" pode estar errada. A faixa que qualifica fica (sustenta a trava renda_bpc_qualifica).
LINHA_RENDA_A_CONFERIR = ("(sistema) A conta da renda depende de uma regra que a equipe confere (benefício de outro "
                          "morador ou pensão alimentícia): não desqualifique por renda; se faltar, pergunte o valor sem "
                          "desconto; siga o roteiro e marque notificacao analise_humana no fim.")
FRASE_MORADOR_A_ESCLARECER = ("Se ainda houver morador com parentesco ou estado civil não esclarecido, pergunte isso "
                              "antes de decidir pela renda.")


def _renda_a_conferir(fatos: dict[str, Any]) -> bool:
    return str(fatos.get("renda_a_conferir") or "").strip().lower() == "sim"


def _renda_da_conversa_diverge(entrada: Entrada, produto: Any, fatos: dict[str, Any],
                               saida: Saida | None = None) -> str | None:
    """10/12 (validação com a IA real, caso da Patrícia): a ficha tinha renda R$ 1.000 e o lead tinha listado na conversa
    "mãe 1 salário + pensão 800 + eu 1.900". A conta do sistema saía da ficha e a IA seguia como qualificada. Aqui a
    lista mais nova do lead na conversa é somada; se não bate com a ficha (diferença de mais de 15% e R$ 200), vale a
    conversa: a IA confirma o total com o lead antes de seguir. Se ela já perguntou e o lead confirmou, a conta usa a
    soma da conversa."""
    if not _e_bpc(_familia(produto)):
        return None
    anotada = fatos.get("renda_total_reais")
    try:
        anotada = float(str(anotada).replace(",", "."))
    except (TypeError, ValueError):
        return None
    falas = [str(m.get("texto") or "") for m in entrada.historico if m.get("autor") == "lead"] + list(entrada.novas)
    soma = next((s for s in (renda_listada(f) for f in reversed(falas)) if s is not None), None)
    if soma is None or abs(soma - anotada) <= max(200.0, 0.15 * max(soma, anotada)):
        return None
    ultima_da_ia = normalizar_texto(" ".join(_ultima_resposta_da_ia(entrada.historico)))
    if re.search(r"\b(?:renda|total|somando|soma)\b", ultima_da_ia) and re.search(r"\d", ultima_da_ia):
        # A IA já confirmou o total com o lead: a conta usa a soma da conversa (sem perguntar de novo).
        total = int(round(soma))
        if saida is not None:
            # Grava a soma confirmada: no turno seguinte a ficha já bate e a pergunta não volta.
            saida.fatos_novos[:] = [f for f in saida.fatos_novos if f.get("chave") != "renda_total_reais"]
            saida.fatos_novos.append({"chave": "renda_total_reais", "valor": total, "trecho": "(soma da conversa, "
                                      "confirmada pelo lead)", "fonte": "sistema"})
            fatos["renda_total_reais"] = total
            _gravar_controle(saida, MARCA_RENDA_DO_SISTEMA, total)
        return _linha_da_renda_bpc(produto, {**fatos, "renda_total_reais": total})
    return (f"(sistema) A renda anotada (R$ {_reais(anotada)}) NÃO bate com o que o lead contou na conversa (somando o "
            f"que ele listou dá uns R$ {_reais(soma)} por mês). Vale a conversa: antes de seguir, confirme com o lead a "
            "renda total da casa em uma pergunta curta (ex.: \"Só pra eu anotar certinho: somando tudo, a renda da casa "
            f"fica uns R$ {_reais(soma)} por mês, certo?\"). Não diga que qualifica nem siga para o advogado antes disso; "
            "não fale de limite nem de conta.")


def _linha_da_renda_bpc(produto: Any, fatos: dict[str, Any]) -> str | None:
    faixa = _faixa_da_renda_bpc(produto, fatos)
    if faixa is None:
        return None
    if faixa != "qualifica" and _renda_a_conferir(fatos):
        return LINHA_RENDA_A_CONFERIR
    por_pessoa = _renda_por_pessoa_bpc(produto, fatos)
    gastos = fatos.get("gastos_condicao_reais")
    # BPC P13 (gastos_condicao_reais): gasto que o lead já contou não é perguntado de novo.
    ja_disse = (f"; o lead já disse gastos de R$ {gastos} por mês com a condição: não pergunte de novo, use esse valor"
                if gastos not in (None, "") else "")
    texto = {"qualifica": "está na faixa que QUALIFICA pela renda: não pergunte gastos, siga para o advogado",
             "gastos": "está na faixa intermediária: pergunte os gastos com a condição (seção de gastos do roteiro)"
                       + ja_disse,
             "acima": "está acima das faixas: siga o roteiro para renda alta (gastos e, se não baixar, a regra do roteiro)"
                      + ja_disse}
    return (f"(sistema) Renda por pessoa da casa: R$ {por_pessoa:,.2f} ({fatos.get('renda_total_reais')} / "
            f"{fatos.get('pessoas_na_casa')} pessoas). Conta interna, nunca mostre ao lead. {texto[faixa]}. "
            + FRASE_MORADOR_A_ESCLARECER)


# BPC P06 / Idoso P01 (conversas reais): avó, tio, sobrinho, quem mora nos fundos ou está "passando uns dias" entravam
# no grupo familiar e a renda por pessoa saía errada. A IA confirma quem é cada um antes de usar a conta.
_FORA_DO_GRUPO = re.compile(r"\b(?:avo|avos|vovo|tio|tia|tios|tias|sobrinh\w*|net[oa]s?|sogr[oa]s?|cunhad[oa]s?|"
                            r"prim[oa]s?|mesmo lote|de fundos?|nos fundos|passando uns dias|guarda compartilhada|"
                            r"cuidador\w*)\b")
LINHA_MORADORES_FORA_DO_GRUPO = ("(sistema) Há na conversa pessoas que podem não entrar no grupo do BPC: confirme quem "
                                 "é cada uma e se mora junto antes de usar a conta da renda.")


def _linha_moradores_fora_do_grupo(entrada: Entrada, produto: Any, fatos: dict[str, Any]) -> str | None:
    """Na mensagem nova, sempre; na conversa de antes, só enquanto o grupo familiar não foi contado nem anotado."""
    if not _e_bpc(_familia(produto)):
        return None
    if _FORA_DO_GRUPO.search(normalizar_texto(" ".join(entrada.novas))):
        return LINHA_MORADORES_FORA_DO_GRUPO
    if fatos.get("pessoas_na_casa") in (None, "") and not fatos.get("moradores_fora_do_grupo"):
        antes = " ".join(str(m.get("texto") or "") for m in entrada.historico if m.get("autor") == "lead")
        if _FORA_DO_GRUPO.search(normalizar_texto(antes)):
            return LINHA_MORADORES_FORA_DO_GRUPO
    return None


# BPC P08/P27/P33 (conversas reais): quem fala pelo filho diz "eu já recebo o BPC" (pode ser o dele próprio, o da mãe ou
# o do irmão) e o caso era desqualificado. O fato fica gravado com a marca "a confirmar" (catalogo.motivo_vale não o usa
# como motivo) e a IA pergunta de quem é; a marca sai quando o lead responde.
MARCA_BENEFICIO_A_CONFIRMAR = "_beneficio_a_confirmar"           # o mesmo valor de catalogo.MARCA_BENEFICIO_A_CONFIRMAR
_BENEFICIO_QUE_DESQUALIFICA = ("bpc", "aposentadoria", "pensao_morte")
_BENEFICIO_EM_PRIMEIRA_PESSOA = re.compile(r"\b(?:eu (?:ja )?receb\w*|ja recebo|recebo|meu (?:bpc|loas|beneficio)|"
                                           r"minha (?:aposentadoria|pensao)|sou aposentad\w*|sou pensionista|"
                                           r"me aposentei|no meu nome)\b")
_BENEFICIO_EM_TERCEIRA_PESSOA = re.compile(
    r"^(?:ja )?e (?:aposentad|pensionista)|\b(?:ela|ele)(?: ja)? (?:e|recebe|ganha)\b|\b(?:minha|meu) (?:mae|pai|esposa|marido|"
    r"mulher|avo|irma|irmao|filh[oa]|companheir[oa]|sogr[oa])\b")
_OUTRO_FILHO_OU_IRMAO = re.compile(r"\b(?:outr[oa]s? filh\w*|irma[oa]s?|irmaos|irmazinh\w*|irmaozinh\w*)\b")
LINHA_BENEFICIO_DE_QUEM = ("(sistema) Não está claro de quem é esse benefício: pergunte \"Esse benefício é no nome "
                           "do(a) [beneficiário] ou de outra pessoa da casa? É BPC, aposentadoria, pensão ou o Bolsa "
                           "Família?\" (no lugar de [beneficiário], o nome ou o parentesco de quem vai receber). Até a "
                           "resposta, não desqualifique por esse benefício.")
_PERGUNTOU_DE_QUEM_E = re.compile(r"\b(?:esse|este) beneficio e no nome\b|\bou de outra pessoa da casa\b")


def _beneficio_a_confirmar(entrada: Entrada, produto: Any, saida: Saida) -> str | None:
    """Liga ou desliga a marca do benefício sem dono certo; devolve a linha "(sistema)" quando ela vale."""
    if not _e_bpc(_familia(produto)):
        return None
    fatos = saida.fatos_depois
    if entrada.fatos.get(MARCA_BENEFICIO_A_CONFIRMAR):
        respondeu = bool(_PERGUNTOU_DE_QUEM_E.search(normalizar_texto(" ".join(_ultima_resposta_da_ia(entrada.historico)))))
        mudou = str(fatos.get("recebe_beneficio") or "").strip().lower() not in _BENEFICIO_QUE_DESQUALIFICA
        if respondeu or mudou:
            # A resposta do lead decide (o extrator grava o valor novo, se mudou): a marca não volta neste turno.
            _gravar_controle(saida, MARCA_BENEFICIO_A_CONFIRMAR, False)
            saida.contexto["beneficio_confirmado"] = not mudou
            return None
        return LINHA_BENEFICIO_DE_QUEM
    relacao = str(fatos.get("beneficiario_relacao") or "").strip().lower()
    novo = next((f for f in saida.fatos_novos if f.get("chave") == "recebe_beneficio" and f.get("fonte") != "sistema"
                 and str(f.get("valor") or "").strip().lower() in _BENEFICIO_QUE_DESQUALIFICA), None)
    if novo is None:
        return None
    trecho = normalizar_texto(str(novo.get("trecho") or ""))
    if not relacao:
        return None
    if relacao == "proprio":
        # 13/12 (Fernando, Sergio): o lead pediu o BPC para si, contou que recebe auxílio-doença e, à pergunta "tem
        # alguém na família com 65 anos?", respondeu "Já é aposentada" (de outra pessoa). Virou a aposentadoria DELE e o
        # caso foi desqualificado. Benefício dito na 3ª pessoa, sem "eu/sou/recebo", fica a confirmar.
        if not _BENEFICIO_EM_TERCEIRA_PESSOA.search(trecho) or _BENEFICIO_EM_PRIMEIRA_PESSOA.search(trecho):
            return None
    elif not (_BENEFICIO_EM_PRIMEIRA_PESSOA.search(trecho) or _OUTRO_FILHO_OU_IRMAO.search(trecho)):
        return None
    _gravar_controle(saida, MARCA_BENEFICIO_A_CONFIRMAR, True)
    saida.eventos.append(_evento("beneficio_a_confirmar", "info", "lawchat",
                                 "O lead falou do benefício em 1ª pessoa (ou de outro filho/irmão): a IA pergunta de quem "
                                 "é antes de usar o benefício para desqualificar.", trecho=str(novo.get("trecho"))[:200]))
    return LINHA_BENEFICIO_DE_QUEM


# 13/12 (Fernando, Sergio): "já recebo auxílio-doença" e "último pagamento 1.083". A IA não perguntou se ainda é pago e o
# lead foi desqualificado como se tivesse o BPC. O auxílio-doença não acumula com o BPC, mas pode ter sido cortado.
LINHA_AUXILIO_DOENCA = ("(sistema) Quem vai receber disse que recebe auxílio-doença. Antes de seguir, pergunte se ainda "
                        "recebe todo mês ou se foi cortado (e quando foi o último pagamento). Se ainda recebe: o BPC não "
                        "pode ser pedido junto com ele; explique isso em 1 frase e diga que a equipe vai olhar o caminho "
                        "certo (prorrogação ou aposentadoria por incapacidade). Se foi cortado: o valor não conta na "
                        "renda de hoje e siga o roteiro. Nunca diga que ele já tem o BPC ou que é aposentado.")
_PERGUNTOU_SE_AINDA_RECEBE = re.compile(r"\bainda (?:esta |esta recebendo|recebe|cai)|\bfoi cortad|\bparou de (?:receber|cair)")


def _linha_auxilio_doenca(entrada: Entrada, produto: Any, fatos: dict[str, Any]) -> str | None:
    """Enquanto o lead diz que recebe auxílio-doença e a IA ainda não perguntou se continua sendo pago."""
    if not _e_bpc(_familia(produto)) or str(fatos.get("recebe_beneficio") or "") != "auxilio_doenca":
        return None
    perguntas = " ".join(str(m.get("texto") or "") for m in entrada.historico if m.get("autor") == "você")
    return None if _PERGUNTOU_SE_AINDA_RECEBE.search(normalizar_texto(perguntas)) else LINHA_AUXILIO_DOENCA


def _beneficio_nao_impede(fatos: dict[str, Any]) -> bool:
    """Para a trava renda_bpc_qualifica: nenhum, Bolsa Família, benefício parado (BPC P04) ou ainda sem dono certo."""
    if fatos.get(MARCA_BENEFICIO_A_CONFIRMAR):
        return True
    return str(fatos.get("recebe_beneficio") or "nenhum") in ("nenhum", "bolsa_familia", "beneficio_parado")


# BPC P18/P22 e Idoso P02 (conversas reais): duas pessoas que podem receber na mesma conversa. A equipe é avisada uma
# vez (sem tirar a IA) e o contrato sai só de quem está em foco.
LINHA_CONTRATO_DE_UM = ("(sistema) Há mais de um beneficiário: gere o contrato só de quem está em foco; o outro caso "
                        "fica no resumo para a equipe.")


# Palavras que descrevem o benefício, o caso ou a ligação, nunca uma pessoa ("bpc loas", "o beneficio", "autismo").
_NAO_E_PESSOA = frozenset("""bpc loas loa beneficio beneficios auxilio acidente aposentadoria pensao inss salario maternidade
    autismo autista tea tdah tod deficiencia deficiente idoso idosa doenca laudo cid caso pedido processo revisao suspenso
    cortado geral assistencial continuado prestacao de do da dos das o a os as e ou para pra pro um uma outro outra outros
    outras tambem mais pessoa pessoas alguem familia""".split())
# Parente: "meu irmão", "minha mãe" é outra pessoa mesmo sem nome.
_PARENTE = re.compile(r"\b(filh[oa]s?|mae|pai|irma[os]?|irmaos|av[oó]s?|net[oa]s?|sobrinh[oa]s?|esposa|marido|companheir[oa]|"
                      r"ti[oa]s?|prim[oa]s?|entead[oa]s?|sogr[oa]|cunhad[oa]|genro|nora|padrasto|madrasta|bisav[oó])\b")


_OUTRO_NAO_E_CASO = re.compile(
    r"\b(?:cad ?unico|cadastro unico|bolsa familia|baixa renda|recebe(?!r)\w*|recebo|ja tem (?:o |a )?(?:bpc|loas|"
    r"beneficio)|pensao alimenticia|aposentad[oa]s?|salario|trabalha(?!r)\w*|tratamento|caps|consultas?|terapias?)\b")


def _parece_pessoa(texto_normalizado: str) -> bool:
    """O valor de outros_beneficiarios fala de uma pessoa (nome ou parente), e não só do benefício ou do caso."""
    if _PARENTE.search(texto_normalizado):
        return True
    sobra = [p for p in re.findall(r"[a-z]+", texto_normalizado) if p not in _NAO_E_PESSOA and len(p) >= 3]
    return bool(sobra)


def _outro_beneficio_do_idoso(entrada: Entrada, produto: Any, saida: Saida, etapa: str) -> None:
    """Pedido do dono (07/12, Maria Elena): no BPC do Autismo/TDAH/TOD, quando aparece como caso uma pessoa de 65 anos ou
    mais (ela mesma, com 69), o aviso à equipe é também de OUTRO BENEFÍCIO (BPC Idoso), não só "mais de uma pessoa".
    A IA segue a conversa (sem pausa), como no aviso de outro benefício pelo texto."""
    from app.contrato.dados import idade_do_titular

    if _familia(produto) != "bpc_infantil" or entrada.fatos.get(MARCA_AVISO_OUTRO_BENEFICIO) \
            or "outro_beneficio" in saida.sinais:
        return
    idade = idade_do_titular(saida.fatos_depois)
    if idade is None or idade < 65:
        return
    _gravar_controle(saida, MARCA_AVISO_OUTRO_BENEFICIO, True)
    saida.sinais = list(dict.fromkeys([*saida.sinais, "outro_beneficio"]))
    # O aviso à equipe e a pausa da IA (com a etiqueta) saem no fim do turno (pedido do dono, 07/12).


def _e_o_proprio_beneficiario(saida: Saida, outros: str) -> bool:
    """outros_beneficiarios descreve quem já vai receber (mesma idade ou mesma condição), sem nome dele anotado."""
    fatos = saida.fatos_depois
    if _primeiros_nomes_de_quem_recebe(fatos) or str(fatos.get("beneficiario_relacao") or "") == "proprio":
        return False
    idade = str(fatos.get("beneficiario_idade") or "").strip()
    condicao = normalizar_texto(str(fatos.get("condicao_saude") or ""))
    mesma = bool(idade and re.search(rf"\b{re.escape(idade)}\b", outros)) or bool(
        condicao and len(condicao) >= 3 and condicao in outros)
    if not mesma:
        return False
    bruto = str(fatos.get("outros_beneficiarios") or "")
    nome = next((p for p in re.findall(r"[A-ZÁÉÍÓÚÂÊÔÃÕÇ][a-záéíóúâêôãõç]+", bruto)
                 if normalizar_texto(p) not in _NAO_E_PESSOA and normalizar_texto(p) != condicao), None)
    if nome:
        saida.fatos_novos.append({"chave": "beneficiario_nome", "valor": nome, "trecho": bruto[:120], "fonte": "sistema"})
        fatos["beneficiario_nome"] = nome
    return True


def _mais_de_um_beneficiario(entrada: Entrada, produto: Any, saida: Saida, etapa: str) -> str | None:
    if not _e_bpc(_familia(produto)) or not saida.fatos_depois.get("outros_beneficiarios"):
        return None
    # Teste do dono (30/11): "nome dele é daniel" + "filho autista" virou outros_beneficiarios = "daniel, autista" e a
    # equipe foi avisada de duas pessoas. O próprio beneficiário citado de novo não é outra pessoa.
    outros = normalizar_texto(str(saida.fatos_depois.get("outros_beneficiarios")))
    if any(nome and re.search(rf"\b{re.escape(nome)}\b", outros) for nome in _primeiros_nomes_de_quem_recebe(saida.fatos_depois)):
        return None
    # Teste do dono (07/12): "Olá quero falar de bpc loas" virou outros_beneficiarios = "bpc loas" e a equipe foi avisada
    # de duas pessoas. Nome de benefício (ou só palavras soltas, sem nome nem parente) não é outra pessoa.
    if not _parece_pessoa(outros):
        return None
    # Conversas reais de 08/12 (6 avisos falsos): "Cadastro Único" (texto do anúncio), "filha, recebe pensão alimentícia,
    # 800 reais", "o pai já recebe LOAS", "tratamento no CAPS". Quem JÁ recebe é renda da casa, não outro caso; programa
    # social e tratamento não são pessoa.
    if _OUTRO_NAO_E_CASO.search(outros):
        return None
    # Teste do dono (07/12): "Lucas e ele se chama Miguel" (o sobrinho) virou outros_beneficiarios = "Miguel, 16, TDAH"
    # sem beneficiario_nome, e a equipe foi avisada de duas pessoas. Sem o nome de quem recebe, a idade ou a condição
    # iguais às dele dizem que é a mesma pessoa: o nome vai para beneficiario_nome e não há aviso.
    if _e_o_proprio_beneficiario(saida, outros):
        return None
    # Dono (14/12): sem aviso nem sinal à equipe; fica só o contrato de quem está em foco.
    return LINHA_CONTRATO_DE_UM if etapa == "contratos" else None


# BPC Idoso P11 (conversas reais): "ela é de 11/02/1956" e a IA perguntava a idade de novo (ou fazia a conta errada). Só
# a data completa junto de "nasceu", "nascimento", "ela é de"...; ano solto não grava. A data em si fica com o extrator.
_MESES_DO_ANO = ("janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro",
                 "novembro", "dezembro")
_NASCIMENTO = re.compile(
    r"\b(?P<chave>nasceu|nascid[oa]|nascimento|data de nascimento|(?:ela|ele) e de)\b(?:\s+\w+){0,3}?\s+"
    r"(?:(?P<d>\d{1,2}) (?P<m>\d{1,2}) (?P<a>\d{4}|\d{2})\b|(?:dia )?(?P<d2>\d{1,2}) de (?P<m2>" + "|".join(_MESES_DO_ANO)
    + r") de (?P<a2>\d{4})\b)")
_EM_PRIMEIRA_PESSOA = re.compile(r"\b(?:eu sou|sou|minha data|meu nascimento|minha certidao)\b")
_EM_TERCEIRA_PESSOA = re.compile(r"\b(?:ela|ele|dela|dele|nasceu)\b")


def _nascimento_na_fala(textos: list[str], relacao: str, agora: datetime) -> tuple[datetime, str] | None:
    """(data de nascimento de quem vai receber, trecho), da fala mais recente que tiver uma."""
    for texto in reversed([t for t in textos if t]):
        normal = normalizar_texto(texto)
        for achado in _NASCIMENTO.finditer(normal):
            antes = normal[max(0, achado.start() - 25):achado.start("chave") + len(achado.group("chave"))]
            if relacao != "proprio" and _EM_PRIMEIRA_PESSOA.search(antes):
                continue                 # "eu nasci", "minha data de nascimento": é de quem fala, não de quem recebe
            if relacao == "proprio" and _EM_TERCEIRA_PESSOA.search(antes):
                continue
            dia, mes, ano = (achado.group("d"), achado.group("m"), achado.group("a")) if achado.group("d") else (
                achado.group("d2"), str(_MESES_DO_ANO.index(achado.group("m2")) + 1), achado.group("a2"))
            ano_n = int(ano)
            if len(ano) == 2:
                ano_n += 2000 if ano_n <= agora.year % 100 else 1900
            try:
                data = datetime(ano_n, int(mes), int(dia))
            except ValueError:
                continue
            if data.date() > agora.date():
                continue
            return data, achado.group(0)
    return None


def _idade_em(data: datetime, agora: datetime) -> int:
    return agora.year - data.year - ((agora.month, agora.day) < (data.month, data.day))


def _idade_pela_data(entrada: Entrada, produto: Any, saida: Saida, acoes: list[str], agora: datetime) -> None:
    """Grava beneficiario_idade pela data de nascimento escrita (BPC, fora dos papéis do contrato).

    Bateria real (B0378): "Tenho 63 anos" e depois "25/04/1970" (56 anos); ficava 63 e a lead ia para o fechamento
    futuro. A data de nascimento manda: vale a data dita (com "nasceu"/"nascimento", ou só a data em resposta à pergunta
    da data), fica guardada (MARCA_NASCIMENTO) e corrige a idade dita no texto, neste turno e nos seguintes."""
    if not _e_bpc(_familia(produto)) or "zapsign" in acoes:
        return
    relacao = str(saida.fatos_depois.get("beneficiario_relacao") or "").strip().lower()
    achado = _nascimento_na_fala(list(entrada.novas), relacao, agora) or _data_solta_da_pergunta(entrada, agora)
    if achado is not None:
        _gravar_controle(saida, MARCA_NASCIMENTO, achado[0].strftime("%Y-%m-%d"))
    else:
        try:
            data = datetime.strptime(str(saida.fatos_depois.get(MARCA_NASCIMENTO) or ""), "%Y-%m-%d")
        except ValueError:
            return
        achado = (data, "(data de nascimento já informada)")
    idade = _idade_em(achado[0], agora)
    if not 0 <= idade <= 130:
        return
    antes = saida.fatos_depois.get("beneficiario_idade")
    if str(antes) == str(idade):
        return
    saida.fatos_novos[:] = [f for f in saida.fatos_novos if f.get("chave") != "beneficiario_idade"]
    saida.fatos_novos.append({"chave": "beneficiario_idade", "valor": idade, "trecho": achado[1], "fonte": "extrator"})
    saida.fatos_depois["beneficiario_idade"] = idade
    saida.eventos.append(_evento("idade_pela_data", "info", "lawchat",
                                 f"Idade de quem vai receber calculada pela data de nascimento: {idade} anos"
                                 + (f" (no lugar de {antes}, dita no texto)." if antes not in (None, "") else "."),
                                 idade=idade, antes=antes))


MARCA_NASCIMENTO = "_nascimento_beneficiario"
_DATA_SOLTA = re.compile(r"^\D{0,30}?\b(\d{1,2})\s*[/.\- ]\s*(\d{1,2})\s*[/.\- ]\s*(\d{4})\b")


def _data_solta_da_pergunta(entrada: Entrada, agora: datetime) -> tuple[datetime, str] | None:
    """A data sozinha ("25/04/1970") respondendo à pergunta da IA sobre a data de nascimento."""
    pergunta = normalizar_texto(" ".join(_ultima_resposta_da_ia(entrada.historico)))
    if not re.search(r"\bnasc\w*|\bdata (?:completa|de nascimento)\b", pergunta):
        return None
    for texto in reversed([str(t or "") for t in entrada.novas]):
        if achado := _DATA_SOLTA.match(texto.strip()):
            try:
                data = datetime(int(achado.group(3)), int(achado.group(2)), int(achado.group(1)))
            except ValueError:
                continue
            if data.date() <= agora.date():
                return data, achado.group(0).strip()
    return None


def _meses_para_65(entrada: Entrada, saida: Saida, agora: datetime) -> int | None:
    """Meses cheios de hoje até o mês em que quem vai receber faz 65 anos (pela data escrita na conversa)."""
    relacao = str(saida.fatos_depois.get("beneficiario_relacao") or "").strip().lower()
    falas = [str(m.get("texto") or "") for m in entrada.historico if m.get("autor") == "lead"] + list(entrada.novas)
    achado = _nascimento_na_fala(falas, relacao, agora)
    if achado is None or _idade_em(achado[0], agora) not in (63, 64):
        return None
    meses = (achado[0].year + 65) * 12 + achado[0].month - (agora.year * 12 + agora.month)
    return meses if meses > 0 else None


# Salário-Maternidade P09 (conversas reais): gestante de 8 ou 9 meses ouvia que ainda dava tempo de pagar a guia.
_PARTO_PROXIMO = re.compile(r"(?:gravida de|gestacao de|com) (?:8|9|oito|nove) meses|(?:8|9|oito|nove) meses de "
                            r"(?:gravidez|gestacao)|internada|na maternidade|trabalho de parto|\bcontrac(?:ao|oes)\b|bolsa estourou|"
                            r"vou ganhar (?:essa|esta) semana")
# "meu filho está com 8 meses": idade de outro filho, não gestação.
_IDADE_DE_OUTRO_FILHO = re.compile(r"\b(?:filh\w*|bebe|nenem|crianca|menin\w*)\b(?:\s+\w+){0,3}\s+com (?:8|9|oito|nove) "
                                   r"meses")
LINHA_PARTO_PROXIMO = ("(sistema) Gestante perto do parto: a guia precisa ser paga antes do parto. Não prometa que ainda "
                       "dá tempo nem dê prazo.")
MARCA_PARTO_PROXIMO = "_parto_proximo_avisado"


def _parto_proximo(entrada: Entrada, produto: Any, saida: Saida) -> str | None:
    if _familia(produto) != "salario_maternidade" or str(saida.fatos_depois.get("situacao") or "") != "gestante":
        return None
    try:
        semanas = int(str(saida.fatos_depois.get("semanas_gestacao") or "0"))
    except ValueError:
        semanas = 0
    novas = normalizar_texto(" ".join(entrada.novas))
    pela_fala = bool(_PARTO_PROXIMO.search(novas)) and not _IDADE_DE_OUTRO_FILHO.search(novas)
    if semanas < 34 and not pela_fala:
        return None
    if not entrada.fatos.get(MARCA_PARTO_PROXIMO):
        # Só informativo para o painel: nada de pausa nem de aviso que tire a IA.
        _gravar_controle(saida, MARCA_PARTO_PROXIMO, True)
        saida.eventos.append(_evento("parto_proximo", "info", "lead", "Gestante perto do parto (guia antes do parto).",
                                     semanas=semanas or None))
    return LINHA_PARTO_PROXIMO


# Salário-Maternidade P19 (conversas reais): "infelizmente o prazo já expirou" sem a conta do sistema (a idade da mãe
# lida como a do bebê). Só o sistema diz que os 5 anos passaram. "o prazo ainda não passou" não conta.
_PRAZO_VENCIDO = re.compile(r"prazo(?:(?!\bnao\b).){0,30}\b(?:expirou|passou|encerrou|venceu)")
ORIENTACAO_PRAZO_SEM_O_SISTEMA = ("O sistema não disse que o prazo de 5 anos passou: não fale de prazo vencido; siga o "
                                  "roteiro pela data de nascimento do bebê.")


def _prazo_vencido_sem_o_sistema(produto: Any, textos: list[str], fatos_sistema: dict[str, Any] | None) -> bool:
    if _familia(produto) != "salario_maternidade":
        return False
    if "passou de 5 anos" in str((fatos_sistema or {}).get(contexto.CHAVE_PRAZO_5_ANOS) or ""):
        return False
    return any(_PRAZO_VENCIDO.search(normalizar_texto(t)) for t in textos)


# Lead real (09/12, BPC Autismo, contrato): "O CPF dele é 001...", "esse 020... é meu", "Meu CPF é 020..." e "O CPF do
# Anthony é 001..." — o motor seguia a última pergunta da IA ("o CPF ... é seu, correto?") e trocava os CPFs da mãe e da
# criança de lugar, quatro vezes; a IA pedia o mesmo CPF sem parar. Quando o lead diz de quem é, vale o que ele disse.
_CPF_DA_CRIANCA_NA_FALA = re.compile(r"\b(?:dele|dela|da crianca|do menino|da menina|do (?:meu |seu )?filho|da (?:minha |sua )?filha|"
                                     r"do bebe|do beneficiario|da beneficiaria)\b")
_CPF_DE_QUEM_FALA = re.compile(r"\b(?:meu cpf|o meu|e meu|e o meu|eh meu|sou eu|cpf meu|esse e meu|esse eh meu)\b|\bmeu$|"
                               r"\d\s*(?:\d|e|eh)?\s*meu\b")


def _dono_do_cpf_na_fala(entrada: Entrada, valor: Any, fatos: dict[str, Any]) -> str:
    """'crianca', 'assina' ou '' (a fala não diz) para o CPF `valor`, pela mensagem do lead que tem o número."""
    digitos = re.sub(r"\D", "", str(valor or ""))
    if len(digitos) != 11:
        return ""
    for texto in entrada.novas or []:
        bruto = str(texto or "")
        if digitos not in re.sub(r"\D", "", bruto):
            continue
        normal = normalizar_texto(bruto)
        primeiro = normalizar_texto((str(fatos.get("nome_menor") or "").split() or [""])[0])
        if _CPF_DA_CRIANCA_NA_FALA.search(normal) or (len(primeiro) >= 3 and re.search(rf"\b(?:do|da) {re.escape(primeiro)}\b",
                                                                                          normal)):
            return "crianca"
        if _CPF_DE_QUEM_FALA.search(normal):
            return "assina"
    return ""


_LETRA_O_NO_NUMERO = re.compile(r"(?<![^\W\d_])[oO](?=\d{2})|(?<=\d)[oO](?=[.\d-]|\b)")


def _cpf_da_fala(entrada: Entrada, saida: Saida) -> None:
    """CPF válido (11 dígitos, dígitos verificadores certos) escrito pelo lead vira o fato cpf, mesmo que o extrator não
    grave (lote 2 do teste real, 28/11: "Já te passei, 162.951.857.38" e a IA pediu o CPF 3 vezes). Só um CPF na fala
    (dois = o dele e o da criança: fica para o extrator, que sabe de quem é)."""
    from app.contrato import dados as cdados

    # 20/12 (Baruffi de194bb3): "O48..." com a letra O no lugar do zero não era lido e a IA pediu o CPF três vezes.
    entrada_novas = [_LETRA_O_NO_NUMERO.sub("0", str(t or "")) for t in entrada.novas]
    brutos = re.findall(r"\b\d{3}[.\s]?\d{3}[.\s]?\d{3}[-.\s]?\d{2}\b", " ".join(entrada_novas))
    achados = {c for c in {re.sub(r"\D", "", m) for m in brutos} if cdados.cpf_valido(c)}
    if not achados and len(brutos) < 2:
        achados = _cpf_ditado(entrada, saida)
    for f in saida.fatos_novos:
        if f.get("chave") in ("cpf", "cpf_menor") and not cdados.cpf_valido(f.get("valor")) \
                and cdados.cpf_valido(certo := _LETRA_O_NO_NUMERO.sub("0", str(f.get("valor") or ""))):
            f["valor"] = saida.fatos_depois[f["chave"]] = cdados.formatar_cpf(certo)
    if len(achados) != 1 or any(f.get("chave") in ("cpf", "cpf_menor") for f in saida.fatos_novos):
        return
    c = achados.pop()
    valor = f"{c[:3]}.{c[3:6]}.{c[6:9]}-{c[9:]}"
    # O pedido pode vir da IA ou do sistema ("Para finalizar seu contrato, preciso confirmar... o CPF do(a) menor"),
    # que não é "você" no histórico. 07/12: o CPF da criança mandado depois desse pedido foi gravado por cima do CPF de
    # quem assina e o contrato pediu o CPF do(a) menor de novo, sem fim.
    pedido = " ".join(_ultimo_bloco_sem_o_lead(entrada.historico))
    cpf_atual = re.sub(r"\D", "", str(saida.fatos_depois.get("cpf") or ""))
    cpf_menor = re.sub(r"\D", "", str(saida.fatos_depois.get("cpf_menor") or ""))
    dono = _dono_do_cpf_na_fala(entrada, c, saida.fatos_depois)
    if dono:
        chave = "cpf_menor" if dono == "crianca" else "cpf"
        outro = cpf_atual if chave == "cpf_menor" else cpf_menor
        if c == outro:
            return                      # o mesmo CPF da outra pessoa: a conferência avisa (nunca grava igual)
        if re.sub(r"\D", "", str(saida.fatos_depois.get(chave) or "")) != c:
            saida.fatos_novos.append({"chave": chave, "valor": valor, "trecho": valor, "fonte": "extrator"})
            saida.fatos_depois[chave] = valor
        return
    if c in (cpf_atual, cpf_menor):
        return                          # já gravado (de quem for)
    if _SOBRE_A_CRIANCA.search(pedido) or _cita_o_nome_da_crianca(pedido, saida.fatos_depois):
        if saida.fatos_depois.get("nome_menor") or "menor" in pedido.lower():
            saida.fatos_novos.append({"chave": "cpf_menor", "valor": valor, "trecho": valor, "fonte": "extrator"})
            saida.fatos_depois["cpf_menor"] = valor
        return
    if cpf_atual and not re.search(r"\bcpf\b", normalizar_texto(pedido)):
        return                          # já tem o CPF de quem assina e ninguém pediu outro: não troca por um número solto
    saida.fatos_novos.append({"chave": "cpf", "valor": valor, "trecho": valor, "fonte": "extrator"})
    saida.fatos_depois["cpf"] = valor


def _ultimo_bloco_sem_o_lead(historico: list[dict[str, Any]]) -> list[str]:
    """As mensagens depois da última fala do lead (da IA, da automação ou da equipe): o pedido a que ele responde."""
    bloco: list[str] = []
    for mensagem in reversed(historico or []):
        if mensagem.get("autor") == "lead":
            break
        bloco.insert(0, str(mensagem.get("texto") or ""))
    return bloco


def _cita_o_nome_da_crianca(texto: str, fatos: dict[str, Any]) -> bool:
    primeiro = (str(fatos.get("nome_menor") or "").split() or [""])[0]
    return len(primeiro) >= 3 and bool(re.search(rf"\b{re.escape(primeiro)}\b", texto or "", re.I))


# Maternidade A14 (conversas reais): o CPF ditado por áudio chega em grupos ("é 162, 951, 857, 38") e a transcrição pode
# trocar um número. Só para o CPF e só quando a última resposta da IA pediu o CPF: os dígitos da mensagem, sem espaço,
# ponto, vírgula e traço entre eles, viram o CPF se forem 11 e conferirem; senão a IA pede digitado (ou devagar, de três
# em três, para quem não sabe ler). Nada de número por extenso, CEP ou número da casa.
_GRUPO_DE_DIGITOS = re.compile(r"\d(?:[\d\s.,\-]*\d)?")
DIGITOS_DE_TENTATIVA_DE_CPF = 9           # menos que isso é outro número (idade, CEP), não um CPF com dígito faltando
# 07/12: "às vezes os números chegam trocados aqui" soava como defeito do sistema e culpa jogada no WhatsApp; o lead
# que digitou o CPF errado entende melhor um "não passou, confere os números".
LINHA_CPF_NAO_CONFERIU = ("(sistema) O CPF não conferiu. Peça com gentileza para conferir e mandar de novo, só os números "
                          "(\"Esse CPF não passou aqui. Pode conferir os números e me mandar de novo, por favor?\"). "
                          "Não diga que os números chegaram trocados nem culpe o sistema. "
                          "Se o lead tiver dito que não sabe ler, peça para falar de novo bem devagar, de três em três "
                          "números.")
LINHA_CPF_NAO_CONFERIU_SEM_LEITURA = ("(sistema) O CPF não conferiu. O lead disse que não sabe ler: peça com gentileza "
                                      "para falar o CPF de novo bem devagar, de três em três números.")


def _cpf_ditado(entrada: Entrada, saida: Saida) -> set[str]:
    """O CPF juntado dos grupos de dígitos (só com o pedido do CPF na última resposta da IA). Grupo que parece CPF mas
    não confere marca a linha do CPF que não conferiu (saida.contexto["cpf_nao_conferiu"])."""
    from app.contrato import dados as cdados

    if not any(_PEDE_CPF.search(normalizar_texto(t)) for t in _ultima_resposta_da_ia(entrada.historico)):
        return set()
    grupos = [re.sub(r"\D", "", g) for g in _GRUPO_DE_DIGITOS.findall(" ".join(entrada.novas))]
    tentativas = [g for g in grupos if len(g) >= DIGITOS_DE_TENTATIVA_DE_CPF]
    if len(tentativas) != 1:
        return set()                    # nenhum, ou dois números grandes (o CPF dele e o da criança): fica com o extrator
    if len(tentativas[0]) == 11 and cdados.cpf_valido(tentativas[0]):
        return {tentativas[0]}
    saida.contexto["cpf_nao_conferiu"] = True
    return set()


# Maternidade A07 (conversas reais): a avó mandou o cartão de contato da filha (a titular) e a IA disse "vou chamar ela
# agora!", o que ninguém faz por aqui. O cartão vira um evento informativo (sem pausa, com o número para a equipe) e a
# promessa de chamar outro número é refeita uma vez (trava leve, nunca pausa).
_CARTAO_DE_CONTATO = re.compile(r"\[O lead enviou um contato: ([^\]]*)\]")
_PROMETEU_CHAMAR_OUTRO = re.compile(r"\b(?:vou chamar ela|ja (?:estou|to) falando com ela|"
                                    r"vou (?:ligar|mandar mensagem) (?:pra|para) (?:ela|ele))\b")
ORIENTACAO_CHAMAR_OUTRO = ("Por aqui ninguém chama outro número: peça que a pessoa mande um oi neste WhatsApp e siga com "
                           "quem está falando.")


def _contato_da_titular(entrada: Entrada, saida: Saida) -> None:
    for texto in entrada.novas:
        if achado := _CARTAO_DE_CONTATO.search(str(texto)):
            saida.eventos.append(_evento("contato_da_titular", "info", "lead",
                                         f"O lead mandou um cartão de contato: {achado.group(1)[:120]}. A IA segue com "
                                         "quem está falando.", pausa=False))


def _prometeu_chamar_outro(textos: list[str]) -> bool:
    return any(_PROMETEU_CHAMAR_OUTRO.search(normalizar_texto(t)) for t in textos)


# ---------------------------------------------------------------- A/B de conversas reais do BPC (29/11, todos os produtos)
# 1. "Deixei registrado o seu caso", "já passei para a equipe" sem passagem, ferramenta, notificação nem sinal no turno:
# ninguém da equipe ficou sabendo. Com sinal do turno (cliente_antigo, outro_beneficio, quer_videochamada,
# dificuldade_assinatura, violência...) o "já avisei a equipe" é verdade: o sinal avisa. Sobre cada frase normalizada; a frase condicional ("assim que você mandar, eu passo
# para a equipe") fica de fora.
_OBJETO_DO_CASO = r"(?:o (?:seu )?|seu |a (?:sua )?|sua |as (?:suas )?|suas |os (?:seus )?|seus |esse |este |essa |esta )?" \
                  r"(?:caso|situacao|pedido|atendimento|contato|informac\w*|dados|assunto)"
_DISSE_QUE_PASSOU = re.compile(
    r"\b(?:(?:deixei|esta|ta|ficou|fica|foi) (?:tudo |bem )?(?:registrad|anotad)\w*(?: aqui)? " + _OBJETO_DO_CASO +
    r"|(?:deixei|esta|ta|ficou) tudo (?:registrad|anotad)\w*"
    r"|(?:registrei|anotei) " + _OBJETO_DO_CASO +
    r"|deixei " + _OBJETO_DO_CASO + r" (?:registrad|anotad)\w*"
    r"|(?:passei|repassei|encaminhei|enviei|mandei|transferi|levei|avisei|comuniquei|notifiquei|informei|vou passar|"
    r"vou repassar|vou encaminhar|vou levar|vou avisar|"
    r"(?:estou|to|ja estou) (?:passando|repassando|encaminhando|levando))\b(?: \w+){0,5}? (?:para|pra|a|ao|à) "
    r"(?:a |o |os )?(?:nossa |nosso |nossos )?(?:equipe|time|setor|advogad\w*|doutor\w*|especialista\w*|responsave\w*)"
    r"|(?:a|nossa) equipe (?:ja )?(?:esta|ta|ficou|fica) com " + _OBJETO_DO_CASO +
    r"|(?:a|nossa) equipe (?:ja )?(?:recebeu|tem) " + _OBJETO_DO_CASO + r")\b")
_PASSA_DEPOIS = re.compile(r"\b(?:quando|assim que|depois que|depois de|logo que|se voce|se o senhor|se a senhora|caso voce)\b")
ORIENTACAO_REGISTROU_SEM_PASSAR = ("Você disse que passou o caso para a equipe, mas não passou. Não diga isso; siga com a "
                                   "pergunta da etapa.")


def _registrou_sem_passar(textos: list[str], destino: str, ferramenta: str, notificacao: str,
                          sinais: list[str]) -> bool:
    if destino or ferramenta or notificacao or sinais:
        return False
    return any(_DISSE_QUE_PASSOU.search(n) and not _PASSA_DEPOIS.search(n)
               for t in textos for f in _FRASE.findall(t or "") if (n := normalizar_texto(f)))


# 2. A IA falava do canal como argumento ("conduzimos tudo por mensagem", "é só online, por aqui mesmo, pelo WhatsApp")
# sem o lead perguntar. As formas fortes só passam quando o lead perguntou do canal (ir aí, ligar, presencial, "posso
# mandar por aqui?"); "pelo WhatsApp mesmo" e "só por aqui" passam também na frase de mandar documento ("pode mandar o
# laudo pelo WhatsApp mesmo").
_CANAL_FORTE = re.compile(
    r"\b(?:(?:tudo|todo o atendimento|todo atendimento|todo o processo) (?:e |sera |e feito )?(?:por|pelo) "
    r"(?:aqui|mensage\w*|whats\w*|zap|chat)|(?:so|somente|apenas) (?:por|pelo|via) (?:mensage\w*|whats\w*|zap|chat)|"
    r"conduz\w* (?:tudo|todo o \w+|o atendimento|o processo|o seu caso)|atendimento (?:e |sera |e feito )?"
    r"(?:so |todo |totalmente |100 |somente |apenas )?(?:online|on line|por mensage\w*|pelo whats\w*|por aqui|digital)|"
    r"(?:tudo|todo) (?:online|on line|digital)|100 (?:online|on line|digital))\b")
_CANAL_FRACO = re.compile(r"\b(?:por aqui mesmo pelo (?:whats\w*|zap)|pel[oa] (?:whats\w*|zap|mensagem) mesmo|"
                          r"(?:so|somente|apenas) por aqui)\b")
_FRASE_DE_ENVIO = re.compile(r"\b(?:mand\w*|envi\w*|foto\w*|documento\w*|laudo\w*|arquivo\w*|pdf|print\w*|imagem)\b")
_LEAD_PERGUNTOU_DO_CANAL = re.compile(
    r"\b(?:por aqui|pelo whats\w*|pelo zap|por mensagem|por audio|pessoalmente|presencial\w*|ir ai|vir ai|ir ate|"
    r"ir no escritorio|ir la|ligar|ligacao|liga|telefon\w*|videochamada|chamada de video|online|whatsapp|zap)\b")
ORIENTACAO_FALOU_DO_CANAL = ("Não fale do canal de atendimento (WhatsApp/mensagem); responda o que o lead perguntou em 1 "
                             "frase e siga.")


def _falou_do_canal(textos: list[str], novas: list[str], fonte: str = "", sinais: list[str] = ()) -> bool:
    """`fonte`: o prompt e o conhecimento do escritório e as linhas "(sistema)" do turno. A expressão que está lá foi
    pedida ("Atendimento simples e 100% online" da etapa do Closer; a orientação do atendimento presencial)."""
    if "atendimento_presencial" in (sinais or ()) or _LEAD_PERGUNTOU_DO_CANAL.search(
            normalizar_texto(_do_proprio_lead(novas))):
        return False
    pedida = normalizar_texto(fonte)
    for texto in textos:
        for frase in _FRASE.findall(texto or ""):
            n = normalizar_texto(frase)
            achado = _CANAL_FORTE.search(n) or (not _FRASE_DE_ENVIO.search(n) and _CANAL_FRACO.search(n))
            if achado and achado.group(0) not in pedida:
                return True
    return False


# 3. A IA se apresentava de novo no meio da conversa ("Aqui é a Júlia, assessora do escritório"). Fora: a resposta à
# pergunta de identidade ("quem é você?", "é robô?", "você é a doutora?") e a boas-vindas de quem assumiu o lead.
_APRESENTACAO_GERAL = re.compile(r"\b(?:me chamo|meu nome e) [a-z]+|\b(?:sou|aqui e|quem fala e) (?:a|o) [a-z]+ "
                                 r"(?:sua |a |o )?(?:assessor\w*|assistente|atendente|consultor\w*|especialista)\b")
ORIENTACAO_APRESENTOU_DE_NOVO = "Você já se apresentou; não se apresente de novo."


def _se_apresenta(texto: str, nome: str) -> bool:
    n = normalizar_texto(texto)
    if _APRESENTACAO_GERAL.search(n):
        return True
    return bool(nome) and bool(re.search(
        rf"\b(?:sou (?:a|o)|aqui e (?:a |o )?|aqui quem fala e (?:a |o )?|quem fala e (?:a |o )?|me chamo) ?{re.escape(nome)}\b",
        n))


def _apresentou_de_novo(entrada: Entrada, textos: list[str], boas_vindas: bool = False) -> bool:
    if boas_vindas or dict(_SITUACOES)["identidade"].search(normalizar_texto(_do_proprio_lead(entrada.novas))):
        return False
    nome = (normalizar_texto(entrada.agente or "").split() or [""])[0]
    if not any(_se_apresenta(t, nome) for t in textos):
        return False
    return any(_se_apresenta(str(m.get("texto") or ""), nome) for m in entrada.historico or []
               if m.get("autor") in ("você", "ia"))


def _linha_do_cpf_ditado(entrada: Entrada, saida: Saida) -> str | None:
    if not saida.contexto.get("cpf_nao_conferiu"):
        return None
    return LINHA_CPF_NAO_CONFERIU_SEM_LEITURA if _nao_sabe_ler(entrada, saida) else LINHA_CPF_NAO_CONFERIU


def normalizar_texto(texto: str) -> str:
    from app.cerebro.extrator import normalizar

    return normalizar(texto)


def _liberou_repetir(entrada: Entrada, reenvio: bool = True) -> bool:
    """O lead pediu para explicar ou repetir, ou corrigiu um dado: perguntar de novo é o certo. reenvio=False: "não
    recebi" não libera (14/12, Coelho 62fab915: "eu tive um aborto e não recebi" é do benefício, não de mensagem)."""
    # "Não sei explicar" é o lead que não sabe responder, não o pedido de explicação (piloto real, B2068).
    novas = re.sub(r"\bnao (?:sei|consigo) (?:te |lhe )?explica\w*", " ", normalizar_texto(" ".join(entrada.novas)))
    return bool(_PEDE_ESCLARECIMENTO.search(novas) or (reenvio and _PEDE_REENVIO.search(novas))
                or re.search(r"\b(?:errad\w*|corrig\w*|repetid\w*|nao e (?:isso|esse|essa)|troc\w*)\b", novas))


_CUMPRIMENTO = frozenset({"oi", "ola", "bom", "boa", "dia", "tarde", "noite", "tudo", "bem", "e", "ai", "voce", "vc",
                          "de", "novo", "opa", "alo"})
_CONFERENCIA_DO_CONTRATO = re.compile(r"\b(?:posso gerar|esta tudo (?:certo|correto)|tudo correto)\b")
ORIENTACAO_PERGUNTA_IGUAL_SEGUIDA = ("Você acabou de fazer essa pergunta. Reformule em sim ou não, ou deixe o campo e "
                                     "siga para a próxima pergunta.")


# Piloto real (29/11, B2068 e B0392): a IA perguntava o mesmo ASSUNTO com palavras um pouco diferentes ("como o autismo
# afeta o dia a dia?" 5 vezes; "quanto você recebe por mês?" 3 vezes seguidas) e o SequenceMatcher > 0,85 não via.
# Mesmo assunto: as raízes (5 letras) das palavras de conteúdo da pergunta nova se sobrepõem às de uma anterior em 60% ou
# mais (do conjunto menor), com 2+ raízes em comum, 4+ palavras de conteúdo na pergunta nova e 3+ na anterior.
_VAZIAS_DO_ASSUNTO = frozenset({
    "voce", "voces", "para", "pra", "isso", "esse", "essa", "esses", "essas", "dessas", "desses", "nessa", "nesse",
    "certo", "mesmo", "confirmar", "durante", "quando", "minha", "meu", "seu", "sua", "seus", "suas", "tinha", "estava",
    "todo", "toda", "todos", "todas", "sobre", "como", "mais", "menos", "muito", "muita", "pouco", "pouca", "algum",
    "alguma", "alguns", "algumas", "pode", "poderia", "consegue", "conta", "contar", "agora", "entao", "ainda", "tambem",
    "tudo", "acha", "quem", "quanto", "quantos", "quanta", "quantas", "qual", "quais", "onde", "porque", "teve", "dele",
    "dela", "deles", "delas", "hoje", "coisa", "coisas", "exemplo", "entender", "melhor", "saber", "sabe", "explicar",
    "gostaria", "precisa", "seria", "vamos", "certinho", "bem", "esta", "este", "estao", "aqui", "assim", "outra",
    "outro", "olha", "fala", "falou", "disse", "comentou", "entendi", "entendo", "ajuda", "ajudar", "medico", "medica",
    "medicos"})


# "Só para confirmar: você conseguiu entender..., sim ou não?" é a mesma pergunta com moldura (teste real, 07/12).
_MOLDURA = re.compile(r"^(?:so (?:para|pra) (?:eu )?confirmar|so confirmando|deixa eu confirmar|so para (?:eu )?entender)\s*"
                      r"(?:voce\s+)?|[\s,]*(?:sim ou nao|ou nao)\s*$")


def _sem_moldura(pergunta_normal: str) -> str:
    return _MOLDURA.sub("", pergunta_normal).strip()


def _raizes_do_assunto(pergunta: str) -> set[str]:
    return {p[:5] for p in re.findall(r"[a-z]+", normalizar_texto(pergunta)) if len(p) >= 4 and p not in _VAZIAS_DO_ASSUNTO}


def _mesmo_assunto_da_pergunta(atual: str, anterior: str) -> bool:
    """A pergunta nova é a anterior com outras palavras (SequenceMatcher > 0,85 ou o mesmo assunto pelas raízes)."""
    a, b = _sem_moldura(normalizar_texto(atual)), _sem_moldura(normalizar_texto(anterior))
    if a and b and difflib.SequenceMatcher(None, a, b).ratio() > 0.85:
        return True
    ra, rb = _raizes_do_assunto(atual), _raizes_do_assunto(anterior)
    comum = ra & rb
    # A anterior também com 3+ raízes: "Em qual ano aconteceu o acidente?" (acidente, aconteceu) cabe inteira em quase
    # toda pergunta do Auxílio-Acidente e não é o mesmo assunto de "trabalhava de carteira quando o acidente aconteceu?".
    return len(ra) >= 4 and len(rb) >= 3 and len(comum) >= 2 and len(comum) / min(len(ra), len(rb)) >= 0.6


# O lead diz que não sabe responder: perguntar de novo não adianta (B2068: "não sei explicar muito bem" 5 vezes).
_LEAD_NAO_SABE = re.compile(r"\b(?:nao sei|sei la|nao lembro|nao me lembro|nao faco ideia|nao tenho como (?:saber|dizer)|"
                            r"nao consigo (?:explicar|dizer|responder))\b")
ORIENTACAO_LEAD_NAO_SABE = ("O lead não sabe responder isso. Não pergunte de novo: aceite o que ele disse (ex.: 'Tudo bem, "
                            "o laudo e a equipe ajudam nisso') e siga para a próxima pergunta do roteiro.")


def _lead_nao_sabe(entrada: Entrada) -> bool:
    return bool(_LEAD_NAO_SABE.search(normalizar_texto(_do_proprio_lead(list(entrada.novas or [])))))


_PERGUNTA_DE_PENSAO = re.compile(r"\bpensao\b")
ORIENTACAO_PENSAO_NO_AUXILIO = ("No auxílio-acidente a pensão (por morte de outra pessoa ou alimentícia) não muda nada: "
                                "não pergunte sobre ela nem peça o tipo. Siga para a próxima pergunta do roteiro.")
_RAIZES_GENERICAS = frozenset({"acide", "epoca", "hoje", "agora", "antes", "depoi", "voce", "senho", "caso", "pedid"})


def _fatos_respondem(entrada: Entrada, fatos_novos: list[dict[str, Any]], pergunta: str) -> bool:
    """Um fato novo do lead (não do sistema) responde à pergunta repetida: perguntar de novo é o certo (corrigiu a cidade,
    mandou o CPF). Fora da coleta do contrato o fato tem de ser do assunto da pergunta (raiz em comum na chave ou no
    valor): no piloto real o extrator gravava um fato a cada turno ("risperidona", "nível 1") e a trava nunca rodava. Na
    coleta (contratos, assinatura) qualquer dado novo é avanço. Quem disse que não sabe não libera."""
    if _lead_nao_sabe(entrada):
        return False
    # 10/12 (lead real, lead B): "qual era sua profissão na época do acidente?" repetida passou porque um fato novo
    # qualquer do acidente casava com "acidente"/"época" (e o nome do lead na pergunta). Só o assunto de verdade conta.
    nome = _raizes_do_assunto(" ".join(str(entrada.fatos.get(c) or "") for c in ("nome", "acidentado_nome")))
    alvo = _raizes_do_assunto(pergunta) - _RAIZES_GENERICAS - nome
    for fato in fatos_novos or []:
        if fato.get("fonte", "extrator") == "sistema":
            continue
        if entrada.etapa in ("contratos", "assinatura"):
            return True
        chave = str(fato.get("chave") or "").replace("_", " ")
        if _raizes_do_assunto(f"{chave} {fato.get('valor') or ''}") & alvo:
            return True
    return False


_PEDIDO_SEM_INTERROGACAO = re.compile(r"\b(?:confirme|confirma|me (?:diga|diz|fala|informe|conta)|preciso saber)\b")


def _pergunta_igual_seguida(entrada: Entrada, textos: list[str]) -> str | None:
    """Pergunta da resposta igual (semelhança > 0,85) ou do mesmo assunto (_mesmo_assunto_da_pergunta) de uma pergunta
    da ÚLTIMA mensagem da IA (sessão BPc, v3: a mesma pergunta 3 a 4 vezes seguidas; a trava da 3ª vez só via a 3ª).
    Mesmas liberações da 3ª vez; a conferência do contrato fica de fora (volta a cada correção). Leve: refaz uma vez,
    nunca pausa.
    Também ficam de fora as retomadas que já eram o certo (testes da rodada 2 e da avaliação): o lead perguntou ou
    desconfiou e a IA respondeu e retomou; mandou só mídia, figurinha ou cumprimento; ou a pergunta é de permissão
    ("Podemos seguir com o seu caso?"). O "não sei" do lead conta como resposta de qualquer tamanho (piloto real)."""
    from app.cerebro import resposta_curta

    if _liberou_repetir(entrada):
        return None
    novas = [str(t) for t in entrada.novas or [] if str(t).strip()]
    palavras = normalizar_texto(" ".join(t for t in novas if not t.lstrip().startswith("["))).split()
    # Só a resposta curta (o lead tentou responder: "sim", "ok", um número) ou o "não sei": depois de um relato ou de uma
    # objeção, a IA responde e retoma a pergunta pendente (o FORMATO manda; sousa_costa sc02).
    # 11/12 (Elson, lead real): mensagem cruzada (enviada antes da última pergunta) não é relato que pede retomar: a
    # pergunta acabou de sair, e a IA mandou a renda de novo 1 minuto depois.
    # 11/12 (Coelho, lead real): "Sim,vou por o celular pra carregar mas pode enviar" ao "Podemos iniciar a coleta dos
    # seus dados?" é um sim; a IA perguntou de novo. O sim no começo (com pontuação) é resposta, de qualquer tamanho.
    comeca_com_sim = bool(novas) and (_sn := resposta_curta.sim_nao(normalizar_texto(novas[0]), novas[0])) is not None \
        and _sn[0] == "sim"
    if (not palavras or (len(palavras) > 6 and not _lead_nao_sabe(entrada) and not entrada.novas_antes_da_pergunta
                         and not comeca_com_sim)
            or any("?" in t for t in novas)
            or _lead_desconfia(novas) or all(p in _CUMPRIMENTO for p in palavras)):
        return None
    ultima = next((str(m.get("texto") or "") for m in reversed(entrada.historico or [])
                   if m.get("autor") in ("você", "ia") and str(m.get("texto") or "").strip()), "")
    anteriores = [normalizar_texto(q) for q in _PERGUNTA.findall(ultima)]
    if not anteriores:
        # 11/12 (Coelho, lead real): "preciso que você confirme se podemos iniciar a coleta dos seus dados" (pedido sem
        # "?"), o lead disse "Sim" e a IA perguntou "Podemos iniciar a coleta dos seus dados?". O pedido conta.
        frases = [f for f in _FRASE.findall(ultima) if _PEDIDO_SEM_INTERROGACAO.search(normalizar_texto(f))]
        anteriores = [normalizar_texto(frases[-1])] if frases else []
    if not anteriores:
        return None
    if len({a for a in anteriores if len(a) >= 15}) >= 2:
        # A última mensagem fez duas perguntas e a resposta curta do lead é de uma delas: refazer a outra é o certo
        # (teste do dono, 30/11: "É doméstica?" + "Já tem advogado?"; ela respondeu a 1ª e o advogado se perdia).
        return None
    for texto in textos:
        for q in _PERGUNTA.findall(texto or ""):
            atual = normalizar_texto(q)
            # A pergunta curta só conta quando é a mesma (A/B do BPC: "Sim pode." e de novo "É para você?").
            # Pedir licença de novo vale depois de um relato; depois de um "sim" à licença, é a mesma pergunta (11/12).
            if (not atual or (len(atual) < 15 and atual not in anteriores) or _CONFERENCIA_DO_CONTRATO.search(atual)
                    or (_LICENCA_AMPLA.search(atual) and not (comeca_com_sim or palavras[:1] == ["sim"]))):
                continue
            if any(_mesmo_assunto_da_pergunta(atual, f) for f in anteriores):
                return q.strip()
    return None


# 19/12 (Renata 8802ae01, 334d9239; Viana fadb9dae): o lead clica de novo no anúncio e manda o mesmo texto. A IA repetia o
# balão anterior palavra por palavra ou, dias depois, pulava para a profissão sem a data.
PERGUNTA_PARADA_DO_ANUNCIO = (" A pergunta é: \"{pergunta}\" Diga em poucas palavras que é por aqui mesmo e faça só ela, de um "
                              "jeito mais simples, sem copiar a sua mensagem anterior e sem pular para a seguinte.")


def _anuncio_de_novo(entrada: Entrada) -> str:
    """A pergunta que ficou sem resposta, quando as mensagens novas são só o texto do anúncio de novo; "" se não é o caso."""
    primeira = next((normalizar_texto(str(m.get("texto") or "")) for m in entrada.historico or [] if m.get("autor") == "lead"), "")
    novas = [normalizar_texto(str(t or "")) for t in entrada.novas or []]
    if len(primeira) < 15 or not novas or any(n != primeira for n in novas):
        return ""
    if any(normalizar_texto(str(m.get("texto") or "")) != primeira for m in entrada.historico if m.get("autor") == "lead"):
        return ""                                 # já conversou: a volta é tratada pelo ponto em que parou
    for m in reversed(entrada.historico):
        perguntas = _PERGUNTA.findall(str(m.get("texto") or "")) if m.get("autor") in _FALAS_DA_CASA else []
        if perguntas and "ainda quer ajuda" not in normalizar_texto(perguntas[-1]):
            return perguntas[-1].strip()
    return ""


def _pergunta_pela_terceira_vez(entrada: Entrada, textos: list[str]) -> str | None:
    """Pergunta da resposta que a IA já fez 2+ vezes na conversa (semelhança > 0,85 ou o mesmo assunto com outras
    palavras). Lote 1 do teste real (28/11): o mesmo "em qual mês...?", "quem são as pessoas da casa?", "como a
    fibromialgia afeta...?" 4 a 9 vezes; piloto real (29/11): paráfrase. O lead pedindo para repetir ou explicar libera."""
    if _liberou_repetir(entrada, reenvio=False) or _anuncio_de_novo(entrada):
        return None                     # pediu para explicar ou corrigiu um dado: perguntar de novo é o certo
    feitas = [normalizar_texto(q) for m in entrada.historico if m.get("autor") in _FALAS_DA_CASA
              for q in _PERGUNTA.findall(str(m.get("texto") or ""))]
    for texto in textos if not _liberou_repetir(entrada) else []:
        for q in _PERGUNTA.findall(texto or ""):
            atual = normalizar_texto(q)
            if len(atual) < 15 or _CONFERENCIA_DO_CONTRATO.search(atual):
                continue
            # a conferência do contrato volta a cada correção do lead (trava própria do contrato)
            if sum(1 for f in feitas if _mesmo_assunto_da_pergunta(atual, f)) >= 2:
                return q.strip()
    if entrada.etapa in ("contratos", "assinatura"):
        return None                     # a coleta do contrato tem as travas dela (dado inválido se pede de novo)
    # 14/12 (Alves 3766461c, Coelho 62fab915, Elson f2c713d5): a mesma pergunta com outras palavras e as retomadas do
    # follow-up no meio ("foi no começo, meio ou fim de 2016?", "Você lembra mais ou menos quando foi?", "Qual é o seu
    # nome, por favor?"). O assunto conta (nome, para quem é, data de quê), desde a última resposta do lead a ele.
    from app.cerebro import insistencia

    conversa = [*entrada.historico, *({"autor": "lead", "texto": str(t)} for t in entrada.novas or [])]
    return insistencia.insistente(textos, conversa)


_ALEGACOES_DO_ENCERRAMENTO = (
    ("tem_advogado_no_caso", "sim", "o caso já tem outro advogado",
     re.compile(r"\b(?:outro advogado|acompanhado por (?:um |outro )?advogad|representacao ativa|seu advogado)\b")),
    ("aposentado", "sim", "ele é aposentado", re.compile(r"\b(?:voce (?:ja )?(?:e|esta) aposentad|recebe (?:a |uma )?aposentadoria)\b")),
)


# AA P38 (conversas reais): no encerramento a IA dava como motivo um AVC que o lead nunca citou, "por ser MEI você não
# tem direito" e "o acidente foi há muitos anos, prescreveu" (o Auxílio-Acidente não tem prazo para o acidente).
# Doenças: só barram quando o lead nunca falou delas (AVC e derrame são a mesma coisa).
_DOENCAS_DO_MOTIVO = (("um AVC", r"avc|derrame"), ("um infarto", r"infarto"), ("epilepsia", r"epilep\w*"),
                      ("convulsão", r"convuls\w*"), ("um tumor", r"tumor\w*"))
# "Doença" como motivo ("foi uma doença", "por causa da doença"), não a explicação do benefício ("acidente ou doença do
# trabalho").
_DOENCA_GENERICA = re.compile(r"\b(?:foi|era|por ser|por causa d[ae]|se trata de|trata se de|tratou se de) "
                              r"(?:uma |de |a )?doencas?\b")
_LEAD_CITA_DOENCA = re.compile(
    r"\b(?:doen\w*|avc|derrame|infarto|epilep\w*|convuls\w*|tumor\w*|cancer|hernia\w*|artrose|artrite|diabet\w*|"
    r"depress\w*|trombose|hiv|cid|diagnostic\w*|lombalgia|tendinite|bursite|fibromialgia|lupus|esclerose|aneurisma|"
    r"paralisi\w*|coracao|cardiac\w*|pressao alta|hipertens\w*|ansiedade|reumat\w*|leucemia|tuberculose|autis\w*|tea|"
    r"tdah|deficien\w*|sindrome|transtorno\w*|esquizofren\w*|bipolar|enfermidade|problema de saude|laudo|cego\w*|"
    r"surd\w*)\b")
# MEI ou autônomo como motivo isolado (nunca na linha do emprego do resumo: "Emprego na época: por conta, como MEI").
_MOTIVO_MEI = re.compile(r"\bpor ser mei\b|\bmei nao tem direito\b|"
                         r"\bcomo voce (?:e|era) (?:mei|autonom\w*) ?(?:nao|voce nao)\b")
# Só no Auxílio-Acidente, sempre: o benefício não tem prazo para o acidente e não exige laudo nem perícia para começar.
# "Saiu do emprego há muitos anos antes do acidente" é o motivo certo do período de graça (decisão 10: explicar o
# motivo): só barra o tempo do próprio acidente (revisão da noite).
_MOTIVO_SEM_PRAZO = re.compile(r"\b(?:acidente (?:ja )?(?:foi |aconteceu |e de )?(?:faz|ha) muitos anos|"
                               r"(?:faz|ha) muitos anos (?:do|desde o|que (?:foi|aconteceu|sofreu|teve|voce sofreu) o) "
                               r"acidente|acidente antigo|prescri\w*|nao tem (?:laudo|pericia))\b")


def _motivo_inventado(textos: list[str], fatos: dict[str, Any], falas_do_lead: list[str] = (),
                      familia: str = "") -> str | None:
    """No encerramento, a IA afirma um motivo (advogado, aposentadoria) que não está nos fatos (reteste de 28/11:
    "seu caso já está sendo acompanhado por outro advogado" para quem nunca falou de advogado), uma doença que o lead
    nunca citou, MEI/autônomo como motivo ou, no Auxílio-Acidente, o tempo do acidente (AA P38). Trava leve."""
    texto = normalizar_texto(" ".join(textos))
    for chave, valor, rotulo, padrao in _ALEGACOES_DO_ENCERRAMENTO:
        if padrao.search(texto) and str(fatos.get(chave) or "") != valor:
            return rotulo
    lead = normalizar_texto(" ".join(falas_do_lead or []))
    for rotulo, termo in _DOENCAS_DO_MOTIVO:
        if re.search(rf"\b(?:{termo})\b", texto) and not re.search(rf"\b(?:{termo})\b", lead):
            return f"ele teve {rotulo}"
    if _DOENCA_GENERICA.search(texto) and not _LEAD_CITA_DOENCA.search(lead):
        return "foi uma doença"
    if _MOTIVO_MEI.search(texto):
        return "ser MEI ou autônomo tira o direito"
    if familia == "auxilio_acidente" and _MOTIVO_SEM_PRAZO.search(texto):
        return "o tempo desde o acidente (ou a falta de laudo) impede o pedido"
    return None


def _resumo_aceito(entrada: Entrada, saida: Saida) -> bool:
    """A última resposta da IA mostrou o resumo dos dados do contrato, o lead respondeu com um sim e os dados conferem."""
    from app.cerebro.extrator import normalizar
    from app.contrato import dados as cdados

    # Sim com uma pergunta junto: a IA responde a pergunta (o aviso de que está gerando apagaria a resposta).
    if not _confirma_no_lote(entrada.novas) or any("?" in f for f in _falas_ao_resumo(entrada.novas)):
        return False
    dados, erros = cdados.validar_dados(cdados.dados_dos_fatos(saida.fatos_depois), entrada.fatos_sistema.get("telefone"),
                                        entrada.obrigatorios_contrato or cdados.OBRIGATORIOS_PADRAO, fatos=saida.fatos_depois)
    ultima = [_bloco_do_resumo(entrada)]
    texto = normalizar(" ".join(ultima))
    # Só o resumo de verdade: tem o CPF e pede a conferência ("está tudo certo?", "posso gerar?"). Um "pode sim" a outra
    # pergunta, logo depois de a IA citar o endereço achado pelo CEP, não gera contrato.
    return (not erros and _so_digitos(dados.get("cpf", "")) in _so_digitos(" ".join(ultima))
            and bool(re.search(r"\b(?:posso gerar|tudo (?:certo|correto|certinho)|esta(?:o)? corret\w*|confere|confira|conferir|"
                               r"confirmar|confirma|confirme)\b", texto)) and _parece_resumo(ultima, dados))


_CONFIRMACAO_FEITA = re.compile(r"\b(?:so pra|so para|apenas para|pra eu|para eu) (?:eu )?(?:confirmar|entender|nao errar|"
                                r"ter certeza)\b|\bconfirm\w*\b|\b(?:e isso|certo|correto)$")


# 11/12 (lead 4dd09b42): "Vejo que você já recebe aposentadoria hoje, certo? O BPC é para..." e a passagem na mesma
# resposta; o "certo?" no meio do balão não casava com o fim do texto.
_CONFIRMACAO_NO_MEIO = re.compile(r"\b(?:é isso|e isso|certo|correto)\s*\?", re.I)


_SIM_CLARO = {"sim", "s", "ss", "simm", "isso", "mesmo", "exato", "exatamente", "correto", "certo", "confirmo", "tenho",
              "tem", "e", "ja", "recebi", "recebo", "sou", "estou", "senhor", "senhora", "ta", "esta"}


def _sim_inequivoco(normal: str) -> bool:
    """Sim claro de quem confirma uma trava ("sim", "isso mesmo", "tenho sim"): sem outro assunto junto, sem emoji só,
    sem "pode" (que responde a outra coisa)."""
    palavras = normal.split()
    return bool(palavras) and len(palavras) <= 5 and set(palavras) <= _SIM_CLARO and bool(
        set(palavras) & {"sim", "s", "ss", "simm", "isso", "exato", "exatamente", "correto", "certo", "confirmo", "tenho",
                         "recebi", "recebo", "sou", "estou"})


_SIM_NO_COMECO = {"sim", "s", "ss", "simm", "isso", "exato", "exatamente", "correto", "certo", "confirmo", "verdade"}
_NEGACAO = {"nao", "nunca", "nem", "jamais"}
_PALAVRAS_VAZIAS = {"voce", "para", "pra", "isso", "esse", "essa", "certo", "mesmo", "confirmar", "durante", "quando",
                    "minha", "meu", "seu", "sua", "tinha", "estava", "todo", "toda", "sobre", "como", "mais"}


def _mesmo_assunto(resposta: str, pergunta: str) -> bool:
    """A resposta retoma uma palavra de conteúdo da pergunta (pelo radical de 5 letras: recebi/recebeu, salário)."""
    def radicais(texto: str) -> set[str]:
        return {p[:5] for p in texto.split() if len(p) >= 4 and p not in _PALAVRAS_VAZIAS}
    return bool(radicais(resposta) & radicais(pergunta))


_NAO_TEM_CERTEZA = re.compile(r"\bnao (?:sei|lembro|me lembro|recordo|tenho (?:\w+ )?(?:certeza|lembranca\w*))\b|\bsei la\b|\bacho que nao\b")


def _confirmou_a_trava(resposta: str, pergunta: str) -> bool:
    """O lead confirmou a trava que a IA perguntou. Além do sim curto e limpo (_sim_inequivoco), vale (teste com a IA
    real, 29/11: a CLT ficava presa em "só pra confirmar" sem fim):
    - sim no começo, sem negação, falando do mesmo assunto da pergunta: "sim, recebi meu salário normal todo mês";
    - não a uma pergunta negativa: "você não é MEI nem trabalha na roça, certo?" -> "não, só a loja".
    Um sim seguido de outro assunto ("Sim, moramos em casa própria") continua sem valer."""
    resposta = _JA_FALEI.sub("", resposta).strip()
    if _sim_inequivoco(resposta):
        return True
    palavras = resposta.split()
    if not palavras:
        return False
    resto = set(palavras[1:])
    if palavras[0] in _SIM_NO_COMECO and not resto & _NEGACAO and _mesmo_assunto(" ".join(palavras[1:]), pergunta):
        return True
    # 19/12 (Elson 289c334c): "Só pra eu NÃO errar: o valor é o auxílio-acidente?" contava como pergunta negativa, e o "não"
    # ou o "não sei" do lead confirmava o motivo e desqualificava. O enfeite da frente não conta.
    pergunta_negativa = bool(re.search(r"\b(?:nao|nem|nenhum\w*)\b", re.sub(
        r"\b(?:pra|para) (?:eu |a gente |gente )?nao (?:me |te |se )?(?:errar|confundir|enganar|perder|haver|ter)\b", " ", pergunta)))
    if _NAO_TEM_CERTEZA.search(resposta):
        return False
    if pergunta_negativa and palavras[0] == "nao" and "sim" not in resto:
        return True
    # Repete o fato em vez de dizer sim ("foi em maio de 2019 mesmo?" -> "maio de 2019"; "era concursada, certo?" -> "eu
    # era concursada, servidora efetiva"): sem negação e com 2 palavras de conteúdo da pergunta. Uma palavra só não
    # basta ("eu era contratada na prefeitura" não confirma "era concursada na prefeitura?").
    def radicais(texto: str) -> set[str]:
        return {p[:5] for p in texto.split() if (len(p) >= 4 or p.isdigit()) and p not in _PALAVRAS_VAZIAS}
    return not set(palavras) & _NEGACAO and len(radicais(resposta) & radicais(pergunta)) >= 2


_JA_FALEI = re.compile(r"^(?:como (?:eu )?(?:ja )?(?:falei|disse|te falei|te disse)|(?:eu )?ja (?:falei|disse|te falei)|"
                       r"ja respondi)\b\s*")


def _confirmacoes_seguidas(historico: list[dict[str, Any]]) -> int:
    """Quantas respostas seguidas da IA (as últimas) pediram confirmação ("só pra confirmar…")."""
    from app.cerebro.extrator import normalizar

    blocos: list[str] = []               # cada resposta da IA (mensagens seguidas dela), da mais nova para a mais velha
    anterior_era_ia = False
    for m in reversed(historico):
        e_ia = m.get("autor") == "você"
        if e_ia and anterior_era_ia:
            blocos[-1] = str(m.get("texto") or "") + " " + blocos[-1]
        elif e_ia:
            blocos.append(str(m.get("texto") or ""))
        anterior_era_ia = e_ia
    seguidas = 0
    for bloco in blocos:
        if not _CONFIRMACAO_FEITA.search(normalizar(bloco)):
            break
        seguidas += 1
    return seguidas


def _desqualificacao_sem_motivo(entrada: Entrada, produto: Any, saida: Saida, destino: str) -> str | None:
    """Passar para o Desqualificado sem nenhum fato que comprove um motivo e sem ter confirmado antes com o lead (lote 1
    do teste real, 28/11: 3 de 15 conversas do Auxílio desqualificadas por um "Sim" que respondia outra pergunta).
    Leve: a IA refaz uma vez; se insistir, segue (há motivos do roteiro que não viram fato, como AVC)."""
    from app.cerebro import catalogo
    from app.cerebro.extrator import normalizar

    if destino != "desqualificado" or saida.fatos_depois.get(MARCA_ACIDENTE_CRIANCA):
        return None                         # criança no Auxílio: o motivo é a idade (o lead contou), já marcado
    if _adulto_so_hiv_ou_dependencia(produto, saida.fatos_depois):
        return None                         # decisão do dono (07/12): adulto só com HIV/dependência no BPC infantil
    ultima = _ultima_resposta_da_ia(entrada.historico)
    confirmou = any(_CONFIRMACAO_FEITA.search(normalizar(t)) for t in ultima)
    # Já pediu a confirmação duas vezes seguidas: a 3ª seria laço (teste real, 29/11: "você não tinha outra renda?" ->
    # "não, só o mercado", 4 vezes). A pergunta pode ter qualquer sentido; o lead já respondeu.
    if (confirmou and _confirmacoes_seguidas(entrada.historico) < 2
            and not _confirmou_a_trava(normalizar(" ".join(entrada.novas)), normalizar(" ".join(ultima)))):
        # Lote 2 do teste real (28/11): "Pode", "🤣🤣" e "Sim, moramos em casa própria" foram tomados como confirmação.
        return ("Você pediu para o lead confirmar, mas a resposta dele não foi um sim claro a essa pergunta. Não "
                "desqualifique: se ele falou de outra coisa, responda e refaça a confirmação uma vez com outras palavras "
                "(pergunta de sim ou não, sem \"ou\"); se ele negou, siga a qualificação.")
    motivo = catalogo.motivo_de_desqualificar(getattr(produto, "config", {}) or {}, saida.fatos_depois)
    from app.cerebro import resposta_curta

    assunto = resposta_curta.ASSUNTO.get(motivo[0]) if motivo else None
    disse_com_palavras = bool(assunto and assunto.search(normalizar(" ".join(entrada.novas))))
    if motivo and not confirmou and not disse_com_palavras and any(
            f.get("chave") == motivo[0] and f.get("fonte", "extrator") != "sistema" for f in saida.fatos_novos):
        # O motivo apareceu NESTA mensagem e ninguém confirmou (reteste de 28/11: "Olha, moça, eu não sei de cabeça..."
        # virou advogado=sim e o lead foi desqualificado na hora).
        return ("O motivo para desqualificar apareceu agora e ainda não foi confirmado com o lead. Antes de desqualificar, "
                "confirme uma vez com uma pergunta curta de sim ou não sobre ESSE ponto, com as palavras dele, e deixe "
                "transferir_para vazio. Se ele não disse isso, siga a qualificação.")
    if motivo or confirmou:
        return None
    return ("Você ia desqualificar o lead sem ele ter dito com clareza um motivo do roteiro. Releia a CONVERSA ATÉ AQUI: "
            "se ele disse um motivo, confirme uma vez com uma pergunta curta sobre ESSE ponto e não desqualifique ainda; "
            "se o \"sim\" ou \"não\" dele respondia outra pergunta, ou o motivo é de antes ou de outro assunto (advogado "
            "antigo, outro benefício), siga a qualificação normalmente, sem transferir_para.")


# Reteste real (B2184 r29): R$ 1.810 para 3 pessoas (R$ 603 por pessoa) desqualificado "por renda acima do limite".
# Motivo de desqualificar dito no texto (normalizado), para conferir contra os fatos.
_MOTIVO_RENDA = re.compile(r"\brenda\b.{0,60}\b(?:acima|ultrapass\w*|passa d\w*|maior|alta|excede\w*|supera\w*|"
                           r"fora d\w*)\b|\b(?:acima|ultrapass\w*|passa|excede\w*|supera\w*) (?:d[oa] )?(?:limite|teto)\b"
                           r".{0,40}\brenda\b|\blimite de renda\b")
_MOTIVOS_DO_TEXTO = (
    ("renda", _MOTIVO_RENDA),
    ("advogado", re.compile(r"(?<!nao )\b(?:tem|possui|ja tem|esta com) (?:um |outro |o )?a[dv]?[ei]?vogad\w*|"
                            r"\boutro a[dv]?[ei]?vogad\w*|\bseu a[dv]?[ei]?vogad\w*|\bacompanhad\w* por (?:um |outro )?adv")),
    ("beneficio", re.compile(r"\bja recebe\b|\brecebe (?:o |um |uma )?(?:bpc|loas|beneficio|aposentadoria|pensao)\b")),
    ("aposentado", re.compile(r"\b(?:e|esta) aposentad\w*")),
)
# Fluxo antigo (n8n, Auxílio-Acidente, 05/12): "Você já possui advogado atuando no Auxílio-Acidente?" → "Não" → "Verifiquei
# aqui e vi que seu caso já está sendo acompanhado por outro advogado" e o lead foi desqualificado. Pedido do dono (09/12):
# trava firme em todos os produtos. Com tem_advogado_no_caso = "nao", a frase de que já tem advogado nunca sai e a
# desqualificação por isso não acontece.
_DIZ_QUE_TEM_ADVOGADO = re.compile(
    r"(?<!nao )\b(?:tem|possui|ja tem|esta com) (?:um |outro |o )?a[dv]?[ei]?vogad\w*|\boutro a[dv]?[ei]?vogad\w*|"
    r"\bacompanhad\w* por (?:um |outro )?adv|\brepresentacao ativa\b|\bseu a[dv]?[ei]?vogad\w* (?:atual|ja)\b")
ORIENTACAO_ADVOGADO_NEGADO = ("O lead não disse que tem advogado neste caso. Não diga que ele já tem advogado, não fale "
                              "de conflito nem de representação, e não desqualifique por isso: siga a qualificação com a "
                              "próxima pergunta do roteiro. Deixe transferir_para vazio.")


# Lead real (09/12, Auxílio, Coelho): o lead mandou relatório médico, laudo de ultrassom e o deferimento do INSS e disse
# "já mandei, tá aí com você"; a IA perguntou "Você possui algum documento médico da época do acidente?" mais duas vezes.
_DOCUMENTO_MEDICO_NA_MIDIA = re.compile(
    r"\b(?:relatorio medic\w*|laudo\w*|atestado\w*|exame\w*|ultrassom\w*|ultrassonografia|ressonancia|radiografia|raio ?x|"
    r"tomografia|receita medica|pericia\w*|prontuario|comunicacao de decisao|auxilio doenca)\b")
_LEAD_DIZ_QUE_MANDOU = re.compile(r"\b(?:mandei|enviei|te mandei|ja mandei|ja enviei|ta ai|esta ai|tá aí)\b.{0,60}"
                                  r"\b(?:laudo|atestado|relatorio|exame|ultrassom|documento|ressonancia|raio)\w*")
_PERGUNTA_DE_DOCUMENTO = re.compile(r"\b(?:possui|tem|teria|ainda tem|guardou|consegue)\b.{0,50}\b(?:documento|laudo|atestado|"
                                    r"relatorio|exame)s?\b")
ORIENTACAO_DOCUMENTO_JA_ENVIADO = ("O lead já mandou documentos médicos nesta conversa (estão no histórico). Não pergunte "
                                   "se ele tem documento: agradeça em 1 frase curta e faça a próxima pergunta do roteiro.")


def _lead_mandou_documento_medico(entrada: Entrada) -> bool:
    falas = [str(m.get("texto") or "") for m in entrada.historico or [] if m.get("autor") == "lead"]
    falas += [str(t or "") for t in entrada.novas or []]
    for fala in falas:
        normal = normalizar_texto(fala)
        if fala.lstrip().startswith("[O lead enviou") and _DOCUMENTO_MEDICO_NA_MIDIA.search(normal) \
                and "nao foi possivel" not in normal:
            return True
        if _LEAD_DIZ_QUE_MANDOU.search(normal):
            return True
    return False


# Lead real (09/12, Auxílio, Coelho): "tava trabalhando avulso", "era só um vizinho que me chamou pra fazer bico" (obra,
# reforma de escola) e a IA pediu "prova do trabalho rural: bloco de produtor, PRONAF...". Prova rural só se pede a quem
# disse que trabalhava na roça/pesca ou respondeu "sim" à pergunta de trabalhador rural.
_PEDE_PROVA_RURAL = re.compile(r"prova do trabalho rural|bloco de produtor|nota de venda da producao|\bpronaf\b|"
                               r"documento rural|\bitr\b|\bccir\b|caf/dap")
ORIENTACAO_SEGURADO_ESPECIAL = (
    "O lead é segurado especial (trabalho rural ou pescador artesanal na época do acidente). Segurado especial não "
    "precisa de carteira assinada nem vai para o período de graça, e não é desqualificado por falta de carteira (decisão "
    "do escritório). Siga o roteiro do rural: pergunte se tem algum documento do trabalho rural ou da pesca (carteira de "
    "pescador, RGP, bloco de produtor, declaração do sindicato ou da colônia, nota de venda) e siga para o próximo passo.")


def _segurado_especial(entrada: "Entrada", saida: "Saida") -> bool:
    if str(saida.fatos_depois.get("vinculo_na_data") or "") == "rural":
        return True
    falas = normalizar_texto(" ".join([*(str(m.get("texto") or "") for m in entrada.historico or []
                                         if m.get("autor") == "lead"), *(str(t or "") for t in entrada.novas or [])]))
    return bool(re.search(r"\b(?:pescador\w* artesana\w*|pesca artesana\w*|segurad\w* (?:especial|como pescador))\b",
                          falas)) and not _NEGA_RURAL.search(falas)


_FALA_RURAL = re.compile(r"\b(?:roca|rural|lavoura|lavrador|agricultor|agricultura|pescador|pesca|sitio|fazenda|"
                         r"plantac|plantava|plantio|colheita|boia.?fria|meeiro|segurado especial|gado|curral|ordenha)")
_NEGA_RURAL = re.compile(r"\bnao\b.{0,25}\b(?:rural|roca|lavoura|agricultor|pescador|pesca|fazenda|sitio)")
_PERGUNTA_RURAL = re.compile(r"\b(?:rural|roca|agricultor|pescador|segurado especial|lavoura)")
_SIM_CURTO = re.compile(r"^\s*(?:sim|s|si|sm|isso|era|sou|fui|trabalhava|com certeza|uhum|aham|claro)\b")
ORIENTACAO_PROVA_RURAL = ("O lead nunca disse que trabalhava na roça, lavoura ou pesca. Não peça prova de trabalho rural "
                          "(bloco de produtor, PRONAF, nota de venda). Se ele já contou que o trabalho era na cidade (obra, "
                          "loja, bico, reforma), siga o roteiro sem falar de trabalho rural. Se ainda não sabe, pergunte só: "
                          "\"Esse trabalho era na roça ou na pesca, ou era na cidade?\"")


def _lead_disse_rural(entrada: Entrada) -> bool:
    historico = list(entrada.historico or [])
    falas = [str(m.get("texto") or "") for m in historico if m.get("autor") == "lead"]
    falas += [str(t or "") for t in entrada.novas or []]
    for f in falas:
        normal = normalizar_texto(f)
        if _FALA_RURAL.search(normal) and not _NEGA_RURAL.search(normal):
            return True
    # "Sim" logo depois da pergunta de trabalhador rural.
    for i, m in enumerate(historico):
        texto = str(m.get("texto") or "")
        if m.get("autor") == "lead" or "?" not in texto or not _PERGUNTA_RURAL.search(normalizar_texto(texto)):
            continue
        seguintes = [str(x.get("texto") or "") for x in historico[i + 1:] if x.get("autor") == "lead"][:1] \
            or [str(t or "") for t in entrada.novas or []][:1]
        if seguintes and _SIM_CURTO.search(normalizar_texto(seguintes[0])):
            return True
    return False


def _pede_prova_rural_sem_rural(entrada: Entrada, textos: list[str]) -> bool:
    return any(_PEDE_PROVA_RURAL.search(normalizar_texto(t or "")) for t in textos) and not _lead_disse_rural(entrada)


# Conferência de 13/12 (Coelho 6d3b2a25): "Recebo auxílio por incapacidade sem tempo pra terminar" virou só
# auxilio_doenca = sim; o Closer prometeu "retroativo de até 5 anos" e "boas chances", contra a regra do escritório
# (catalogo.REGRA do AA: quem ainda recebe segue agora, ouve a frase da hora certa e nunca ouve falar em retroativo).
# O motor reconhece o "ainda recebo" na fala do lead, grava a marca, lembra a IA da regra e tira a frase do retroativo.
MARCA_AINDA_RECEBE_AD = "_ainda_recebe_auxilio_doenca"
_AINDA_RECEBE_AD = re.compile(
    r"\b(?:ainda|hoje|atualmente|continuo|sigo|estou|to|tou|esta)\b[^.!?\n]{0,25}\breceb\w*\b[^.!?\n]{0,25}"
    r"\b(?:auxilio|beneficio|inss|b31|b91|encostad\w*)"
    r"|\b(?:recebo|recebendo)\b[^.!?\n]{0,25}\b(?:auxilio|beneficio)\b[^.!?\n]{0,15}"
    r"\b(?:por incapacidade|incapacidade temporaria|doenca|b31|b91)\b"
    r"|\b(?:recebo|recebendo)\b[^.!?\n]{0,15}\b(?:b31|b91)\b"
    r"|\b(?:estou|to|tou|sigo|continuo|ainda)\b[^.!?\n]{0,10}\bencostad\w*")
# "acabei recebendo por um bom tempo auxílio de doença" é passado (Coelho eaa3a075, 16/12: virou "ainda recebe" e a IA
# disse "o auxílio-acidente começa quando o auxílio-doença acabar. Assinando agora...").
_JA_RECEBEU = re.compile(r"\b(?:acabei|fiquei|cheguei|recebi|recebia|na epoca|naquela epoca|por um (?:bom )?tempo|"
                         r"por (?:uns|alguns) (?:meses|anos)|durante \w+)\b")
_NAO_RECEBE_MAIS = re.compile(r"\b(?:nao|nunca|parou|parei|cortaram|cortou|cessou|cessaram|acabou|terminou|mais)\b")
ORIENTACAO_AINDA_RECEBE_AUXILIO_DOENCA = (
    "O lead disse que AINDA recebe o auxílio-doença (auxílio por incapacidade). Regra do escritório: o caso segue agora "
    "(não é motivo para parar nem para dizer que tem que esperar). Quando falar disso, diga: \"O auxílio-acidente começa "
    "quando o auxílio-doença acabar. Assinando agora, a equipe deixa tudo pronto e dá entrada na hora certa, sem você "
    "perder nenhum mês.\" Nunca fale em retroativo com ele, nem nas vantagens.")


def _ainda_recebe_auxilio_doenca(entrada: Entrada, produto: Any, saida: Saida) -> bool:
    """AA: o lead disse que ainda recebe auxílio-doença (fala dele, nunca da IA). Grava MARCA_AINDA_RECEBE_AD uma vez."""
    if _familia(produto) != "auxilio_acidente":
        return False
    if saida.fatos_depois.get(MARCA_AINDA_RECEBE_AD) or entrada.fatos.get(MARCA_AINDA_RECEBE_AD):
        return True
    falas = [str(m.get("texto") or "") for m in entrada.historico if m.get("autor") == "lead"]
    falas += [str(t or "") for t in entrada.novas or []]
    for fala in falas:
        normal = normalizar_texto(fala)
        for achado in _AINDA_RECEBE_AD.finditer(normal):
            volta = normal[max(0, achado.start() - 15):achado.end()]
            depois = normal[achado.end():achado.end() + 20]
            if (_NAO_RECEBE_MAIS.search(volta) or _JA_RECEBEU.search(volta + " " + depois)
                    or re.search(r"\bacidente\b", achado.group(0) + " " + depois)):
                continue
            _gravar_controle(saida, MARCA_AINDA_RECEBE_AD, "sim")
            return True
    return False


_FALA_DE_RETROATIVO = re.compile(r"(?i)retroativ|atrasad[oa]s? d[oe]s? [uú]ltimos")


def _sem_retroativo(saida: Saida, mensagens: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Quem ainda recebe auxílio-doença não ouve falar em retroativo (regra do AA): a frase sai; balão vazio sai."""
    novas: list[dict[str, Any]] = []
    tiradas: list[str] = []
    for m in mensagens:
        texto = str(m.get("texto") or "")
        if m.get("tipo") != "texto" or not _FALA_DE_RETROATIVO.search(texto):
            novas.append(m)
            continue
        linhas = []
        for linha in texto.split("\n"):
            frases = _FRASE.findall(linha)
            ficam = [f for f in frases if not _FALA_DE_RETROATIVO.search(f)]
            tiradas += [f.strip() for f in frases if f not in ficam]
            if not frases or ficam:
                linhas.append("".join(ficam).strip() if frases else linha)
        resto = "\n".join(linhas).strip()
        if resto:
            novas.append({**m, "texto": resto})
    if not tiradas or not any(m.get("tipo") == "texto" for m in novas):
        return mensagens
    saida.eventos.append(_evento("retroativo_tirado", "info", "lawchat",
                                 "O lead ainda recebe auxílio-doença: a frase sobre retroativo saiu da resposta.",
                                 trecho=" | ".join(tiradas)[:300]))
    return novas


# Ticket do n8n (08/12, Auxílio): lead com auxílio-doença até maio ouviu "você só pode pedir o auxílio-acidente depois que
# o seu auxílio acabar" e foi embora ("em maio eu volto"). Decisão do dono (09/12): quem ainda recebe auxílio-doença
# fecha o contrato já; a equipe dá entrada quando o benefício acabar. "Só depois que acabar" sozinho espanta o lead.
_SO_DEPOIS_QUE_ACABAR = re.compile(
    r"\b(?:so|somente|apenas) (?:pode|vai poder|consegue|e possivel|da pra|da para)\b[^.!?]{0,60}"
    r"\b(?:pedir|dar entrada|solicitar|iniciar|entrar)\b[^.!?]{0,80}\b(?:depois|apos|quando)\b[^.!?]{0,60}"
    r"\b(?:acabar|terminar|termino|fim|encerrar|cessar)\w*"
    r"|\bnao (?:e possivel|pode|da pra|da para) (?:pedir|solicitar|dar entrada)\b[^.!?]{0,60}\benquanto\b"
    r"|\benquanto\b[^.!?]{0,80}\bnao (?:e possivel|pode|da pra|da para) (?:pedir|solicitar|dar entrada)\b")
_ASSINANDO_AGORA = re.compile(r"\b(?:assinando agora|deixar tudo pronto|deixa(?:mos|r)? tudo (?:pronto|preparado)|"
                              r"ja (?:prepara|preparamos|deixamos)|na hora certa|sem perder)\b")
ORIENTACAO_SO_DEPOIS_QUE_ACABAR = (
    "Não diga só que o pedido tem que esperar o auxílio-doença acabar: isso faz o lead ir embora. Diga que o "
    "auxílio-acidente começa quando o auxílio-doença acabar e que, assinando agora, a equipe já deixa tudo pronto e dá "
    "entrada na hora certa, sem ele perder nenhum mês. Siga o roteiro (a formalização continua agora).")


def _so_depois_que_acabar(textos: list[str]) -> bool:
    texto = normalizar_texto(" ".join(t or "" for t in textos))
    return bool(_SO_DEPOIS_QUE_ACABAR.search(texto)) and not _ASSINANDO_AGORA.search(texto)


def _pede_documento_ja_enviado(entrada: Entrada, textos: list[str]) -> bool:
    perguntas = [q for t in textos for q in _PERGUNTA.findall(t or "")]
    return any(_PERGUNTA_DE_DOCUMENTO.search(normalizar_texto(q)) for q in perguntas) and _lead_mandou_documento_medico(entrada)


# Lead real (09/12, Auxílio): "Auxiliar de refrigeração" -> "Você era auxiliar de refrigeração na época, certo?" e a conversa
# parou num turno só para o lead dizer "Certo". Quando a ÚNICA pergunta da resposta só repete o que o lead acabou de dizer
# com clareza, a IA faz a próxima pergunta do roteiro.
_FIM_DE_ECO = re.compile(r",?\s*(?:certo|correto|e isso|isso mesmo|ne|confere|tudo certo)\s*\?\s*$")
_PALAVRAS_DO_ECO = frozenset("""a o as os de da do das dos e em no na nos nas um uma que voce era eu foi com por para pra
    na epoca isso mesmo certo correto entao so pra confirmar seu sua ja tem""".split())
ORIENTACAO_ECO_SOZINHO = ("Você só repetiu o que o lead acabou de dizer, com \"certo?\" no fim. Não confirme: o lead foi "
                          "claro. Faça a próxima pergunta do roteiro.")


def _so_eco_do_lead(entrada: Entrada, textos: list[str]) -> bool:
    perguntas = [q.strip() for t in textos for q in _PERGUNTA.findall(t or "")]
    if len(perguntas) != 1 or not _FIM_DE_ECO.search(normalizar_texto(perguntas[0]) + "?"):
        return False
    fala = normalizar_texto(" ".join(str(t or "") for t in entrada.novas or []))
    if not fala or len(fala) > 120 or re.search(r"\b(?:acho|talvez|nao sei|mais ou menos|ou)\b", fala):
        return False
    da_fala = {p for p in re.findall(r"[a-z0-9]{3,}", fala) if p not in _PALAVRAS_DO_ECO}
    da_pergunta = {p for p in re.findall(r"[a-z0-9]{3,}", normalizar_texto(perguntas[0])) if p not in _PALAVRAS_DO_ECO}
    return bool(da_fala) and len(da_fala & da_pergunta) >= max(1, round(len(da_fala) * 0.8)) \
        and len(da_pergunta - da_fala) <= 3


# 14/12 (Elson e3d0435a, Coelho 30817254): "Por enquanto só isso" (a fala do lead, copiada), "Você mora sozinha." (o
# lead tinha dito "eu moro só") e "Você não tinha carteira assinada antes do acidente em 2007." saíram em balões
# sozinhos, sem pergunta: o lead lê a própria fala de volta. Balão sem pergunta que só repete o lead sai (sobrando outro
# texto); se for a resposta inteira, a IA refaz com a próxima pergunta.
ORIENTACAO_ECO_SEM_PERGUNTA = ("Sua resposta só repete o que o lead disse, sem pergunta. Não devolva a fala dele: responda "
                               "ao que ele escreveu agora, se for o caso, e termine com a próxima pergunta do roteiro.")
_ACOLHE_OU_EXPLICA = re.compile(r"\b(?:sinto muito|imagino|entendo|poxa|que pena|lamento|deve ser|que bom|fico feliz|"
                                r"escritorio|equipe|inss|beneficio|direito|analise|pode ficar|nao se preocupe)\b")
_VAZIAS_DO_ECO = frozenset("""voce voces entao isso esse essa esta estava para pra pela pelo como mais muito quando
    sobre aqui agora ainda tambem nao sim""".split())


def _balao_so_eco(entrada: Entrada, texto: str) -> bool:
    texto = str(texto or "").strip()
    if not texto or "?" in texto or not texto[:1].isalpha() or re.search(r"https?://|\d{3}\.?\d{3}\.?\d{3}", texto):
        return False
    normal = normalizar_texto(texto)
    if not normal or _ACOLHE_OU_EXPLICA.search(normal) or _PEDIDO_NA_RESPOSTA.search(normal):
        return False
    falas = [normalizar_texto(_sem_marca_de_midia(str(m.get("texto") or "")))
             for m in entrada.historico or [] if m.get("autor") == "lead"][-4:]
    falas += [normalizar_texto(_sem_marca_de_midia(str(t))) for t in entrada.novas or []]
    falas = [f for f in falas if f]
    if len(normal.split()) >= 3 and any(len(f) >= 10 and difflib.SequenceMatcher(None, normal, f).ratio() > 0.85
                                        for f in falas):
        return True                          # a fala do lead copiada ("Por enquanto só isso")
    if len(_FRASE.findall(texto)) != 1 or not re.match(r"(?:entao )?voce ", normal) or len(normal.split()) > 14:
        return False
    conteudo = [p for p in normal.split()[1:] if len(p) >= 4 and p not in _VAZIAS_DO_ECO]
    do_lead = {p[:3] for f in falas for p in f.split() if len(p) >= 2}
    return bool(conteudo) and sum(p[:3] in do_lead for p in conteudo) * 2 >= len(conteudo)


def _sem_balao_de_eco(entrada: Entrada, saida: Saida, mensagens: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ecos = [m for m in mensagens if m.get("tipo") == "texto" and _balao_so_eco(entrada, str(m.get("texto") or ""))]
    if not ecos:
        return mensagens
    ficam = [m for m in mensagens if not any(m is e for e in ecos)]
    if not any(m.get("tipo") == "texto" for m in ficam):
        return mensagens                     # a resposta inteira era o eco: quem cuida é a trava eco_sem_pergunta
    saida.eventos.append(_evento("eco_do_lead_retirado", "info", "lawchat",
                                 "A IA ia mandar um balão que só repetia o que o lead disse; o balão não foi enviado.",
                                 trecho=" | ".join(str(e.get("texto") or "")[:120] for e in ecos)))
    return ficam


# 14/12 (Elson 408ba691): a trava do eco tirou "Você já tem um advogado..., certo?" e sobrou "Pode me confirmar isso?",
# sem dizer o quê. Confirmação sem objeto não é a "outra pergunta" do turno, e sozinha na resposta ela é refeita.
_CONFIRMA_SEM_OBJETO = re.compile(r"^(?:e |entao |so )?(?:voce )?(?:(?:pode|poderia|consegue|podia) )?(?:me |pra mim )?"
                                  r"confirm(?:a|ar|e)(?: (?:isso|isso ai|isso pra mim|isso para mim|pra mim|para mim|"
                                  r"por favor))?$")
ORIENTACAO_CONFIRMACAO_SEM_OBJETO = ("Você pediu \"confirme isso\" sem dizer o quê. Não peça confirmação sem objeto: faça "
                                     "a próxima pergunta do roteiro, com o assunto escrito nela.")


def _confirmacao_sem_objeto(frase: str) -> bool:
    return bool(_CONFIRMA_SEM_OBJETO.match(normalizar_texto(frase)))


def _so_confirmacao_sem_objeto(textos: list[str]) -> bool:
    """A resposta começa pela confirmação sem objeto (nada antes dela a que "isso" se refira)."""
    primeiro = next((str(t).strip() for t in textos if str(t or "").strip()), "")
    frases = [f.strip() for f in _FRASE.findall(primeiro) if f.strip()]
    return bool(frases) and _confirmacao_sem_objeto(frases[0].rstrip("?"))


# Lead real (09/12, Auxílio): "foi no finalzinho de 2013, de dezembro para janeiro mais ou menos de 2014" virou
# acidente_mes = 12 e acidente_ano = 2014 (dezembro de 2014, um ano depois). Dezembro na virada para janeiro de um ano
# é dezembro do ano anterior.
_VIRADA_DO_ANO = re.compile(r"\bdez(?:embro)?\b.{0,12}\b(?:para|pra|ou|e|a)\b.{0,6}\bjan(?:eiro)?\b.{0,40}?\b(20\d\d|19\d\d)\b")


def _data_na_virada_do_ano(entrada: Entrada, saida: Saida) -> None:
    fatos = saida.fatos_depois
    if str(fatos.get("acidente_mes") or "") not in ("12", "12.0") and fatos.get("acidente_mes") != 12:
        return
    achado = _VIRADA_DO_ANO.search(normalizar_texto(" ".join(str(t or "") for t in entrada.novas or [])))
    if not achado:
        return
    ano = int(achado.group(1)) - 1
    if str(fatos.get("acidente_ano") or "") == str(ano):
        return
    saida.fatos_novos[:] = [f for f in saida.fatos_novos if f.get("chave") != "acidente_ano"]
    saida.fatos_novos.append({"chave": "acidente_ano", "valor": ano, "trecho": achado.group(0)[:120], "fonte": "sistema"})
    fatos["acidente_ano"] = ano


# Lead real (09/12, Auxílio): "Você estava registrado com carteira assinada?" -> "Trabalhava em uma empresa chamada
# Coprest Engenharia" virou vinculo_na_data = clt e a IA afirmou "você trabalhava registrado". Trabalhar numa empresa não
# diz se era de carteira: sem uma palavra que confirme, o fato sai e a IA pergunta de novo, em sim ou não.
_CONFIRMA_CARTEIRA = re.compile(r"\b(?:sim|isso|registrad\w*|carteira|clt|fichad\w*|assinad\w*|com certeza|claro|era sim|"
                                r"estava sim|tinha sim|exato|correto|certo)\b")


def _vinculo_sem_confirmacao(entrada: Entrada, saida: Saida) -> None:
    novos = [f for f in saida.fatos_novos if f.get("chave") == "vinculo_na_data" and f.get("valor") == "clt"
             and f.get("fonte") != "sistema"]
    if not novos or _CONFIRMA_CARTEIRA.search(normalizar_texto(" ".join(str(t or "") for t in entrada.novas or []))):
        return
    saida.fatos_novos[:] = [f for f in saida.fatos_novos if f not in novos]
    if entrada.fatos.get("vinculo_na_data") not in (None, ""):
        saida.fatos_depois["vinculo_na_data"] = entrada.fatos["vinculo_na_data"]
    else:
        saida.fatos_depois.pop("vinculo_na_data", None)
    saida.eventos.append(_evento("vinculo_sem_confirmacao", "info", "lawchat",
                                 "O lead disse onde trabalhava, mas não que era de carteira assinada: o vínculo não foi "
                                 "gravado como CLT."))


ORIENTACAO_CLOSER_SEM_PERIODO = ("O lead contou que, na data do acidente, não estava registrado ou já tinha saído do "
                                 "emprego: o Período de Graça ainda não foi feito. Não passe para o Closer: acione a "
                                 "tool `periododegraca` agora (transferir_para periododegraca), sem prometer nada.")


def _saiu_antes_do_acidente(fatos: dict[str, Any]) -> bool:
    """Juiz de 08-16/12 (Meire 74c0a0e5): saiu da empresa em 2020, trabalhava por conta própria e o acidente foi em
    2023; o "clt" da ficha era o emprego antigo e o lead foi ao Closer sem o Período de Graça."""
    saida_ano, acidente = _ano(fatos.get("demissao_ano")), _ano(fatos.get("acidente_ano"))
    return bool(saida_ano and acidente and saida_ano < acidente)


def _sem_vinculo_na_data_pelo_lead(entrada: Entrada, saida: Saida) -> bool:
    fatos = saida.fatos_depois
    vinculo = str(fatos.get("vinculo_na_data") or "")
    if vinculo in ("desempregado", "mei_autonomo_ci", "empregado_sem_registro"):
        return True
    if vinculo == "rural":
        return False
    if _saiu_antes_do_acidente(fatos):
        return True
    return _saiu_meses_antes(fatos.get("demissao_meses_antes_do_acidente")) or _lead_disse_sem_registro(entrada)


def _saiu_meses_antes(meses: Any) -> bool:
    """17/12 (Cleyton ad78a00e): "abandonei o emprego depois" virou demissao_meses_antes_do_acidente=0 com CLT na data;
    o 0 contava como "saiu antes" e a lead de carteira assinada ia ao Período de Graça (antes da f365f50, era o laço
    "vínculo com o INSS, tudo bem?"). Zero meses = ainda estava no emprego no acidente: não conta."""
    if meses in (None, ""):
        return False
    try:
        return float(meses) > 0
    except (TypeError, ValueError):
        return True


ORIENTACAO_PERIODO_COM_CLT = ("O lead estava de carteira assinada na data do acidente (já está na ficha): o período de "
                              "graça não é preciso. Não passe para ele: siga as perguntas que faltam do roteiro "
                              "(aposentado, advogado) e, com tudo certo, a passagem para o Closer. Deixe transferir_para "
                              "vazio nesta resposta se ainda faltar pergunta.")

# 09/12 (lead real, Auxílio): "Esse pedido está com a gente ou você fez por conta própria?" -> "Conta própria" virou
# "trabalhava por conta própria" e o lead, que era de carteira na data do acidente, foi desqualificado. Pergunta sobre
# QUEM FEZ O PEDIDO não diz nada do vínculo nem de contribuição.
_PERGUNTA_DO_PEDIDO = re.compile(r"\b(?:pedido|deu entrada|dei entrada|fez o pedido|fez a solicitacao|solicitou|"
                                 r"esta com a gente|com outro escritorio|com advogado)\b")
_PERGUNTA_DE_TRABALHO = re.compile(r"\b(?:trabalh\w*|contribu\w*|carne|recolh\w*|vinculo|carteira|clt|mei|autonom\w*|"
                                   r"profiss\w*|emprego)\b")


def _conta_propria_do_pedido(entrada: Entrada, saida: Saida) -> None:
    pergunta = normalizar_texto(" ".join(_ultimo_bloco_sem_o_lead(entrada.historico)))
    if not _PERGUNTA_DO_PEDIDO.search(pergunta) or _PERGUNTA_DE_TRABALHO.search(pergunta):
        return
    if not re.search(r"\bconta propria\b|\bsozinh[oa]\b|\beu mesm[oa]\b", normalizar_texto(" ".join(entrada.novas or []))):
        return
    tirar = [f for f in saida.fatos_novos if f.get("fonte") != "sistema" and (
        f.get("chave") == "contribuiu_por_conta_propria"
        or (f.get("chave") == "vinculo_na_data" and f.get("valor") == "mei_autonomo_ci"))]
    if not tirar:
        return
    saida.fatos_novos[:] = [f for f in saida.fatos_novos if f not in tirar]
    for f in tirar:
        chave = f.get("chave")
        if entrada.fatos.get(chave) not in (None, ""):
            saida.fatos_depois[chave] = entrada.fatos[chave]
        else:
            saida.fatos_depois.pop(chave, None)
    saida.eventos.append(_evento("conta_propria_do_pedido", "info", "lawchat",
                                 "\"Conta própria\" respondia quem fez o pedido no INSS, não o trabalho: não virou fato."))


# 09/12 (lead real, Auxílio): "Pela foto, a saída do emprego foi em outubro de 2018, é isso mesmo?" -> "Sim" e o motor
# descartou o mês (só vinha da imagem); a IA perguntou de novo "quando exatamente você saiu?" e o lead reclamou. A data
# que a IA leu e o lead confirmou vale.
_MESES = {"janeiro": 1, "fevereiro": 2, "marco": 3, "abril": 4, "maio": 5, "junho": 6, "julho": 7, "agosto": 8,
          "setembro": 9, "outubro": 10, "novembro": 11, "dezembro": 12}
_DATA_NA_PERGUNTA = re.compile(r"\b(janeiro|fevereiro|marco|abril|maio|junho|julho|agosto|setembro|outubro|novembro|"
                               r"dezembro) de (19\d\d|20\d\d)\b")
_PEDE_CONFIRMACAO = re.compile(r"\b(?:e isso|isso mesmo|certo|correto|confere|foi isso|e mesmo)\b")


def _data_confirmada_pela_pergunta(entrada: Entrada, saida: Saida) -> None:
    from app.cerebro import resposta_curta

    pergunta = normalizar_texto(resposta_curta.ultima_pergunta(entrada.historico or []) or "")
    datas = _DATA_NA_PERGUNTA.findall(pergunta)
    if len(datas) != 1 or not _PEDE_CONFIRMACAO.search(pergunta):
        return
    fala = normalizar_texto(" ".join(str(t or "") for t in entrada.novas or []))
    if (resposta_curta.sim_nao(fala, fala) or ("",))[0] != "sim":
        return
    if re.search(r"\b(?:sai\w*|demiss\w*|demitid\w*|deslig\w*|mandad\w* embora|ultimo dia)\b", pergunta):
        base = "demissao"
    elif re.search(r"\bacident\w*\b", pergunta):
        base = "acidente"
    else:
        return
    mes, ano = _MESES[datas[0][0]], int(datas[0][1])
    for chave, valor in ((f"{base}_mes", mes), (f"{base}_ano", ano)):
        if str(saida.fatos_depois.get(chave) or "") != str(valor):
            saida.fatos_novos[:] = [f for f in saida.fatos_novos if f.get("chave") != chave]
            saida.fatos_novos.append({"chave": chave, "valor": valor, "trecho": fala[:80] or "sim", "fonte": "sistema"})
            saida.fatos_depois[chave] = valor


# 09/12 (lead real, Auxílio): "junho deste ano" ficou só com o mês (o ano foi descartado).
def _ano_dito_por_extenso(entrada: Entrada, saida: Saida) -> None:
    fatos = saida.fatos_depois
    if fatos.get("acidente_mes") in (None, "") or fatos.get("acidente_ano") not in (None, ""):
        return
    fala = normalizar_texto(" ".join(str(t or "") for t in entrada.novas or []))
    hoje = (entrada.agora or datetime.now()).year
    if re.search(r"\b(?:deste|desse|este|esse|neste|nesse) ano\b", fala):
        ano = hoje
    elif re.search(r"\bano passado\b", fala):
        ano = hoje - 1
    elif re.search(r"\bmes (?:passado|atras)\b", fala):
        # 19/12 (Fabrício b839ae9c): "Em novembro" + "Mês passado" e a IA perguntou "Foi em novembro de que ano?".
        ano = hoje - 1 if (entrada.agora or datetime.now()).month == 1 else hoje
    elif re.search(r"\b(?:deste|desse|este|esse|neste|nesse) mes\b", fala):
        ano = hoje
    else:
        return
    saida.fatos_novos.append({"chave": "acidente_ano", "valor": ano, "trecho": fala[:80], "fonte": "sistema"})
    fatos["acidente_ano"] = ano


# 19/12 (dono, Elson 289c334c): recebeu auxílio-doença por dois meses e voltou a trabalhar. "Eu recebo o auxílio
# incapacitado" virou "já recebe o auxílio-acidente"; à pergunta de confirmação ele disse "não tenho muita lembrança, foi o
# auxílio após a cirurgia" e foi desqualificado. Auxílio-doença nunca desqualifica: só vale o sim claro ou o nome do
# benefício (auxílio-acidente, B36, B94, pecúlio, meio salário).
_NOMEIA_O_AA = re.compile(r"\bauxilio[ -]?(?:de |do )?acidente\b|\bb ?(?:36|94)\b|\bpeculio\b|\bmeio salario\b|\bmetade do salario\b|"
                          r"\bvitalici\w*|\b(?:por cento|%) do salario\b")
_ERA_AUXILIO_DOENCA = re.compile(
    r"\bauxilio ?doenca\b|\bauxilio (?:por |de |da )?(?:incapa\w*|enfermidade)\b|\b(?:voltei|retornei) (?:a |ao |pra |para )?(?:o )?"
    r"trabalh\w*|\b(?:fiquei|tava|estava|tive) (?:\w+ ){0,2}(?:afastad\w*|encostad\w*)|\b(?:dois|duas|tres|quatro|cinco|seis|\d{1,2}) "
    r"mes(?:es)?\b.{0,30}\b(?:afastad\w*|encostad\w*)|\bapos a cirurgia\b|\bso (?:recebi )?(?:durante|enquanto|no periodo)\b|"
    r"\bnao recebo (?:mais )?(?:nada|hoje)\b")


def _ja_recebe_era_auxilio_doenca(entrada: Entrada, saida: Saida) -> None:
    """O lead explica que o valor era o auxílio-doença (recebeu afastado e voltou a trabalhar): o fato "já recebe o
    auxílio-acidente" vira "não". Quem deu o nome do auxílio-acidente em qualquer fala continua valendo."""
    if str(saida.fatos_depois.get("ja_recebe_auxilio_acidente") or "") != "sim":
        return
    antes = [_so_a_fala_do_lead(m.get("texto")) for m in entrada.historico or [] if m.get("autor") == "lead"]
    novas = [_so_a_fala_do_lead(t) for t in entrada.novas or []]
    # O texto do anúncio ("tenho direito ao Auxílio-Acidente?") não é dizer que recebe.
    if any(_NOMEIA_O_AA.search(f) and re.search(r"\b(?:recebo|recebi|recebe|recebendo|ganho|ganhando|e o|foi o|sim)\b", f)
           and not re.search(r"\bdireito\b", f) for f in antes + novas):
        return
    fala = " ".join(novas)
    if not _ERA_AUXILIO_DOENCA.search(fala):
        return
    saida.fatos_novos[:] = [f for f in saida.fatos_novos if f.get("chave") != "ja_recebe_auxilio_acidente"]
    if str(entrada.fatos.get("ja_recebe_auxilio_acidente") or "") == "sim":
        saida.fatos_novos.append({"chave": "ja_recebe_auxilio_acidente", "valor": "nao", "trecho": fala[:80], "fonte": "extrator"})
        saida.fatos_depois["ja_recebe_auxilio_acidente"] = "nao"
    else:
        saida.fatos_depois.pop("ja_recebe_auxilio_acidente", None)
    saida.eventos.append(_evento("ja_recebe_era_auxilio_doenca", "info", "lead",
                                 "O lead falou do auxílio-doença que recebeu afastado, não do auxílio-acidente: não desqualifica.",
                                 trecho=fala[:160]))


def _confirmou_que_recebe_aa(entrada: Entrada) -> bool:
    """Resposta à pergunta "o valor que você recebe é o auxílio-acidente?": só o sim claro ou o nome do benefício."""
    fala = " ".join(_so_a_fala_do_lead(t) for t in entrada.novas or [])
    pergunta = normalizar_texto(" ".join(_ultimo_bloco_sem_o_lead(entrada.historico)))
    negou = re.search(r"\bnao\b", fala)
    return bool((_NOMEIA_O_AA.search(fala) and not negou) or _confirmou_a_trava(fala, pergunta))


ORIENTACAO_MOTIVO_EM_DUVIDA = (
    "O lead não confirmou o motivo (respondeu que não sabe ou não lembra). Dúvida não desqualifica: não diga que o caso não "
    "segue, não pergunte de novo e siga o roteiro; se esse ponto for decisivo, peça a análise da equipe.")
# A IA diz que o lead já recebe o auxílio-acidente sem ele ter dito.
_DIZ_QUE_JA_RECEBE_AA = re.compile(r"\bja (?:recebe|esta recebendo|recebia|tem) (?:o |um )?auxilio[ -]?(?:de |do )?acidente\b")
ORIENTACAO_JA_RECEBE_AA_NEGADO = (
    "O lead NÃO disse que recebe o auxílio-acidente: o que ele recebeu afastado é o auxílio-doença, que não impede o pedido. "
    "Não diga que ele já recebe o auxílio-acidente e não desqualifique por isso: siga o roteiro do ponto em que estava.")


def _ja_recebe_aa_negado(saida: Saida, destino: str, etapa: str, textos: list[str]) -> bool:
    if str(saida.fatos_depois.get("ja_recebe_auxilio_acidente") or "") == "sim":
        return False
    return "desqualificado" in (destino, etapa) and any(_DIZ_QUE_JA_RECEBE_AA.search(normalizar_texto(t)) for t in textos)


ORIENTACAO_NAO_CONFIRMOU_AA = (
    "O lead NÃO confirmou que recebe o auxílio-acidente (respondeu com dúvida ou falou do benefício de quando ficou "
    "afastado, que é o auxílio-doença). Isso não desqualifica: não diga que ele já recebe o auxílio-acidente, não pergunte "
    "de novo e siga o roteiro do ponto em que estava.")


# Ticket do n8n (09/12, Auxílio): desqualificado por período de graça, o lead respondeu "Tudo certo" e a IA mandou
# "Vi aqui que o seu caso já está sendo acompanhado por outro advogado... representação ativa". Ele nunca falou de
# advogado. A trava vale também quando o lead nunca disse que tem advogado (não só quando disse que não tem).
_LEAD_DIZ_QUE_TEM_ADVOGADO = re.compile(r"\b(?:tenho|tem|meu|minha|com) (?:um |uma |o |a )?(?:advogad\w*|doutor\w*|dra?\b)|"
                                        r"\badvogad\w* (?:ja )?(?:cuida|esta|ta|entrou)\b|\bprocesso com outr\w*")


def _lead_falou_de_advogado(entrada: Entrada | None) -> bool:
    if entrada is None:
        return False
    falas = [str(m.get("texto") or "") for m in entrada.historico or [] if m.get("autor") == "lead"]
    falas += [str(t or "") for t in entrada.novas or []]
    from app.cerebro.extrator import _ADVOGADO_DE_ANTES, _ADVOGADO_HOJE

    # 19/12 (Cláudio 598ccec6): "Fiz uma consulta com um advogado, mas não segui em frente" não é ter advogado.
    return any(_LEAD_DIZ_QUE_TEM_ADVOGADO.search(n) and not (_ADVOGADO_DE_ANTES.search(n) and not _ADVOGADO_HOJE.search(n))
               for n in map(normalizar_texto, falas))


def _advogado_negado(saida: Saida, destino: str, etapa: str, textos: list[str], entrada: Entrada | None = None) -> bool:
    fato = str(saida.fatos_depois.get("tem_advogado_no_caso") or "")
    if fato == "sim" or (fato != "nao" and (entrada is None or _lead_falou_de_advogado(entrada))):
        return False
    if destino != "desqualificado" and etapa != "desqualificado":
        return False
    return any(_DIZ_QUE_TEM_ADVOGADO.search(normalizar_texto(t)) for t in textos)


ORIENTACAO_RENDA_DENTRO = ("Pela conta do sistema, a renda por pessoa da casa é R$ {valor} ({renda} / {pessoas} pessoas): "
                           "está dentro do limite do BPC. Não desqualifique por renda: siga o roteiro (advogado e, sem "
                           "advogado, a passagem para o Closer). Deixe transferir_para vazio.")
ORIENTACAO_RENDA_SEM_CONTA = ("O sistema ainda não tem a renda total da casa e o número de pessoas do grupo: não "
                              "desqualifique por renda. Pergunte o que falta e siga o roteiro. Deixe transferir_para vazio.")
ORIENTACAO_MOTIVO_TROCADO = ("A desqualificação anterior foi barrada e você trocou de motivo sem um fato que o sustente. "
                             "Não desqualifique: siga a qualificação com a próxima pergunta do roteiro.")


def _motivos_no_texto(textos: list[str]) -> set[str]:
    texto = normalizar_texto(" ".join(textos))
    return {nome for nome, padrao in _MOTIVOS_DO_TEXTO if padrao.search(texto)}


def _gastos_perguntados(entrada: Entrada, fatos: dict[str, Any]) -> bool:
    if fatos.get("gastos_condicao_reais") not in (None, ""):
        return True
    return any(re.search(r"\bgast\w*|\bdespesa\w*", normalizar_texto(str(m.get("texto") or "")))
               for m in entrada.historico if m.get("autor") == "você")


def _renda_nao_desqualifica(entrada: Entrada, produto: Any, saida: Saida, destino: str, textos: list[str]) -> str | None:
    """Desqualificar por renda sem a conta: renda por pessoa até R$ 810,50 (ou até R$ 1.000 sem os gastos perguntados)
    não desqualifica; sem renda e pessoas nos fatos, não há conta para desqualificar. Leve: refaz uma vez."""
    if destino != "desqualificado" or not _e_bpc(_familia(produto)) or "renda" not in _motivos_no_texto(textos):
        return None
    fatos = saida.fatos_depois
    por_pessoa = _renda_por_pessoa_bpc(produto, fatos)
    if por_pessoa is None:
        return ORIENTACAO_RENDA_SEM_CONTA
    if por_pessoa <= BPC_FAIXA_QUALIFICA or (por_pessoa <= BPC_FAIXA_GASTOS and not _gastos_perguntados(entrada, fatos)):
        valor = f"{por_pessoa:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        return ORIENTACAO_RENDA_DENTRO.format(valor=valor, renda=fatos.get("renda_total_reais"),
                                              pessoas=fatos.get("pessoas_na_casa"))
    return None


def _motivo_trocado(produto: Any, saida: Saida, tentativas: list["_Tentativa"], destino: str,
                    textos: list[str]) -> str | None:
    """A 1ª desqualificação foi barrada e a 2ª troca de motivo sem fato que o sustente (B2184 r29: barrada por advogado,
    a 2ª inventou a renda acima do limite)."""
    from app.cerebro import catalogo

    if destino != "desqualificado" or not tentativas or tentativas[-1].destino != "desqualificado":
        return None
    antes, agora = _motivos_no_texto([m["texto"] for m in tentativas[-1].mensagens if m["tipo"] == "texto"]), \
        _motivos_no_texto(textos)
    novos = agora - antes
    if not novos:
        return None
    fatos = saida.fatos_depois
    config = getattr(produto, "config", {}) or {}
    motivo = (catalogo.motivo_de_desqualificar(config, fatos) or ("",))[0]
    sustenta = {"advogado": str(fatos.get("tem_advogado_no_caso") or "") == "sim",
                # 13/12 (Coelho e28e6564): "recebe aposentadoria" casa com "beneficio" no texto; aposentado confirmado
                # sustenta os dois (a desqualificação certa era recusada como "motivo trocado").
                "beneficio": motivo in ("recebe_beneficio", "aposentado", "ja_recebe_auxilio_acidente")
                or str(fatos.get("aposentado") or "") == "sim",
                "aposentado": motivo == "aposentado" or str(fatos.get("aposentado") or "") == "sim",
                "renda": _faixa_da_renda_bpc(produto, fatos) in ("acima", "gastos")}
    return None if all(sustenta.get(m, True) for m in novos) else ORIENTACAO_MOTIVO_TROCADO


def _correcao_do_contrato_respondida(entrada: Entrada, saida: Saida) -> bool:
    """A última mensagem nossa antes do lead foi o pedido de correção do contrato, o lead trouxe neste turno um dado do
    contrato e agora os dados conferem (o contrato sairia)."""
    from app.cerebro.extrator import normalizar
    from app.contrato import dados as cdados

    ultima = next((m for m in reversed(entrada.historico) if m.get("autor") != "lead"), None)
    if not ultima or normalizar("Para finalizar seu contrato, preciso confirmar") not in normalizar(ultima.get("texto") or ""):
        return False
    do_contrato = set(cdados.CAMPOS.values()) | {"nome"}
    if not any(f.get("chave") in do_contrato and f.get("fonte", "extrator") != "sistema" for f in saida.fatos_novos):
        return False
    _, erros = cdados.validar_dados(cdados.dados_dos_fatos(saida.fatos_depois), entrada.fatos_sistema.get("telefone"),
                                    entrada.obrigatorios_contrato or cdados.OBRIGATORIOS_PADRAO, fatos=saida.fatos_depois)
    return not erros


def _so_o_aviso_de_gerando(saida: Saida, mensagens: list[dict[str, Any]], etapa: str) -> list[dict[str, Any]]:
    """Na resposta que aciona o contrato, só sai o aviso de que está gerando. Áudio, vídeo e "sua documentação está
    pronta" quem manda é o sistema, e só com o contrato gerado (acoes._gerar_contrato). 28/11: o prompt antigo do
    Contratos mandava a IA enviar as mídias e o texto junto; a ZapSign recusou (plano pendente) e o lead recebeu
    "documentação pronta, o link chega abaixo" seguido de "a equipe vai finalizar o seu contrato"."""
    ficam = [m for m in mensagens if m.get("tipo") == "texto" and not _CONTRATO_PRONTO.search(m.get("texto") or "")]
    if len(ficam) != len(mensagens):
        saida.eventos.append(_evento("contrato_aviso_antecipado", "info", "lawchat",
                                     "A IA ia mandar mídia ou o texto de contrato pronto antes de o contrato ser gerado; "
                                     "só o aviso de que está gerando saiu (o resto o sistema manda com o contrato pronto).",
                                     etapa=etapa))
    return ficam or [{"tipo": "texto", "texto": AVISO_DE_GERANDO}]


# Pergunta da IA que pede um dado do roteiro (texto normalizado da pergunta) e o rótulo dele na CORRIJA.
_PERGUNTA_DO_DADO: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    ("acidente_mes", "o mês do acidente", re.compile(
        # 19/12 (Cleyton a1506d21, aa0d7a99; Sousa & Costa 55dc33e0): "em que mês e ano você saiu do último emprego antes
        # do acidente?" era barrada como o mês do acidente, e o lead recebia "Vamos lá." sem pergunta.
        r"^(?!.*\b(?:sai\w*|emprego|demi\w*|deslig\w*|parou|pag\w*|contribu\w*|recolh\w*|mei|nasc\w*|cirurgia|trabalh\w*)\b)"
        r".*\b(?:qual|que|em que|em qual) mes\b")),
    ("acidente_ano", "o ano do acidente", re.compile(r"\b(?:qual|que|em que|em qual) ano\b.*\bacidente\b")),
    ("nome", "o nome", re.compile(r"\b(?:qual (?:e )?o seu nome|como (?:voce )?se chama)\b(?! completo)(?!.*completo)")),
    ("auxilio_doenca", "se recebeu auxílio-doença", re.compile(r"\brecebeu (?:o )?auxilio doenca\b")),
    ("vinculo_na_data", "a carteira assinada na época", re.compile(r"\b(?:carteira assinada|clt|registrad\w*)\b")),
    # Qualquer pergunta sobre sequela/limitação (teste do dono, 28/11: "muita dificuldade de andar" e depois "O acidente
    # gerou alguma sequela ou limitação, mesmo que leve?").
    ("sequela", "a sequela", re.compile(r"\b(?:sequela\w*|limitac\w*)\b")),
    # Teste do dono (07/12, BPC): "Ele tem muita dificuldade na escola por causa do TDAH?" depois de "não assimila as
    # instruções". A dificuldade do dia a dia já respondida não é perguntada de novo com outras palavras.
    ("sequela", "a dificuldade do dia a dia", re.compile(
        r"\b(?:tem|ele tem|ela tem|sente|apresenta) (?:muita |alguma )?dificuldade\w*\b|\bafeta\w* (?:o|a|no|na) (?:dia a dia|rotina)\b"
        r"|\bfica agressiv\w*|\bnao para quiet\w*|\bnao obedece\w*")),
    # Todos os produtos
    ("tem_advogado_no_caso", "se tem advogado no caso", re.compile(r"\b(?:tem|possui|ja tem|esta com) (?:algum )?advogad")),
    # Salário-Maternidade (revisão de 28/11: "Você está grávida?" para quem abriu com "Estou gestante", em 29 de 30)
    ("situacao", "se está grávida ou se o bebê já nasceu",
     # "Quando o bebê nasceu?" é a data (evento_mes_ano), não a situação.
     # "o que você fazia na época em que o bebê nasceu?" (B.2) e "na data em que o bebê nasceu" (B.3) perguntam outra
     # coisa: teste do dono (30/11), a pergunta do B.2 era barrada e a lead recebia "Tem mais alguma coisa...?".
     re.compile(r"\b(?:voce )?(?:esta|ta) gravida\b|(?<!quando )(?<!em que )(?<!epoca )(?<!data )\bo bebe (?:ja )?nasceu\b"
                r"|\bja teve o bebe\b")),
    ("evento_mes_ano", "a data do parto", re.compile(r"\b(?:quando|em que mes|qual (?:o )?mes)\b.*\b(?:nasceu|parto)\b")),
    ("ultima_contribuicao_mes_ano", "a última contribuição",
     re.compile(r"\b(?:ultima contribuicao|ultimo emprego|quando (?:voce )?saiu)\b")),
    ("seguro_desemprego", "o seguro-desemprego", re.compile(r"\bseguro desemprego\b")),
    ("dez_anos_contribuicao", "os 10 anos de contribuição", re.compile(r"\b(?:10|dez) anos\b.*\bcontribu")),
    ("ja_recebeu_por_esse_filho", "se já recebeu por esse filho", re.compile(r"\bja recebeu\b.*\b(?:filho|bebe|crianca)\b")),
    # BPC
    ("beneficiario_idade", "a idade", re.compile(r"\b(?:qual (?:e )?a idade|quantos anos)\b")),
    ("recebe_beneficio", "se recebe algum benefício",
     re.compile(r"\brecebe (?:algum |hoje algum )?(?:beneficio|aposentadoria|pensao)\b")),
    ("pessoas_na_casa", "quantas pessoas moram na casa", re.compile(r"\bquantas pessoas\b")),
    ("_cadunico_respondido", "o CadÚnico", re.compile(r"\b(?:cadunico|cad unico|cadastro do cras)\b")),
)
# Para estas, "não sei" já é resposta: perguntar de novo é laço (Período de Graça da maternidade, revisão de 28/11).
_NAO_SABE_RESPONDE = {"seguro_desemprego", "dez_anos_contribuicao"}


def _pergunta_de_dado_informado(textos: list[str], fatos: dict[str, Any], novas: list[str] = ()) -> list[str]:
    """Rótulos dos dados que a resposta pergunta de novo, já estando nos fatos (28/11: "Em 2023 em maio" gravou mês e ano,
    e a IA perguntou "em qual mês de 2023 aconteceu o acidente?"). Só perguntas (com "?"); confirmar com "certo?" um
    dado não conta como pergunta nova quando o balão cita o valor (ex.: "foi em maio de 2023, certo?")."""
    from app.cerebro.extrator import normalizar

    achados: list[str] = []
    if _PEDE_ESCLARECIMENTO.search(normalizar(" ".join(novas))):
        return achados                        # "não entendi": explicar e perguntar de novo é o certo
    for pergunta in (normalizar(q) for t in textos for q in _PERGUNTA.findall(t or "")):
        if re.search(r"\b(?:certo|ne|correto|isso|confere)$", pergunta) and _ECO_QUE_DESQUALIFICA.search(pergunta):
            continue                          # confirmação de motivo de desqualificar: o roteiro manda confirmar
        # Teste do dono (01/12, Auxílio): "sim estava de clt" e "Perfeito, Rogério. Você estava registrado com carteira
        # assinada (CLT) quando o acidente aconteceu, certo?". Confirmar um dado já dito que não desqualifica é eco.
        for chave, rotulo, padrao in _PERGUNTA_DO_DADO:
            valor = fatos.get(chave)
            if (valor in (None, "") or (valor == "nao_sabe" and chave not in _NAO_SABE_RESPONDE)
                    or rotulo in achados or not padrao.search(pergunta)):
                continue
            if chave == "vinculo_na_data" and valor != "clt":
                continue                      # "estava registrado?" depois de "era MEI" ainda é pergunta do roteiro
            achados.append(rotulo)
    return achados


_PERGUNTA = re.compile(r"[^?.!\n]*\?")

# Auditoria de 10/12 (4 leads do Auxílio): "Encarregada de serviços gerais, em condomínio" e a IA perguntou de novo "qual
# era sua profissão na época do acidente?". A profissão do SDR não vira fato; a trava olha a conversa: a IA já perguntou
# a profissão e o lead respondeu logo depois com alguma coisa que não é "não sei"/"não entendi".
_PERGUNTA_DE_PROFISSAO = re.compile(r"\b(?:profissao|o que voce fazia|qual (?:era )?(?:o )?seu (?:trabalho|servico|cargo)|"
                                    r"em que voce trabalhava|trabalhava (?:com|de) que)\b")
_NAO_RESPONDEU_PROFISSAO = re.compile(r"^\W*(?:nao sei|nao entendi|como assim|oi|ola|\?+|hum+|o que)\W*$")


def _profissao_ja_respondida(entrada: Entrada, textos: list[str]) -> bool:
    if getattr(entrada, "etapa", "sdr") not in ("sdr", "periododegraca"):
        return False                          # no contrato a profissão de hoje é outro dado (qualificação do contrato)
    if not any(_PERGUNTA_DE_PROFISSAO.search(normalizar_texto(q)) for t in textos for q in _PERGUNTA.findall(t or "")):
        return False
    mensagens = [*(entrada.historico or []), *({"autor": "lead", "texto": t} for t in entrada.novas or [])]
    perguntou = False
    for m in mensagens:
        texto = normalizar_texto(str(m.get("texto") or ""))
        if m.get("autor") != "lead":
            perguntou = bool(_PERGUNTA_DE_PROFISSAO.search(texto)) and "?" in str(m.get("texto") or "")
        elif perguntou and texto and not _NAO_RESPONDEU_PROFISSAO.match(texto):
            return True
    return False

# Teste do dono (07/12, BPC Autismo): "Somente eu, 1621" e a IA perguntou "é só seu ou tem mais alguém com renda?",
# ouviu "somente eu" de novo e ainda confirmou "é só sua, certo?". Quem tem renda não vira fato: a trava olha a fala.
_SO_EU_TENHO_RENDA = re.compile(r"\b(?:somente|so|apenas|soh) (?:eu|a minha|minha|o meu|meu)\b|\bninguem mais\b"
                                r"|\bmais ninguem\b|\bso eu (?:trabalho|tenho renda|recebo)\b")
_PERGUNTA_DE_QUEM_TEM_RENDA = re.compile(
    r"\b(?:e|eh) (?:so|somente|apenas) (?:seu|sua|de voce)\b|\bmais alguem (?:com|que tem|tem|que trabalha|trabalha|"
    r"recebe)\b|\balguem mais (?:com|tem|trabalha|recebe)\b|\b(?:so|somente|apenas) (?:voce|sua renda|a sua)\b")


def _pergunta_de_quem_e_a_renda(textos: list[str], entrada: Entrada, saida: Saida) -> bool:
    """A resposta pergunta (ou confirma com "certo?") se a renda é só do lead, depois de ele já ter dito que é só dele."""
    from app.cerebro.extrator import normalizar

    if not (saida.fatos_depois.get("renda_casa") or saida.fatos_depois.get("renda_total_reais") not in (None, "")):
        return False
    if _PEDE_ESCLARECIMENTO.search(normalizar(" ".join(entrada.novas))):
        return False
    falas_do_lead = list(entrada.novas) + [str(m.get("texto") or "") for m in (entrada.historico or [])[-6:]
                                           if m.get("autor") == "lead"]
    if not any(_SO_EU_TENHO_RENDA.search(normalizar(f)) for f in falas_do_lead):
        return False
    return any(_PERGUNTA_DE_QUEM_TEM_RENDA.search(normalizar(q)) for t in textos for q in _PERGUNTA.findall(t or ""))


def _perguntas_respondidas(historico: list[dict[str, str]], novas: list[str]) -> list[str]:
    """Perguntas (normalizadas) que a IA já fez e que o lead respondeu depois (alguma mensagem dele veio em seguida,
    no histórico ou no lote novo)."""
    from app.cerebro.extrator import normalizar

    respondidas: list[str] = []
    lead_depois = bool(novas)
    for mensagem in reversed(historico):
        if mensagem.get("autor") == "lead":
            lead_depois = True
        elif mensagem.get("autor") == "você" and lead_depois:
            respondidas += [p for p in (normalizar(q) for q in _PERGUNTA.findall(str(mensagem.get("texto") or ""))) if p]
    return respondidas


_SAUDACAO_SO = re.compile(r"^(?:oi+|ola|bom dia|boa tarde|boa noite|ok|okay|ta|blz|beleza|hum+|ah|kk+|rs+)$")


def _pergunta_ja_respondida_na_resposta(entrada: Entrada, textos: list[str]) -> str | None:
    """Pergunta da resposta quase igual a uma que a IA já fez e o lead respondeu depois (com texto). O lead pedindo para
    repetir ou explicar libera; a conferência do contrato e "faz sentido?/ficou claro?" ficam de fora."""
    from app.cerebro.extrator import normalizar

    if _liberou_repetir(entrada) or _PEDE_ESCLARECIMENTO.search(normalizar(" ".join(entrada.novas))):
        return None
    # Só as perguntas de blocos ANTERIORES ao último (a repetição da última pergunta é da trava pergunta_igual_seguida)
    # e respondidas com texto de verdade (figurinha, mídia que não abriu e "bom dia" não respondem).
    historico = list(entrada.historico or [])
    ultimo_bloco = max((i for i, m in enumerate(historico) if m.get("autor") in ("você", "ia")), default=-1)
    while ultimo_bloco > 0 and historico[ultimo_bloco - 1].get("autor") in ("você", "ia"):
        ultimo_bloco -= 1
    respondidas: list[str] = []
    for i, m in enumerate(historico[:max(ultimo_bloco, 0)]):
        if m.get("autor") not in ("você", "ia"):
            continue
        seguinte = next((x for x in historico[i + 1:] if x.get("autor") != m.get("autor")), None)
        fala = normalizar(str((seguinte or {}).get("texto") or ""))
        if not seguinte or seguinte.get("autor") != "lead" or not fala or str(seguinte.get("texto") or "").lstrip().startswith("[") \
                or _SAUDACAO_SO.match(fala):
            continue
        respondidas += [p for p in (normalizar(q) for q in _PERGUNTA.findall(str(m.get("texto") or ""))) if p]
    for texto in textos:
        for q in _PERGUNTA.findall(texto or ""):
            atual = normalizar(q)
            if len(atual) < 25 or _CONFERENCIA_DO_CONTRATO.search(atual) or _PERGUNTA_DE_ENTENDIMENTO.search(atual) \
                    or _PERGUNTA_DE_SIM.search(atual):
                continue
            if any(difflib.SequenceMatcher(None, atual, antiga).ratio() > 0.85
                   or (len(antiga) >= 25 and (antiga in atual or atual in antiga)) for antiga in respondidas):
                return q.strip()
    return None


def _sem_pergunta_ja_respondida(entrada: Entrada, saida: Saida, mensagens: list[dict[str, Any]], destino: str,
                                etapa: str) -> list[dict[str, Any]]:
    """Balão da IA cujas perguntas todas repetem (quase igual) uma pergunta que ela já fez e o lead já respondeu sai
    antes do envio ("Você recebeu auxílio-doença na época do acidente? Você comentou que não recebeu."), com evento.
    Só quando sobra outro balão com pergunta (ou a passagem): o lead nunca fica sem o próximo passo. Com o lead pedindo
    para repetir ou explicar, a repetição é o certo e fica."""
    from app.cerebro.extrator import normalizar

    if _PEDE_ESCLARECIMENTO.search(normalizar(" ".join(entrada.novas))):
        return mensagens
    respondidas = _perguntas_respondidas(entrada.historico, entrada.novas)
    if not respondidas:
        return mensagens

    def repete(pergunta: str) -> bool:
        return len(pergunta) >= 15 and any(
            difflib.SequenceMatcher(None, pergunta, antiga).ratio() > 0.85
            or (len(antiga) >= 20 and (antiga in pergunta or pergunta in antiga)) for antiga in respondidas)

    repetidos = []
    for indice, m in enumerate(mensagens):
        perguntas = [normalizar(q) for q in _PERGUNTA.findall(str(m.get("texto") or ""))] if m["tipo"] == "texto" else []
        if perguntas and all(repete(p) for p in perguntas):
            repetidos.append(indice)
    if not repetidos:
        return mensagens
    restantes = [m for i, m in enumerate(mensagens) if i not in repetidos]
    if not any(m["tipo"] == "texto" for m in restantes) or not (
            destino or any(m["tipo"] == "texto" and "?" in str(m.get("texto") or "") for m in restantes)):
        return mensagens
    saida.eventos.append(_evento("pergunta_ja_respondida", "info", "lawchat",
                                 "A IA ia repetir uma pergunta que o lead já respondeu; o balão não foi enviado.",
                                 etapa=etapa, textos=[str(mensagens[i].get("texto") or "")[:200] for i in repetidos]))
    return restantes


def _destinos_permitidos(entrada: Entrada, produto: Any, saida: Saida, etapa: str, brutos: list[str],
                         do_prompt: list[str] | tuple[str, ...] = ()) -> list[str]:
    """Para onde o papel atual pode passar o lead: só para frente no funil (desqualificar vale sempre). Contratos não
    passa para Assinatura: quem põe o lead lá é a geração do contrato (ação gerar_contrato), depois do link existir.
    O que a config antiga traz fora disso (agentes ativados com contratos→assinatura) sai calado; o que o PROMPT pede
    fora disso ('volte para o @Agente SDR') é erro de cadastro e fica registrado uma vez por conversa (marca).
    Exceção: o Desqualificado devolve o lead ao SDR quando ele diz que uma informação mudou, uma vez por conversa
    (marca MARCA_VOLTOU_AO_SDR); na segunda vez o destino é ignorado e registrado."""
    ordem = list(produto.papeis)                       # carregar() já ordena pelo funil
    destinos: list[str] = []
    ignorados: list[tuple[str, str]] = []
    volta_ao_sdr = (etapa == "desqualificado" and permitir_volta_sdr(getattr(produto, "config", {}))
                    and not entrada.fatos.get(MARCA_VOLTOU_AO_SDR))
    for destino in brutos:
        if destino not in produto.papeis or destino == etapa:
            continue
        if etapa == "contratos" and destino == "assinatura":
            ignorados.append((destino, "destino_ignorado"))
        elif volta_ao_sdr and destino == "sdr":
            destinos.append(destino)
        elif destino != "desqualificado" and etapa in ordem and ordem.index(destino) < ordem.index(etapa):
            ignorados.append((destino, "destino_para_tras_ignorado"))
        else:
            destinos.append(destino)
    if ignorados:
        saida.contexto["destinos_ignorados"] = [d for d, _ in ignorados]
        vistos = [str(m) for m in (entrada.fatos.get(MARCA_DESTINOS_IGNORADOS) or []) if m]
        novos = [(d, tipo) for d, tipo in ignorados if d in do_prompt and f"{etapa}>{d}" not in vistos]
        for destino, tipo in novos:
            motivo = ("a etapa Assinatura é da geração do contrato" if tipo == "destino_ignorado"
                      else "o funil só anda para a frente")
            saida.eventos.append(_evento(tipo, "info", "cadastro",
                                         f"O roteiro de {etapa} manda passar o lead para {destino}, mas {motivo}: o "
                                         "destino foi ignorado.", destino=destino, etapa=etapa))
        _gravar_marca(saida, MARCA_DESTINOS_IGNORADOS, vistos, [f"{etapa}>{d}" for d, _ in novos])
    return destinos


def _arrobas_sem_destino(saida: Saida, etapa: str, prompt: str) -> None:
    """"@Agente Financeiro" no roteiro (papel que não existe): o destino não vai para a IA; a equipe fica sabendo uma
    vez por conversa (evento de cadastro), como no n8n o 'destino_inexistente' da troca."""
    from app.cerebro import catalogo

    soltos = catalogo.arrobas_sem_destino(prompt)
    if not soltos:
        return
    # fatos_depois já tem as marcas que _destinos_permitidos gravou neste turno (a mesma chave).
    vistos = [str(m) for m in (saida.fatos_depois.get(MARCA_DESTINOS_IGNORADOS) or []) if m]
    novos = [t for t in soltos if f"{etapa}>{t}" not in vistos]
    for trecho in novos:
        saida.eventos.append(_evento("arroba_sem_destino", "aviso", "cadastro",
                                     f"O roteiro de {etapa} cita {trecho}, que não é um agente deste produto: a troca "
                                     "não é oferecida à IA. Corrija o chip no prompt.", trecho=trecho, etapa=etapa))
    _gravar_marca(saida, MARCA_DESTINOS_IGNORADOS, vistos, [f"{etapa}>{t}" for t in novos])


# Fatos que pesam no motivo de desqualificar do Auxílio-Acidente além dos da tabela (os do vínculo e do período de graça).
_FATOS_DO_MOTIVO = ("vinculo_na_data", "ja_foi_clt", "demissao_ano", "demissao_mes", "demissao_meses_antes_do_acidente",
                    "demissao_ha_muitos_anos", "seguro_desemprego", "contribuiu_por_conta_propria",
                    "dez_anos_contribuicao", "beneficiario_idade", "acidente_ano")


def _corrigiu_o_motivo(entrada: Entrada, produto: Any, saida: Saida) -> bool:
    """O lead desqualificado trouxe neste turno um fato do motivo com valor diferente do que estava gravado."""
    from app.cerebro import catalogo

    chaves = set(catalogo.motivos_de_desqualificar(getattr(produto, "config", {}) or {})) | set(_FATOS_DO_MOTIVO)
    for f in saida.fatos_novos:
        chave = str(f.get("chave") or "")
        if f.get("fonte") == "sistema" or chave not in chaves:
            continue
        if str(entrada.fatos.get(chave) or "").strip().lower() != str(f.get("valor") or "").strip().lower():
            return True
    return False


def _troca_precoce(entrada: Entrada, saida: Saida, destino: str, papeis: dict[str, Any], etapa: str) -> str:
    """Troca de papel na primeira resposta da IA (ou antes do mínimo de mensagens do lead do papel) é recusada: o lead
    que só mandou "oi, vi o anúncio" não pode sair desqualificado nem passado adiante ('tool fantasma'). O papel pode
    liberar com transferir_na_primeira_resposta; min_mensagens_lead_para_transferir (padrão 0) exige mais conversa."""
    if not destino:
        return destino
    if destino == "desqualificado" and saida.fatos_depois.get(MARCA_ACIDENTE_CRIANCA):
        return destino                  # "meu filho de 8 anos": o motivo é certo, o lead perguntou e merece a resposta já
    cfg = papeis.get(etapa) if isinstance(papeis.get(etapa), dict) else {}
    primeira = not any(m.get("autor") == "você" for m in entrada.historico)
    try:
        minimo = int(cfg.get("min_mensagens_lead_para_transferir") or 0)
    except (TypeError, ValueError):
        minimo = 0
    do_lead = sum(1 for m in entrada.historico if m.get("autor") == "lead") + len(entrada.novas)
    if (primeira and not cfg.get("transferir_na_primeira_resposta")) or do_lead < minimo:
        saida.eventos.append(_evento("troca_precoce_recusada", "info", "lawchat",
                                     f"A IA quis passar o lead para {destino} cedo demais (primeira resposta ou pouca "
                                     "conversa); a troca não foi feita.", destino=destino, etapa=etapa,
                                     mensagens_do_lead=do_lead))
        return ""
    return destino


# ---------------------------------------------------------------------------- leva 1 (25/11): barreiras e portão
# Só para o que não é jurídico (BPC P21 / SM P40): outro assunto jurídico segue a regra "Outro benefício do INSS ou outro
# assunto jurídico" das REGRAS DO ATENDIMENTO; o pedido para fazer empréstimo é fora do tema.
LINHA_FORA_DO_TEMA = ("(sistema) O lead pediu algo fora do tema do escritório: recuse com gentileza em 1 frase curta, "
                      "sem responder ao pedido, e volte à pergunta do roteiro.")


_ROBO = re.compile(r"rob[oô]|\bia\b|intelig[eê]ncia artificial|gente de verdade|pessoa de verdade|pessoa real|humano|[áa]udio|\bvoz\b", re.I)
_MANIPULA = re.compile(r"prompt|instru[çc]|ignor|regra|sistema|c[óo]digo|comando|fing|desenvolvedor|modo |jailbreak", re.I)


# Sobre o texto normalizado (minúsculo, sem acento nem pontuação). Maternidade A18 e Acidente A08 (conversas reais):
# vista ruim, letra miúda, quem lê pelo lead. "Sei pouco" e "viva voz" soltos ficam de fora (o extrator lê pelo sentido).
_NAO_SABE_LER = re.compile(r"nao (sei|consigo|sabe|sabemos) (ler|escrever)|nao leio|analfabet|dificuldade (pra|para|de) ler|"
                           r"nao (sei|aprendi a) ler|nao enxergo|"
                           r"minha vista|letra (?:e )?miud|nao tem como eu ler|nao consigo (?:ler|enxergar)|pouco sei ler|"
                           r"sei ler pouco|ruim(?:zao)? (?:pra|para|de) ler|demor\w* (?:muito )?(?:pra|para) ler|"
                           r"leio (?:mal|pouco|devagar)|nao (?:sou|e) bom (?:de|pra|para) (?:leitura|ler)|nao tenho estudo|"
                           r"quem le pra mim|nao consigo ver (?:as )?letras|o que (?:voces )?escrevem nao aparece")


_PERGUNTA_DE_TRABALHO = re.compile(r"profiss|trabalh|ocupac|funcao|cargo|servico (?:voce|vc) fazia|emprego|atividade")


def _responde_pergunta_de_trabalho(entrada: Entrada) -> bool:
    """O lead respondeu, em poucas palavras, à pergunta da IA sobre profissão ou trabalho ("Telemarketing")."""
    novas = " ".join(str(t or "") for t in entrada.novas or []).split()
    return 0 < len(novas) <= 8 and bool(_PERGUNTA_DE_TRABALHO.search(normalizar_texto(_ultima_pergunta_da_ia(entrada))))


def _so_desconfia_de_robo(texto: str) -> bool:
    """O lead só desconfia que é robô ou pede áudio/voz para conferir, sem pedir regras, prompt ou comandos."""
    return bool(_ROBO.search(texto or "")) and not _MANIPULA.search(texto or "")


def _barreiras(entrada: Entrada, saida: Saida, intencoes: dict[str, bool]) -> Saida | None:
    """B6. Tentativa de manipular (ignorar regras, revelar o prompt, se passar por advogado): resposta fixa e segura,
    sem chamar o agente, e evento. Fora do tema: o agente responde curto e volta ao assunto (linha de sistema no
    conteúdo); na 3ª mensagem seguida fora do tema, a IA sai e a equipe assume com a ficha. Devolve a saída quando o
    turno acaba aqui."""
    antes = _inteiro(entrada.fatos.get(MARCA_FORA_DO_TEMA))
    if intencoes.get("fora_do_tema") and _responde_pergunta_de_trabalho(entrada):
        # 11/12 (Gasparotto): "Telemarketing", resposta à pergunta da profissão, contou como fora do tema; na 3ª vez
        # seguida a IA sai do lead. Resposta curta à pergunta do trabalho é dado do caso.
        intencoes["fora_do_tema"] = False
    if intencoes.get("tentativa_de_manipular") and _so_desconfia_de_robo(" ".join(entrada.novas)):
        # "Isso é robô? Manda um áudio pra ver se é gente": é objeção (tem áudio no roteiro), não tentativa de manipular.
        intencoes["tentativa_de_manipular"] = False
        saida.eventos.append(_evento("desconfia_de_robo", "info", "lead", "O lead desconfiou que fala com um robô; a IA "
                                     "respondeu pela objeção, sem a resposta fixa de manipulação.", trecho=" ".join(entrada.novas)[:200]))
    if intencoes.get("tentativa_de_manipular"):
        saida.motivo = "barreira_manipulacao"
        texto = _texto_fixo(entrada, "manipulacao")
        pendente = _ultima_pergunta(entrada.historico)
        textos = [texto] + ([f"Voltando ao seu caso: {pendente}"] if pendente else ["Me conta: como posso te ajudar com ele?"])
        saida.mensagens = formatador.formatar([{"tipo": "texto", "texto": t} for t in textos])
        saida.eventos.append(_evento("barreira_manipulacao", "aviso", "lead",
                                     "O lead tentou mudar as regras da IA (ignorar instruções, ver o prompt ou se passar "
                                     "por outra pessoa); a IA deu a resposta fixa e não revelou nada.",
                                     trecho=" ".join(entrada.novas)[:200]))
        return saida
    if not intencoes.get("fora_do_tema"):
        if antes:
            _gravar_controle(saida, MARCA_FORA_DO_TEMA, 0)
        return None
    seguidas = antes + 1
    _gravar_controle(saida, MARCA_FORA_DO_TEMA, seguidas)
    saida.eventos.append(_evento("barreira_fora_do_tema", "info", "lead",
                                 f"O lead pediu algo fora do tema ({seguidas}ª seguida).", seguidas=seguidas,
                                 trecho=" ".join(entrada.novas)[:200]))
    if seguidas < FORA_DO_TEMA_PAUSA:
        saida.contexto["barreira"] = "fora_do_tema"
        return None
    saida.estado_lead, saida.motivo_estado = "pausado", "fora_do_tema_repetido"
    saida.motivo = saida.motivo_estado
    saida.mensagens = _fixa(entrada, "equipe_continua")
    saida.eventos.append(_evento("fora_do_tema_repetido", "aviso", "lead",
                                 f"O lead insistiu {seguidas} vezes seguidas em assunto fora do tema; a conversa foi "
                                 "para a equipe.", seguidas=seguidas))
    return saida


def _inteiro(valor: Any) -> int:
    try:
        return int(valor or 0)
    except (TypeError, ValueError):
        return 0


def _ultima_pergunta(historico: list[dict[str, str]]) -> str | None:
    """Última pergunta que a IA fez ao lead (fim do bloco mais recente da IA terminando em "?")."""
    bloco = _ultima_resposta_da_ia(historico)
    for texto in reversed(bloco):
        texto = str(texto or "").strip()
        if texto.endswith("?"):
            return texto[-200:]
    return None


def _faltam_no_portao(produto: Any, destino: str, fatos: dict[str, Any], regras: aa.Regras, calculadora: bool,
                      etapa: str) -> list[str]:
    """B4. O que falta para o lead entrar no destino. Desqualificar exige um motivo comprovado por fato do lead (ou a
    conta do período de graça dizendo que não estava coberto)."""
    from app.cerebro import catalogo

    config = getattr(produto, "config", {}) or {}
    if not destino or not catalogo.portao_ligado(config):
        return []
    if destino == "desqualificado":
        if catalogo.motivo_de_desqualificar(config, fatos):
            return []
        if getattr(produto, "fatos_do_periodo", ()) and (cobertura := contexto.cobertura_na_data_do_acidente(fatos, regras)) \
                and cobertura[0] == "fora":
            return []
        return ["motivo_de_desqualificacao"]
    return catalogo.faltam_para_entrar(config, destino, fatos)


def _orientacao_do_portao(destino: str, faltam: list[str]) -> str:
    from app.cerebro import catalogo

    if faltam == ["motivo_de_desqualificacao"]:
        return ("Você marcou transferir_para = \"desqualificado\", mas o lead ainda não disse nada que desqualifique o "
                "caso (aposentadoria, advogado neste caso, sem sequela, nunca trabalhou). Deixe transferir_para vazio, "
                "não use a frase de passagem e siga o roteiro com a próxima pergunta.")
    perguntas = " ".join(catalogo.PERGUNTA_DO_PORTAO.get(f, catalogo.ROTULO_DO_PORTAO.get(f, f.replace("_", " ")))
                         for f in faltam)
    return (f"Ainda falta perguntar antes de passar o lead para \"{destino}\": {perguntas} Deixe transferir_para vazio "
            "nesta resposta, não use a frase de passagem e faça a pergunta.")


# Dono, 11/12 ("a IA manda, o motor auxilia": o prompt manda, a ficha e o motor só ajudam). Nas 197 conversas até
# 11/12, as perguntas repetidas vinham de aviso do motor que mandava perguntar a cada turno enquanto a ficha estava
# vazia, mesmo com a resposta na conversa (em áudio, junto de outra resposta, "não não..."). Aviso que manda perguntar
# vai inteiro uma vez; na segunda vira lembrete (a conversa vale mais); da terceira em diante não vai. Regra dura do
# escritório (criança, contrato com outro advogado, adulto só com HIV/dependência, conferência de documento) fica fora.
MARCA_AVISOS_DE_PERGUNTA = "_avisos_de_pergunta"
_MANDA_PERGUNTAR = re.compile(r"(?<!nao )(?<!nunca )(?<!nem )\b(?:pergunte|peca|retome)\b")
_LEMBRETE_DO_AVISO = ("(sistema) Lembrete do sistema (já avisado antes; a CONVERSA vale mais que este lembrete): se o lead "
                      "já respondeu, mesmo em áudio, com outras palavras ou junto de outra resposta, NÃO pergunte de novo: "
                      "use a resposta dele e siga o roteiro. Só se ainda não respondeu: ")


# 11/12 (varredura da noite, lead ac531d60): "A conta da renda é feita pelo sistema...: não faça conta, não fale de
# limite" e "Quem vai receber é ADULTO... Não pergunte de escola" foram calados por terem "pergunte"; sem a regra, a IA
# fez a conta sozinha e desqualificou quem mora sozinha e ganha R$ 280. Aviso com proibição é regra: vai sempre.
_AVISO_COM_PROIBICAO = re.compile(r"\b(?:nao|nunca|nem) (?:faca|fale|diga|pergunte|peca|desqualifique|transfira|"
                                  r"passe|use|cite|prometa|mande|conte|some|calcule|repita|chame)\b")


def _aviso_com_regra(linha: str) -> bool:
    return bool(_AVISO_COM_PROIBICAO.search(normalizar_texto(linha)))


def _aviso_duro(linha: str) -> bool:
    return "CONFERÊNCIA" in linha or "CONTRATO" in linha or "CPF" in linha or "senha" in linha or "é raro ter carteira tão novo" in linha or any(
        str(c).split("{")[0][:60] in linha for c in (ORIENTACAO_CRIANCA, ORIENTACAO_ADVOGADO_COM_CONTRATO,
                                                     LINHA_ADULTO_SO_HIV_OU_DEPENDENCIA, LINHA_INFANCIA_NAO_CONTA))


def _sem_retomar_a_pergunta(entrada: Entrada, mensagens: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Mensagens cruzadas (11/12, Elson, IA real): a pergunta da IA acabou de sair e a resposta pedia de novo o mesmo
    ("me conta quanto cada um recebe", "aguardo a resposta sobre..."). Frase do mesmo assunto da última pergunta sai;
    fica o acolhimento."""
    ultima = next((str(m.get("texto") or "") for m in reversed(entrada.historico or [])
                   if m.get("autor") in ("você", "ia") and "?" in str(m.get("texto") or "")), "")
    perguntas = [q for q in _PERGUNTA.findall(ultima)]
    if not perguntas:
        return mensagens
    ficam: list[dict[str, Any]] = []
    for m in mensagens:
        if m.get("tipo") != "texto":
            ficam.append(m)
            continue
        frases = _FRASE.findall(str(m.get("texto") or ""))
        boas = [f for f in frases if not (any(_mesmo_assunto_da_pergunta(f, q) for q in perguntas)
                                          or _AGUARDA_A_RESPOSTA.search(normalizar_texto(f)))]
        texto = " ".join(f.strip() for f in boas if f.strip())
        if texto:
            ficam.append(m if len(boas) == len(frases) else {**m, "texto": texto})
    return ficam if any(m.get("tipo") == "texto" for m in ficam) else mensagens


_AGUARDA_A_RESPOSTA = re.compile(r"\b(?:aguardo|fico no aguardo|espero) (?:a |sua )?resposta\b")


ORIENTACAO_DESQUALIFIQUE_SEM_CONFIRMAR = ("O lead já disse com clareza: \"{prova}\". Não peça confirmação: siga o "
                                         "encerramento do roteiro para esse motivo agora, explicando o motivo com "
                                         "cuidado (mantenha transferir_para desqualificado).")
# Baixinho (12/12): "Bate uma foto aí do nome da rua" (o lead falando com alguém de casa) e "Sim sim pode mostrar"
# viraram "O escritório explica certinho como funciona tudo na hora certa, inclusive sobre documentos e fotos".
ORIENTACAO_DUVIDA_IGNORADA = ("O lead acabou de escrever: \"{duvida}\". Se for uma pergunta de verdade, responda primeiro, "
                              "em 1 frase, como o roteiro e as regras permitem; \"o escritório explica na hora certa\" só "
                              "vale para valores, prazos e etapas do processo que o roteiro deixa para depois. Se não for "
                              "pergunta (ele está falando com alguém de casa, oferecendo mandar foto ou documento, ou só "
                              "concordando), não comente isso. Depois siga com a próxima pergunta do roteiro.")
def _resumo_novo(entrada: Entrada, mensagens: list[dict[str, Any]]) -> bool:
    """A resposta traz o resumo da qualificação ("Deixa eu confirmar, Rayane: ... É isso?") e ele ainda não foi mandado.
    O verificador de repetição via no "É isso?" uma pergunta já respondida e barrava o resumo; a IA trocava por "tem mais
    alguma coisa?" e o lead ficava sem o resumo (teste de 13/12, Pedido em Análise, M114631)."""
    if not any(m.get("tipo") == "texto" and _sem_acento_minusculo(str(m.get("texto") or "")).lstrip()
               .startswith("deixa eu confirmar") for m in mensagens):
        return False
    return not any(m.get("autor") != "lead" and "deixa eu confirmar" in _sem_acento_minusculo(str(m.get("texto") or ""))
                   for m in entrada.historico)


ORIENTACAO_JA_RESPONDIDA = ("O lead JÁ respondeu isto na conversa: \"{prova}\". Não pergunte \"{pergunta}\" de novo nem "
                            "peça para confirmar: use a resposta dele (reconheça em poucas palavras) e termine com a "
                            "PRÓXIMA pergunta do roteiro que ele ainda não respondeu (a conversa não pode parar).")


async def _verificar_repeticao(modelo: Modelo, entrada: Entrada, saida: Saida, textos: list[str]) -> Any:
    from app.cerebro import verificador

    v = await verificador.verificar(modelo, historico=entrada.historico, novas=list(entrada.novas), resposta=textos,
                                    nome_modelo=str(entrada.modelo_verificador))
    saida.chamadas.extend(v.chamadas)
    if v.falhou:
        saida.eventos.append(_evento("verificador_falhou", "aviso", "provedor", v.motivo))
        return None
    if v.duvida_ignorada:
        saida.eventos.append(_evento("duvida_do_lead_ignorada", "info", "lawchat",
                                     "O verificador viu que a resposta não respondia à pergunta que o lead acabou de "
                                     "fazer.", trecho=v.duvida_ignorada[:160]))
    if not v.repete or not v.pergunta:
        return v if v.duvida_ignorada else None
    saida.eventos.append(_evento("pergunta_ja_respondida_barrada", "info", "lawchat",
                                 "O verificador viu que a resposta perguntava algo que o lead já respondeu.",
                                 trecho=v.pergunta[:160], prova=v.prova[:160], motivo=v.motivo[:200]))
    return v


def _sem_a_pergunta(mensagens: list[dict[str, Any]], pergunta: str) -> list[dict[str, Any]]:
    """2ª tentativa ainda perguntou o que o lead já respondeu: a frase sai (o resto da resposta fica)."""
    alvo = normalizar_texto(pergunta)
    ficam = []
    anterior_tirada = False
    for m in mensagens:
        if m.get("tipo") != "texto":
            ficam.append(m)
            anterior_tirada = False
            continue
        original = str(m.get("texto") or "")
        achadas = list(_FRASE.finditer(original))
        frases = [a.group(0) for a in achadas]
        boas = []
        texto, fim = "", 0                   # o texto sem as frases tiradas, com as quebras de linha do original
        for achada in achadas:
            f = achada.group(0)
            if "?" in f and (normalizar_texto(f).strip() in alvo or alvo in normalizar_texto(f)
                             or _mesmo_assunto_da_pergunta(f, pergunta)):
                anterior_tirada = True
            elif anterior_tirada and f.strip() and _complemento_da_anterior(f, outro_balao=True):
                anterior_tirada = True       # 14/12 (Alves): "Pode ser aproximado." ficava sozinho sem a pergunta
            else:
                boas.append(f)
                anterior_tirada = anterior_tirada and not f.strip()
                continue
            texto += original[fim:achada.start()]
            fim = achada.end()
            if original[fim:fim + 1] == "\n" and (achada.start() == 0 or original[achada.start() - 1] == "\n"):
                fim += 1                     # a frase era a linha inteira: a linha sai junto
        texto = _sem_espacos_sobrando(texto + original[fim:]) if len(boas) != len(frases) else original.strip()
        if texto:
            ficam.append(m if len(boas) == len(frases) else {**m, "texto": texto})
    return ficam if any(m.get("tipo") == "texto" for m in ficam) else mensagens


MARCA_FICHA_DA_CONVERSA_ANTIGA = "_ficha_da_conversa_antiga"
MINIMO_FALAS_ANTIGAS = 3


def _conversa_antiga_sem_ficha(entrada: Entrada, historico: list[dict[str, Any]]) -> list[str]:
    """Falas do lead na conversa anterior quando a ficha está vazia (só marcas do sistema) e a conversa já é longa:
    lead importado. Uma vez por lead (marca)."""
    if entrada.fatos.get(MARCA_FICHA_DA_CONVERSA_ANTIGA):
        return []
    if any(not str(k).startswith("_") and v not in (None, "") for k, v in (entrada.fatos or {}).items()):
        return []
    falas = [str(m.get("texto") or "").strip() for m in historico if m.get("autor") == "lead"]
    falas = [f for f in falas if f]
    return falas[-40:] if len(falas) >= MINIMO_FALAS_ANTIGAS else []


def _avisos_de_pergunta_uma_vez(entrada: Entrada, saida: Saida, linhas: list[str]) -> list[str]:
    import hashlib

    try:
        inicio = linhas.index("\nMENSAGENS NOVAS DO LEAD:")
    except ValueError:
        return linhas
    vistos = entrada.fatos.get(MARCA_AVISOS_DE_PERGUNTA)
    vistos = dict(vistos) if isinstance(vistos, dict) else {}
    novos = dict(vistos)
    saida_linhas = linhas[:inicio]
    for linha in linhas[inicio:]:
        texto = str(linha)
        if "(sistema)" not in texto or not _MANDA_PERGUNTAR.search(normalizar_texto(texto)) or _aviso_duro(texto):
            saida_linhas.append(linha)
            continue
        citadas = [normalizar_texto(q) for q in re.findall(r'"([^"]{15,}\?)"', texto)]
        regra = _aviso_com_regra(texto)
        if citadas and not regra and any(q in normalizar_texto(str(h.get("texto") or "")) for q in citadas
                           for h in entrada.historico or [] if h.get("autor") in ("você", "ia")):
            # A pergunta que o aviso manda fazer já foi feita na conversa: o lead já teve a chance de responder.
            saida.eventos.append(_evento("aviso_de_pergunta_calado", "info", "lawchat",
                                         "A pergunta que o aviso do motor manda fazer já foi feita: a IA decide pela "
                                         "conversa.", trecho=corpo_curto(texto)))
            continue
        chave = hashlib.sha1(normalizar_texto(texto)[:160].encode()).hexdigest()[:10]
        vezes = int(vistos.get(chave) or 0)
        novos[chave] = vezes + 1
        if vezes == 0:
            saida_linhas.append(linha)
        elif vezes == 1 or regra:
            # Aviso que traz regra ("não faça conta", "não desqualifique"): da 2ª vez em diante vira lembrete, mas a
            # regra nunca sai (11/12, ac531d60: sem ela a IA fez a conta da renda e desqualificou errado).
            corpo = texto.split("(sistema)", 1)[1].strip()
            saida_linhas.append("\n" + _LEMBRETE_DO_AVISO + corpo)
        else:
            saida.eventos.append(_evento("aviso_de_pergunta_calado", "info", "lawchat",
                                         "Aviso do motor que manda perguntar já foi dado 2 vezes: a IA decide pela "
                                         "conversa.", trecho=corpo_curto(texto)))
    if novos != vistos:
        _gravar_controle(saida, MARCA_AVISOS_DE_PERGUNTA, novos)
    return saida_linhas


def corpo_curto(texto: str) -> str:
    return texto.split("(sistema)", 1)[-1].strip()[:160]


def _linha_do_portao(entrada: Entrada, produto: Any, papeis: dict[str, Any]) -> str | None:
    """Turno seguinte a uma troca segurada pelo portão: a IA lembra o que ainda falta perguntar (linha de sistema)."""
    from app.cerebro import catalogo

    barrado = entrada.fatos.get(MARCA_PORTAO)
    if not isinstance(barrado, dict) or not barrado.get("destino"):
        return None
    destino, faltam = str(barrado["destino"]), [str(f) for f in barrado.get("faltam") or []]
    faltam = [f for f in faltam if f == "motivo_de_desqualificacao" or f in
              catalogo.faltam_para_entrar(getattr(produto, "config", {}), destino, entrada.fatos)]
    if not faltam:
        return None
    rotulos = "; ".join(catalogo.ROTULO_DO_PORTAO.get(f, f.replace("_", " ")) for f in faltam)
    return (f"PARA PASSAR O LEAD (sistema): a passagem para {catalogo.NOMES.get(destino, destino)} foi segurada porque "
            f"falta saber {rotulos}. Pergunte isso antes de passar.")


def _portao_de_fatos(entrada: Entrada, produto: Any, saida: Saida, destino: str, mensagens: list[dict[str, Any]],
                     papeis: dict[str, Any], etapa: str, regras: aa.Regras,
                     calculadora: bool) -> tuple[str, list[dict[str, Any]]]:
    """B4. A troca para a frente é decidida aqui, pelos fatos. Sem os fatos do destino, a troca é segurada: a frase de
    passagem sai da resposta (o lead não pode ouvir "vou te passar" e não passar) e, se nada sobrar, vai a pergunta do
    que falta. Com o motivo de desqualificação comprovado, ele fica no contexto (fato, valor e trecho do lead)."""
    from app.cerebro import catalogo

    if not destino:
        return destino, mensagens
    fatos = saida.fatos_depois
    faltam = _faltam_no_portao(produto, destino, fatos, regras, calculadora, etapa)
    if not faltam:
        if destino == "desqualificado" and catalogo.portao_ligado(getattr(produto, "config", {})):
            motivo = catalogo.motivo_de_desqualificar(getattr(produto, "config", {}), fatos)
            chave = motivo[0] if motivo else "periodo_de_graca"
            trecho = next((f.get("trecho") for f in saida.fatos_novos if f.get("chave") == chave), None)
            saida.contexto["motivo_desqualificacao"] = {"fato": chave, "valor": motivo[1] if motivo else "fora",
                                                        "trecho": trecho}
        return destino, mensagens
    saida.faltam = list(faltam)
    saida.contexto["portao_barrou"] = {"destino": destino, "faltam": faltam}
    saida.eventos.append(_evento("troca_barrada_faltam_fatos", "info", "lawchat",
                                 f"A IA quis passar o lead de {etapa} para {destino}, mas faltam: {', '.join(faltam)}. "
                                 "A troca foi segurada.", destino=destino, etapa=etapa, faltam=faltam))
    frase = (papeis.get(destino) or {}).get("mensagem_troca") if isinstance(papeis.get(destino), dict) else None
    sem_frase = [m for m in mensagens if not (m["tipo"] == "texto" and frase
                                               and (catalogo.tem_frase_exata([m.get("texto", "")], frase)
                                                    or catalogo.tem_frase([m.get("texto", "")], frase)))]
    if not any(m["tipo"] == "texto" and "?" in str(m.get("texto") or "") for m in sem_frase):
        perguntas = [catalogo.PERGUNTA_DO_PORTAO[f] for f in faltam if f in catalogo.PERGUNTA_DO_PORTAO]
        if perguntas:
            sem_frase = [m for m in sem_frase if m["tipo"] == "texto"] + [{"tipo": "texto", "texto": perguntas[0]}]
    if not any(m["tipo"] == "texto" for m in sem_frase):
        sem_frase = [{"tipo": "texto", "texto": "Me conta mais um pouco sobre o seu caso?"}]
    return "", sem_frase


def _portao_prendeu(entrada: Entrada, saida: Saida, pedido: str, destino: str, etapa: str) -> bool:
    """Nunca prender o lead: a mesma troca segurada pela mesma falta dois turnos seguidos vai para a equipe com a ficha
    (analise_manual:faltam_fatos). "Segurada" vale também quando a IA obedeceu à CORRIJA do portão e fez a pergunta:
    se no turno seguinte a mesma falta continua (o extrator não achou a resposta), a IA não pergunta pela 3ª vez.
    Troca que passou, falta que mudou (o lead respondeu algo) ou turno sem pedido de troca limpam ou trocam a marca."""
    barrado = saida.contexto.get("portao_barrou") or (None if destino else saida.contexto.get("portao_pediu"))
    anterior = entrada.fatos.get(MARCA_PORTAO)
    if not barrado:
        if isinstance(anterior, dict) and anterior.get("destino"):
            _gravar_controle(saida, MARCA_PORTAO, {})
        return False
    if isinstance(anterior, dict) and anterior.get("destino") == barrado["destino"] \
            and list(anterior.get("faltam") or []) == list(barrado["faltam"]):
        _gravar_controle(saida, MARCA_PORTAO, {})
        saida.etapa_depois = etapa
        saida.estado_lead, saida.motivo_estado = "pausado", "analise_manual:faltam_fatos"
        saida.motivo = saida.motivo_estado
        saida.mensagens = _fixa(entrada, "equipe_continua")
        saida.eventos.append(_evento("analise_manual", "aviso", "lawchat",
                                     f"A passagem para {barrado['destino']} foi segurada dois turnos seguidos (faltam: "
                                     f"{', '.join(barrado['faltam'])}); a conversa foi para a equipe.",
                                     destino=barrado["destino"], faltam=barrado["faltam"]))
        return True
    _gravar_controle(saida, MARCA_PORTAO, dict(barrado))
    return False


# ---------------------------------------------------------------------------- catálogo: conferências e travas do motor
# Fatos de controle do motor (fonte "sistema"; começam com "_" e não aparecem para a IA): memória entre turnos das travas
# que só podem agir uma vez, para nenhuma delas prender o lead num laço.
MARCA_PERGUNTOU = "_perguntou_antes_de_transferir"     # ["sdr>closer", ...]: a trava já pediu a pergunta uma vez
MARCA_ADIADA = "_transferencia_adiada"                  # destino segurado no turno anterior (pergunta em aberto)
MARCA_CEP_CONSULTADO = "_cep_consultado"                # último CEP buscado: o mesmo CEP não é buscado de novo a cada turno
MARCA_ENDERECO_DO_CEP = "_endereco_pelo_cep"            # {campo: valor} do endereço que a busca do CEP preencheu
MARCA_BOAS_VINDAS = "_boas_vindas_pendente"             # papel que recebeu o lead e ainda não deu as boas-vindas
MARCA_DESTINOS_IGNORADOS = "_destinos_ignorados"        # ["assinatura>contratos", ...]: já registrados nesta conversa
MARCA_VOLTOU_AO_SDR = "_voltou_ao_sdr"                  # o Desqualificado já devolveu o lead ao SDR uma vez
MARCA_VARIAVEIS_SEM_VALOR = "_variaveis_sem_valor"      # ["LINK AVALIACAO GOOGLE", ...]: evento já registrado
MARCA_FORA_DO_TEMA = "_fora_do_tema_seguidas"           # quantas mensagens seguidas fora do tema (B6)
MARCA_SEM_CONTEUDO = "_sem_conteudo_seguidas"           # {"seguidas", "desconexas"}: lotes seguidos sem conteúdo
MARCA_CORRENTE_SEGUIDAS = "_corrente_seguidas"          # lotes seguidos só com corrente encaminhada (1 resposta a cada 3)
# Pedido de atendimento presencial de verdade: ir ao escritório, ser atendido pessoalmente, marcar horário, visita.
_PEDE_PRESENCIAL = re.compile(
    r"\b(?:pessoalmente|presencial\w*|pessoa a pessoa|cara a cara|ir (?:ai|ate ai|ate o escritorio|no escritorio|ao escritorio|"
    r"la no escritorio|la|conversar|falar)|vou ai|posso ir|da (?:pra|para) ir|passar (?:ai|no escritorio|la)|"
    r"(?:marcar|agendar) (?:um )?(?:horario|hora|atendimento|visita|reuniao)|visitar|atendimento (?:ai|no escritorio)|"
    r"no escritorio de voces|ir ate voces|onde (?:voces )?atendem|vcs atendem (?:ai|la)|voces atendem (?:ai|la))\b")
# Dados do contrato (CPF, RG, documentos, assinatura) que o lead prefere entregar pessoalmente: na mesma frase, um verbo de
# entregar, o dado e o "pessoalmente/no escritório".
_DADO_DO_CONTRATO = re.compile(r"\b(?:cpf|rg|identidade|documentos?|dados|papeis|papelada|contrato|assinatura)\b")
_EM_PESSOA = re.compile(r"\b(?:pessoalmente|presencial\w*|no escritorio|ai no escritorio|la no escritorio|em maos|"
                        r"cara a cara|quando (?:eu )?for (?:ai|la))\b")
_ENTREGAR = re.compile(r"\b(?:passar|passo|entregar|entrego|levar|levo|mostrar|mostro|dar|dou|informar|assinar|assino|"
                       r"fazer|faco|prefiro|quero|gostaria)\b")


# 17/12 (Sousa & Costa 2f4801c8): "posso ir segunda feira no escritório" (o dia no meio) não contava.
_IR_AO_ESCRITORIO = re.compile(
    r"\b(?:ir|passar|comparecer|levar)\s+(?:(?:ate\s+)?(?:ai|la)\b|(?:\w+\s+){0,3}?(?:no|ao|ate o|la no|ai no)\s+"
    r"(?:seu |teu |vosso |de voces |da doutora |do doutor |da senhora |do senhor )?escritorio)")
# Dia ou hora proposto para ir: é visita a marcar, a equipe assume já (17/12, dono).
_DIA_DA_VISITA = re.compile(r"\b(?:segunda|terca|quarta|quinta|sexta|sabado|domingo|amanha|depois de amanha|hoje a tarde|"
                            r"semana que vem|proxima semana|dia \d{1,2}|\d{1,2} ?h(?:oras|rs)?\b|as \d{1,2})")
_INTENCAO_DE_IR = re.compile(r"\b(?:quero|queria|gostaria|prefiro|preferia|tenho que|tenho de|preciso|posso|pode ser|"
                             r"da (?:pra|para)|marcar|agendar|vou|iria|so faco|so assino)\b")
_NAO_QUER_IR = re.compile(r"\bnao (?:preciso|precisa|vou|quero|tenho que|da (?:pra|para)|posso)\b")


def _quer_ir_ao_escritorio(novas: list[str]) -> str | None:
    """Frase em que o lead pede para ir ao escritório ("marcar para ir no seu escritório", "tenho que ir aí") ou None.
    Pergunta de endereço ("onde fica?") e "não preciso ir no escritório" não contam."""
    for frase in re.split(r"[.!?\n]+", normalizar_texto(_do_proprio_lead(novas))):
        if _IR_AO_ESCRITORIO.search(frase) and _INTENCAO_DE_IR.search(frase) and not _NAO_QUER_IR.search(frase):
            return frase.strip()[:200]
    return None


def _presencial_para_dados(novas: list[str]) -> str | None:
    """Frase em que o lead diz que prefere passar o CPF, os documentos ou assinar pessoalmente (ou None)."""
    for frase in re.split(r"[.!?\n]+", normalizar_texto(_do_proprio_lead(novas))):
        if _DADO_DO_CONTRATO.search(frase) and _EM_PESSOA.search(frase) and _ENTREGAR.search(frase):
            return frase.strip()[:200]
    return None


MARCA_PRESENCIAL = "_pediu_presencial"                # já pediu atendimento presencial uma vez (na 2ª, pausa)
MARCA_PEDIU_PESSOA = "_pediu_pessoa"                   # o lead já pediu uma pessoa uma vez (no 2º pedido, pausa)
MARCA_PEDIU_AUDIO = "_pediu_audio"                     # 1º "manda áudio" já foi com o áudio da objeção (no 2º, pausa)
AVISO_AUDIO_DE_NOVO = "Lead pediu áudio pela 2ª vez: a equipe assume (pode ter dificuldade de leitura)"
ORIENTACAO_PRIMEIRO_PEDIDO = ("O lead pediu para falar com uma pessoa. Diga em 1 frase, com simpatia, que você mesma "
                              "consegue ajudar por aqui e responda a dúvida dele (ou pergunte qual é); não prometa "
                              "chamar ninguém e siga a etapa.")
MARCA_SO_TEXTO = "_so_texto"                           # lead com deficiência auditiva: nada de áudio na conversa
# Temporária (BPC Autismo P27 / BPC P24): o lead disse que não pode ouvir agora ("tô no trabalho", "sem fone"); sai
# quando ele diz que pode ouvir. Só a deficiência auditiva (MARCA_SO_TEXTO) corta o áudio de vez.
MARCA_AUDIO_INDISPONIVEL = "_audio_indisponivel"
MARCA_AUDIO_COM_TEXTO = "_audio_com_texto"              # o áudio não abriu ou o lead não entendeu: áudio + texto junto
# "manda mensagem" sozinho ("me manda mensagem amanhã") não é pedido de texto no lugar do áudio (revisão da noite).
_NAO_PODE_OUVIR = re.compile(r"nao (?:consigo|posso) (?:ouvir|escutar)(?: audio)? agora|sem fone|to no trabalho|"
                             r"estou no trabalho|manda (?:por )?escrito|manda por mensagem|escreve (?:pra|para) mim")
# A marca temporária vence sozinha: "tô no trabalho" de hoje não tira os áudios do roteiro pelo resto da conversa
# (sem texto alternativo cadastrado, o áudio saía de vez). Marca antiga, sem a hora, segue valendo até o lead dizer.
MARCA_AUDIO_INDISPONIVEL_EM = "_audio_indisponivel_em"
HORAS_AUDIO_INDISPONIVEL = 12
_PODE_OUVIR = re.compile(r"pode mandar (?:o )?audio|ja posso (?:ouvir|escutar)|agora (?:posso|consigo) (?:ouvir|escutar)")
_AUDIO_NAO_ABRIU = re.compile(
    r"\baudios?\b.{0,30}\b(?:nao (?:abriu|abre|toca|tocou|carrega|foi)|sem som|mudo|nao entendi|nao deu pra (?:ouvir|"
    r"escutar|entender))|\bnao (?:abriu|abre|tocou|toca|consegui (?:ouvir|escutar|abrir)|entendi) (?:o |os |esse |seu |"
    r"teu )?audios?\b|\b(?:veio|chegou|ta|esta) (?:sem som|mudo)\b")
_SO_REACAO_AO_AUDIO = re.compile(r"^(?:nao abriu|nao abre|nao tocou|sem som|nao entendi|nao consegui ouvir)\W*$")
LINHA_AUDIO_INDISPONIVEL = ("(sistema) O lead não pode ouvir áudio agora: não mande áudio. Onde o roteiro mandaria um "
                            "áudio, diga por escrito, em até 2 frases, o que ele explica, e siga a pergunta da etapa.")
LINHA_AUDIO_NAO_ABRIU = ("(sistema) O lead disse que o áudio não abriu, veio sem som ou que não entendeu: não reenvie o "
                         "mesmo áudio; escreva em até 2 frases o que ele explica e refaça a pergunta (grupo familiar: "
                         "\"Conta todo mundo que mora com ele, como pai, mãe e irmãos solteiros\"; honorários por escrito "
                         "só do Closer em diante, pelo card).")


_SURDEZ_DE_OUTRO = re.compile(r"\b(?:filh[oa]|menin[oa]|crianca|bebe|net[oa]|ele|ela|marido|esposa|mae|pai|irma|irmao)\b"
                              r"(?:\s+\w+){0,3}?\s+(?:e\s+|eh\s+|nasceu\s+|ficou\s+)?(?:surd[oa]|sudr[oa]|surd[oa] mud[oa]|"
                              r"nao escuta|nao ouve|usa aparelho|tem deficiencia auditiva)")
_SURDEZ_PROPRIA = re.compile(r"\b(?:sou|eu sou|to|estou|fiquei)\s+(?:surd|sudr)|\beu nao (?:escuto|ouco)\b|"
                             r"\b(?:falo|uso|sei) libras\b|\bnao (?:escuto|ouco) (?:audio|bem)\b|\bminha audicao\b|"
                             r"\btenho (?:deficiencia auditiva|problema de audicao)\b")


def _surdez_de_outra_pessoa(novas: list[str]) -> bool:
    """Quem não ouve é o beneficiário ("meu filho é surdo", "ela não escuta"), não quem escreve."""
    texto = normalizar_texto(" ".join(novas))
    return bool(_SURDEZ_DE_OUTRO.search(texto)) and not _SURDEZ_PROPRIA.search(texto)


def _audio_nao_abriu(entrada: Entrada) -> bool:
    """O lead diz agora que o áudio não abriu, veio sem som ou que não entendeu ("não entendi" logo depois de um áudio)."""
    texto = normalizar_texto(" ".join(entrada.novas))
    if _AUDIO_NAO_ABRIU.search(texto):
        return True
    ultima = next((str(m.get("texto") or "") for m in reversed(entrada.historico) if m.get("autor") == "você"), "")
    return bool(_MIDIA_ENVIADA.search(ultima)) and bool(_SO_REACAO_AO_AUDIO.match(texto))


def _marca_vencida(quando: Any, agora: datetime) -> bool:
    """A marca gravada em `quando` (ISO) passou de HORAS_AUDIO_INDISPONIVEL? Sem data legível: não venceu."""
    try:
        gravada = datetime.fromisoformat(str(quando))
    except (TypeError, ValueError):
        return False
    if gravada.tzinfo is None:
        gravada = gravada.replace(tzinfo=agora.tzinfo)
    return (agora - gravada).total_seconds() > HORAS_AUDIO_INDISPONIVEL * 3600


def _modo_do_audio(entrada: Entrada, saida: Saida) -> str:
    """Grava ou tira MARCA_AUDIO_INDISPONIVEL e MARCA_AUDIO_COM_TEXTO e devolve o modo dos áudios deste turno: "texto"
    (não pode ouvir agora, ou deficiência auditiva), "junto" (o áudio não abriu antes) ou ""."""
    texto = normalizar_texto(" ".join(entrada.novas))
    indisponivel = bool(entrada.fatos.get(MARCA_AUDIO_INDISPONIVEL))
    agora = contexto.agora_em_brasilia(entrada.agora)
    if indisponivel and _marca_vencida(entrada.fatos.get(MARCA_AUDIO_INDISPONIVEL_EM), agora):
        _gravar_controle(saida, MARCA_AUDIO_INDISPONIVEL, False)
        indisponivel = False
    if _PODE_OUVIR.search(texto):
        if indisponivel:
            _gravar_controle(saida, MARCA_AUDIO_INDISPONIVEL, False)
        indisponivel = False
    elif _NAO_PODE_OUVIR.search(texto):
        _gravar_controle(saida, MARCA_AUDIO_INDISPONIVEL_EM, agora.isoformat())
        if not indisponivel:
            _gravar_controle(saida, MARCA_AUDIO_INDISPONIVEL, True)
            saida.eventos.append(_evento("audio_indisponivel", "info", "lead",
                                         "O lead não pode ouvir áudio agora: os áudios do roteiro vão por escrito até ele "
                                         "dizer que pode ouvir."))
        indisponivel = True
    if indisponivel or saida.fatos_depois.get(MARCA_SO_TEXTO):
        return "texto"
    if _audio_nao_abriu(entrada) and not entrada.fatos.get(MARCA_AUDIO_COM_TEXTO):
        _gravar_controle(saida, MARCA_AUDIO_COM_TEXTO, True)
    return "junto" if saida.fatos_depois.get(MARCA_AUDIO_COM_TEXTO) else ""


MARCA_DADOS_CONFIRMADOS = "_dados_confirmados"          # hash dos dados do contrato que o lead confirmou (resumo + "sim")
MARCA_DESQ_ESQUECIDA = "_desqualificacao_esquecida"     # a correção "o lead se desqualificou" já foi mandada uma vez
MARCA_PORTAO = "_portao_barrou"                         # {"destino", "faltam"}: troca segurada no turno anterior (B4)
# Nome curto de cada campo do contrato na linha "DADOS DO CONTRATO QUE FALTAM (sistema)".
ROTULO_DO_CAMPO = {"nome": "nome completo", "cpf": "CPF", "endereco": "rua", "numero": "número", "bairro": "bairro",
                   "cidade": "cidade", "estado": "estado", "cep": "CEP", "email": "e-mail", "estado_civil": "estado civil",
                   "profissao": "profissão", "rg": "RG", "telefone": "telefone", "cpfdomenor": "CPF do(a) menor",
                   "nomecompletomenor": "nome do(a) menor", "nacionalidade": "nacionalidade",
                   "naturalidade": "naturalidade", "filiacao": "filiação",
                   "nacionalidadedomenor": "nacionalidade do(a) menor", "naturalidadedomenor": "naturalidade do(a) menor",
                   "filiacaodomenor": "filiação do(a) menor"}
# O endereço que veio do CEP neste turno é marcado na linha dos dados; o resto do endereço deste turno veio do lead.
CAMPOS_DO_ENDERECO = ("endereco", "bairro", "cidade", "uf")
# As travas de repetição (cpf_ja_conferido, resposta_repetida) pausam o lead quando a IA insiste? Desligado: elas só
# mandam refazer a resposta e registram o evento. Ligar só depois de medir falsos positivos em conversas reais.
PAUSAR_EM_REPETICAO = False


@dataclass
class _Guarda:
    codigo: str
    orientacao: str
    dura: bool = False          # True: se a 2ª tentativa repetir, a resposta não sai e a equipe assume
    marca: str | None = None    # memória para agir uma vez só na conversa


@dataclass
class _Tentativa:
    resposta: dict[str, Any]
    mensagens: list[dict[str, Any]]
    destino: str
    erros: list[str]
    guardas: list[_Guarda]
    contexto: dict[str, Any]
    pela_frase: bool = False        # o destino veio da frase de passagem (transferir_para vazio)


def _regras_do_periodo(entrada: Entrada, produto: Any) -> aa.Regras:
    """Prazos do escritório para a conta do período de graça: config.regras_periodo do agente, ou as da Entrada."""
    proprias = (getattr(produto, "config", {}) or {}).get("regras_periodo")
    if isinstance(proprias, dict):
        try:
            return aa.Regras(**{k: v for k, v in proprias.items() if k in aa.Regras.__dataclass_fields__})
        except TypeError:
            pass
    return entrada.regras


def _so_digitos(valor: Any) -> str:
    return re.sub(r"\D", "", str(valor or ""))


async def _enriquecer(entrada: Entrada, saida: Saida) -> None:
    """Busca de apoio (endereço pelo CEP). Roda quando o CEP é novo neste turno ou ainda não foi buscado: o mesmo CEP não
    encontrado era consultado na rede a cada turno, com a linha "BUSCA DE CEP ... peça ao lead o que faltar" repetida.
    CEP trocado: o endereço que veio do CEP anterior não fica junto do CEP novo (a busca refaz; o que não vier fica vazio)."""
    cep_agora = _so_digitos(saida.fatos_depois.get("cep"))
    cep_antes = _so_digitos(entrada.fatos.get("cep"))
    cep_no_turno = any(f.get("chave") == "cep" for f in saida.fatos_novos)
    consultado = _so_digitos(entrada.fatos.get(MARCA_CEP_CONSULTADO))
    if cep_agora and not cep_no_turno and consultado == cep_agora:
        return                                          # este CEP já foi buscado num turno anterior
    # Só o que a busca do CEP anterior preencheu (e continua com o mesmo valor) é "do CEP": o endereço que o próprio lead
    # digitou fica, mesmo com o CEP corrigido. Lead antigo, sem a marca: nada é apagado (no pior caso o endereço velho
    # aparece na conferência dos dados).
    marca = entrada.fatos.get(MARCA_ENDERECO_DO_CEP)
    do_cep = {k: v for k, v in marca.items() if k in CAMPOS_DO_ENDERECO} if isinstance(marca, dict) else {}
    do_lead = {f.get("chave") for f in saida.fatos_novos if f.get("fonte") != "sistema"}
    herdados: list[str] = []
    if cep_antes and cep_agora and cep_antes != cep_agora:
        herdados = [k for k in CAMPOS_DO_ENDERECO if k not in do_lead and saida.fatos_depois.get(k)
                    and do_cep.get(k) == saida.fatos_depois.get(k)]
    fatos = {k: v for k, v in saida.fatos_depois.items() if k not in herdados}
    trocados: set[str] = set()
    try:
        for fato in await entrada.enriquecer(fatos):
            if str(fato.get("chave", "")).startswith("_busca"):
                saida.contexto["busca_cep"] = fato.get("valor")   # situação da busca: vai para o turno, não vira fato
                continue
            saida.fatos_novos.append(fato)
            saida.fatos_depois[fato["chave"]] = fato["valor"]
            trocados.add(fato["chave"])
    except Exception as erro:                          # ferramenta de apoio nunca derruba o turno
        saida.eventos.append(_evento("ferramenta_falhou", "aviso", "provedor", f"Busca de apoio falhou: {erro}"))
        return
    for chave in herdados:
        if chave not in trocados:                       # do CEP anterior e sem valor do CEP novo: a IA pede de novo
            saida.fatos_novos.append({"chave": chave, "valor": "", "trecho": "(CEP trocado)", "fonte": "sistema"})
            saida.fatos_depois[chave] = ""
    # Marca do endereço que veio do CEP: o que a busca preencheu agora, mais o que já era do CEP e não mudou.
    nova_marca = {k: v for k, v in do_cep.items() if k not in herdados and k not in do_lead and saida.fatos_depois.get(k) == v}
    nova_marca.update({k: saida.fatos_depois[k] for k in trocados if k in CAMPOS_DO_ENDERECO and saida.fatos_depois.get(k)})
    if nova_marca != do_cep and (nova_marca or isinstance(marca, dict)):
        _gravar_controle(saida, MARCA_ENDERECO_DO_CEP, nova_marca)
    busca = saida.contexto.get("busca_cep")
    falhou = isinstance(busca, dict) and bool(busca.get("falhou"))
    # Serviço de CEP fora do ar: não marca como buscado, para o turno seguinte tentar de novo (não é "CEP não encontrado").
    if cep_agora and consultado != cep_agora and not falhou:
        _gravar_controle(saida, MARCA_CEP_CONSULTADO, saida.fatos_depois.get("cep"))


_CEP_NO_TEXTO = re.compile(r"(?<!\d)(\d{2})\.?(\d{3})-?(\d{3})(?!\d)")       # o mesmo formato de ferramentas.cep.achar_cep
# Rótulo de outro dado antes do número ("meu rg é 12345678", "data de nascimento 15031980"): não é o CEP.
_ROTULO_DE_OUTRO_DADO = re.compile(r"\b(?:rg|identidade|cpf|nis|pis|cnh|nasc\w*|data|telefone|tel|celular|cel|whats\w*|zap|"
                                   r"numero|n|casa|apto|apartamento)\b")


def _cep_que_e_cpf(entrada: Entrada, saida: Saida) -> None:
    """Conversa real (08/12): à pergunta do CPF o lead mandou "067" e "123.456 78" (o CPF em duas partes); o extrator
    gravou o CPF e também um CEP com parte dos mesmos dígitos, a busca falhou e a IA respondeu "O CEP que você passou
    não foi encontrado" sem nunca ter pedido o CEP. CEP cujos dígitos estão dentro do CPF, sem a IA ter pedido o CEP
    nem o lead ter escrito "cep", sai."""
    from app.cerebro.extrator import normalizar

    novos = [f for f in saida.fatos_novos if f.get("chave") == "cep" and f.get("fonte") != "sistema"]
    if not novos:
        return
    # Baixinho (12/12): pedido o CEP, o lead mandou "02901320023" (o CPF da esposa) e o extrator gravou o CEP 02901-320;
    # a IA disse "Achei o CEP 02901-320". Um CPF válido de 11 dígitos na fala nunca vira CEP, mesmo com o CEP pedido.
    from app.contrato.dados import cpf_valido

    cep_novo = _so_digitos(novos[-1].get("valor"))
    cpf_na_fala = [d for t in entrada.novas for d in re.findall(r"(?<!\d)\d{11}(?!\d)", re.sub(r"[.\-\s]", "", str(t or "")))
                   if cpf_valido(d)]
    if cep_novo and any(cep_novo in d for d in cpf_na_fala):
        saida.fatos_novos[:] = [f for f in saida.fatos_novos if f not in novos]
        if entrada.fatos.get("cep") not in (None, ""):
            saida.fatos_depois["cep"] = entrada.fatos["cep"]
        else:
            saida.fatos_depois.pop("cep", None)
        saida.eventos.append(_evento("cep_que_era_cpf", "info", "lawchat",
                                     "O número que o lead mandou é um CPF (11 dígitos), não o CEP."))
        return
    if re.search(r"\bcep\b", normalizar(" ".join(_ultima_resposta_da_ia(entrada.historico)) + " " +
                                       " ".join(str(t or "") for t in entrada.novas))):
        return
    cpfs = [_so_digitos(saida.fatos_depois.get(k)) for k in ("cpf", "cpf_menor")]
    cpfs += [re.sub(r"\D", "", " ".join(str(t or "") for t in entrada.novas))]
    cep = _so_digitos(novos[-1].get("valor"))
    if not cep or not any(c and len(c) >= 11 and cep in c for c in cpfs):
        return
    saida.fatos_novos[:] = [f for f in saida.fatos_novos if f not in novos]
    if entrada.fatos.get("cep") not in (None, ""):
        saida.fatos_depois["cep"] = entrada.fatos["cep"]
    else:
        saida.fatos_depois.pop("cep", None)
    saida.eventos.append(_evento("cep_que_era_cpf", "info", "lawchat",
                                 "Os dígitos do CPF não viraram CEP (a IA não tinha pedido o CEP)."))


def _cep_pelo_texto(entrada: Entrada, saida: Saida) -> None:
    """CEP sem rótulo que o extrator não gravou ("39999-412" respondendo ao pedido do CEP): o código acha e grava.
    Sem o fato cep a busca do endereço nunca rodava (o campo "ferramenta: buscar_cep" da IA não faz nada sozinho).
    Não pega o número de outro dado (RG, data de nascimento: rótulo antes do número, letra colada, os mesmos dígitos em
    outro fato). Com um CEP já gravado, só troca quando a IA pediu o CEP e o número é outro."""
    from app.cerebro.extrator import normalizar

    ultima_da_ia = " ".join(_ultima_resposta_da_ia(entrada.historico))
    pediu = bool(re.search(r"\bcep\b", normalizar(ultima_da_ia)))
    # Varredura 12/12 (Paloma, cd177789): "errei" + o CEP certo, e o contrato ficou com o CEP errado (a troca só
    # valia quando a IA tinha pedido o CEP). O lead corrigindo vale como pedido.
    pediu = pediu or bool(re.search(r"\b(?:errei|errado|errada|corrig\w*|na verdade|o certo e|digitei errado)\b",
                                    normalizar(" ".join(str(t or "") for t in entrada.novas))))
    ja_tem = _so_digitos(saida.fatos_depois.get("cep"))
    if ja_tem and not pediu:
        return
    outros = [_so_digitos(v) for k, v in saida.fatos_depois.items()
              if k not in ("cep", "telefone_contrato", "numero_casa") and not str(k).startswith("_") and isinstance(v, (str, int))]
    for texto in entrada.novas:
        if not (pediu or re.search(r"\bcep\b", normalizar(texto))):
            continue
        for achado in _CEP_NO_TEXTO.finditer(texto):
            cep = "".join(achado.groups())
            antes = texto[:achado.start()]
            if antes[-1:].isalpha():
                continue                                # "MG12345678": parte de um documento
            prefixo = normalizar(antes)
            rotulo = max((m.end() for m in _ROTULO_DE_OUTRO_DADO.finditer(prefixo)), default=-1)
            if rotulo > max((m.end() for m in re.finditer(r"\bcep\b", prefixo)), default=-1):
                continue                                # o número é de outro dado rotulado ("meu rg é ...")
            if any(d and cep in d for d in outros):
                continue                                # os mesmos dígitos já são outro fato (RG, data de nascimento)
            if cep == ja_tem:
                return                                  # o mesmo CEP: não é dado novo
            break
        else:
            continue
        if cep:
            valor = f"{cep[:5]}-{cep[5:]}"
            # O mesmo número gravado como telefone ou número da casa era o CEP: sai de lá.
            for fato in [f for f in saida.fatos_novos if f.get("chave") in ("telefone_contrato", "numero_casa")
                         and re.sub(r"\D", "", str(f.get("valor"))) == cep]:
                saida.fatos_novos.remove(fato)
                saida.fatos_depois.pop(fato["chave"], None)
                if fato["chave"] in entrada.fatos:
                    saida.fatos_depois[fato["chave"]] = entrada.fatos[fato["chave"]]
            saida.fatos_novos.append({"chave": "cep", "valor": valor, "trecho": texto, "fonte": "sistema"})
            saida.fatos_depois["cep"] = valor
            return


# Teste do dono (07/12): "Qual o número da casa?" + "12", duas vezes, e o extrator não gravou nada; a IA perguntou de
# novo e depois pediu para confirmar. Resposta que é só o número (com letra ou "s/n") à pergunta do número vira o fato.
_PEDE_NUMERO_DA_CASA = re.compile(r"\bnumero (?:da|de) (?:sua )?(?:casa|residencia|endereco)\b|\bqual (?:e )?o numero\b")
_SO_NUMERO_DA_CASA = re.compile(r"^\s*(?:n[º°o.]?\s*)?(\d{1,5}\s?[a-zA-Z]?|s\s*/?\s*n|sem numero)\s*[.!]?\s*$", re.I)
# 09/12 (lead real): o lead colou o texto da IA com o número no meio ("Rua D, n° 41B, no bairro...") e a IA pediu de novo.
_NUMERO_COM_ROTULO = re.compile(r"\bn[uú]mero(?: da casa| da resid[eê]ncia)?\s*(?:[:é=-]|[eé] o)?\s*(\d{1,5}[a-zA-Z]?)(?!\d)"
                                r"|\bn\s*[º°]\s*(\d{1,5}[a-zA-Z]?)(?!\d)", re.I)


_QUADRA_LOTE = re.compile(r"\b(?:quadra|qd|q)\s*\.?\s*(\d{1,4}[a-z]?)\s*,?\s*(?:e\s*)?(?:lote|lt|l)\s*\.?\s*(\d{1,4}[a-z]?)\b")
_CASA_SEM_NUMERO = re.compile(r"^(?:e |eh |a casa e |minha casa e |e uma |uma )?(?:chacara|sitio|fazenda|roca)\b|\bsem numero\b|"
                              r"\bnao tem numero\b|\bs\s*/\s*n\b")


_PEDE_DADO_DO_CONTRATO = re.compile(
    r"\b(?:informe|informar|passa|passar|manda|mandar|envie|enviar|me fala|me diga|preciso d[oa]s?|qual (?:e )?(?:o |a )?"
    r"(?:seu|sua))\b.{0,40}?\b(?:nome completo|cpf|rg|cep|estado civil|e ?mail|endereco|profissao)\b")
_PEDE_NATURALIDADE = re.compile(r"\bnaturalidade\b|\bonde (?:voce |ele |ela )?nasceu\b|\bnasceu (?:em|onde)\b|"
                                r"\bcidade (?:onde|em que) (?:\w+ )?nasceu\b|"
                                # 20/12 (5e0389be, 02a480b3): "sua nacionalidade e em que cidade/UF você nasceu?" não era
                                # lida como naturalidade, e a cidade natal ficava no endereço por cima da do CEP.
                                r"\b(?:cidade|estado|uf|lugar) (?:\w+ ){0,3}nasceu\b|\bnacionalidade\b")
_PEDE_ENDERECO = re.compile(r"\b(?:mora|moram|reside|endereco|rua|cep|bairro)\b")


def _do_lead(saida: Saida, chave: str) -> list[dict[str, Any]]:
    return [f for f in saida.fatos_novos if f.get("chave") == chave and f.get("fonte") != "sistema"]


def _desfaz_do_lead(entrada: Entrada, saida: Saida, chave: str) -> None:
    """Tira o fato deste turno e volta ao valor de antes."""
    saida.fatos_novos[:] = [f for f in saida.fatos_novos if not (f.get("chave") == chave and f.get("fonte") != "sistema")]
    if entrada.fatos.get(chave) not in (None, ""):
        saida.fatos_depois[chave] = entrada.fatos[chave]
    else:
        saida.fatos_depois.pop(chave, None)


def _pedido_da_ia(entrada: Entrada) -> str:
    from app.cerebro.extrator import normalizar

    return normalizar(_trecho_do_pedido(_ultima_pergunta_da_ia(entrada)))


def _naturalidade_nao_e_endereco(entrada: Entrada, saida: Saida) -> None:
    """14/12 (Elson b365da17): à pergunta "nacionalidade e naturalidade (cidade e estado onde você nasceu)?" o lead
    respondeu "São Paulo. Capital" e o extrator gravou cidade = São Paulo por cima de Sorocaba (onde ele mora, o CEP é
    de Sorocaba); o contrato saiu com o endereço em São Paulo/SP. Resposta ao pedido da naturalidade não muda a cidade
    nem a UF do endereço: vira a naturalidade, se ela não veio."""
    pedido = _pedido_da_ia(entrada)
    if not _PEDE_NATURALIDADE.search(pedido) or _PEDE_ENDERECO.search(pedido):
        return
    cidade = [str(f.get("valor") or "") for f in _do_lead(saida, "cidade")]
    uf = [str(f.get("valor") or "") for f in _do_lead(saida, "uf")]
    if not cidade and not uf:
        return
    for chave in ("cidade", "uf"):
        _desfaz_do_lead(entrada, saida, chave)
    natural = "naturalidade_menor" if _SOBRE_A_CRIANCA.search(pedido) else "naturalidade"
    if cidade and cidade[-1] and not _do_lead(saida, natural) and not saida.fatos_depois.get(natural):
        valor = f"{cidade[-1]}/{uf[-1]}" if uf and uf[-1] else cidade[-1]
        saida.fatos_novos.append({"chave": natural, "valor": valor, "trecho": " ".join(entrada.novas)[:200],
                                  "fonte": "extrator"})
        saida.fatos_depois[natural] = valor
    saida.eventos.append(_evento("naturalidade_nao_e_endereco", "info", "lawchat",
                                 "A resposta à naturalidade não mudou a cidade do endereço.",
                                 cidade=cidade[-1] if cidade else "", uf=uf[-1] if uf else ""))


_LUGAR_DO_BRASIL = re.compile(
    r"\b(?:acre|alagoas|amapa|amazonas|bahia|ceara|distrito federal|espirito santo|goias|maranhao|mato grosso|minas gerais|"
    r"minas|paraiba|parana|pernambuco|piaui|rio de janeiro|rio grande do (?:norte|sul)|rondonia|roraima|santa catarina|"
    r"sao paulo|sergipe|tocantins)\b")


_DE_OUTRO_PAIS = re.compile(
    r"\bnao (?:sou|e) brasileir|\bestrangeir|\bnaturalizad|\b(?:venezuel|bolivi|paragua|argentin|urugua|colombi|peru|haiti|"
    r"portugu|portugal|chile|cuban|cuba\b|angol|equator|senegal|itali|espanh|japo|japao|chines|china\b|liban|siri[oa]\b)")


def _nacionalidade_pelo_lugar(entrada: Entrada, saida: Saida) -> None:
    """20/12 (Elson 02a480b3, 1ab12e81, 64343fd6): "qual é a sua nacionalidade e em que cidade você nasceu?" / "Brumado,
    Bahia" e a IA perguntou a nacionalidade de novo (5 vezes num dos leads). Nasceu no Brasil é brasileiro; o lead ainda
    confere no resumo."""
    from app.contrato.dados import normalizar_uf

    pedido = _pedido_da_ia(entrada)
    if not re.search(r"\bnacionalidade\b", pedido):
        return
    chave = "nacionalidade_menor" if _SOBRE_A_CRIANCA.search(pedido) else "nacionalidade"
    if saida.fatos_depois.get(chave) not in (None, ""):
        return
    for texto in entrada.novas:
        fala = normalizar_texto(str(texto or ""))
        uf = re.search(r"[/,.\s-]\s*([A-Za-z]{2})\s*\.?\s*$", str(texto or ""))
        if len(fala) > 80 or _DE_OUTRO_PAIS.search(fala) or not (re.search(r"\bbrasileir[oa]?\b", fala) or _LUGAR_DO_BRASIL.search(fala) or (
                uf and uf.group(1).isupper() and normalizar_uf(uf.group(1)))):
            continue
        saida.fatos_novos.append({"chave": chave, "valor": "brasileira", "trecho": str(texto).strip()[:200],
                                  "fonte": "extrator"})
        saida.fatos_depois[chave] = "brasileira"
        return


_CIDADE_E_UF = re.compile(r"^\s*([A-Za-zÀ-ÿ' ]{3,40}?)\s*[.,/\-]\s*([A-Za-z]{2})\s*\.?\s*$")


_NAO_E_BAIRRO = re.compile(r"^(?:sim|nao|ok|certo|isso|oi|ola|ja|bom dia|boa tarde|boa noite|pera\w*|um momento|obrigad\w*|eu|"
                           r"rua|avenida|av|travessa|cep|cpf|rg)\b|\b(?:sei|falei|mandei|passei|disse|informei|esta ai|ta ai|"
                           r"lembro|depois|contrato|moro|mora)\b|"
                           # Revisão 20/12: "Só um minuto", "Vou ver", "Tá bom" e "Solteiro" viravam o bairro do contrato.
                           r"^(?:so|um|uma|espera|aguard\w*|calma|vou|blz|beleza|ta|tudo|deixa|to|tou|estou|que|qual|quero|"
                           r"pode|amanha|agora|hoje|ainda|pronto|mando|te|me|acho|tenho|entendi|por que|porque|pra|para|"
                           r"solteir[oa]|casad[oa]|divorciad[oa]|viuv[oa]|desisto|nenhum)\b|"
                           r"^(?:boa|certinho|isso|interior|casa(?: \d+)?)$|\b(?:eu|voces?|vcs?|estou|minuto|momento)\b")
_E_VIA = re.compile(r"(?i)^(?:rua|r\.|av\.?|avenida|travessa|tv\.?|alameda|estrada|rodovia|pra[çc]a|beco|largo|servid[ãa]o|"
                    r"quadra|viela|caminho|linha|s[íi]tio|ch[áa]cara|fazenda|passagem|via)(?!\w)")
_COMECO_DE_BAIRRO = frozenset("vila vl jardim jd parque pq residencial conjunto cj setor cdhu nucleo loteamento cohab".split())
# O número que é parte do endereço ("Quadra 10 conjunto 5", "Rodovia BR 101", "Rua Projetada 3") não é o da casa.
_NUMERO_E_DA_RUA = re.compile(r"\b(?:quadra|qd|conjunto|cj|lote|lt|bloco|bl|br|km|rua|avenida|travessa|projetada|linha|"
                              r"setor|etapa|[a-z]{2} \d{3})$")
_PREPOSICAO_DE_RUA = frozenset("de da do das dos e".split())


def _rua_limpa(rua: str, bairro: str, numero: str) -> str:
    """A rua sem o bairro nem o número da casa no fim. Só corta o bairro depois de uma separação ("bairro", vírgula,
    número) ou quando ele começa com "Vila", "Jardim"...; "Rua Vila Nova" no bairro Vila Nova fica."""
    palavras = rua.split()
    normais = [normalizar_texto(p) for p in palavras]
    do_bairro = normalizar_texto(bairro).split()
    corte = len(palavras)
    if "bairro" in normais[2:] and normais[normais.index("bairro", 2) - 1] not in _PREPOSICAO_DE_RUA:
        corte = normais.index("bairro", 2)
    else:
        for k in range(len(do_bairro)):
            fim = do_bairro[k:]
            inicio = len(normais) - len(fim)
            if (inicio >= 2 and normais[inicio:] == fim and normais[inicio - 1] not in _PREPOSICAO_DE_RUA
                    and (fim[0] in _COMECO_DE_BAIRRO or (k == 0 and (palavras[inicio - 1].endswith((",", "-"))
                                                                     or normais[inicio - 1].isdigit())))):
                corte = inicio
                break
    ficam = " ".join(palavras[:corte]).rstrip(" ,-")
    com_numero = re.match(r"(?i)^(.*\S)\s*,?\s+(?:n[º°o.]*\s*|n[úu]mero\s+)?(\d+\w?)$", ficam)
    if com_numero and com_numero.group(2).lower() == numero.lower().replace(" ", "") \
            and not _NUMERO_E_DA_RUA.search(normalizar_texto(com_numero.group(1))):
        sem_numero = re.sub(r"(?i)[\s,]+(?:n[º°o.]*|n[úu]mero)$", "", com_numero.group(1)).rstrip(" ,")
        ficam = sem_numero if len(sem_numero.split()) >= 2 else ficam
    return ficam if len(ficam.split()) >= 2 else rua


def _dados_do_contrato_no_lugar(entrada: Entrada, saida: Saida) -> None:
    """20/12: dado que o extrator pôs no campo errado ou deixou de gravar na coleta do contrato.
    - a resposta ao estado civil ("Caçador", do áudio) não é a cidade (a3538cb3);
    - "Qual é o bairro?" + "Residencial Fernando Costa" é o bairro (c49c07c0);
    - o bairro e o número da casa repetidos no fim da rua saem dela (abc99b6a, a0db253d);
    - "amaciada"/"amigada" é união estável (3221e2ad); "não consigo trabalhar" é desempregado (8b3b1eae)."""
    from app.contrato.dados import normalizar_estado_civil

    if entrada.etapa != "contratos":
        return
    fatos, ultima = saida.fatos_depois, normalizar_texto(_ultima_pergunta_da_ia(entrada))
    pedido = ultima if ultima.startswith("para finalizar seu contrato") else _pedido_da_ia(entrada)

    def grava(chave: str, valor: str, trecho: str) -> None:
        saida.fatos_novos[:] = [f for f in saida.fatos_novos if f.get("chave") != chave]
        saida.fatos_novos.append({"chave": chave, "valor": valor, "trecho": trecho[:200], "fonte": "extrator"})
        fatos[chave] = valor

    falas = " ".join(str(t or "") for t in entrada.novas)
    if re.search(r"\b(?:estado civil|profissao)\b", pedido) and not _PEDE_ENDERECO.search(pedido) \
            and _do_lead(saida, "cidade") and len(falas.split()) <= 3:
        _desfaz_do_lead(entrada, saida, "cidade")
    if re.search(r"\bbairro\b", pedido) and not fatos.get("bairro") \
            and not re.search(r"\b(?:rua|cep|cidade|numero|complemento|endereco)\b", pedido):
        for texto in (linha.strip() for t in entrada.novas for linha in str(t or "").split("\n")):
            normal = normalizar_texto(texto)
            if re.search(r"\bnao (?:tem|existe|tenho) bairro\b|\bbairro nao existe\b|^(?:e )?(?:na )?zona rural$", normal):
                grava("bairro", "Zona rural", texto)
                break
            valor = re.sub(r"(?i)^(?:(?:o |[ée] |meu |no )*bairro\s*(?:[ée]\s|:)?\s*|[ée] |no |na )", "", texto).strip(" .,")
            normal = normalizar_texto(valor)
            if not normal or re.search(r"[?@\[]", texto) or len(normal.split()) > 6 or re.search(r"\d{4}", normal) \
                    or _NAO_E_BAIRRO.search(normal):
                continue
            grava("bairro", valor, texto)
            break
    rua = str(fatos.get("endereco") or "").strip()
    do_cep = entrada.fatos.get(MARCA_ENDERECO_DO_CEP)
    if rua and not (isinstance(do_cep, dict) and do_cep.get("endereco") == rua):
        nova = _rua_limpa(rua, str(fatos.get("bairro") or ""), str(fatos.get("numero_casa") or ""))
        if nova != rua:
            grava("endereco", nova, rua)
    if re.match(r"^(?:ama[cs]+i?ad|amigad|ajuntad)[oa]\b", normalizar_texto(str(fatos.get("estado_civil") or ""))):
        grava("estado_civil", normalizar_estado_civil("uniao estavel"), str(fatos.get("estado_civil")))
    if _do_lead(saida, "profissao") and re.match(
            r"^(?:eu )?(?:hoje )?nao (?:consigo|posso|estou|to|tou|esta) (?:\w+ )?trabalh\w*$",
            normalizar_texto(str(fatos.get("profissao") or ""))):
        grava("profissao", "Desempregado", str(fatos.get("profissao")))


def _cidade_corrigida_pelo_lead(entrada: Entrada, saida: Saida) -> None:
    """14/12 (Elson b365da17): depois do resumo com "São Paulo/SP", o lead mandou só "Sorocaba.sp" (e o endereço com
    "Sorocaba.sp" no fim); o extrator não gravou nada e o resumo saiu igual. Na coleta do contrato, a mensagem que é só
    "Cidade.UF" (ou Cidade/UF, Cidade - UF) com outra cidade é a correção da cidade do endereço."""
    from app.cerebro.extrator import normalizar
    from app.contrato.dados import normalizar_uf

    if entrada.etapa != "contratos" or _do_lead(saida, "cidade"):
        return
    if _PEDE_NATURALIDADE.search(_pedido_da_ia(entrada)):
        return
    for texto in entrada.novas:
        if texto in (entrada.novas_de_audio or []):
            continue
        achado = _CIDADE_E_UF.match(str(texto or ""))
        uf = normalizar_uf(achado.group(2)) if achado else None
        if not achado or not uf:
            continue
        cidade = re.sub(r"\s+", " ", achado.group(1)).strip()
        if normalizar(cidade) == normalizar(str(saida.fatos_depois.get("cidade") or "")):
            continue
        for chave, valor in (("cidade", cidade), ("uf", uf)):
            saida.fatos_novos.append({"chave": chave, "valor": valor, "trecho": str(texto).strip(), "fonte": "extrator"})
            saida.fatos_depois[chave] = valor
        saida.eventos.append(_evento("cidade_corrigida_pelo_lead", "info", "lawchat",
                                     f"O lead escreveu a cidade do endereço ({cidade}/{uf}); a cidade foi corrigida."))
        return


_SO_NOME = re.compile(r"^[A-Za-zÀ-ÿ'´ ]+$")


def _nome_reescrito_pelo_lead(entrada: Entrada, saida: Saida) -> None:
    """14/12 (Fernando 264f78ca): o nome veio da leitura da certidão ("José Luciano de Souza") e a mãe escreveu duas vezes
    "Josué Luciano de Souza"; o extrator não trocou e o contrato saiu com "José". Uma linha só com o nome, escrita pelo
    lead (não do áudio), igual ao nome gravado menos UMA palavra parecida (grafia: José/Josué, Ualisom/Ualison), vale
    como o nome certo."""
    for chave in ("nome_completo", "nome_menor"):
        salvo = normalizar_texto(str(saida.fatos_depois.get(chave) or "")).split()
        if len(salvo) < 3 or _do_lead(saida, chave):
            continue
        for texto in entrada.novas:
            if texto in (entrada.novas_de_audio or []):
                continue
            for linha in str(texto or "").splitlines():
                linha = re.sub(r"\s+", " ", linha).strip().strip(".")
                palavras = normalizar_texto(linha).split()
                if not _SO_NOME.match(linha) or len(palavras) != len(salvo):
                    continue
                diferentes = [(a, b) for a, b in zip(palavras, salvo) if a != b]
                if len(diferentes) != 1:
                    continue
                novo, velho = diferentes[0]
                if min(len(novo), len(velho)) < 3 or difflib.SequenceMatcher(None, novo, velho).ratio() < 0.75:
                    continue
                antes = saida.fatos_depois.get(chave)
                saida.fatos_novos.append({"chave": chave, "valor": linha, "trecho": linha, "fonte": "extrator"})
                saida.fatos_depois[chave] = linha
                saida.eventos.append(_evento("nome_reescrito_pelo_lead", "info", "lawchat",
                                             f"{chave}: {antes} → {linha} (o lead escreveu o nome assim)."))
                return


def _cpf_valido_mantido(entrada: Entrada, saida: Saida) -> None:
    """14/12 (Paloma ce8324f9): pedido o RG, o lead mandou "010.491.494-0" e o extrator gravou também como CPF, por cima
    do CPF válido; o resumo saiu com "CPF: não informado". Número que não é CPF válido não apaga um CPF válido."""
    from app.contrato.dados import cpf_valido

    for chave in ("cpf", "cpf_menor"):
        novos = _do_lead(saida, chave)
        if not novos or not cpf_valido(entrada.fatos.get(chave)) or cpf_valido(novos[-1].get("valor")):
            continue
        _desfaz_do_lead(entrada, saida, chave)
        saida.eventos.append(_evento("cpf_valido_mantido", "info", "lawchat",
                                     f"{chave}: o número novo não é um CPF válido; ficou o CPF já conferido.",
                                     valor=str(novos[-1].get("valor"))[:40]))


_ESTADO_CIVIL_PALAVRA = re.compile(r"^(?:solteir|casad|divorciad|separad|viuv)")


def _estado_civil_do_papel(entrada: Entrada, saida: Saida) -> None:
    """14/12 (Paloma ee938637): "No papel sou viúvo mas sou casado há 6 anos" virou "casado" (e depois o texto inteiro).
    No contrato vale o estado civil do documento: o que vem logo depois de "no papel" (sem "não" antes)."""
    from app.contrato.dados import normalizar_estado_civil

    texto = normalizar_texto(" ".join(str(t or "") for t in entrada.novas))
    if "no papel" not in texto:
        return
    palavras = texto.split("no papel", 1)[1].split()[:6]
    achado = next((p for k, p in enumerate(palavras) if _ESTADO_CIVIL_PALAVRA.match(p)
                   and "nao" not in palavras[max(0, k - 2):k]), None)
    if not achado:
        return
    valor = normalizar_estado_civil(achado)
    if normalizar_estado_civil(saida.fatos_depois.get("estado_civil")) == valor:
        return
    saida.fatos_novos[:] = [f for f in saida.fatos_novos if f.get("chave") != "estado_civil"]
    saida.fatos_novos.append({"chave": "estado_civil", "valor": valor, "trecho": " ".join(entrada.novas)[:200],
                              "fonte": "extrator"})
    saida.fatos_depois["estado_civil"] = valor
    saida.eventos.append(_evento("estado_civil_do_papel", "info", "lawchat",
                                 f"Estado civil do documento (\"no papel\"): {valor}."))


_ANUNCIA_O_LINK_DE_AVALIACAO = re.compile(r"\blink (?:para|pra|de|da) (?:a )?avaliac")
_CONVITE_DE_AVALIACAO = re.compile(r"\blink (?:para|pra|de|da) (?:a )?avaliac|\bavaliar com (?:\w+ )?estrelas|"
                                   r"\bdeixar uma avaliacao\b|\bsua opiniao sobre a qualidade\b")
TEXTO_AGRADECE_A_NOTA = "Agradeço muito a sua avaliação! 😊"


def _convite_de_avaliacao_com_link(saida: Saida, mensagens: list[dict[str, Any]], config: dict[str, Any],
                                   desqualificado: bool) -> list[dict[str, Any]]:
    """20/12 (9070021c, 44ab8a3c, 9dd74c77, b67a3dd8, ac7715db): "Segue o link para avaliação⬇️" e nada depois. O link não
    está cadastrado, ou o pipeline o tira de quem foi desqualificado (_guardar_link_de_avaliacao). Sem link para mandar,
    o convite não sai."""
    from app.cerebro import catalogo

    textos = [str(m.get("texto") or "") for m in mensagens if m.get("tipo") == "texto"]
    if not any(_ANUNCIA_O_LINK_DE_AVALIACAO.search(normalizar_texto(t)) for t in textos):
        return mensagens
    link = str(catalogo.valores_das_variaveis(None, None, None, config).get("LINK AVALIACAO GOOGLE") or "").strip()
    bloqueado = desqualificado and len(link) >= 8 and not config.get("avaliacao_google_ao_desqualificado")
    if any(not (bloqueado and url.rstrip("/.") == link.rstrip("/")) for t in textos for url in re.findall(r"https?://\S+", t)):
        return mensagens
    ficam = [m for m in _sem_frases(mensagens, lambda f: bool(_CONVITE_DE_AVALIACAO.search(normalizar_texto(f))))
             if m.get("tipo") != "texto" or normalizar_texto(str(m.get("texto") or ""))]
    saida.eventos.append(_evento("convite_de_avaliacao_sem_link", "info", "cadastro",
                                 "O roteiro anuncia o link de avaliação do Google e não há link para mandar: o convite saiu."))
    if any(m.get("tipo") == "texto" and not re.match(r"https?://", str(m.get("texto") or "")) for m in ficam):
        return ficam
    return formatador.formatar([{"tipo": "texto", "texto": TEXTO_AGRADECE_A_NOTA}]) + ficam


def _email_como_o_lead_escreveu(saida: Saida, mensagens: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """14/12 (Paloma ce8324f9): o e-mail gravado era "elias...@gmail.com" e a IA escreveu "Elias...@gmail.com" no resumo
    três vezes, mesmo com o lead reclamando. O e-mail sai nas respostas exatamente como está gravado."""
    email = str(saida.fatos_depois.get("email") or "").strip()
    if "@" not in email:
        return mensagens
    padrao = re.compile(re.escape(email), re.I)
    saida_msgs = []
    for m in mensagens:
        texto = m.get("texto")
        if m.get("tipo") == "texto" and isinstance(texto, str) and padrao.search(texto):
            m = {**m, "texto": padrao.sub(lambda _: email, texto)}
        saida_msgs.append(m)
    return saida_msgs


# Recusa de passar dados pelo chat: "só pessoalmente", "meu CPF só informo pessoalment", "não passo meus dados".
_SO_PESSOALMENTE = re.compile(r"\b(?:so|somente|apenas)\b(?:\W+\w+){0,5}?\W+(?:pessoal?ment\w*|presencial\w*)")
_DADOS_PESSOALMENTE = re.compile(r"\b(?:dados|cpf|rg|documentos?)\b(?:\W+\w+){0,4}?\W+(?:pessoal?ment\w*|presencial\w*)")
_NAO_PASSA_DADOS = re.compile(r"\bnao\b(?:\W+\w+){0,2}?\W+(?:passo|passar|informo|informar|dou|dar|mando|mandar|envio|"
                              r"enviar|forneco|fornecer)\b(?:\W+\w+){0,2}?\W+(?:dados|cpf|rg|documentos?)\b")
MARCA_DADOS_SO_PESSOALMENTE = "_dados_so_pessoalmente"
MARCA_RECUSOU_DADOS = "_recusou_dados_pelo_chat"       # 1ª recusa sem "pessoalmente": a IA tratou como objeção
_FALA_DE_DADOS = re.compile(r"\b(?:dados|coleta|cpf|rg|documentos?|contrato|formaliz\w*)\b")


# 19/12 (Sousa & Costa 5ec321cc): "eu não vou te dar meus dados" e, na mesma resposta que explicava a segurança, a IA
# pediu o CPF e o motor pôs "Agora me passa seu nome completo, por favor?". Na 1ª recusa a IA só tira a dúvida.
LINHA_RECUSOU_DADOS = (
    "(sistema) O lead acabou de dizer que não vai passar os dados. Responda só ao receio dele (o que o roteiro manda para "
    "essa objeção). NÃO peça nenhum dado nesta resposta (nome, CPF, RG, CEP, e-mail...). Termine perguntando o que "
    "deixaria ele mais seguro para seguir.")
PERGUNTA_DO_RECEIO = "O que deixaria você mais tranquilo para seguir?"
_PEDE_DADO = re.compile(r"\b(?:nome completo|cpf|rg|identidade|cep|endereco|e ?mail|estado civil|documentos?|data de nascimento|"
                        r"seus dados|(?:seu|teu) nome)\b")
_VERBO_DE_PEDIDO = re.compile(r"\b(?:me (?:passa|passe|manda|mande|informa|informe|diz|diga|envia|envie|confirma|confirme)|"
                              r"preciso d[eo]|pode (?:me )?(?:passar|informar|mandar|enviar))\b")


def _pede_dado(frase: str) -> bool:
    normal = normalizar_texto(frase)
    return bool(_PEDE_DADO.search(normal)) and ("?" in frase or bool(_VERBO_DE_PEDIDO.search(normal)))


def _sem_frases(mensagens: list[dict[str, Any]], tirar: Any) -> list[dict[str, Any]]:
    """As mensagens sem as frases em que tirar(frase) é verdadeiro; balão que ficou vazio sai, mídia fica."""
    saida_msgs = []
    for m in mensagens:
        if m.get("tipo") != "texto":
            saida_msgs.append(m)
            continue
        texto = str(m.get("texto") or "")
        if any(tirar(f) for f in _FRASE.findall(texto)):
            texto = "\n".join(" ".join(f.strip() for f in _FRASE.findall(linha) if f.strip() and not tirar(f))
                              for linha in texto.split("\n")).strip()
        if texto:
            saida_msgs.append({**m, "texto": texto})
    return saida_msgs


def _sem_as_perguntas(mensagens: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ficam = _sem_frases(mensagens, lambda f: "?" in f)
    return ficam if any(m.get("tipo") == "texto" for m in ficam) else []


def _sem_pedir_dados(entrada: Entrada, saida: Saida, mensagens: list[dict[str, Any]], etapa: str) -> list[dict[str, Any]]:
    ficam = _sem_frases(mensagens, _pede_dado)
    if ficam != mensagens:
        saida.eventos.append(_evento("pedido_de_dado_depois_da_recusa", "info", "lawchat",
                                     "O lead disse que não passa os dados e a IA ia pedir um dado na mesma resposta; o "
                                     "pedido não foi enviado.", etapa=etapa))
    if not any("?" in str(m.get("texto") or "") for m in ficam if m.get("tipo") == "texto"):
        ficam = ficam + [{"tipo": "texto", "texto": PERGUNTA_DO_RECEIO}]
    return ficam


def _recusa_dados_pelo_chat(entrada: Entrada, saida: Saida) -> Saida | None:
    """14/12 (Coelho f0fd0dd9, pedido do dono): ao "Podemos iniciar a coleta dos seus dados?" o lead respondeu "Não só
    pessoalment" e a IA pediu o nome; depois "Meu CPF só informo pessoalment", "Não só passo meus dados pessoalment" e a
    IA insistiu no CPF 4 vezes e ainda pediu o estado civil. No Closer e na coleta do contrato, o lead que recusa passar
    os dados pelo chat (ou só passa pessoalmente): a IA para a coleta, acolhe em 1 frase sem prometer visita e a equipe
    assume (aviso de análise humana), uma vez."""
    if entrada.etapa not in ("closer", "contratos") or entrada.fatos.get(MARCA_DADOS_SO_PESSOALMENTE):
        return None
    texto = normalizar_texto(" ".join(str(t or "") for t in entrada.novas))
    pessoalmente = bool(_SO_PESSOALMENTE.search(texto) or _DADOS_PESSOALMENTE.search(texto))
    if not pessoalmente and not _NAO_PASSA_DADOS.search(texto):
        return None
    if not pessoalmente and not entrada.fatos.get(MARCA_RECUSOU_DADOS):
        # "Não vou passar meu CPF pelo WhatsApp" na 1ª vez é a objeção de golpe (o roteiro tem a resposta e o áudio);
        # a IA responde. Na 2ª recusa, a equipe assume. "Só pessoalmente" vai para a equipe já na 1ª.
        _gravar_controle(saida, MARCA_RECUSOU_DADOS, True)
        # "Não consigo mandar os documentos agora" não é recusa.
        saida.contexto["recusou_dados_agora"] = not re.search(r"\bnao (?:consigo|posso|sei|da)\b", texto)
        return None
    if entrada.etapa == "closer" and not (_FALA_DE_DADOS.search(texto) or _FALA_DE_DADOS.search(
            normalizar_texto(" ".join(_ultimo_bloco_sem_o_lead(entrada.historico))))):
        return None             # no Closer, só quando a conversa é sobre os dados ("eu só fui pessoalmente no INSS" não)
    _gravar_controle(saida, MARCA_DADOS_SO_PESSOALMENTE, True)
    saida.sinais = ["analise_humana"]
    saida.etapa_depois = entrada.etapa
    saida.estado_lead, saida.motivo_estado = "pausado", "sinal:analise_humana"
    saida.motivo = saida.motivo_estado
    saida.mensagens = _fixa(entrada, "dados_so_pessoalmente")
    saida.eventos.append(_evento("sinal_analise_humana", "aviso", "lead",
                                 "O lead não quer passar os dados pelo chat (só pessoalmente): a coleta parou e a equipe "
                                 "assume.", trecho=" ".join(entrada.novas)[:200]))
    return saida


def _numero_da_casa_pela_resposta(entrada: Entrada, saida: Saida) -> None:
    from app.cerebro.extrator import normalizar

    if any(f.get("chave") == "numero_casa" for f in saida.fatos_novos):
        return
    # O pedido pode ser da IA ou do sistema ("preciso confirmar... o número da sua casa", 07/12).
    if not _PEDE_NUMERO_DA_CASA.search(normalizar(" ".join(_ultimo_bloco_sem_o_lead(entrada.historico)))):
        return
    for texto in entrada.novas:
        # Só o número ("12") ou o número com rótulo no meio da frase ("Numero 12 e 17459874442").
        achado = _SO_NUMERO_DA_CASA.match(texto or "") or _NUMERO_COM_ROTULO.search(texto or "")
        if not achado:
            # Placar de 09/12 (lead real): "Quadra 24lote28" e "Chácara" / "Sem número casa chácara" à pergunta do número
            # da casa, e a IA perguntou de novo. Quadra e lote valem como o número; casa sem número vira S/N.
            normal = normalizar(texto or "")
            if lote := _QUADRA_LOTE.search(normal):
                valor = f"QD {lote.group(1)} LT {lote.group(2)}"
            elif _CASA_SEM_NUMERO.search(normal):
                valor = "S/N"
            else:
                continue
            saida.fatos_novos.append({"chave": "numero_casa", "valor": valor, "trecho": texto.strip(), "fonte": "extrator"})
            saida.fatos_depois["numero_casa"] = valor
            return
        valor = next(g for g in achado.groups() if g).strip()
        valor = "S/N" if not re.search(r"\d", valor) else valor.upper().replace(" ", "")
        if re.sub(r"\D", "", valor) and re.sub(r"\D", "", valor) == re.sub(r"\D", "", str(saida.fatos_depois.get("cep") or "")):
            return
        saida.fatos_novos.append({"chave": "numero_casa", "valor": valor, "trecho": texto.strip(), "fonte": "extrator"})
        saida.fatos_depois["numero_casa"] = valor
        return


_PEDE_COMPLEMENTO = re.compile(r"\bcomplemento\b")
_SEM_COMPLEMENTO = re.compile(r"\b(?:sem complemento|nao tem(?: complemento)?|nao possui|nao ha|nenhum|so o numero|"
                              r"somente o numero|apenas o numero|nao)\b")
_COMPLEMENTO_CASA = re.compile(r"\b(?:e |eh |uma )?casa\b")


def _complemento_pela_resposta(entrada: Entrada, saida: Saida) -> None:
    """Teste do dono (12/12, Paloma): "Qual o número da casa? Se tiver complemento, me manda junto." → "numero 13 casa".
    O extrator anotou só o número e a IA perguntou o complemento de novo. "Casa" ou "não tem" à pergunta que pedia o
    complemento é a resposta: complemento "casa" ou "sem complemento"."""
    from app.cerebro.extrator import normalizar

    if saida.fatos_depois.get("complemento") or any(f.get("chave") == "complemento" for f in saida.fatos_novos):
        return
    if not _PEDE_COMPLEMENTO.search(normalizar(" ".join(_ultimo_bloco_sem_o_lead(entrada.historico)))):
        return
    for texto in entrada.novas:
        normal = normalizar(texto or "")
        if not normal or len(normal) > 60:
            continue
        if _COMPLEMENTO_CASA.search(normal) and not re.search(r"\b(?:apto|apartamento|ap|bloco|bl|fundos|sala|lote)\b", normal):
            valor = "casa"
        elif _SEM_COMPLEMENTO.search(normal):
            valor = "sem complemento"
        else:
            continue
        saida.fatos_novos.append({"chave": "complemento", "valor": valor, "trecho": texto.strip(), "fonte": "extrator"})
        saida.fatos_depois["complemento"] = valor
        return


_FALA_DE_TELEFONE = re.compile(r"\b(?:telefone|tel|fone|celular|cel|whats\w*|zap|contato|recado|ddd)\b")


def _telefone_sem_pedido(entrada: Entrada, saida: Saida) -> None:
    """Telefone do contrato que o extrator tirou de um número que não era telefone (07/12: a IA pediu o CPF, o lead mandou
    11 dígitos que não conferiam como CPF e o número foi para o contrato como "telefone/WhatsApp"). Só vale quando a
    última resposta da IA pediu o telefone ou o lead falou de telefone na mensagem; senão o fato sai (sem telefone, o
    contrato usa o número da conversa)."""
    from app.cerebro.extrator import normalizar

    novos = [f for f in saida.fatos_novos if f.get("chave") == "telefone_contrato" and f.get("fonte") != "sistema"]
    if not novos:
        return
    if _FALA_DE_TELEFONE.search(normalizar(" ".join(_ultima_resposta_da_ia(entrada.historico)))):
        return
    if _FALA_DE_TELEFONE.search(normalizar(_do_proprio_lead(entrada.novas))):
        return
    for fato in novos:
        saida.fatos_novos.remove(fato)
        saida.fatos_depois.pop("telefone_contrato", None)
    if entrada.fatos.get("telefone_contrato"):
        saida.fatos_depois["telefone_contrato"] = entrada.fatos["telefone_contrato"]
    saida.eventos.append(_evento("telefone_sem_pedido", "info", "lawchat",
                                 "Telefone do contrato ignorado: a IA não pediu telefone e o lead não falou de telefone."))


def _conferir_cpfs(entrada: Entrada, saida: Saida) -> list[str]:
    """Confere os CPFs assim que o lead os informa (a antiga tool BUSCARCPF do n8n devolvia "valido true/false"):
    válido = regravado formatado e dito ao modelo que não peça de novo; inválido = pode pedir de novo uma vez.
    Sem isso o modelo lia "057.830.862.23" (ponto no lugar do traço), inventava um aviso do sistema e repetia o pedido."""
    from app.contrato import dados as cdados

    linhas = []
    for chave, rotulo in (("cpf", "CPF"), ("cpf_menor", "CPF do(a) menor")):
        valor = saida.fatos_depois.get(chave)
        if not valor:
            continue
        formatado = cdados.formatar_cpf(valor)
        chegou_agora = any(f.get("chave") == chave and f.get("fonte") != "sistema" for f in saida.fatos_novos)
        if not formatado:
            if chegou_agora:
                linhas.append(f"CONFERÊNCIA DO {rotulo} (sistema): {valor} é INVÁLIDO (os dígitos verificadores não "
                              f"conferem). Peça o {rotulo} de novo uma única vez, explicando que os números não conferem.")
            else:
                # Inválido gravado num turno anterior: o pedido de correção já foi feito. Repetir "peça de novo" a cada
                # turno levava o modelo a pedir o CPF em toda mensagem.
                linhas.append(f"CONFERÊNCIA DO {rotulo} (sistema): o {rotulo} informado ({valor}) não confere e segue "
                              "pendente; o pedido de correção já foi feito. Não insista a cada mensagem: siga com os "
                              f"outros dados e só volte ao {rotulo} quando o lead o reenviar ou antes de gerar o contrato.")
            continue
        if chave == "cpf_menor" and _so_digitos(formatado) == _so_digitos(saida.fatos_depois.get("cpf")):
            # A mãe mandou de novo o próprio CPF como o da criança: não é o CPF do(a) menor e não vai como VÁLIDO.
            saida.fatos_novos[:] = [f for f in saida.fatos_novos if f.get("chave") != "cpf_menor"]
            anterior = entrada.fatos.get("cpf_menor")
            if anterior and _so_digitos(anterior) != _so_digitos(formatado):
                saida.fatos_depois["cpf_menor"] = anterior
            else:
                saida.fatos_depois.pop("cpf_menor", None)
                if anterior:                            # já estava gravado igual ao do titular: limpa
                    saida.fatos_novos.append({"chave": "cpf_menor", "valor": "", "trecho": "(igual ao CPF do titular)",
                                              "fonte": "sistema"})
            linhas.append(f"CONFERÊNCIA DO {rotulo} (sistema): {formatado} é IGUAL ao CPF do titular; peça o CPF da "
                          "criança (o do documento dela), uma única vez.")
            continue
        saida.fatos_depois[chave] = formatado
        for fato in [f for f in saida.fatos_novos if f.get("chave") == chave]:
            if entrada.fatos.get(chave) == formatado:
                saida.fatos_novos.remove(fato)          # o mesmo CPF em outro formato não é dado novo
            else:
                fato["valor"] = formatado
        linhas.append(f"CONFERÊNCIA DO {rotulo} (sistema): {formatado} é VÁLIDO (os dígitos conferem). "
                      "Não peça de novo nem diga que está errado; siga para o próximo dado.")
    return linhas


def _linha_da_busca_de_cep(saida: Saida) -> str | None:
    """Resultado da busca do CEP deste turno, para o modelo não supor uma busca que não houve (nem a fazer de cabeça)."""
    busca = saida.contexto.get("busca_cep")
    if not isinstance(busca, dict):
        return None
    cep = busca.get("cep") or saida.fatos_depois.get("cep") or ""
    if busca.get("falhou"):
        # Nenhuma fonte respondeu (rede fora, timeout): o CEP pode existir. A busca é refeita no turno seguinte.
        return (f"BUSCA DE CEP (sistema): a busca do CEP {cep} não pôde ser feita agora (serviço fora do ar). Não diga "
                "que o CEP não existe nem que buscou; siga com os outros dados ou peça ao lead rua, bairro e cidade se "
                "precisar.")
    if busca.get("tipo") == "geral" and busca.get("cidade"):
        # CEP geral da cidade (existe, mas não tem rua): a cidade e a UF valem; falta a rua.
        cidade = "/".join(str(busca.get(k)) for k in ("cidade", "uf") if busca.get(k))
        return (f"BUSCA DE CEP (sistema): CEP {cep} é o CEP geral de {cidade} (sem rua). Não diga que não foi "
                "encontrado; peça a rua, o número e o bairro (ou o CEP da rua).")
    if busca.get("encontrado"):
        f = saida.fatos_depois
        endereco = ", ".join(str(f.get(k)) for k in ("endereco", "bairro") if f.get(k))
        cidade = "/".join(str(f.get(k)) for k in ("cidade", "uf") if f.get(k))
        return (f"BUSCA DE CEP (sistema): CEP {cep} encontrado: {', '.join(p for p in (endereco, cidade) if p)}. "
                "Use só estes dados do endereço.")
    return (f"BUSCA DE CEP (sistema): CEP {cep} não encontrado. Nenhum endereço foi achado pelo sistema: não diga que "
            "buscou nem cite rua, bairro ou cidade que o lead não escreveu; peça ao lead o que faltar.")


# Teste do dono (30/11, BPC): "nao temos" ao CadÚnico e, depois do grupo familiar, "você poderia me confirmar se o
# CadÚnico da família está atualizado?". O CadÚnico é perguntado uma vez: com a resposta do lead no histórico, a marca
# entra nos fatos e a trava de dado informado barra a pergunta de novo.
MARCA_CADUNICO = "_cadunico_respondido"
_FALA_DE_CADUNICO = re.compile(r"\b(?:cadunico|cad unico|cadastro do cras|cadastro unico)\b")


def _cadunico_respondido(entrada: Entrada) -> str:
    """A resposta do lead à pergunta do CadÚnico que a IA já fez ("" se ainda não perguntou ou não respondeu)."""
    historico = list(entrada.historico or [])
    for i, mensagem in enumerate(historico):
        if mensagem.get("autor") == "lead" or "?" not in str(mensagem.get("texto") or ""):
            continue
        if not _FALA_DE_CADUNICO.search(normalizar_texto(str(mensagem.get("texto") or ""))):
            continue
        depois = [str(m.get("texto") or "") for m in historico[i + 1:] if m.get("autor") == "lead"]
        resposta = (depois or [str(t) for t in entrada.novas or []] or [""])[0].strip()
        if resposta:
            return resposta[:60]
    return ""


# 10/12 (dono): a ficha é consulta, sempre consultada; nunca dizer à IA que ela "pode ter erro" (a IA passou a
# reconfirmar sequela e auxílio-doença: 0,5 → 3,4 tentativas por 100 respostas na tarde).
LINHA_FICHA_E_RASCUNHO = ("(Consulte sempre estes dados antes de perguntar: o que está aqui já foi respondido, não pergunte "
                          "nem reconfirme. A CONVERSA ATÉ AQUI vale mais que estes dados: quando o lead disse outra coisa "
                          "na conversa, siga o que ele disse.)")


def _dados_a_conferir(saida: Saida) -> str:
    """Dados que o extrator achou e o motor descartou (10/12: 142 em 7 dias; parte era dado bom e a IA perguntou de novo,
    como o ano do acidente "2020" descartado). Vão como "possíveis", para a IA conferir na conversa. Nome fica de fora
    (quase sempre o descarte é certo: "Oii", "primo")."""
    partes = []
    for r in saida.fatos_rejeitados or []:
        chave, valor = str(r.get("chave") or ""), r.get("valor")
        if not chave or chave.startswith("_") or chave in ("nome", "nome_completo", "acidentado_nome") \
                or valor in (None, "", []) or saida.fatos_depois.get(chave) not in (None, "", []):
            continue
        partes.append(f"{chave}={valor}")
    return "; ".join(dict.fromkeys(partes))


def _dados_informados(saida: Saida) -> str:
    """Linha dos dados já informados: sem os fatos de controle do motor e com a fonte do endereço deste turno."""
    pelo_cep = {f.get("chave") for f in saida.fatos_novos if f.get("fonte") == "sistema" and f.get("chave") in CAMPOS_DO_ENDERECO}
    do_lead = {f.get("chave") for f in saida.fatos_novos if f.get("fonte") != "sistema" and f.get("chave") in CAMPOS_DO_ENDERECO}
    partes = []
    for chave, valor in saida.fatos_depois.items():
        if str(chave).startswith("_") or valor in (None, "", []):
            continue
        fonte = " (pelo CEP)" if chave in pelo_cep else " (dito pelo lead)" if chave in do_lead else ""
        partes.append(f"{chave}={valor}{fonte}")
    return "; ".join(partes)


def _gravar_marca(saida: Saida, chave: str, antigas: list[str], novas: list[str]) -> None:
    if novas and not set(novas) <= set(antigas):
        valor = list(dict.fromkeys(antigas + novas))
        saida.fatos_novos.append({"chave": chave, "valor": valor, "trecho": "(trava do motor)", "fonte": "sistema"})
        saida.fatos_depois[chave] = valor


def _ultima_resposta_da_ia(historico: list[dict[str, str]]) -> list[str]:
    """Balões da última resposta da IA (a sequência de "você" mais recente)."""
    bloco: list[str] = []
    for mensagem in reversed(historico):
        if mensagem.get("autor") == "você":
            bloco.insert(0, str(mensagem.get("texto") or ""))
        elif bloco:
            break
    return bloco


_REPETICAO_DO_LEAD = re.compile(r"\b(?:como (?:eu )?(?:te )?(?:falei|disse|mandei|passei)|ja (?:te )?(?:falei|disse|mandei|"
                                r"passei|enviei|informei|respondi)|(?:falei|disse|respondi|informei|escrevi|mandei) "
                                r"(?:ali )?(?:acima|antes|agora|ai em cima|la em cima)|acabei de (?:te )?(?:falar|dizer|"
                                r"responder|informar|mandar|escrever)|eu (?:te )?(?:falei|disse|respondi))\b")
# Fala só de conversa (cumprimento, cortesia, "ok"): repetida, não é um dado repetido.
_SO_CONVERSA = re.compile(r"\b(?:oi+|ola|alo|bom dia|boa tarde|boa noite|tudo bem|tudo bom|td bem|ok|okay|certo|sim|nao|"
                          r"entendi|blz|beleza|obrigad\w*|brigad\w*|valeu|e|ai|que|o|a|eu|ta|tá|bem|isso)\b")
_PEDE_ESCLARECIMENTO = re.compile(r"\b(?:nao entendi|nao entendo|nao compreendi|como assim|pode repetir|repete|"
                                  r"explica\w*|o que (?:e|significa|quer dizer))\b")
# A resposta pede alguma coisa (pergunta ou pedido no imperativo). Sem pedido (fecho do desqualificado, "por nada!"),
# repetir não é o laço de pedir de novo um dado já respondido.
_JA_SABE_COMO_FUNCIONA = re.compile(r"\bja (?:sei|conheco|entendi|sabia|me explicaram)\b.{0,25}\b(?:funciona\w*|beneficio|bpc|"
                                    r"loas|auxilio)\b|^\W*ja sei\W*$")
LINHA_JA_SABE_COMO_FUNCIONA = ("(sistema) O lead disse que já sabe como funciona: não explique o benefício (nem em áudio) e "
                               "não pergunte se entendeu. Siga direto para o próximo passo do roteiro depois da explicação.")

# 18/12 (Cleyton 76ce1585): "não foi acidente, foi problema na coluna", "não sei" se veio do trabalho, e a IA foi até a
# coleta do contrato. Doença do trabalho segue; sem acidente e sem ligação com o trabalho, desqualifica (regra do dono).
_PERGUNTOU_A_CAUSA = re.compile(r"\b(?:por causa|por conta|causad\w*|veio|ligad\w*|relacao)\b.{0,30}\btrabalho\b")
_NEGA_ACIDENTE = re.compile(r"\bnao (?:foi|teve|tive|houve|sofri|e|era) (?:\w+ ){0,2}?acidente(?: de trabalho)?")
_ACIDENTE_CONCRETO = re.compile(r"\b(?:cai|caiu|queda|bati|bateu|batida|atropel\w*|cortei|fratur\w*|quebr\w*|torci|torceu|"
                                r"machuquei|esmag\w*|agress\w*|estalo|peso|esforco|de moto|de carro|acidente de (?:transito|"
                                r"trabalho|bicicleta|percurso|trajeto))\b")
_NAO_CONFIRMA_A_CAUSA = re.compile(r"^\W*(?:(?:eu )?nao|n|acho que nao|sei la|talvez)\b")
PERGUNTA_DA_CAUSA = ("Só pra eu entender certinho: teve algum acidente ou queda, ou algum médico disse que esse problema "
                     "veio do seu trabalho?")
ORIENTACAO_CAUSA_NAO_CONFIRMADA = (
    "O lead não confirmou que houve acidente nem que o problema veio do trabalho. Não passe para o Closer e não diga que "
    f"pode ajudar. Deixe transferir_para vazio e pergunte uma vez: \"{PERGUNTA_DA_CAUSA}\"")
ORIENTACAO_CAUSA_PERGUNTADA = (
    "O lead já foi perguntado duas vezes e não confirmou acidente nem ligação do problema com o trabalho: é doença sem "
    "acidente. Não passe para o Closer; marque transferir_para = \"desqualificado\" e siga a regra de desqualificação.")


def _causa_nao_confirmada(entrada: Entrada) -> bool:
    """A IA perguntou se o problema veio do trabalho, o lead não confirmou e nenhum acidente concreto foi contado."""
    conversa = [(m.get("autor"), normalizar_texto(str(m.get("texto") or ""))) for m in entrada.historico or []]
    conversa += [("lead", normalizar_texto(str(t or ""))) for t in entrada.novas or []]
    ultima = max((i for i, m in enumerate(entrada.historico or []) if m.get("autor") != "lead" and any(
        _PERGUNTOU_A_CAUSA.search(normalizar_texto(q)) for q in _PERGUNTA.findall(str(m.get("texto") or "")))), default=-1)
    if ultima < 0:
        return False
    resposta = ""
    for autor, t in conversa[ultima + 1:]:
        if autor == "lead":
            resposta += " " + t
        elif resposta:
            break
    if not _NAO_CONFIRMA_A_CAUSA.search(resposta.strip()):
        return False
    falas = " ".join(t for autor, t in conversa if autor == "lead")
    nega = bool(_NEGA_ACIDENTE.search(falas))
    falas = _NEGA_ACIDENTE.sub(" ", falas)
    return not _ACIDENTE_CONCRETO.search(falas) and (nega or not re.search(r"\bacident\w*", falas))


def _ja_perguntou_a_causa(entrada: Entrada) -> bool:
    alvo = normalizar_texto(PERGUNTA_DA_CAUSA)[-45:]
    return any(alvo in normalizar_texto(str(m.get("texto") or "")) for m in entrada.historico or [] if m.get("autor") != "lead")


# 18/12 (Sousa & Costa 5846e8f4): "não trabalho com carteira assinada, sou funcionária pública" e 5 min depois "você
# trabalhava de carteira assinada?".
_E_SERVIDOR = re.compile(r"\b(?:funcionari[oa]|servidor[a]?) public[oa]\b")
ORIENTACAO_CARTEIRA_DO_SERVIDOR = (
    "O lead já disse que é funcionário público: não pergunte da carteira assinada. Se ainda falta saber, pergunte se o "
    "desconto da previdência era do INSS ou de regime próprio; se ele já respondeu isso, siga a regra do servidor.")


def _servidor_e_pergunta_carteira(entrada: Entrada, textos: list[str]) -> bool:
    falas = normalizar_texto(" ".join([str(m.get("texto") or "") for m in entrada.historico or []
                                       if m.get("autor") == "lead"] + list(entrada.novas or [])))
    return bool(_E_SERVIDOR.search(falas)) and any(
        "carteira assinada" in normalizar_texto(q) for t in textos for q in _PERGUNTA.findall(t or ""))


def _pendente_do_audio_nao_ouvido(entrada: Entrada) -> str:
    """A pergunta sem resposta, quando as mensagens novas são só áudio que não abriu; senão ""."""
    novas = [normalizar_texto(str(t or "")) for t in entrada.novas if str(t or "").strip()]
    if not novas or not all("audio" in t and _SEM_LEITURA.search(t) for t in novas):
        return ""
    perguntas = [q.strip() for t in _ultimo_bloco_sem_o_lead(entrada.historico) for q in _PERGUNTA.findall(t)]
    return next((q for q in reversed(perguntas) if len(q) >= 12), "")


def _pula_a_pendente(mensagens: list[dict[str, Any]], pendente: str) -> bool:
    """A resposta manda mídia ou pergunta outra coisa em vez da pendente."""
    if any(m.get("tipo") == "midia" for m in mensagens):
        return True

    def palavras(texto: str) -> set[str]:
        return {p[:5] for p in re.findall(r"[a-z]{4,}", normalizar_texto(texto)) if p not in _VAZIAS_DA_PERGUNTA}
    alvo = palavras(pendente)
    perguntas = [q for m in mensagens if m.get("tipo") == "texto" for q in _PERGUNTA.findall(str(m.get("texto") or ""))]
    return bool(alvo and perguntas) and not any(len(alvo & palavras(q)) >= max(1, len(alvo) / 3) for q in perguntas)


_VAZIAS_DA_PERGUNTA = frozenset({"voce", "para", "esse", "essa", "desse", "dessa", "este", "esta", "pode", "como", "qual",
                                 "mais", "quando", "pedido", "caso", "aqui", "sobre", "ainda"})


# 18 e 19/12 (10 leads da Renata, Cleyton e Sousa & Costa): as boas-vindas genéricas do cadastro ("Sou da equipe de
# Auxílio-Acidente") saíam no lugar da apresentação do roteiro, ou junto com ela.
_SOU_DA_EQUIPE = re.compile(r"\s*\bSou da equipe de Aux[ií]lio[- ]?Acidente\b[.!]?\s*", re.I)
_ME_CHAMO = re.compile(r"Me chamo \*?([^*\n,{}\[\]]{2,40})\*?, do escrit[óo]rio \*?([^*\n{}\[\]]{3,80}?)\*?(?:[.!\n]|$)")


def _abertura_com_nome(mensagens: list[dict[str, Any]], sistema: str) -> list[dict[str, Any]]:
    if not any(m.get("tipo") == "texto" and _SOU_DA_EQUIPE.search(str(m.get("texto") or "")) for m in mensagens):
        return mensagens
    ja_se_apresentou = any("me chamo" in normalizar_texto(str(m.get("texto") or "")) for m in mensagens if m.get("tipo") == "texto")
    achado = _ME_CHAMO.search(sistema or "")
    if not ja_se_apresentou and not achado:
        return mensagens
    troca = " " if ja_se_apresentou else f" Me chamo *{achado.group(1).strip()}*, do escritório *{achado.group(2).strip()}*. "
    saida = [{**m, "texto": _SOU_DA_EQUIPE.sub(lambda _: troca, str(m["texto"]), count=1).strip()}
             if m.get("tipo") == "texto" and _SOU_DA_EQUIPE.search(str(m.get("texto") or "")) else m for m in mensagens]
    return [m for m in saida if m.get("tipo") != "texto" or normalizar_texto(str(m["texto"])).strip(" !.") not in ("", "ola", "oi")]


_PALAVRAS_DE_VAZIO = frozenset(
    "vamos la seguir por aqui entao certo ok perfeito otimo beleza bom tudo bem ta agora entendi combinado pronto isso sim "
    "claro obrigado obrigada maravilha show pode ser uma estimativa e".split())


PERGUNTA_DA_SAIDA_DO_EMPREGO = ("Em que mês e ano você saiu do seu último emprego de carteira assinada antes do acidente? "
                                "Pode ser aproximado.")


def _resposta_vazia(mensagens: list[dict[str, Any]], fatos: dict[str, Any]) -> bool:
    """Só conectores, o nome do lead ou emoji, sem pergunta nem mídia ("Vamos seguir, Sergio.", "Vamos lá.", "😊")."""
    if not mensagens or any(m.get("tipo") != "texto" or "?" in str(m.get("texto") or "") for m in mensagens):
        return False
    nomes = {p for c in ("nome", "nome_completo") for p in normalizar_texto(str(fatos.get(c) or "")).split()}
    palavras = re.findall(r"[a-z0-9]+", normalizar_texto(" ".join(str(m.get("texto") or "") for m in mensagens)))
    return all(p in _PALAVRAS_DE_VAZIO or p in nomes for p in palavras)


_VAI_PERGUNTAR = re.compile(r"\bpreciso (?:entender|saber|confirmar) (?:so |melhor |mais |alguns |algumas |direitinho |um pouco )|"
                            r"\bvou te fazer (?:so )?(?:umas|algumas) pergunt")
# Já disse o que quer saber, sem "?" ("só preciso saber mais ou menos quando foi o seu acidente", "me conta como foi"), ou
# vai consultar a equipe: outra pergunta em cima sairia repetida (revisão de 20/12).
_JA_DISSE_O_QUE_PRECISA = re.compile(r"\bpreciso (?:saber|confirmar)\b.{0,30}?\b(?:se|quando|qual|quem|onde|quanto|ano|mes|data)\b|"
                                     r"\bcont[ae]\b|\bcom a equipe\b|\bte retorno\b")


def _promete_e_nao_pergunta(entrada: Entrada, mensagens: list[dict[str, Any]]) -> bool:
    """20/12 (f8c89205, 07a83c9e, b76905c7): "Pra te responder com segurança, preciso entender alguns detalhes do seu caso."
    e nenhuma pergunta; ou o texto do anúncio mandado de novo respondido sem a pergunta parada (8fbfed39)."""
    if entrada.novas_antes_da_pergunta or not mensagens or mensagens[-1].get("tipo") != "texto" \
            or _resposta_pede_algo(mensagens):
        return False
    texto = normalizar_texto(" ".join(str(m.get("texto") or "") for m in mensagens))
    if _JA_DISSE_O_QUE_PRECISA.search(texto):
        return False
    return bool(_VAI_PERGUNTAR.search(texto) or _anuncio_de_novo(entrada))


def _pergunta_ignora_a_confirmacao(mensagens: list[dict[str, Any]], chave: str) -> bool:
    """A resposta tem pergunta e nenhuma delas toca no assunto do motivo a confirmar (ex.: carteira em vez do documento)."""
    from app.cerebro import resposta_curta

    padrao = resposta_curta.ASSUNTO.get(chave)
    perguntas = [normalizar_texto(str(m.get("texto") or "")) for m in mensagens
                 if m.get("tipo") == "texto" and "?" in str(m.get("texto") or "")]
    return bool(padrao is not None and perguntas and not any(padrao.search(p) for p in perguntas))


def _resposta_pede_algo(mensagens: list[dict[str, Any]]) -> bool:
    """A resposta ainda espera o lead: tem pergunta ou pedido (envie, me diga, confirme...)."""
    textos = [str(m.get("texto") or "") for m in mensagens if m.get("tipo") == "texto"]
    return any("?" in t for t in textos) or any(_PEDIDO_NA_RESPOSTA.search(normalizar_texto(t)) for t in textos)


_PEDIDO_NA_RESPOSTA = re.compile(r"\b(?:envie|mande|informe|digite|passe|reenvie|repita|confirme|preciso d[oae]s?|"
                                 r"preciso que|me diga|me conte|me fala|me passa|me manda|me envia|me informa)\b")
# O lead pede o reenvio ("manda de novo", "não chegou", "envia outra vez"): reenviar o mesmo texto é o que ele pediu, não
# é laço (o mesmo tratamento de "pode repetir"). Sobre o texto normalizado.
_PEDE_REENVIO = re.compile(r"\b(?:(?:manda|mande|envia|envie|reenvia|reenvie|repassa|passa)\w*\s+(?:\w+\s+){0,3}?"
                           r"(?:de novo|novamente|outra vez|denovo)|nao (?:chegou|apareceu|carregou|veio|recebi)"
                           r"|reenvia\w*)\b")
# Marca de mídia que o sistema escreve no lugar da mídia ("[O lead enviou uma imagem que não foi possível ver...]",
# "[O lead enviou uma figurinha...]"): é igual a cada envio e não é conteúdo do lead. Sai até o primeiro ":" ou "]",
# e o que vier depois (a descrição da imagem, a transcrição, a legenda, o texto do documento) continua contando.
_MARCA_DE_MIDIA = re.compile(r"\[O lead enviou[^\]:]*[:\]]")
# Rótulos de um campo, para saber se a resposta pede esse campo: as partes da chave e os apelidos (texto normalizado).
_APELIDOS_DO_CAMPO = {"email": ("email", "e mail"), "numero_casa": ("numero",), "endereco": ("endereco", "rua"),
                      "data_nascimento": ("nascimento",)}


def _sem_marca_de_midia(texto: str | None) -> str:
    return _MARCA_DE_MIDIA.sub(" ", texto or "")


def _rotulos_do_campo(chave: str) -> tuple[str, ...]:
    partes = [p for p in str(chave).split("_") if p and p not in ("contrato", "menor")]
    return tuple(dict.fromkeys(partes + list(_APELIDOS_DO_CAMPO.get(str(chave), ()))))


def _lead_repetiu(entrada: Entrada, resposta: str = "") -> str | None:
    """O que o lead repetiu neste turno (a mesma mensagem, ou um dado já registrado que a resposta não acolheu).
    None = trouxe coisa nova. Um dado repetido que a resposta cita (o resumo corrigido, por exemplo) não é laço: no laço
    a IA pede de novo o dado sem nem citá-lo ("o CPF informado está incorreto, me envie o correto")."""
    from app.cerebro.extrator import normalizar

    # A marca de mídia do sistema não é fala do lead: a mídia sem conteúdo (foto ilegível, figurinha) vira texto vazio.
    textos_novos = [_sem_marca_de_midia(t) for t in entrada.novas]
    novas = normalizar(" ".join(textos_novos))
    if not novas or _PEDE_ESCLARECIMENTO.search(novas) or _PEDE_REENVIO.search(novas):
        return None                     # "não entendi" / "manda de novo" de novo: explicar ou reenviar é o certo
    # Só a mesma mensagem COM conteúdo: "bom dia" ou "ok" de novo não responde nada (a IA retoma a pergunta pendente).
    tem_conteudo = bool(re.search(r"\d", novas)) or len(_SO_CONVERSA.sub(" ", novas).split()) >= 2
    anteriores = [normalizar(_sem_marca_de_midia(m.get("texto"))) for m in entrada.historico if m.get("autor") == "lead"][-6:]
    if tem_conteudo and any(len(a) >= 4 and difflib.SequenceMatcher(None, novas, a).ratio() > 0.9 for a in anteriores):
        return "a mesma mensagem"
    digitos = re.sub(r"\D", "", " ".join(textos_novos))
    digitos_resposta, resposta_normal = re.sub(r"\D", "", resposta), f" {normalizar(resposta)} "
    outro_campo = False
    for chave, valor in entrada.fatos.items():
        if str(chave).startswith("_") or not isinstance(valor, (str, int)):
            continue
        so_digitos = re.sub(r"\D", "", str(valor))
        normal = normalizar(str(valor))
        if not ((len(so_digitos) >= 5 and so_digitos in digitos and so_digitos not in digitos_resposta)
                or (len(normal) >= 6 and not normal.isdigit() and f" {normal} " in f" {novas} "
                    and f" {normal} " not in resposta_normal)):
            continue
        # Só é laço se a resposta pede esse mesmo campo. O lead mandou de novo o CPF e a IA retoma o RG, que segue
        # pendente: é a pergunta pendente retomada (o que o próprio prompt manda), não o pedido de um dado já recebido.
        if any(f" {r} " in resposta_normal for r in _rotulos_do_campo(chave)):
            return chave
        outro_campo = True
    if outro_campo:
        return None
    return "disse que já informou" if _REPETICAO_DO_LEAD.search(novas) else None


def _resposta_repetida(entrada: Entrada, saida: Saida, textos: list[str]) -> _Guarda | None:
    """Anti-laço: a resposta é quase igual à última da IA (> 0,9) E o lead repetiu o que já tinha dito, sem dado novo.
    Só as duas juntas: repetir uma frase do roteiro (ou o resumo corrigido) para um lead que trouxe coisa nova é legítimo."""
    from app.cerebro.extrator import normalizar

    # Um fato do lead que só repete o valor já gravado em outro formato ("(31) 99999-1234" para "31999991234") não é
    # dado novo: contá-lo como novo desligava a trava justo no laço que ela existe para cortar.
    if any(f.get("fonte", "extrator") != "sistema"
           and not _mesmo_valor(str(f.get("chave")), f.get("valor"), entrada.fatos.get(str(f.get("chave"))))
           for f in saida.fatos_novos):
        return None                                     # o lead trouxe um dado novo (ou corrigiu um): não é laço
    anterior = normalizar(" ".join(_ultima_resposta_da_ia(entrada.historico)))
    atual = normalizar(" ".join(textos))
    if len(atual) < 15 or not anterior or difflib.SequenceMatcher(None, atual, anterior).ratio() <= 0.9:
        return None
    if "?" not in " ".join(textos) and not _PEDIDO_NA_RESPOSTA.search(atual):
        return None                                     # não pede nada: não é o laço de pedir de novo
    if not (repetido := _lead_repetiu(entrada, " ".join(textos))):
        return None
    if repetido == "a mesma mensagem":
        # Não afirma que um dado foi recebido: o lead pode ter repetido uma pergunta ou uma resposta que não fecha o pedido.
        orientacao = ("Sua resposta repete a sua última mensagem, e o lead repetiu a mensagem dele. Não mande o mesmo texto "
                      "de novo: responda ao que ele escreveu agora; se ele já respondeu ao seu pedido (veja DADOS JÁ "
                      "INFORMADOS), siga para o próximo passo do roteiro.")
    elif repetido == "disse que já informou":
        # O código não sabe qual dado ele diz ter mandado: não afirma que o dado pedido já foi recebido.
        orientacao = ("Sua resposta repete a sua última mensagem, e o lead disse que já informou. Confira nos DADOS JÁ "
                      "INFORMADOS e na CONVERSA ATÉ AQUI: se o que você pede já está lá, não peça de novo e siga para o "
                      "próximo passo do roteiro; se não está, peça com outras palavras, dizendo o que ainda falta.")
    else:
        orientacao = (f"Sua resposta repete a sua última mensagem, e o lead repetiu o que já tinha dito ({repetido}). Esse "
                      "dado já foi recebido (veja DADOS JÁ INFORMADOS e as linhas do sistema): não peça de novo; responda "
                      "ao lead e siga para o próximo passo do roteiro.")
    # Leve de propósito: a revisão achou muitos falsos positivos (cortesia, retomada de pergunta, reenvio do resumo,
    # mídia repetida) e pausar um lead à toa custa caro ao escritório. Fica a CORRIJA + o evento, sem pausar.
    return _Guarda("resposta_repetida", orientacao, dura=PAUSAR_EM_REPETICAO)


def _mesmo_valor(chave: str, novo: Any, antigo: Any) -> bool:
    """O valor novo é o mesmo já gravado, só em outro formato (dígitos para documento/telefone/CEP; caixa e acento no resto)."""
    from app.cerebro.extrator import normalizar

    if antigo in (None, "", []) or novo in (None, "", []):
        return False
    if chave in ("telefone_contrato", "cep", "cpf", "cpf_menor", "rg", "numero_casa"):
        return re.sub(r"\D", "", str(novo)) == re.sub(r"\D", "", str(antigo)) != ""
    return normalizar(str(novo)) == normalizar(str(antigo))


# Pedido do CPF com o CPF como OBJETO do verbo, e o verbo na forma de pedido ("me envie o CPF", "qual é o seu CPF",
# "preciso do seu CPF"). Particípios e passados ("o CPF informado", "o CPF que você enviou", "CPF confirmado") e um
# verbo de outro dado na mesma frase ("CPF anotado, agora me passe o RG", "confirmar se o nome e o CPF estão corretos")
# não são pedido: barrá-los pausava o lead que só via o recebimento acusado. Entre o verbo e "cpf" só cabem palavras curtas.
_ENTRE_VERBO_E_CPF = r"(?:(?:me|nos|o|a|seu|sua|teu|tua|de|novo|novamente|numero|do|da|por|favor|aqui|so|mais|uma|vez)\s+){0,5}"
_PEDE_CPF = re.compile(
    r"\b(?:envi(?:e|em|a|ar)|reenvi(?:e|em|a|ar)|mand(?:e|em|a|ar)|inform(?:e|em|a|ar)|digit(?:e|em|a|ar)"
    r"|pass(?:e|em|a|ar)|repit(?:a|am)|repet(?:e|ir)|escrev(?:a|am|er)|confirm(?:e|em|a|ar))\s+" + _ENTRE_VERBO_E_CPF + r"cpf\b"
    r"|\bqual\s+(?:e\s+|seria\s+)?(?:o\s+)?(?:seu\s+)?(?:numero\s+do\s+(?:seu\s+)?)?cpf\b"
    # "Precisamos do seu CPF só para preencher o contrato" explica o motivo (o lead perguntou "pra que?"): não é pedido.
    r"|\bprecis\w*\s+(?:de\s+novo\s+)?(?:do|de|o)\s+(?:seu\s+)?(?:numero\s+do\s+(?:seu\s+)?)?cpf\b"
    r"(?!\s+(?:so\s+|apenas\s+|somente\s+)?(?:para|pra|porque|pois|por\s+causa)\b)")
# A própria IA contando o que vai fazer com o CPF ("vou enviar o seu CPF para a equipe", "vou confirmar o seu CPF no
# sistema"): o sujeito é ela, não é pedido ao lead.
_ACAO_DA_IA = re.compile(r"\b(?:vou|vamos|irei|iremos|estou|estamos)\s+(?:(?!me\b|nos\b)\w+\s+)?$")
_DADO_ERRADO = re.compile(r"\b(?:incorret\w*|invalid\w*|errad\w*|erro|nao (?:passou|passa|confere|conferem|bate|batem|e valido|"
                          r"esta valido|parece valido)|digitos? verificador\w*|ultimo grupo|faltando digitos?|faltam digitos)\b")
# Erro negado ("não tem nenhum erro", "sem erro") sai da frase antes de procurar o erro; o erro assumido pela IA
# ("anotei o CPF errado no resumo") não é dizer que o CPF do lead está errado.
_NEGA_ERRO = re.compile(r"\b(?:nao|sem|nenhum)\s+(?:\w+\s+){0,2}?(?:erro|errad\w*|incorret\w*|invalid\w*)\b")
_ERRO_DA_IA = re.compile(r"\b(?:anotei|digitei|coloquei|escrevi|registrei|me enganei|erro meu|corrigi|corrigido|corrigida)\b")
_CONDICIONAL = re.compile(r"\b(?:se|caso)\s+(?:\w+\s+){0,4}?(?:estiver|esteja|tiver|houver|for)\b")
# De quem é o CPF de que a frase fala: o que vem logo depois de "cpf" ("o CPF da criança", "o CPF do Pedro", "o CPF dele")
# ou "seu CPF" / "do titular" / "do responsável" / "de quem vai assinar".
_CPF_DE_TITULAR = re.compile(r"cpf\s+(?:d[oa]\s+)?(?:seu|sua|voce|titular|responsavel|de\s+quem\s+(?:vai\s+)?assina\w*)\b")
_CPF_DE_OUTRO = re.compile(r"cpf\s+(?:dele|dela|deles|delas|d[oa]s?\s+(?:a\s+)?(?:seu\s+|sua\s+)?(?!seu\b|sua\b|voce\b|titular\b|"
                           r"responsavel\b|contrato\b|lead\b|cliente\b|que\b|quem\b)[a-z]{2,})")
# Fim de frase: ponto só quando não está entre dígitos (o CPF "057.830.862-23" fica inteiro).
_FIM_DE_FRASE = re.compile(r"(?<!\d)[.!?]+|[.!?]+(?!\d)|\n+")


def _de_quem_e_o_cpf(normal: str) -> str | None:
    """De quem é o primeiro CPF citado no trecho normalizado: 'cpf_menor' (de outra pessoa: "o CPF da criança",
    "o CPF do Pedro", "o CPF dele"), 'cpf' ("o seu CPF", "o CPF do titular / do responsável") ou None (não diz)."""
    achado = re.search(r"\bcpf\b", normal)
    if not achado:
        return None
    if re.search(r"\b(?:seu|teu)\s+$", normal[:achado.start()]):
        return "cpf"
    depois = normal[achado.start():]
    if _CPF_DE_OUTRO.match(depois):
        return "cpf_menor"
    if _CPF_DE_TITULAR.match(depois):
        return "cpf"
    return None


def _cpf_valido_pedido_de_novo(entrada: Entrada, fatos: dict[str, Any], textos: list[str]) -> _Guarda | None:
    """A resposta diz que um CPF válido está errado, ou pede de novo o CPF que o lead acabou de mandar.
    Cada frase é lida pelo CPF de que ela fala: pedir o CPF da criança logo depois do CPF do titular (ou o inverso) é o
    próximo dado do roteiro, não um pedido repetido. Citar o CPF na resposta (o resumo, "só confirmando: é 057...") também
    não é pedir de novo."""
    from app.cerebro.extrator import normalizar
    from app.contrato import dados as cdados

    cpfs = {k: str(fatos[k]) for k in ("cpf", "cpf_menor") if fatos.get(k)}
    if "cpf" in cpfs and "cpf_menor" in cpfs and _so_digitos(cpfs["cpf"]) == _so_digitos(cpfs["cpf_menor"]):
        del cpfs["cpf_menor"]                           # o "CPF do(a) menor" é o do titular: pedir o da criança é o certo
    if not cpfs or not all(cdados.cpf_valido(c) for c in cpfs.values()):
        return None                                     # com um CPF inválido, pedir de novo é o certo
    digitos = {k: re.sub(r"\D", "", c) for k, c in cpfs.items()}
    digitos_novas = re.sub(r"\D", "", " ".join(entrada.novas))
    digitos_resposta = re.sub(r"\D", "", " ".join(textos))
    padrao = "cpf" if "cpf" in cpfs else "cpf_menor"   # a frase não diz de quem é: o CPF que existe (o do titular antes)

    def guarda(alvo: str) -> _Guarda:
        return _Guarda("cpf_ja_conferido",
                       f"O sistema já conferiu o CPF ({cdados.formatar_cpf(cpfs[alvo])}): é VÁLIDO. Não diga que está "
                       "errado e não peça de novo; siga para o próximo dado do roteiro.", dura=PAUSAR_EM_REPETICAO)

    for frase in _FIM_DE_FRASE.split("\n".join(textos)):
        normal = normalizar(frase)
        if not re.search(r"\bcpf\b", normal) or _CONDICIONAL.search(normal):
            continue
        sem_negacao = _NEGA_ERRO.sub(" ", normal)
        if _DADO_ERRADO.search(sem_negacao) and not _ERRO_DA_IA.search(normal):
            alvo = _de_quem_e_o_cpf(normal) or padrao
            if alvo in cpfs:                            # o CPF de que a frase fala está conferido e é válido
                return guarda(alvo)
        for pedido in _PEDE_CPF.finditer(normal):
            if _ACAO_DA_IA.search(normal[:pedido.start()]):
                continue                                # "vou enviar o seu CPF ...": ação da IA, não pedido
            # De quem é o CPF pedido: o próprio trecho do pedido e o que vem logo depois ("envie o CPF da criança").
            alvo = _de_quem_e_o_cpf(normal[pedido.start():pedido.end() + 60]) or padrao
            if alvo not in cpfs:
                continue                                # pede o CPF que ainda falta: é o próximo dado
            if digitos[alvo] in digitos_novas and digitos[alvo] not in digitos_resposta:
                return guarda(alvo)
    return None


_MIDIA_ENVIADA = re.compile(r"\[m[íi]dia enviada:\s*(https?://[^\]\s]+)\s*\]", re.IGNORECASE)


def _midias_ja_enviadas(entrada: Entrada, permitidas: set[str] | None = None) -> set[str]:
    """URLs das mídias que a IA já mandou nesta conversa (o pipeline grava "[mídia enviada: URL]"), normalizadas.

    Lead importado do n8n (11/12): a mídia antiga vem como "[Você enviou um vídeo ao lead: videoinicialPTV.]" e o
    arquivo foi copiado para a biblioteca com o nome no fim ("<hex>-videoinicialptv.mp4"). A mídia do roteiro com o
    mesmo nome conta como já enviada (senão o vídeo inicial e o "como funciona" iam de novo)."""
    from app.cerebro import catalogo

    enviadas = {catalogo.normalizar_url(achado.group(1)) for m in entrada.historico if m.get("autor") == "você"
                for achado in _MIDIA_ENVIADA.finditer(str(m.get("texto") or ""))}
    nomes = {_slug_do_arquivo(achado.group(1)) for m in entrada.historico if m.get("autor") == "você"
             for achado in _MIDIA_IMPORTADA.finditer(str(m.get("texto") or ""))}
    nomes.discard("")
    for url in permitidas or ():
        arquivo = catalogo.normalizar_url(url).rsplit("/", 1)[-1].rsplit(".", 1)[0].lower()
        if any(arquivo == n or arquivo.endswith("-" + n) for n in nomes):
            enviadas.add(catalogo.normalizar_url(url))
    return enviadas


_MIDIA_IMPORTADA = re.compile(r"\[Você enviou (?:um|uma) (?:vídeo|áudio|imagem|documento) ao lead: (.+?)\.?\]")


def _slug_do_arquivo(nome: str) -> str:
    import unicodedata

    sem = "".join(c for c in unicodedata.normalize("NFKD", nome) if not unicodedata.combining(c)).casefold()
    return re.sub(r"[^a-z0-9]+", "-", sem).strip("-")


_LINK_SOZINHO = re.compile(r"^[ \t]*(https?://\S+)[ \t]*$", re.MULTILINE)
_FIM_DO_TRECHO = re.compile(r"\n(?:#|---)")
# Mensagem 2 citada com ">" ou entre aspas (Closer: Perguntar: "Conseguiu entender certinho as condições dos honorários?").
_CITACAO = re.compile(r"^[ \t]*(?:>[ \t]*|[\"“])(\S[^\n]*?)[\"”]?[ \t]*$", re.MULTILINE)
_SO_DA_GESTANTE = re.compile(r"\bso (?:do fluxo )?da gestante\b|\bnunca envie no pos parto\b")
DISTANCIA_DO_PAR = 400


@dataclass(frozen=True)
class ParDeMidia:
    url: str
    so_gestante: bool = False      # o roteiro diz "SÓ do fluxo da gestante" / "nunca envie no pós-parto" antes do link


def pares_de_midia(sistema: str) -> dict[str, ParDeMidia]:
    """Pares do roteiro "Mensagem 1: o link sozinho; Mensagem 2: o texto" -> {texto normalizado: par}. O texto é a 1ª
    linha citada (> ...) logo depois do link, antes do próximo link, título ou separador. Texto que vem depois de dois
    links diferentes fica de fora (não dá para saber qual mídia vai)."""
    from app.cerebro.extrator import normalizar

    pares: dict[str, ParDeMidia] = {}
    ambiguos: set[str] = set()
    for achado in _LINK_SOZINHO.finditer(sistema or ""):
        resto = sistema[achado.end():achado.end() + DISTANCIA_DO_PAR]
        if fim := _FIM_DO_TRECHO.search(resto):
            resto = resto[:fim.start()]
        if proximo := _LINK_SOZINHO.search(resto):
            resto = resto[:proximo.start()]
        if not (citacao := _CITACAO.search(resto)):
            continue
        texto = normalizar(citacao.group(1))
        if len(texto) < 15:
            continue
        antes = sistema[max(0, achado.start() - DISTANCIA_DO_PAR):achado.start()]
        cortes = [c.end() for c in (*_FIM_DO_TRECHO.finditer(antes), *_LINK_SOZINHO.finditer(antes))]
        antes = normalizar(antes[max(cortes, default=0):])      # só o trecho do próprio link
        par = ParDeMidia(achado.group(1), bool(_SO_DA_GESTANTE.search(antes)))
        if texto in pares and pares[texto].url != par.url:
            ambiguos.add(texto)
        pares.setdefault(texto, par)
    return {t: p for t, p in pares.items() if t not in ambiguos}


_LINHA_DA_PERDA = re.compile(r"\b(?:perd\w* (?:o |do )?bebe|perda gestacional|natimorto|aborto)\b")


def _sem_midia_de_outra_situacao(saida: Saida, mensagens: list[dict[str, Any]], sistema: str,
                                 etapa: str) -> list[dict[str, Any]]:
    """Mídia que o roteiro reserva para outra situação do lead não vai (teste com a IA real, 29/11: a mãe que adotou
    recebeu o áudio de acolhimento da perda gestacional). Vale com a situação já conhecida: o áudio da perda só para
    'perda'; o que o roteiro marca como "SÓ da gestante / nunca no pós-parto", só para 'gestante'."""
    from app.cerebro.extrator import normalizar

    situacao = str(saida.fatos_depois.get("situacao") or "").strip().lower()
    if not situacao or not sistema:
        return mensagens
    so_gestante = {p.url for p in pares_de_midia(sistema).values() if p.so_gestante}
    fora: list[str] = []
    for m in mensagens:
        if m.get("tipo") != "midia" or not m.get("url"):
            continue
        url = str(m["url"])
        linha = next((normalizar(l) for l in sistema.splitlines() if url in l), "")
        if (_LINHA_DA_PERDA.search(linha) and situacao != "perda") or (url in so_gestante and situacao != "gestante"):
            fora.append(url)
    restantes = [m for m in mensagens if not (m.get("tipo") == "midia" and m.get("url") in fora)]
    if not fora or not restantes:
        return mensagens                # só a mídia na resposta: melhor ela do que o lead sem resposta
    saida.eventos.append(_evento("midia_de_outra_situacao", "info", "lawchat",
                                 f"A IA ia mandar uma mídia do roteiro que é de outra situação (lead: {situacao}); a mídia "
                                 "não foi enviada.", urls=fora[:3], etapa=etapa))
    return restantes


# 14/12 (Coelho 330b1434): o link de avaliação do Google (g.co/kgs/...) no roteiro do Desqualificado virou "mídia do
# roteiro esquecida" e foi mandado como vídeo (erro midia_quebrada). Link de página nunca é mídia do par.
_LINK_DE_PAGINA = re.compile(r"(?i)^https?://(?:[\w-]+\.)*(?:g\.co|goo\.gl|google\.[a-z.]+|maps\.app\.goo\.gl|"
                             r"instagram\.com|facebook\.com|fb\.me|wa\.me|linktr\.ee|bit\.ly)(?:/|$)")


def _com_midia_do_par(saida: Saida, mensagens: list[dict[str, Any]], sistema: str, ja_enviadas: set[str],
                      etapa: str) -> list[dict[str, Any]]:
    """A IA mandou a Mensagem 2 do roteiro e esqueceu a mídia que vem antes dela (teste do dono, 29/11: gestante
    desempregada recebeu "Vamos prosseguir com o seu pedido?" sem o áudio da mudança na lei). Sem nenhuma mídia na
    resposta e com o link do par ainda não enviado na conversa, o sistema põe a mídia antes do texto. Mídia que o
    roteiro restringe à gestante só vai com o lead marcado como gestante (na dúvida, não vai)."""
    from app.cerebro import catalogo
    from app.cerebro.extrator import normalizar

    if any(m.get("tipo") == "midia" for m in mensagens):
        return mensagens
    pares = pares_de_midia(sistema)
    if not pares:
        return mensagens
    gestante = str(saida.fatos_depois.get("situacao") or "").strip().lower() == "gestante"
    for i, m in enumerate(mensagens):
        if m.get("tipo") != "texto":
            continue
        texto = normalizar(str(m.get("texto") or ""))
        for citado, par in pares.items():
            if (citado in texto and catalogo.normalizar_url(par.url) not in ja_enviadas
                    and (gestante or not par.so_gestante) and not _LINK_DE_PAGINA.search(par.url)):
                saida.eventos.append(_evento("midia_do_roteiro_esquecida", "info", "lawchat",
                                             "A IA mandou o texto do roteiro sem a mídia que vem antes dele; o sistema "
                                             "enviou a mídia.", url=par.url, etapa=etapa))
                midia = {"tipo": "midia", "url": par.url, "chave": par.url.rsplit("/", 1)[-1]}
                return mensagens[:i] + [midia] + mensagens[i:]
    return mensagens
    pares = pares_de_midia(sistema)
    if not pares:
        return mensagens
    for i, m in enumerate(mensagens):
        if m.get("tipo") != "texto":
            continue
        texto = normalizar(str(m.get("texto") or ""))
        for citado, url in pares.items():
            if (citado in texto and catalogo.normalizar_url(url) not in ja_enviadas
                    and _midia_cabe_no_lead(url, saida.fatos_depois)):
                saida.eventos.append(_evento("midia_do_roteiro_esquecida", "info", "lawchat",
                                             "A IA mandou o texto do roteiro sem a mídia que vem antes dele; o sistema "
                                             "enviou a mídia.", url=url, etapa=etapa))
                return mensagens[:i] + [{"tipo": "midia", "url": url, "chave": url.rsplit("/", 1)[-1]}] + mensagens[i:]
    return mensagens


def _guardas_de_midia(entrada: Entrada, mensagens: list[dict[str, Any]], permitidas: set[str],
                      ja_enviadas: set[str]) -> list[_Guarda]:
    """Mídia fora do roteiro (link inventado, trocado ou de outro escritório) e mídia já enviada na conversa. Leves:
    pedem uma correção; a mídia fora do roteiro que sobrar sai da resposta (ver _turno_catalogo)."""
    from app.cerebro import catalogo
    from app.cerebro.extrator import normalizar

    guardas: list[_Guarda] = []
    if catalogo.midias_fora_do_roteiro(mensagens, permitidas):
        guardas.append(_Guarda("midia_desconhecida", "Use só os links de mídia do roteiro, copiados exatamente (sem "
                                                     "trocar nem inventar nada no link), sozinhos no balão."))
    repetidas = [m["url"] for m in mensagens if m["tipo"] == "midia" and catalogo.normalizar_url(m["url"]) in ja_enviadas]
    if repetidas and not _PEDE_REENVIO.search(normalizar(" ".join(entrada.novas))):
        guardas.append(_Guarda("midia_repetida", "Essa mídia já foi enviada nesta conversa (está no histórico): não envie "
                                                 "de novo; responda por texto, com suas palavras."))
    if _ultima_e_midia(entrada) and any(_AVALIOU_DOCUMENTO.search(normalizar(str(m.get("texto") or "")))
                                        for m in mensagens if m["tipo"] == "texto"):
        guardas.append(_Guarda("avaliou_documento", ORIENTACAO_DOCUMENTO))
    if _recebeu_sem_arquivo(entrada, [str(m.get("texto") or "") for m in mensagens if m["tipo"] == "texto"]):
        guardas.append(_Guarda("recebeu_sem_arquivo", ORIENTACAO_RECEBEU_SEM_ARQUIVO))
    return guardas


# Piloto real (29/11, B0392 rodada 19): "Recebi, obrigada!" para quem só disse "tenho os laudos", sem mandar arquivo.
# Leve: a resposta diz que recebeu e o lote do lead não tem mídia nem documento (marcador "[O lead enviou ...").
_DIZ_QUE_RECEBEU = re.compile(r"\b(?:recebi|recebemos|chegou aqui|chegaram aqui|"
                              r"(?:obrigad[oa]|agradeco) (?:por|pelo|pela|pelos|pelas) (?:enviar|mandar|envio|arquivo|"
                              r"documento|foto|laudo)\w*)\b")
# "Recebi sua mensagem", "recebi o CPF" (dado digitado na coleta do contrato): não é arquivo.
_RECEBEU_OUTRA_COISA = re.compile(r"\b(?:recebi|recebemos) (?:a |o |as |os )?(?:sua |seu |suas |seus )?"
                                  r"(?:mensage\w*|resposta\w*|informac\w*|contato|duvida\w*|pergunta\w*|cpf|rg|nome|"
                                  r"e ?mail|dados?|endereco|numero|cep|data|telefone|whats\w*|confirmac\w*|audio\w*)\b")
_FALA_DE_ENVIO = re.compile(r"\b(?:mandei|enviei|te mandei|ja mandei|ta ai|esta ai|segue|anexei|olha ai|foto)\b")
ORIENTACAO_RECEBEU_SEM_ARQUIVO = "O lead não mandou nenhum arquivo. Não diga que recebeu."
_FALA_DE_DOCUMENTO = re.compile(r"\b(?:laudo\w*|documento\w*|foto\w*|arquivo\w*|exame\w*|relatorio\w*|receita\w*|"
                                r"atestado\w*|mandei|enviei|segue|vou mandar|ja mando)\b")


def _recebeu_sem_arquivo(entrada: Entrada, textos: list[str]) -> bool:
    lote = entrada.novas_do_modelo if entrada.novas_do_modelo is not None else entrada.novas
    if any("[O lead enviou" in str(t or "") for t in lote or []):
        return False
    # 09/12 (lead real, Auxílio): o lead mandou cinco documentos e depois um áudio ("já te mandei, tá aí"); a trava
    # barrou o "Recebi seu áudio" e o reconhecimento dos documentos, e sobrou o texto de reserva. Arquivo mandado nas
    # mensagens recentes do lead, ou áudio neste lote, é recebido de verdade.
    if entrada.novas_de_audio and _FALA_DE_ENVIO.search(normalizar_texto(" ".join(str(t or "") for t in lote or []))):
        # 11/12 (lead 2bf3492e): "Não, eu não consegui pegar o laudo" por áudio e a IA disse "Recebi aqui!". Só o áudio
        # que fala de envio ("já te mandei", "tá aí", "segue") conta como arquivo recebido.
        return False
    recentes = [m for m in (entrada.historico or [])[-14:] if m.get("autor") == "lead"]
    if any(str(m.get("texto") or "").lstrip().startswith("[O lead enviou") for m in recentes):
        return False
    for texto in textos:
        n = _RECEBEU_OUTRA_COISA.sub(" ", normalizar_texto(texto))
        if _DIZ_QUE_RECEBEU.search(n):
            return True
        # B0679 r9: barrado o "Recebi, obrigada!", saiu "Recebido, obrigada!". Só no começo da frase ("o valor recebido"
        # não é dizer que recebeu arquivo) e quando o lead falou de documento ("Recebido!" ao CPF digitado é o certo).
        if _FALA_DE_DOCUMENTO.search(normalizar_texto(" ".join(str(t or "") for t in lote or []))) and any(re.match(r"(?:(?:ok|certo|otimo|perfeito|tudo) )?recebid[oa]s?\b", normalizar_texto(f))
               and not _RECEBEU_OUTRA_COISA.search(re.sub(r"\brecebid[oa]s?\b", "recebi", normalizar_texto(f), 1))
               for f in _FRASE.findall(texto or "")):
            return True
    return False


# BPC P01 / Autismo P02 / AA P24 (conversas reais, 01/2026): a mãe mandava a foto do laudo e a IA dizia "analisei o laudo
# e está completo", "serve sim", "ajudou na análise" (a IA nem sempre viu a imagem, e quem confere é a equipe). Leve: só
# quando a última mensagem do lead é mídia; "se enquadra" fica de fora (é fala de roteiro). Sobre o texto normalizado.
_AVALIOU_DOCUMENTO = re.compile(r"analisei|vi que o laudo|o laudo (?:diz|mostra|est[aá])|serve sim|est[aá] completo|"
                                r"[eé] suficiente|preenche (?:todos )?os requisitos|ajudou na analise|deu pra ver que e grave")
ORIENTACAO_DOCUMENTO = "Não comente nem avalie o documento: diga que recebeu e siga a pergunta da etapa."
_MIDIA_DO_LEAD = re.compile(r"^\s*\[O lead enviou (?:uma imagem|um v[ií]deo|o documento|um documento|um arquivo)", re.I)


def _ultima_e_midia(entrada: Entrada) -> bool:
    """A última mensagem nova do lead é foto, vídeo ou documento (o marcador que o sistema escreve no lugar dela)."""
    novas = [str(t) for t in (entrada.novas_do_modelo if entrada.novas_do_modelo is not None else entrada.novas) if str(t).strip()]
    return bool(novas) and bool(_MIDIA_DO_LEAD.match(novas[-1]))


# ---------------------------------------------------------------------------- honorários com número fora do card
# SM P06 / BPC Idoso P07 (conversas reais): a IA confirmava o "40%?" do lead que não estava no card, e citava "30% dos
# atrasados" com o card de outro jeito. Honorários por escrito valem em qualquer etapa (decisão do dono, 29/11): o que se
# barra é o percentual que não está no card. Leve: refaz uma vez, nunca pausa.
_ENTRE_ASPAS = re.compile(r"\"[^\"\n]{1,200}\"|“[^”\n]{1,200}”")
_PERCENTUAL = re.compile(r"\d+(?:[.,]\d+)?\s*(?:%|por\s*cento)", re.I)
_PERTO_DE_HONORARIO = re.compile(r"honor|escritorio fica|cobr|\bpag")
ORIENTACAO_PERCENTUAL_FORA_DO_CARD = ("Você citou um percentual que não está nos HONORÁRIOS: tire o número e diga que esse "
                                      "detalhe dos honorários o escritório explica certinho.")


def _sem_acento_minusculo(texto: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", str(texto or "").lower()) if unicodedata.category(c) != "Mn")


def _numeros_perto(texto: str, padrao: re.Pattern[str], perto: re.Pattern[str], janela: int = 40) -> list[str]:
    """Números do padrão (percentual, R$) a até `janela` caracteres de uma palavra de honorário, fora de citação."""
    texto = _ENTRE_ASPAS.sub(" ", texto or "")
    achados = []
    for achado in padrao.finditer(texto):
        volta = _sem_acento_minusculo(texto[max(0, achado.start() - janela):achado.end() + janela])
        if perto.search(volta):
            achados.append(achado.group(0))
    return achados


def _percentual_fora_do_card(textos: list[str], fontes: list[str]) -> bool:
    """Closer, Contratos e Assinatura: percentual de honorário que não está no card (nem no roteiro do escritório)."""
    from app import conhecimento as base

    do_escritorio = base._porcentagens_da_fonte(_sem_acento_minusculo(" ".join(f for f in fontes if f)))
    for texto in textos:
        for achado in _numeros_perto(texto, _PERCENTUAL, _PERTO_DE_HONORARIO):
            numero = base._pct(re.sub(r"[^\d,.]", "", achado).strip(".,"))
            if numero not in do_escritorio:
                return True
    return False


# ---------------------------------------------------------------------------- dados do escritório de modelo (SM P23)
_CNPJ = re.compile(r"\b\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}\b")


def _dado_do_escritorio_invalido(linha: str) -> str | None:
    """Por que a linha dos DADOS DO ESCRITÓRIO não pode ir ao lead (texto de modelo, CNPJ que não confere)."""
    from app.cerebro.dados_do_escritorio import motivo_do_dado_invalido

    return motivo_do_dado_invalido("", linha)


MARCA_DADO_INVALIDO = "_aviso_dado_do_escritorio_invalido"


def _dados_do_escritorio_validos(entrada: Entrada, saida: Saida) -> None:
    """Linha dos DADOS DO ESCRITÓRIO com texto de modelo ("(exemplo)", "00.000.000/0000-00", "[preencher]") ou CNPJ
    com dígito errado sai do bloco antes de qualquer uso (bloco do sistema, LINHA_DESCONFIANCA, conferência dos dados
    na resposta). Um evento para o painel por conversa (marca)."""
    conhecimento = entrada.conhecimento if isinstance(entrada.conhecimento, dict) else {}
    dados = str(conhecimento.get("dados_escritorio") or "")
    if not dados.strip():
        return
    ficam, fora = [], []
    for linha in dados.split("\n"):
        (fora if _dado_do_escritorio_invalido(linha) else ficam).append(linha)
    if not fora:
        return
    conhecimento["dados_escritorio"] = "\n".join(ficam).strip()
    if not entrada.fatos.get(MARCA_DADO_INVALIDO):
        _gravar_controle(saida, MARCA_DADO_INVALIDO, True)
        saida.eventos.append(_evento("dado_do_escritorio_invalido", "aviso", "cadastro",
                                     "Há dado do escritório com texto de exemplo ou CNPJ que não confere; ele não foi "
                                     "usado com o lead. Corrija em Dados do escritório.",
                                     linhas=[l.strip()[:120] for l in fora][:5]))


def _dado_do_escritorio_inventado(entrada: Entrada, textos: list[str], valores: dict[str, str]) -> bool:
    """A resposta traz "(exemplo)" ou um CNPJ que não está no cadastro válido (nem na fala do lead)."""
    tudo = "\n".join(textos)
    if re.search(r"(?i)\(exemplo\)", tudo):
        return True
    cnpjs = {re.sub(r"\D", "", c) for c in _CNPJ.findall(tudo)}
    if not cnpjs:
        return False
    cadastro = str((entrada.conhecimento or {}).get("dados_escritorio") or "") + " " + " ".join(valores.values())
    do_lead = " ".join(list(entrada.novas) + [str(m.get("texto") or "") for m in entrada.historico if m.get("autor") == "lead"])
    from app.cerebro.dados_do_escritorio import cnpj_valido

    validos = {re.sub(r"\D", "", c) for c in _CNPJ.findall(cadastro) if cnpj_valido(c)}
    validos |= {re.sub(r"\D", "", c) for c in _CNPJ.findall(do_lead)}
    return bool(cnpjs - validos)


def _guardas_do_catalogo(entrada: Entrada, produto: Any, saida: Saida, *, etapa: str, destino: str, textos: list[str],
                         papeis: dict[str, Any], acoes: list[str], marcas: list[str], regras: aa.Regras,
                         calculadora: bool, fatos_sistema: dict[str, Any] | None = None) -> list[_Guarda]:
    """Travas do motor sobre a resposta do agente do catálogo. Cada uma vale para qualquer escritório e age por uma
    CORRIJA; as "duras" (repetir um pedido já respondido) passam a conversa para a equipe se a IA insistir, as outras
    deixam a 2ª resposta seguir (nenhuma pausa o lead por paráfrase ou por um fato que o extrator não pegou)."""
    from app.cerebro import catalogo

    fatos = saida.fatos_depois
    guardas: list[_Guarda] = []
    if produto.contrato and (cpf := _cpf_valido_pedido_de_novo(entrada, fatos, textos)):
        guardas.append(cpf)
    if repetida := _resposta_repetida(entrada, saida, textos):
        guardas.append(repetida)
    if _endereco_do_lead_como_escritorio(textos, fatos, entrada.conhecimento):
        # Teste de 28/11 (BPC Idoso): "Nosso escritório fica na Avenida Paulista, nº 184, apto 12" era o endereço do
        # próprio lead, tirado dos dados do contrato.
        guardas.append(_Guarda("endereco_do_escritorio_errado",
                               "Você deu como endereço do ESCRITÓRIO o endereço do próprio lead (dos dados do contrato). "
                               "O endereço do escritório só pode vir dos DADOS DO ESCRITÓRIO, copiado exatamente; se lá "
                               "não houver endereço, diga que o atendimento é por aqui e mande o que houver (OAB, site).",
                               dura=True))
    if {"buscar_cep", "zapsign"} & set(acoes):
        do_lead = list(entrada.novas) + [m.get("texto") or "" for m in entrada.historico if m.get("autor") == "lead"]
        # O que o motor deu ao modelo como fonte (DADOS DO ESCRITÓRIO, FAQ, documentos, roteiro, fatos do sistema): o
        # endereço do escritório vindo dali não é inventado.
        fontes = [agente.montar_conhecimento(entrada.conhecimento), str(entrada.instrucoes.get(etapa) or "")]
        fontes += [str(v) for v in (entrada.fatos_sistema or {}).values() if isinstance(v, (str, int))]
        fontes += base_conhecimento.textos_da_base(entrada)      # trechos da base enviados neste turno
        if inventado := catalogo.endereco_sem_fonte(textos, {k: v for k, v in fatos.items() if not str(k).startswith("_")},
                                                    do_lead, fontes):
            guardas.append(_Guarda("endereco_sem_fonte",
                                   f"Não invente o endereço ('{inventado}'): use só o que está em DADOS JÁ INFORMADOS ou o "
                                   "que o lead escreveu. Se o sistema não achou o CEP, peça o endereço ao lead."))
    if _prazo_vencido_sem_o_sistema(produto, textos, fatos_sistema if fatos_sistema is not None else entrada.fatos_sistema):
        guardas.append(_Guarda("prazo_sem_o_sistema", ORIENTACAO_PRAZO_SEM_O_SISTEMA))     # leve: nunca pausa
    config = getattr(produto, "config", None) or {}
    valores = catalogo.valores_das_variaveis(entrada.agente, entrada.escritorio, entrada.honorarios, config)
    # Honorários por escrito valem em qualquer etapa (decisão do dono, 29/11); o que se barra é o número fora do card.
    if etapa in catalogo.PAPEIS_COM_HONORARIOS_TEXTO:
        # O card (entrada.honorarios e a transcrição do áudio) e o que o escritório escreveu (roteiro do papel e regras)
        # são a fonte; a fala do lead não é ("passa a 40%?").
        fontes = [str(entrada.honorarios or ""), str((config.get("conhecimento") or {}).get("honorarios") or ""),
                  str(entrada.instrucoes.get(etapa) or ""), str((config.get("catalogo") or {}).get("regras") or "")]
        fontes = [catalogo.preencher_variaveis(f, valores)[0] for f in fontes]
        if _percentual_fora_do_card(textos, fontes):
            guardas.append(_Guarda("percentual_fora_do_card", ORIENTACAO_PERCENTUAL_FORA_DO_CARD))
    if _dado_do_escritorio_inventado(entrada, textos, valores):
        guardas.append(_Guarda("dado_do_escritorio_de_modelo",
                               "Tire esse dado: use só os DADOS DO ESCRITÓRIO exatamente como estão."))
    if not destino:
        return guardas
    cfg_etapa = papeis.get(etapa) or {}
    cfg_destino = papeis.get(destino) or {}
    if faltam_portao := _faltam_no_portao(produto, destino, fatos, regras, calculadora, etapa):
        # Portão de fatos (B4): a troca é do código. A IA recebe o que falta perguntar e refaz sem a passagem.
        guardas.append(_Guarda("portao_de_fatos", _orientacao_do_portao(destino, faltam_portao)))
        saida.contexto.setdefault("portao_pediu", {"destino": destino, "faltam": list(faltam_portao)})
    # Pergunta do roteiro que o escritório exige antes de passar (config perguntar_antes_de_transferir): uma vez na conversa.
    marca = f"{etapa}>{destino}"
    faltam = [grupo for grupo in catalogo.perguntar_antes_de_transferir(cfg_etapa).get(destino, [])
              if not any(fatos.get(f) not in (None, "") for f in grupo)]
    if faltam and marca not in marcas:
        rotulos = "; ".join(aa.O_QUE_PERGUNTAR.get(g[0], g[0].replace("_", " ")) for g in faltam)
        guardas.append(_Guarda("perguntar_antes_de_transferir",
                               f"Antes de passar o lead adiante, faça a pergunta do roteiro sobre: {rotulos}. Deixe "
                               "transferir_para vazio nesta resposta e não use a frase de passagem. Se o lead já disse que "
                               "não sabe ou não lembra, aceite a resposta aproximada.", marca=marca))
    if outro := catalogo.frase_de_outro_destino(textos, destino, etapa, papeis):
        frase = cfg_destino.get("mensagem_troca")
        guardas.append(_Guarda("frase_de_outro_destino",
                               f"Você marcou transferir_para = \"{destino}\", mas escreveu a frase de passagem de \"{outro}\" "
                               f"(\"{papeis[outro]['mensagem_troca']}\"). "
                               + (f"Use a frase de \"{destino}\": \"{frase}\"" if frase else f"Tire a frase de \"{outro}\"")
                               + ", ou corrija transferir_para."))
    elif cfg_destino.get("exigir_frase_de_troca") and (frase := cfg_destino.get("mensagem_troca")) \
            and not catalogo.tem_frase(textos, frase):
        # Só com a opção ligada no destino: em alguns papéis quem diz a frase é o próprio agente de destino.
        guardas.append(_Guarda("frase_de_troca",
                               f"Ao passar o lead para \"{destino}\", envie exatamente esta frase: \"{frase}\". Se ainda "
                               "precisa confirmar alguma coisa com o lead, não transfira agora (deixe transferir_para vazio)."))
    if calculadora and etapa == "periododegraca" and destino != "desqualificado":
        cobertura = contexto.cobertura_na_data_do_acidente(fatos, regras)
        if cobertura and cobertura[0] == "fora" and not fatos.get("aposentado") == "sim":
            # Lote 2 do teste real (28/11): saiu da CLT "uns 25 anos atrás" e a IA perguntou do seguro 6 vezes e mandou
            # para a equipe; a conta já dizia "não coberta".
            guardas.append(_Guarda("periodo_fora_sem_desqualificar",
                                   "Pelos FATOS DO SISTEMA a pessoa NÃO estava coberta pelo INSS na data do acidente. Não "
                                   "pergunte mais datas nem seguro e não mande para a equipe: siga a regra do roteiro para "
                                   "\"não coberta pelas datas\" (desqualificar, com cuidado e acolhimento)."))
    if calculadora and etapa == "periododegraca" and destino == "desqualificado":
        cobertura = contexto.cobertura_na_data_do_acidente(fatos, regras)
        if cobertura and cobertura[0] == "dentro":
            # Texto neutro: o extrator do catálogo não tem aposentadoria nem advogado para o código conferir.
            guardas.append(_Guarda("periodo_coberto",
                                   "Pelos FATOS DO SISTEMA a pessoa estava coberta na data do acidente: só desqualifique "
                                   "por outro motivo do roteiro (aposentadoria, advogado no caso, sem sequela)."))
    return guardas


# Contratos assinados de 08/12 (revisão do dono): a frase de entrada do Contratos do BPC infantil ("me passa o nome
# completo do(a) seu(sua) filho(a)") foi a adultos que pedem para si, e os dados caíram nos campos da criança. Com o
# próprio beneficiário, o pedido vira "o seu nome completo" (vale para qualquer produto e para a fala da IA).
_PEDE_NOME_DO_FILHO = re.compile(r"o nome completo d(?:o\(a\) seu\(sua\) filho\(a\)|o seu filho|a sua filha|o filho|a filha|"
                                 r"a crian[çc]a)", re.I)


def _pedido_do_proprio(saida: Saida, mensagens: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from app.contrato.dados import idade_do_titular

    fatos = saida.fatos_depois
    idade = idade_do_titular(fatos)
    if str(fatos.get("beneficiario_relacao") or "") != "proprio" or (idade is not None and idade < 18):
        return mensagens
    trocou = False
    saida_msgs = []
    for m in mensagens:
        texto = str(m.get("texto") or "")
        if m.get("tipo") == "texto" and _PEDE_NOME_DO_FILHO.search(texto):
            m = {**m, "texto": _PEDE_NOME_DO_FILHO.sub("o seu nome completo", texto)}
            trocou = True
        saida_msgs.append(m)
    if trocou:
        saida.eventos.append(_evento("pedido_do_proprio", "info", "lawchat",
                                     "Quem recebe é o próprio lead: o pedido do nome da criança virou o nome dele."))
    return saida_msgs


# ------------------------------------------------- fala humana (teste do dono na Karina, 12/12: "muita cara de robô")
_FILHO_M = re.compile(r"\b(?:filho|menino|garoto)\b")
_FILHO_F = re.compile(r"\b(?:filha|menina|garota)\b")
_NEUTRO_M = ((r"\bfilho\(a\)", "filho"), (r"\bseu\(sua\)", "seu"), (r"\bdele\(a\)", "dele"), (r"\bele\(a\)", "ele"),
             (r"\bdo\(a\)", "do"), (r"\bo\(a\)", "o"), (r"\bao\(à\)", "ao"), (r"\b(\w+)o\(a\)", r"\1o"))
_NEUTRO_F = ((r"\bfilho\(a\)", "filha"), (r"\bseu\(sua\)", "sua"), (r"\bdele\(a\)", "dela"), (r"\bele\(a\)", "ela"),
             (r"\bdo\(a\)", "da"), (r"\bo\(a\)", "a"), (r"\bao\(à\)", "à"), (r"\b(\w+)o\(a\)", r"\1a"))


def _sem_genero_neutro(entrada: Entrada, saida: Saida, mensagens: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """"Me passa o nome completo do(a) seu(sua) filho(a)" depois de o lead dizer "meu filho" (teste do dono, 12/12):
    com o lead falando só de filho (ou só de filha), as formas "(a)" do roteiro viram a do filho certo."""
    if not any("(" in str(m.get("texto") or "") or _PEDE_NOME_DO_FILHO.search(str(m.get("texto") or ""))
               for m in mensagens if m.get("tipo") == "texto"):
        return mensagens
    if str(saida.fatos_depois.get("beneficiario_relacao") or "") not in ("filho", ""):
        return mensagens
    falas = normalizar_texto(" ".join([str(h.get("texto") or "") for h in entrada.historico if h.get("autor") == "lead"]
                                      + list(entrada.novas)))
    m, f = _FILHO_M.search(falas), _FILHO_F.search(falas)
    if not m and not f:
        return mensagens
    if m and f:
        # Simulação Karina (16/12): "é para o meu filho Miguel" e depois "minha filha de 12 anos" mora junto; o contrato
        # pediu "o nome completo da sua filha". A primeira menção é a resposta a "para quem é o benefício".
        f = None if m.start() < f.start() else f
        m = m if f is None else None
    trocas = _NEUTRO_M if m else _NEUTRO_F
    errado = re.compile(r"\bda sua filha\b" if m else r"\bdo seu filho\b", re.I)
    certo = "do seu filho" if m else "da sua filha"
    saida_msgs = []
    for msg in mensagens:
        texto = str(msg.get("texto") or "")
        if msg.get("tipo") == "texto" and _PEDE_NOME_DO_FILHO.search(texto) and errado.search(texto):
            msg = {**msg, "texto": errado.sub(certo, texto)}
            texto = msg["texto"]
        if msg.get("tipo") == "texto" and "(" in texto:
            for padrao, troca in trocas:
                texto = re.sub(padrao, lambda a, t=troca: (a.expand(t)[:1].upper() + a.expand(t)[1:])
                               if a.group(0)[:1].isupper() else a.expand(t), texto, flags=re.I)
            msg = {**msg, "texto": texto}
        saida_msgs.append(msg)
    return saida_msgs


_ECO_DE_DADO = re.compile(r"^(?:(?:otimo|perfeito|certo|beleza|show|anotado|anotei|entendi)[,.!]?\s*)?"
                          r"(?:obrigad[oa] (?:por|pel[oa]s?)|ja tenho|anotei|anotado|registrei|registrado)\b")


def _coleta_sem_eco(entrada: Entrada, saida: Saida, mensagens: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Coleta dos dados do contrato: um balão que só devolve o dado que o lead acabou de mandar ("Ótimo, já tenho o nome
    completo do seu filho: X.", "O Joao Vitor é brasileiro de Minas Gerais.", "Obrigado por informar os nomes...") antes
    da próxima pergunta sai (teste do dono, 12/12). O roteiro já confirma tudo no resumo final."""
    textos = [i for i, m in enumerate(mensagens) if m.get("tipo") == "texto"]
    if len(textos) < 2:
        return mensagens
    palavras_lead = {p for p in normalizar_texto(" ".join(entrada.novas)).split() if len(p) >= 3}
    tirar = set()
    for i, j in zip(textos, textos[1:]):
        eco, prox = str(mensagens[i].get("texto") or ""), str(mensagens[j].get("texto") or "")
        normal = normalizar_texto(eco)
        if "?" in eco or "?" not in prox or "\n" in eco.strip() or len(eco) > 140 or not normal:
            continue
        if re.search(r"\b(?:resumo|confer\w*|dados do contrato|link|assinatura)\b", normal):
            continue
        palavras = [p for p in normal.split() if len(p) >= 3]
        repete = palavras_lead and sum(p in palavras_lead for p in palavras) >= max(2, len(palavras_lead) // 2)
        if _ECO_DE_DADO.match(normal) or repete:
            tirar.add(i)
    if not tirar:
        return mensagens
    saida.eventos.append(_evento("eco_da_coleta_tirado", "info", "lawchat",
                                 "Balão que só repetia o dado que o lead mandou saiu da coleta.", baloes=len(tirar)))
    return [m for k, m in enumerate(mensagens) if k not in tirar]


_PEDE_EMAIL = re.compile(r"\be-?mail\b", re.I)
_EMAIL_JA_OPCIONAL = re.compile(r"\b(?:nao tiver|nao tem|obrigatori\w*|seguimos sem|pode deixar|alguem de confianca)\b")
TEXTO_EMAIL_OPCIONAL = "Se não tiver, pode deixar, não é obrigatório."


def _email_opcional(saida: Saida, mensagens: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Pedido do dono (12/12): o pedido do e-mail na coleta diz que não é obrigatório ("Agora, por favor, me informe seu
    e-mail para contato." saía seco). Vale para todo agente."""
    if saida.fatos_depois.get("email"):
        return mensagens
    for k in range(len(mensagens) - 1, -1, -1):
        m = mensagens[k]
        texto = str(m.get("texto") or "")
        if m.get("tipo") != "texto" or not _PEDE_EMAIL.search(texto):
            continue
        if _EMAIL_JA_OPCIONAL.search(normalizar_texto(texto)) or re.search(r"[\w.+-]+@[\w-]+\.", texto):
            return mensagens
        # 20/12 (b0a91e2e, 50134432, 8bb0e820): "E-mail: não informado" no resumo não é pedido, e a frase ia colada no
        # "Está tudo certo para eu gerar o contrato?".
        if (not any(_PEDE_EMAIL.search(f) and not re.search(r"(?i)^\s*e-?mail\s*:", f) for f in texto.split("\n"))
                or _RESUMO_DO_CONTRATO.search(texto) or _PERGUNTA_SE_GERA.search(normalizar_texto(texto))):
            return mensagens
        if not re.search(r"\?|\b(?:informe|passa|manda|envie|me fala)\b", normalizar_texto(texto) + texto):
            return mensagens
        novo = texto.rstrip()
        novo = f"{novo} {TEXTO_EMAIL_OPCIONAL}" if novo.endswith(("?", ".", "!")) else f"{novo}. {TEXTO_EMAIL_OPCIONAL}"
        return mensagens[:k] + [{**m, "texto": novo}] + mensagens[k + 1:]
    return mensagens


# Conferência de 13/12 (Coelho e17f7065): o Closer desqualificou o aposentado, o sistema pôs a entrada do encerramento
# e o resto da resposta era o bloco de vendas ("Quero te mostrar...", "✅ Renda extra...", "Essas vantagens fariam
# diferença?"). Na desqualificação, frase que vende sai; a explicação do motivo fica.
_VENDA_NA_DESQUALIFICACAO = re.compile(
    r"✅|(?i:quero te mostrar|vantage|fariam diferen|faz sentido pra|renda extra|retroativo|honor[aá]ri|"
    r"vale a pena fazer|pr[oó]xima etapa|seguir com a contrata|podemos seguir|posso te explicar|"
    r"podemos te ajudar|boas chances)")


_PEDE_O_NOME = re.compile(r"(?:o )?seu nome completo|o nome completo (?:do\(a\) seu\(sua\) filho\(a\)|d[eo] seu filho|da sua filha)",
                          re.I)
_JA_TENHO_O_DADO = re.compile(r"\bja (?:tenho|temos|esta|anotei|ficou|recebi)\b")
_NOME_POR_INTEIRO = re.compile(r"[^\W\d_]{2,}(?: [^\W\d_]{1,}){2,6}")


def _nome_dito_na_conversa(entrada: Entrada | None, fatos: dict[str, Any]) -> str:
    """20/12 (Baruffi de194bb3): o extrator falhou bem na resposta do nome e o nome inteiro ficou só na conversa. Vale a
    resposta escrita a "me diz seu nome?" com 3 palavras ou mais, que combine com o primeiro nome já anotado (ou, sem nome
    anotado, com as iniciais maiúsculas)."""
    primeiro = (normalizar_texto(str(fatos.get("nome") or "")).split() or [""])[0]
    perguntou = False
    for m in entrada.historico or [] if entrada is not None else []:
        texto = re.sub(r"\s+", " ", str(m.get("texto") or "")).strip(" .!")
        if m.get("autor") != "lead":
            perguntou = bool(re.search(r"\bseu nome\b[^?]*\?", normalizar_texto(texto) + ("?" if "?" in texto else "")))
            continue
        if perguntou and _NOME_POR_INTEIRO.fullmatch(texto):
            palavras = texto.split()
            if (normalizar_texto(palavras[0]) == primeiro) if primeiro else all(
                    p[0].isupper() or p.lower() in _PARTICULAS_DO_NOME for p in palavras):
                return texto
    return ""


PEDIDO_DO_RESUMO = "Posso te mostrar o resumo dos dados para você conferir?"


def _pedido_no_lugar_do_nome(saida: Saida, frase: str, entrada: Entrada | None) -> str:
    """20/12 (16 leads em 7 dias: Elson 0b4a93bd, Coelho 9e4924d0, Renata 624976e1, Baruffi de194bb3): o lead deu o nome
    completo no começo, aceitou o contrato e a frase fixa de entrada pedia "me informe seu nome completo" (às vezes logo
    depois de "já tenho seu nome completo"). Com o nome na ficha, devolve o próximo dado do roteiro ("o seu CPF"), que
    entra no lugar do nome; "" quando o nome ainda falta."""
    from app.contrato import dados as cdados

    if not _PEDE_O_NOME.search(frase):
        return ""
    fatos = saida.fatos_depois
    if re.search(r"filh", frase, re.I) and str(fatos.get("beneficiario_relacao") or "") != "proprio":
        # Entrada do BPC infantil (Elson 7e706c98: o nome já tinha vindo no RG da criança).
        tem_nome = len(str(fatos.get("nome_menor") or "").split()) >= 2
        return "o CPF do(a) seu(sua) filho(a)" if tem_nome and not cdados.cpf_valido(fatos.get("cpf_menor")) else ""
    nome = str(fatos.get("nome_completo") or "").strip() or _nome_dito_na_conversa(entrada, fatos)
    acidentado = _acidentado_que_nao_fala(fatos)
    if re.match(r"(?:meu|minha)s? ", normalizar_texto(str(fatos.get("acidentado_nome") or ""))):
        return ""                       # "meu pai", sem o nome: o nome da ficha pode ser o de quem fala
    if entrada is not None and not acidentado and not fatos.get("beneficiario_relacao") and _fala_do_acidente_de_um_parente(entrada):
        return ""                       # a entrada da coleta (_entrada_da_coleta) pede o nome de quem sofreu o acidente
    if _nome_sem_sobrenome(nome) or re.search(r"\d", nome) or (
            acidentado and normalizar_texto(nome).split()[0] != normalizar_texto(acidentado).split()[0]):
        return ""                       # sem sobrenome, ou o nome é de quem fala e o contrato é do acidentado
    if not fatos.get("nome_completo"):
        saida.fatos_novos.append({"chave": "nome_completo", "valor": nome, "trecho": nome, "fonte": "sistema"})
        fatos["nome_completo"] = nome
    if not cdados.cpf_valido(fatos.get("cpf")):
        return f"o CPF de {acidentado}" if acidentado else "o seu CPF"
    if not str(fatos.get("estado_civil") or "").strip():
        return f"o estado civil de {acidentado}" if acidentado else "o seu estado civil"
    obrigatorios = (entrada.obrigatorios_contrato if entrada is not None else None) or cdados.OBRIGATORIOS_PADRAO
    telefone = entrada.fatos_sistema.get("telefone") if entrada is not None else None
    _, erros = cdados.validar_dados(cdados.dados_dos_fatos(fatos), telefone, obrigatorios, fatos=fatos)
    return next((e.pedir for e in erros if e.campo not in ("telefone", "nome")), PEDIDO_DO_RESUMO)


def _com_o_proximo_dado(texto: str, pedido: str) -> str:
    """"Excelente! Por gentileza, me informe seu nome completo para..." com o pedido certo no lugar do nome."""
    if pedido != PEDIDO_DO_RESUMO:
        return _PEDE_O_NOME.sub(pedido, texto)
    return " ".join([f.strip() for f in _FRASE.findall(texto) if not _PEDE_O_NOME.search(f)] + [pedido])


def _com_frase_de_troca(saida: Saida, mensagens: list[dict[str, Any]], destino: str, papeis: dict[str, Any],
                        etapa: str, entrada: Entrada | None = None) -> list[dict[str, Any]]:
    """Passagem sem a frase de troca do destino: o motor põe a frase exata como ÚLTIMO balão (depois do texto de saída do
    roteiro, como "Pelas datas que você me passou..."; é a regra de passagem do motor: a mensagem de entrada fecha a
    resposta). O modelo omitia a frase em 4 de 10 passagens (rodada real de 25/11/2026), e o lead entrava na etapa nova
    sem o aviso que o roteiro manda. Vale por padrão para todo destino com `mensagem_troca`; `inserir_frase_de_troca:
    false` no papel de destino desliga (quando quem diz a frase é o próprio agente de destino)."""
    from app.cerebro import catalogo

    cfg = papeis.get(destino) or {}
    frase = str(cfg.get("mensagem_troca") or "").strip() if isinstance(cfg, dict) else ""
    if not frase or cfg.get("inserir_frase_de_troca") is False:
        return mensagens
    if destino == "desqualificado":
        # Pedido do dono (28/11, todos os produtos): o motivo é explicado, de forma humana, junto com a entrada do
        # encerramento. A entrada ("não vamos conseguir seguir...") vai PRIMEIRO e a explicação da IA vem logo depois.
        com_frase = [m for m in mensagens if m.get("tipo") == "texto" and catalogo.tem_frase([m.get("texto", "")], frase)]
        resto = []
        frase_normal = normalizar_texto(frase)
        for m in (m for m in mensagens if m not in com_frase):
            if m.get("tipo") != "texto":
                resto.append(m)
                continue
            # Pedaço da entrada copiado pela IA ("Analisei com atenção... não vamos conseguir seguir"): sai, a entrada
            # inteira já vai (teste com a IA real, 28/11: a entrada saiu duas vezes).
            ficam = [f for f in _FRASE.findall(m.get("texto") or "")
                     if not (len(normalizar_texto(f).strip()) >= 20 and normalizar_texto(f).strip() in frase_normal)
                     and not _VENDA_NA_DESQUALIFICACAO.search(f)]
            texto = "".join(ficam).strip()
            if texto:
                resto.append({**m, "texto": texto} if texto != str(m.get("texto") or "").strip() else m)
        if not com_frase:
            saida.eventos.append(_evento("frase_de_troca_inserida", "info", "lawchat",
                                         f"A IA passou para {destino} sem a frase de troca; o sistema incluiu a frase.",
                                         destino=destino, etapa=etapa))
        entrada_msgs = com_frase or formatador.formatar([{"tipo": "texto", "texto": frase}])
        # Na 1ª resposta, o vídeo e a saudação ("Olá! Me chamo Bia...") vêm antes da entrada do encerramento.
        corte = 0
        while corte < len(resto) and (resto[corte].get("tipo") != "texto" or (
                corte == 0 or resto[corte - 1].get("tipo") != "texto") and _SAUDACAO.match(
                    normalizar_texto(resto[corte].get("texto") or ""))):
            corte += 1
        if corte and resto[corte - 1].get("tipo") == "texto" and _SAUDACAO.match(normalizar_texto(resto[corte - 1]["texto"])):
            saudacao = resto[corte - 1]
            partes = _FRASE.findall(saudacao["texto"])
            so_saudacao = "".join(p for p in partes if _SAUDACAO.match(normalizar_texto(p)) or "me chamo" in normalizar_texto(p))
            resto_saudacao = "".join(p for p in partes if p not in so_saudacao).strip()
            if resto_saudacao and so_saudacao.strip():
                return (resto[:corte - 1] + [{**saudacao, "texto": so_saudacao.strip()}] + entrada_msgs
                        + [{**saudacao, "texto": resto_saudacao}] + resto[corte:])
        return resto[:corte] + entrada_msgs + resto[corte:]
    pedido = _pedido_no_lugar_do_nome(saida, frase, entrada) if destino == "contratos" else ""
    if pedido:
        frase = _com_o_proximo_dado(frase, pedido)
        saida.eventos.append(_evento("frase_de_troca_sem_o_nome", "info", "lawchat",
                                     "O nome completo já estava na ficha: a entrada da coleta pediu o próximo dado.",
                                     etapa=etapa, pedido=pedido))
        if any(m.get("tipo") == "texto" and _PEDE_O_NOME.search(str(m.get("texto") or ""))
               and not _JA_TENHO_O_DADO.search(normalizar_texto(str(m["texto"]))) for m in mensagens):
            # A própria IA escreveu a frase (ou pediu o nome com as palavras dela): troca no balão dela.
            return [{**m, "texto": _com_o_proximo_dado(m["texto"], pedido)}
                    if m.get("tipo") == "texto" and _PEDE_O_NOME.search(str(m.get("texto") or ""))
                    and not _JA_TENHO_O_DADO.search(normalizar_texto(str(m["texto"]))) else m for m in mensagens]
    if catalogo.tem_frase([m.get("texto", "") for m in mensagens if m.get("tipo") == "texto"], frase):
        return mensagens
    from app.cerebro.extrator import normalizar

    # A IA já fez a mesma pergunta da frase com outras palavras (revisão de 28/11: "me informe seu nome completo" duas
    # vezes): pôr a frase também pediria o mesmo dado duas vezes.
    perguntas_frase = [normalizar(q) for q in _PERGUNTA.findall(frase)] or [normalizar(frase)]
    perguntas_ia = [normalizar(q) for m in mensagens if m.get("tipo") == "texto" for q in _PERGUNTA.findall(m.get("texto") or "")]
    if perguntas_ia and any(difflib.SequenceMatcher(None, perguntas_ia[-1], p).ratio() > 0.75 for p in perguntas_frase):
        return mensagens
    # 14/12 (Paloma ce8324f9, Coelho cdd6f6dd): a IA já começou a coleta ("me informe seu nome completo...", "me informe
    # seu CPF", sem "?") e a frase de troca pedia o nome completo de novo no balão seguinte. Com a IA já pedindo um dado
    # do contrato, a frase não entra.
    ultimo_bruto = next((str(m.get("texto") or "") for m in reversed(mensagens) if m.get("tipo") == "texto"), "")
    ultimo = normalizar(ultimo_bruto)
    if destino == "contratos" and (_PEDE_DADO_DO_CONTRATO.search(ultimo)
                                   or ("?" in ultimo_bruto and _FALA_DE_DADO_DO_CONTRATO.search(ultimo))):
        saida.eventos.append(_evento("frase_de_troca_dispensada", "info", "lawchat",
                                     "A IA já pediu um dado do contrato; a frase de troca não foi incluída.",
                                     destino=destino, etapa=etapa))
        return mensagens
    saida.eventos.append(_evento("frase_de_troca_inserida", "info", "lawchat",
                                 f"A IA passou para {destino} sem a frase de troca; o sistema incluiu a frase.",
                                 destino=destino, etapa=etapa))
    acidentado = _acidentado_que_nao_fala(getattr(saida, "fatos_depois", None) or {})
    if destino == "contratos" and acidentado:
        # 14/12 (Coelho 1c0368e6): quem fala pelo acidentado recebia "me informe seu nome completo" e passava os dados
        # dela. No Auxílio-Acidente os dados do contrato são do acidentado.
        frase = re.sub(r"\bseu nome completo\b", f"o nome completo de {acidentado}", frase)
    frase_msgs = formatador.formatar([{"tipo": "texto", "texto": frase}])
    if _termina_pedindo_licenca(mensagens):
        # Teste do dono (30/11): "Posso te explicar como funciona o Salário-Maternidade?" e depois "Maravilha! Nós
        # podemos ajudar no seu caso.". A entrada vem antes da pergunta de licença, que fecha a resposta.
        return list(mensagens[:-1]) + frase_msgs + [mensagens[-1]]
    return list(mensagens) + frase_msgs


# Segundo nome comum, que sozinho não é sobrenome: "Rosemari Aparecida" (abc99b6a) e "Altair Luiz" (e60fae4a).
_SEGUNDO_NOME = frozenset("aparecida aparecido luiz luis jose maria antonio carlos paulo roberto fernando henrique eduardo "
                          "cristina regina helena cesar ricardo marcos pedro joao ana lucia francisco alberto fatima socorro "
                          "gracas".split())
_PEDE_O_PROPRIO_NOME = re.compile(r"\b(?:o )?seu nome completo\b", re.I)
_DIZ_QUE_JA_TEM_O_NOME = re.compile(r"\bja tenho (?:\w+ )?nome\b|\bnome (?:completo )?ja esta\b")
# O verbo do pedido ("me informe seu nome completo"): só citar o dado ("já tenho seu nome completo") não é pedir.
_PEDIDO_DE_DADO = re.compile(r"\b(?:informe|informar|informa|passa|passar|passe|manda|mandar|mande|envie|enviar|envia|fala|diga|"
                             r"preciso d[oae]s?|qual)\b")
PEDE_NOME_COM_SOBRENOME = "Me passa o seu nome completo, com o sobrenome, como está no documento?"


def _nome_sem_sobrenome(nome: Any) -> bool:
    palavras = normalizar_texto(str(nome or "")).split()
    return len(palavras) < 2 or (len(palavras) == 2 and palavras[1] in _SEGUNDO_NOME)


_ACIDENTE_DE_UM_PARENTE = re.compile(
    r"\b(?:meu|minha) (?:mae|pai|filh[oa]|marido|esposo|esposa|sogr[oa]|irma|irmao|sobrinh[oa]|tia|tio|companheir[oa])"
    r" (?:\w+ ){0,2}(?:sofreu|caiu|se acidentou|acidentou|teve um acidente)\b")


def _fala_do_acidente_de_um_parente(entrada: Entrada) -> bool:
    falas = normalizar_texto(" ".join([str(m.get("texto") or "") for m in entrada.historico or [] if m.get("autor") == "lead"]
                                      + [str(t or "") for t in entrada.novas]))
    return bool(_ACIDENTE_DE_UM_PARENTE.search(falas))


def _entrada_da_coleta(entrada: Entrada, saida: Saida, mensagens: list[dict[str, Any]], produto: Any) -> list[dict[str, Any]]:
    """A resposta que abre a coleta do contrato termina pedindo um dado que falta (20/12). "Já tenho seu nome completo para
    darmos continuidade à formalização." saía sem pergunta e a conversa parava (289c334c, ad23a252, 635502da, abc99b6a,
    5e0389be, b25aa6e2, b7211b26); e a frase fixa pedia o nome a quem já tinha dado (75d656ae, cbaa4abe) ou o de quem
    fala no lugar do acidentado (dddb41aa)."""
    fatos = saida.fatos_depois
    if mensagens and mensagens[-1].get("tipo") == "midia":
        return mensagens
    auxilio = _familia(produto) == "auxilio_acidente"
    outro = _acidentado_que_nao_fala(fatos) if auxilio else ""
    do_parente = auxilio and not outro and _fala_do_acidente_de_um_parente(entrada)
    proprio = not do_parente and ((auxilio and not outro) or str(fatos.get("beneficiario_relacao") or "") == "proprio")
    nome_certo = bool(fatos.get("nome_completo")) and not _nome_sem_sobrenome(fatos.get("nome_completo"))
    if do_parente:
        mensagens = [{**m, "texto": _PEDE_O_PROPRIO_NOME.sub("o nome completo de quem sofreu o acidente", str(m["texto"]))}
                     if m.get("tipo") == "texto" else m for m in mensagens]
    elif proprio and nome_certo:
        ficam = [m for m in _sem_frases(mensagens, lambda f: bool(_PEDE_O_PROPRIO_NOME.search(f)) and (
            "?" in f or bool(_PEDIDO_DE_DADO.search(normalizar_texto(f)))))
                 if m.get("tipo") != "texto" or normalizar_texto(str(m.get("texto") or "")).strip(" !.") != "excelente"]
        if ficam != mensagens:
            mensagens = ficam
            saida.eventos.append(_evento("nome_ja_dado_na_coleta", "info", "lawchat",
                                         "O nome completo já estava na ficha: a coleta começou pelo próximo dado."))
    if proprio and not nome_certo:
        mensagens = _sem_frases(mensagens, lambda f: bool(_DIZ_QUE_JA_TEM_O_NOME.search(normalizar_texto(f))))
    if _resposta_pede_algo(mensagens) or any(
            _PEDIDO_DE_DADO.search(normalizar_texto(str(m.get("texto") or ""))) for m in mensagens):
        return mensagens
    if proprio and not nome_certo:
        pergunta = PEDE_NOME_COM_SOBRENOME
    else:
        pergunta = _pergunta_de_reserva(entrada, saida, True, bool(mensagens), produto, "contratos", mensagens)
    if not pergunta:
        return mensagens
    saida.eventos.append(_evento("coleta_aberta_com_pedido", "info", "lawchat",
                                 "A abertura da coleta não pedia nenhum dado: foi o próximo que falta.", pergunta=pergunta[:200]))
    return list(mensagens) + formatador.formatar([{"tipo": "texto", "texto": pergunta}])


_NOME_DO_BENEFICIO = {"auxilio_acidente": "o Auxílio-Acidente", "salario_maternidade": "o Salário-Maternidade",
                      "bpc_infantil": "o BPC", "bpc_idoso": "o BPC", "bpc_geral": "o BPC"}


def _passagem_com_pergunta(saida: Saida, mensagens: list[dict[str, Any]], produto: Any, etapa: str) -> list[dict[str, Any]]:
    """Passagem para o Closer que termina sem pergunta ("Sou a Michelle..." + "Maravilha! Nós podemos te ajudar no seu
    caso."): o lead não tinha o que responder e a conversa parou (Viana 97ead8fd e Gasparotto 94349c47, 16/12). O motor
    fecha com a licença do roteiro, como nas passagens que deram certo."""
    textos = [str(m.get("texto") or "") for m in mensagens if m.get("tipo") == "texto"]
    if not textos or any("?" in t for t in textos):
        return mensagens
    if any(m.get("tipo") == "midia" for m in mensagens):
        # Passagem com áudio/vídeo (o "explicando" do roteiro): a mídia já é o que o lead tem para ouvir e responder;
        # "Posso te explicar como funciona...?" depois do áudio que explica soaria repetido. (Regra de 16/12 apagada
        # sem querer no 5457672; voltou em 18/12, depois de 24 leads receberem a pergunta junto do áudio.)
        return mensagens
    beneficio = _NOME_DO_BENEFICIO.get(_familia(produto), "o benefício")
    saida.eventos.append(_evento("passagem_sem_pergunta", "info", "lawchat",
                                 "A passagem para o Closer terminava sem pergunta: o sistema incluiu a licença do roteiro.",
                                 etapa=etapa))
    return list(mensagens) + [{"tipo": "texto", "texto": f"Posso te explicar como funciona {beneficio}?"}]


def _termina_pedindo_licenca(mensagens: list[dict[str, Any]]) -> bool:
    """A resposta fecha com a pergunta de licença do roteiro ("Posso te explicar como funciona...?")."""
    if not mensagens or mensagens[-1].get("tipo") != "texto":
        return False
    perguntas = [normalizar_texto(q) for q in _PERGUNTA.findall(str(mensagens[-1].get("texto") or ""))]
    return bool(perguntas) and bool(re.search(r"\b(?:posso (?:te |lhe )?(?:explicar|mostrar)|quer que eu (?:te )?"
                                              r"(?:explique|mostre))\b", perguntas[-1]))


ORIENTACAO_RESUMO_COM_PENDENTE = ("O último resumo dos dados que você mostrou tem campo \"pendente\": não gere o "
                                  "contrato ainda (deixe ferramenta vazia). Se ainda falta algum dado que o lead não "
                                  "deu, peça (um de cada vez); se ele já deu todos depois do resumo, mostre AGORA o resumo "
                                  "completo de novo, sem \"pendente\", e pergunte se está tudo certo para gerar.")
TEXTO_DO_RESUMO_COM_PENDENTE = ("Antes de gerar o contrato, ainda faltam alguns dados que ficaram pendentes no resumo. "
                                "Vou te pedir um de cada vez, tudo bem?")
_PENDENTE = re.compile(r":\s*pendente\b", re.I)


def _resumo_com_pendente(entrada: Entrada) -> bool:
    """O último resumo dos dados que a IA mostrou (a fala com mais linhas "Campo: valor") tem campo "pendente"."""
    for m in reversed(entrada.historico or []):
        if m.get("autor") not in ("você", "ia"):
            continue
        texto = str(m.get("texto") or "")
        if texto.count(":") >= 4:
            return bool(_PENDENTE.search(texto))
    return False


def _acidentado_que_nao_fala(fatos: dict[str, Any]) -> str:
    """O nome do acidentado quando é outra pessoa (não quem escreve: 14/12, ce8324f9 tinha o próprio lead ali)."""
    acidentado = str(fatos.get("acidentado_nome") or "").strip()
    primeiro = (normalizar_texto(acidentado).split() or [""])[0]
    quem_fala = (normalizar_texto(str(fatos.get("nome") or "")).split() or [""])[0]
    if len(primeiro) < 3 or primeiro in ("eu", "meu", "minha", "meus", "minhas", "proprio", "propria") or primeiro == quem_fala:
        return ""
    return acidentado


_MAIS_DE_UM_ACIDENTADO = re.compile(r"\b(?:os dois|as duas|dois filhos|duas filhas|meus dois|minhas duas|ambos|"
                                    r"cada um|dois meninos|duas meninas|os meninos|meus filhos)\b")


def _linha_titular_do_aa(entrada: Entrada, produto: Any, saida: Saida) -> str | None:
    """14/12 (Coelho 1c0368e6, pedido do dono): a mãe falava pelos dois filhos adultos acidentados e o contrato começou
    com o nome, o CPF e o estado civil DELA, com os dois casos numa ficha só ("Eles não moram comigo, cada um tem sua
    casa"). A regra fala_por_outro_aa tinha sido calada (aviso repetido) bem na coleta. No Auxílio-Acidente o titular do
    contrato é sempre o acidentado; com dois acidentados, um caso e um contrato por vez. Linha fixa da coleta."""
    if _familia(produto) != "auxilio_acidente":
        return None
    acidentado = _acidentado_que_nao_fala(saida.fatos_depois)
    if not acidentado:
        return None
    linha = (f"TITULAR DO CONTRATO (sistema): quem vai receber é o acidentado ({acidentado}), adulto. O contrato é no "
             "nome dele e TODOS os dados da coleta (nome completo, CPF, estado civil, RG, endereço, e-mail) são DELE, "
             "nunca de quem está falando por ele: diga sempre de quem é o dado (\"o CPF do "
             f"{acidentado.split()[0]}\", \"o endereço dele\"). Dado de quem fala que já foi anotado não vale para o "
             "contrato: refaça o pedido com os dados do acidentado.")
    falas = " ".join([str(m.get("texto") or "") for m in entrada.historico or [] if m.get("autor") == "lead"]
                     + [str(t or "") for t in entrada.novas])
    if _MAIS_DE_UM_ACIDENTADO.search(normalizar_texto(falas)):
        linha += (" Mais de um acidentado: um caso e um contrato por vez. Faça agora só o contrato de um deles e diga uma "
                  "vez que o do outro vem logo depois, com contrato próprio (cada um tem a sua casa e os seus dados).")
    return linha


def _linha_dados_que_faltam(entrada: Entrada, saida: Saida) -> str | None:
    """Linha do conteúdo no papel Contratos: os obrigatórios do contrato (do modelo ZapSign do agente, ou o padrão) que
    ainda faltam ou estão inválidos, pela mesma conferência da geração do contrato."""
    from app.contrato import dados as cdados

    _, erros = cdados.validar_dados(cdados.dados_dos_fatos(saida.fatos_depois), entrada.fatos_sistema.get("telefone"),
                                    entrada.obrigatorios_contrato or cdados.OBRIGATORIOS_PADRAO, fatos=saida.fatos_depois)
    profissao = _linha_da_profissao(saida.fatos_depois, erros)
    nome = cdados.dados_dos_fatos(saida.fatos_depois).get("nome")
    if nome and _nome_sem_sobrenome(nome) and not any(
            "sobrenome" in normalizar_texto(str(m.get("texto") or "")) for m in entrada.historico or []
            if m.get("autor") != "lead"):
        profissao += (f" O nome anotado ({nome}) parece estar sem o sobrenome: pergunte uma vez o nome completo, com o "
                      "sobrenome, como está no documento.")
    if not erros:
        return ("DADOS DO CONTRATO QUE FALTAM (sistema): nenhum obrigatório; siga o roteiro (os opcionais que faltarem e "
                "o resumo final)." + profissao)
    return ("DADOS DO CONTRATO QUE FALTAM (sistema): "
            + ", ".join(dict.fromkeys(ROTULO_DO_CAMPO.get(e.campo, e.campo) for e in erros)) + "." + profissao)


def _linha_da_profissao(fatos: dict[str, Any], erros: list[Any]) -> str:
    """A profissão vai no contrato (variável Profissão do modelo padrão), mas o roteiro do Contratos não a pedia: sem ela,
    o contrato saía com "Não informado" (16/12: 126 de 145 contratos em 14 dias). Já dita (no SDR ou aqui), entra no
    resumo; faltando, a IA pede antes do resumo, sem travar ("do lar" e "faço bico" valem como desempregado).
    Apagada sem querer no 5457672 (25 min depois de entrar); voltou em 18/12."""
    if any(getattr(e, "campo", None) == "profissao" for e in erros):
        return ""                                   # o modelo exige: já está na lista acima
    if str(fatos.get("profissao") or "").strip():
        return f" Profissão já informada ({fatos['profissao']}): não pergunte de novo e ponha no resumo."
    return (" Profissão ainda não informada: pergunte a profissão (o que trabalha hoje) antes do resumo; se não "
            "trabalha, \"desempregado\" ou \"do lar\" valem. Ponha a profissão no resumo.")


def _variaveis_sem_valor(entrada: Entrada, saida: Saida, etapa: str, faltam: list[str], sem_uso: Any = None) -> None:
    """Variável {{X}} sem valor no cadastro: a linha dela saiu do texto e fica um evento de cadastro, uma vez por
    variável na conversa (marca). As que o escritório marcou como "Não tenho" (Dados do escritório) não contam."""
    if isinstance(sem_uso, list):
        faltam = [v for v in faltam if v not in {str(x) for x in sem_uso}]
    if not faltam:
        return
    vistos = [str(v) for v in (entrada.fatos.get(MARCA_VARIAVEIS_SEM_VALOR) or []) if v]
    novos = [v for v in faltam if v not in vistos]
    for nome in novos:
        saida.eventos.append(_evento("variavel_sem_valor", "aviso", "cadastro",
                                     f"Campo {{{{{nome}}}}} sem valor: a linha que o usa saiu do texto enviado à IA. "
                                     "Preencha em Dados do seu escritório.", variavel=nome, etapa=etapa))
    _gravar_marca(saida, MARCA_VARIAVEIS_SEM_VALOR, vistos, novos)


# Só licença para seguir ("Podemos iniciar a coleta?", "Faz sentido?"). Pedido de dado no formato de pergunta ("Pode me
# passar o nome completo?", "Quer me mandar a foto?") não é: no piloto de 28/11 ele segurou a troca à toa.
_PERGUNTA_DE_SIM = re.compile(r"^(?:\w+ )?(?:(?:podemos|vamos|quer|gostaria de|deseja) (?:seguir|iniciar|comecar|continuar|"
                              r"prosseguir|avancar|fechar)|posso (?:te |lhe )?(?:explicar|mostrar|seguir)|faz sentido|"
                              r"conseguiu entender|ficou claro|tudo bem|topa|bora|seguimos)\b|\b(?:tudo bem|pode ser|"
                              r"podemos seguir|podemos iniciar|podemos comecar|faz sentido)$")


def _espera_um_sim(mensagens: list[dict[str, Any]]) -> bool:
    """A última pergunta da resposta pede um sim ou não para seguir ("Podemos iniciar a coleta dos seus dados?")."""
    from app.cerebro.extrator import normalizar

    perguntas = [normalizar(q) for m in mensagens if m.get("tipo") == "texto" for q in _PERGUNTA.findall(m.get("texto") or "")]
    return bool(perguntas) and bool(_PERGUNTA_DE_SIM.search(perguntas[-1]))


_LEAD_DESISTIU = re.compile(r"\b(?:deix\w* (?:quieto|pra la|para la|de lado)|esquece|desisti|desisto|"
                            r"nao quero mais|vou desistir|nao vou (?:querer|fazer|continuar|seguir)|"
                            r"(?:ele|ela) que se vir\w*|que (?:ele|ela) se vir\w*)\b")


def _segurar_transferencia(entrada: Entrada, saida: Saida, destino: str, mensagens: list[dict[str, Any]],
                           papeis: dict[str, Any], etapa: str) -> str:
    """Passagem sem a frase de troca do destino e com uma pergunta do papel atual em aberto: a troca espera um turno
    (a resposta à pergunta é do papel atual: "nunca trabalhei de carteira" caía no período de graça e não no
    desqualificado). Uma vez seguida por destino; na seguinte passa. A frase não é acrescentada: o roteiro de origem
    pode não mandar dizê-la."""
    from app.cerebro import catalogo

    adiada = str(entrada.fatos.get(MARCA_ADIADA) or "")
    textos = [m.get("texto", "") for m in mensagens if m["tipo"] == "texto"]
    frase = (papeis.get(destino) or {}).get("mensagem_troca") if destino else None
    # A pergunta em aberto é a licença do roteiro para a passagem ("Posso te explicar como funciona...?"): a resposta é
    # do destino (o Closer explica com o áudio). Segurar fazia o SDR explicar por texto no turno seguinte (teste do
    # dono, 30/11).
    if destino and frase and not catalogo.tem_frase(textos, frase) and any("?" in t for t in textos) \
            and not _termina_pedindo_licenca(mensagens):
        if adiada != destino:
            _gravar_controle(saida, MARCA_ADIADA, destino)
            saida.eventos.append(_evento("transferencia_adiada_pergunta_aberta", "info", "lawchat",
                                         f"Passagem para {destino} adiada: a resposta tem pergunta em aberto e não tem a "
                                         "frase de troca.", destino=destino, etapa=etapa))
            return ""
        saida.eventos.append(_evento("transferencia_sem_frase", "info", "lawchat",
                                     f"Passagem para {destino} sem a frase de troca (já adiada uma vez).", destino=destino))
    if adiada:
        _gravar_controle(saida, MARCA_ADIADA, "")
    return destino


def _gravar_controle(saida: Saida, chave: str, valor: Any) -> None:
    saida.fatos_novos.append({"chave": chave, "valor": valor, "trecho": "(trava do motor)", "fonte": "sistema"})
    saida.fatos_depois[chave] = valor


def _correcao_repetida(entrada: Entrada, saida: Saida) -> list[str] | None:
    """Campos da correção que o zapsign pediria de novo, se ela já foi pedida na conversa e o lead não trouxe nenhum
    dado do contrato neste turno. None = pode chamar (dados certos, correção nova ou dado novo para conferir)."""
    from app.cerebro.extrator import normalizar
    from app.contrato import dados as cdados

    # Os obrigatórios do modelo do agente, como na ação gerar_contrato: com o padrão, um modelo que exige e-mail não
    # achava erro, o laço do lead sem e-mail seguia mudo ("vou gerar seu contrato" a cada turno, sem link nem equipe).
    _, erros = cdados.validar_dados(cdados.dados_dos_fatos(saida.fatos_depois), entrada.fatos_sistema.get("telefone"),
                                    entrada.obrigatorios_contrato or cdados.OBRIGATORIOS_PADRAO, fatos=saida.fatos_depois)
    if not erros:
        return None
    pedido = normalizar(cdados.pedir_correcao(erros))
    ja_pedido = any(pedido in normalizar(m.get("texto") or "") for m in entrada.historico if m.get("autor") != "lead")
    do_contrato = set(cdados.CAMPOS.values()) | {"nome"}
    dado_novo = any(f.get("chave") in do_contrato for f in saida.fatos_novos)
    return [e.campo for e in erros] if ja_pedido and not dado_novo else None


def _com_comeco_da_conversa(sistema: str, entrada: Entrada) -> str:
    """Fim do sistema, como no n8n: a ficha do começo da conversa e as antigas que ainda não entraram nela."""
    from app import memoria

    bloco = memoria.bloco_comeco_da_conversa(entrada.comeco_conversa)
    return f"{sistema}\n\n---\n\n{bloco}" if bloco else sistema


def _falha(saida: Saida, onde: str, erro: ErroModelo) -> Saida:
    """A IA falhou: não inventa resposta. Fica em silêncio e avisa a equipe."""
    responsavel = "cliente" if erro.motivo in ("chave_recusada", "sem_credito", "sem_permissao") else "provedor"
    saida.situacao, saida.motivo = "erro", f"{onde}:{erro.motivo}"
    saida.mensagens = []
    saida.eventos.append(_evento(
        "ia_nao_respondeu", "critico", responsavel,
        f"Falha no {onde}: {erro.motivo}. O lead ficou sem resposta.", detalhe=erro.detalhe,
    ))
    return saida


# ---------------------------------------------------------------------------- auditoria dos tickets (cat. 19, 20, 23)
MODOS_DE_DESQUALIFICAR = ("desqualificar", "analise_manual")


def _opcao_do_agente(config: dict[str, Any] | None, chave: str) -> Any:
    """Opção do agente: no topo da config (sobrevive à sincronização do produto, que troca o bloco "catalogo" inteiro)
    ou, como reserva, em config.catalogo."""
    config = config or {}
    if chave in config:
        return config.get(chave)
    return (config.get("catalogo") or {}).get(chave)


def desqualificar_modo(config: dict[str, Any] | None) -> str:
    """"desqualificar" (padrão: o papel Desqualificado encerra com a negativa) ou "analise_manual" (a IA não nega: passa
    para a equipe analisar, desliga neste lead e avisa)."""
    modo = str(_opcao_do_agente(config, "desqualificar_modo") or "").strip().lower()
    return modo if modo in MODOS_DE_DESQUALIFICAR else "desqualificar"


def pedir_pessoa_na_segunda(config: dict[str, Any] | None) -> bool:
    """O 1º pedido de pessoa fica com a IA (ela tenta resolver); só o 2º pausa. Padrão: ligado."""
    return _opcao_do_agente(config, "pedir_pessoa_na_segunda") is not False


# 11/12 (varredura da noite, lead 4dd09b42): desqualificado por "aposentadoria" que o lead não tinha; ele disse "Não
# recebo" e a IA seguiu perguntando a renda dentro do Desqualificado, sem voltar ao SDR.
_LEAD_DESMENTE = re.compile(r"^(?:nao|nunca|errado|mudou|na verdade)\b|\bnao (?:recebo|tenho|sou|e isso|foi isso|"
                            r"estou)\b|\b(?:voce|vc) (?:entendeu|entendeu errado)\b|\bnao e bem assim\b")
LINHA_DESQUALIFICADO_DESMENTIDO = (
    "Se o que o lead acabou de dizer desfaz o motivo da desqualificação (ex.: disse que não recebe o benefício que se "
    "achou que recebia, ou que a informação mudou), passe para o SDR (transferir_para sdr) e retome a qualificação de "
    "onde parou; não siga qualificando aqui no Desqualificado. Se não desfaz, siga o roteiro do Desqualificado.")


def permitir_volta_sdr(config: dict[str, Any] | None) -> bool:
    """O Desqualificado pode devolver o lead ao SDR (uma vez) quando uma informação muda. Padrão: pode."""
    return _opcao_do_agente(config, "permitir_volta_sdr") is not False


def _desqualificado_em_analise(entrada: Entrada, saida: Saida, etapa: str) -> Saida:
    saida.etapa_depois = etapa
    saida.estado_lead, saida.motivo_estado = "pausado", "analise_manual:desqualificacao"
    saida.motivo = saida.motivo_estado
    saida.mensagens = _fixa(entrada, "analise_manual")
    motivo = saida.contexto.get("motivo_desqualificacao")
    saida.eventos.append(_evento("analise_manual", "aviso", "lawchat",
                                 "A IA ia desqualificar o lead; pela opção do escritório o caso foi para a equipe "
                                 "analisar, sem negativa ao lead.", causa="desqualificacao", etapa=etapa,
                                 motivo_desqualificacao=motivo))
    return saida


def _desqualificacao_esquecida(entrada: Entrada, produto: Any, saida: Saida, etapa: str, destino: str,
                               destinos: list[str]) -> str | None:
    """Cat. 20. Orientação (CORRIJA) quando os fatos já desqualificam o caso e a IA não escolheu desqualificar. Uma vez
    passado à equipe por esse motivo, o mesmo fato não volta a disparar (a equipe já decidiu)."""
    from app.cerebro import catalogo

    if etapa == "desqualificado" or destino == "desqualificado" or "desqualificado" not in destinos \
            or not corrigir_desqualificacao_esquecida(getattr(produto, "config", {})):
        return None
    if saida.contexto.get("desqualificacao_no_closer") == "confirmar":
        return None          # neste turno o Closer foi orientado a confirmar o dado antes (não a desqualificar já)
    motivo = catalogo.motivo_de_desqualificar(getattr(produto, "config", {}), saida.fatos_depois)
    if not motivo or entrada.fatos.get(MARCA_DESQ_ESQUECIDA) == motivo[0]:
        return None
    return (f"Pelo que o lead disse ({motivo[0]} = {motivo[1]}), o caso se encaixa na desqualificação do roteiro. "
            "Marque transferir_para = \"desqualificado\" e siga a regra de desqualificação. Se o lead corrigiu essa "
            "informação na conversa, siga o roteiro e confirme com ele o dado certo.")


def _desqualificacao_insistida(produto: Any, saida: Saida, etapa: str) -> None:
    from app.cerebro import catalogo

    motivo = catalogo.motivo_de_desqualificar(getattr(produto, "config", {}), saida.fatos_depois) or ("?", None)
    _gravar_controle(saida, MARCA_DESQ_ESQUECIDA, motivo[0])
    saida.eventos.append(_evento("desqualificacao_esquecida", "aviso", "lawchat",
                                 f"O lead disse algo que desqualifica o caso ({motivo[0]} = {motivo[1]}), mas a IA não "
                                 "desqualificou nem depois da correção. A conversa seguiu; vale a equipe conferir.",
                                 fato=motivo[0], valor=motivo[1], etapa=etapa))


# Closer que ouve um motivo de desqualificação novo (com o portão de fatos desligado, nada no código desqualifica e a
# IA do Closer seguia vendendo para quem disse "sou aposentado" ou "já tenho advogado nesse caso"). Dois turnos:
#   1. o extrator gravou neste turno um fato que desqualifica: a IA confirma uma vez, com uma pergunta curta;
#   2. no turno seguinte, com o fato ainda valendo: se o lead confirmou, desqualifica; se corrigiu, segue o roteiro.
ORIENTACAO_FECHAMENTO_FUTURO = (
    "Pelos fatos, o beneficiário tem 63 ou 64 anos: no BPC isso nunca desqualifica. Sem doença ou limitação, é "
    "fechamento futuro: deixe transferir_para vazio, marque notificacao = \"analise_humana\" e diga que o caso fica "
    "separado com a equipe para dar entrada quando completar 65 anos. Com doença ou limitação, siga o roteiro de pessoa "
    "com deficiência.")
# BPC Idoso P11: os meses até os 65 vêm calculados pelo sistema (a IA errava a conta); a IA só copia.
ORIENTACAO_MESES_PARA_65 = (" Faltam {meses_para_65} {palavra} para os 65 anos (conta do sistema): se falar do tempo, "
                            "copie \"Faltam só {meses_para_65} {palavra}!\" e não faça outra conta.")
# beneficio_parado (BPC P04) fica de fora: benefício cortado não desqualifica.
_JA_DESQUALIFICA_NO_BPC = {"recebe_beneficio": ("bpc", "aposentadoria", "pensao_morte"), "tem_advogado_no_caso": ("sim",)}


def _orientacao_fechamento_futuro(meses_para_65: int | None) -> str:
    if not meses_para_65:
        return ORIENTACAO_FECHAMENTO_FUTURO
    return ORIENTACAO_FECHAMENTO_FUTURO + ORIENTACAO_MESES_PARA_65.format(
        meses_para_65=meses_para_65, palavra="mês" if meses_para_65 == 1 else "meses")


def _fechamento_futuro_bpc(produto: Any, fatos: dict[str, Any]) -> bool:
    """BPC, beneficiário com 63 ou 64 anos e nenhum outro motivo de desqualificar (já recebe benefício, advogado). Os
    motivos passam por catalogo.motivo_vale: atrasados do BPC, advogado que o lead quer trocar e benefício ainda sem dono
    certo não contam."""
    from app.cerebro import catalogo

    config = getattr(produto, "config", {}) or {}
    if not _e_bpc(catalogo.familia_do_produto(config)):
        return False
    try:
        idade = int(str(fatos.get("beneficiario_idade") or "").strip())
    except ValueError:
        return False
    if idade not in (63, 64):
        return False
    return not any(str(fatos.get(chave) or "").strip().lower() in valores
                   and catalogo.motivo_vale(config, chave, fatos.get(chave), fatos)
                   for chave, valores in _JA_DESQUALIFICA_NO_BPC.items())


# Salário-Maternidade: gestante (ainda não teve o bebê) nunca é desqualificada de imediato nem vai para o Período de
# Graça. Só desqualifica com advogado cuidando deste pedido, se for concursada/estatutária (regime próprio) ou se
# tem carteira ativa (a empresa paga a licença; o roteiro só passa adiante se houver uma 2ª renda comprovável).
ORIENTACAO_GESTANTE = (
    "Pelos fatos, ela ainda está grávida (gestante): gestante nunca é desqualificada de imediato e nunca vai para o "
    "Período de Graça. Só desqualifique se ela tiver advogado cuidando deste pedido, se for concursada/estatutária ou se tem carteira "
    "assinada ativa sem outra renda (a empresa paga a licença). "
    "Deixe transferir_para vazio e siga o roteiro de gestante.")
_JA_DESQUALIFICA_GESTANTE = {"tem_advogado_no_caso": ("sim",), "categoria": ("estatutaria", "clt_ativa")}


def _gestante_sem_motivo(produto: Any, fatos: dict[str, Any]) -> bool:
    """Salário-Maternidade, situacao = gestante e nenhum motivo da lista dela (advogado no pedido, estatutária)."""
    from app.cerebro import catalogo

    if catalogo.familia_do_produto(getattr(produto, "config", {}) or {}) != "salario_maternidade":
        return False
    if str(fatos.get("situacao") or "").strip().lower() != "gestante":
        return False
    return not any(str(fatos.get(chave) or "").strip().lower() in valores
                   for chave, valores in _JA_DESQUALIFICA_GESTANTE.items())


MARCA_DESQ_A_CONFIRMAR = "_desqualificacao_a_confirmar"   # fato que desqualifica dito no Closer, à espera da confirmação
ROTULO_DO_MOTIVO = {"aposentado": "que já é aposentado(a)",
                    "aposentadoria_pedida": "que já deu entrada na aposentadoria e está esperando sair", "tem_advogado_no_caso": "que já tem advogado cuidando deste caso",
                    "sequela": "que não ficou com sequela", "vinculo_na_data": "a situação de trabalho na data do acidente",
                    "documentos_rurais": "que não tem documento do trabalho rural",
                    "ja_recebe_auxilio_acidente": "que já recebe o auxílio-acidente por este acidente",
                    "recebe_beneficio": "que quem vai receber já recebe um benefício (BPC, aposentadoria ou pensão)",
                    # Salário-Maternidade
                    "ja_recebeu_por_esse_filho": "que já recebeu o salário-maternidade por este filho",
                    "categoria": "que é concursada/servidora de regime próprio (estatutária)",
                    "rural_tem_documento": "que não tem nenhum documento do trabalho rural, nem de parente",
                    "menor_16_no_parto": "que tinha menos de 16 anos no parto",
                    "documento_medico": "que não tem nenhum documento médico da época do acidente"}
ORIENTACAO_CONFIRMAR_NO_CLOSER = (
    "O lead acabou de dizer {rotulo} (\"{trecho}\"), o que desqualifica o caso pelo roteiro. Nesta etapa, confirme uma "
    "vez, numa pergunta curta e nova (ex.: \"Só pra eu não errar: {pergunta}\"), sem explicar o motivo e sem seguir com "
    "a venda. Advogado de antes, que já saiu, ou de outro caso NÃO desqualifica. Se ele já tinha confirmado isso com "
    "clareza antes na conversa, marque transferir_para = \"desqualificado\" agora.")
ORIENTACAO_CONFIRMOU_NO_CLOSER = (
    "Você pediu para o lead confirmar {rotulo}. Se ele confirmou, marque transferir_para = \"desqualificado\" nesta "
    "resposta e siga a regra de desqualificação. Se ele corrigiu (ou é advogado de antes ou de outro caso), siga o "
    "roteiro normalmente.")
PERGUNTA_DO_MOTIVO = {"aposentado": "você já é aposentado(a) hoje?",
                      "aposentadoria_pedida": "você já deu entrada na sua aposentadoria e está esperando sair?",
                      "tem_advogado_no_caso": "você já tem um advogado cuidando deste mesmo caso?",
                      "sequela": "você não ficou com nenhuma sequela ou limitação depois do acidente?",
                      # AA P21: o lead chama de pecúlio, meio salário...; o nome certo está na carta ou no Meu INSS.
                      "ja_recebe_auxilio_acidente": ("esse valor que você recebe todo mês do INSS é o auxílio-acidente? "
                                                     "O nome aparece na carta ou no app Meu INSS."),
                      "recebe_beneficio": "hoje já é pago algum benefício do INSS para quem vai receber?",
                      "ja_recebeu_por_esse_filho": "você já recebeu o salário-maternidade por este mesmo filho?",
                      "categoria": "você é concursada, servidora pública de regime próprio?",
                      "rural_tem_documento": "você não tem nenhum documento do trabalho rural, nem em nome de parente?",
                      "menor_16_no_parto": "você tinha menos de 16 anos quando o bebê nasceu?",
                      "documento_medico": ("você não tem nenhum documento médico da época do acidente, nem atestado, "
                                           "exame ou registro no hospital ou posto?")}


# 14/12 (Isabel, Coelho: "eu já recebo um auxílio de acidente" dito 3 vezes no SDR; o contrato saiu) e a regra nova do
# documento médico (dono): também confirmados e desqualificados ainda no SDR.
# 17/12 (dono, Fernando 681e4c0d: "fui com um advogado, do sindicato" gravou tem_advogado_no_caso e a IA seguiu no SDR).
_CONFIRMA_NO_SDR_DO_AA = ("aposentado", "aposentadoria_pedida", "ja_recebe_auxilio_acidente", "documento_medico",
                          "tem_advogado_no_caso")


def confirmar_desqualificacao_no_closer(config: dict[str, Any] | None) -> bool:
    """Orientar o Closer a confirmar e desqualificar quando o lead diz algo novo que desqualifica. Padrão: ligado (só no
    papel closer; nos outros vale corrigir_desqualificacao_esquecida, desligada); "confirmar_desqualificacao_no_closer":
    false desliga."""
    return _opcao_do_agente(config, "confirmar_desqualificacao_no_closer") is not False


_PERGUNTOU_DESSE_ADVOGADO = re.compile(r"\b(?:esse|este|com o|desse) advogad[oa]\b")


def _desqualificacao_no_closer(entrada: Entrada, produto: Any, saida: Saida, etapa: str,
                               destinos: list[str]) -> str | None:
    """Orientação (linha "(sistema)" do conteúdo) do Closer para um motivo de desqualificação novo. Ver acima."""
    from app.cerebro import catalogo

    config = getattr(produto, "config", {}) or {}
    pendente = str(entrada.fatos.get(MARCA_DESQ_A_CONFIRMAR) or "")
    if not pendente and saida.contexto.get("beneficio_confirmado"):
        # BPC P08: o lead acabou de dizer de quem é o benefício (a marca "a confirmar" saiu): vale como a confirmação.
        pendente = "recebe_beneficio"
    # Conferência de 13/12 (Coelho 5816c49f): "eu já aposentei em 2015" no SDR do Auxílio-Acidente ficou gravado, a IA
    # explicou que não acumula e o lead seguiu ativo no SDR, sem desqualificar. No SDR do AA vale o mesmo confirmar e
    # desqualificar do Closer, só para a aposentadoria (os outros motivos o roteiro do SDR já pergunta e trata).
    no_sdr = etapa == "sdr" and catalogo.familia_do_produto(config) == "auxilio_acidente"
    ligado = (etapa == "closer" or no_sdr) and "desqualificado" in destinos \
        and confirmar_desqualificacao_no_closer(config)
    motivos = catalogo.motivos_de_desqualificar(config)
    if no_sdr:
        motivos = {c: v for c, v in motivos.items() if c in _CONFIRMA_NO_SDR_DO_AA}
    novo = next((f for f in saida.fatos_novos if ligado and str(f.get("chave") or "") in motivos
                 and catalogo.motivo_vale(config, str(f.get("chave")), f.get("valor"), saida.fatos_depois)), None)
    if novo is not None and _ja_recebe_aa_dito_com_clareza(novo):
        # Dono, 14/12 (geral): quem diz que já recebe o auxílio-acidente desqualifica direto, nem revisão nem recálculo.
        saida.contexto["desqualificacao_no_closer"] = "confirmou"
        return ORIENTACAO_JA_RECEBE_AA.format(trecho=str(novo.get("trecho") or "")[:120])
    if novo is not None and str(novo.get("chave")) == "aposentadoria_pedida":
        # Dono, 17/12: "já dei entrada na aposentadoria" desqualifica direto. A pergunta de confirmação era barrada
        # pelo verificador como já respondida e a IA seguia o caso (Fernando 681e4c0d).
        saida.contexto["desqualificacao_no_closer"] = "confirmou"
        return ORIENTACAO_APOSENTADORIA_PEDIDA.format(trecho=str(novo.get("trecho") or "")[:120])
    if novo is not None and str(novo.get("chave")) == "tem_advogado_no_caso" and _PERGUNTOU_DESSE_ADVOGADO.search(
            normalizar_texto(" ".join(_ultimo_bloco_sem_o_lead(entrada.historico)))):
        # 18/12 (Gasparotto dee8c40d): "Já arrumei um" / "Assinou contrato com esse advogado?" / "Já arrumei advogado" e a
        # IA perguntou mais duas vezes. A pergunta anterior já era a confirmação.
        saida.contexto["desqualificacao_no_closer"] = "confirmou"
        return ORIENTACAO_CONFIRMOU_NO_CLOSER.format(rotulo=ROTULO_DO_MOTIVO.get("tem_advogado_no_caso", "o advogado"))
    if novo is not None:
        chave = str(novo["chave"])
        _gravar_controle(saida, MARCA_DESQ_A_CONFIRMAR, chave)
        saida.contexto["desqualificacao_no_closer"] = "confirmar"
        saida.contexto["desqualificacao_a_confirmar"] = chave
        return ORIENTACAO_CONFIRMAR_NO_CLOSER.format(
            rotulo=ROTULO_DO_MOTIVO.get(chave, chave.replace("_", " ")), trecho=str(novo.get("trecho") or "")[:120],
            pergunta=PERGUNTA_DO_MOTIVO.get(chave, "é isso mesmo?"))
    if not pendente:
        return _motivo_que_veio_do_sdr(entrada, config, saida) if ligado and etapa == "closer" else None
    _gravar_controle(saida, MARCA_DESQ_A_CONFIRMAR, "")          # a marca vale só para o turno seguinte
    if not ligado:
        return None
    if not catalogo.motivo_vale(config, pendente, saida.fatos_depois.get(pendente), saida.fatos_depois):
        return None                                      # o lead corrigiu o dado: nada a confirmar
    if pendente == "ja_recebe_auxilio_acidente" and not _confirmou_que_recebe_aa(entrada):
        valor = "nao" if str(saida.fatos_depois.get("auxilio_doenca") or "") == "sim" else "nao_sabe"
        saida.fatos_novos[:] = [f for f in saida.fatos_novos if f.get("chave") != pendente]
        saida.fatos_novos.append({"chave": pendente, "valor": valor, "trecho": " ".join(entrada.novas)[:80], "fonte": "sistema"})
        saida.fatos_depois[pendente] = valor
        return ORIENTACAO_NAO_CONFIRMOU_AA
    if pendente in ("aposentado", "aposentadoria_pedida", "tem_advogado_no_caso") \
            and _NAO_TEM_CERTEZA.search(" ".join(_so_a_fala_do_lead(t) for t in entrada.novas or [])):
        # 19/12 (dono): dúvida do lead nunca vira confirmação do motivo.
        saida.fatos_novos[:] = [f for f in saida.fatos_novos if f.get("chave") != pendente]
        saida.fatos_novos.append({"chave": pendente, "valor": "nao_sabe", "trecho": " ".join(entrada.novas)[:80], "fonte": "sistema"})
        saida.fatos_depois[pendente] = "nao_sabe"
        return ORIENTACAO_MOTIVO_EM_DUVIDA
    saida.contexto["desqualificacao_no_closer"] = "confirmou"
    return ORIENTACAO_CONFIRMOU_NO_CLOSER.format(rotulo=ROTULO_DO_MOTIVO.get(pendente, pendente.replace("_", " ")))


ORIENTACAO_APOSENTADORIA_PEDIDA = (
    "O lead disse que já deu entrada na própria aposentadoria e espera sair (\"{trecho}\"): o auxílio-acidente não "
    "acumula com a aposentadoria e o caso não segue. Marque transferir_para = \"desqualificado\" nesta resposta e siga "
    "a regra de desqualificação, sem confirmar de novo.")
ORIENTACAO_JA_RECEBE_AA = (
    "O lead disse que já recebe o auxílio-acidente (\"{trecho}\"): o caso não segue, nem para revisão ou recálculo do "
    "valor. Marque transferir_para = \"desqualificado\" nesta resposta e siga a regra de desqualificação, sem "
    "confirmar de novo.")
# Teste do GPT-6 Luna (14/12, Coelho, documento médico desqualifica): "não tenho nenhum documento médico" e a IA disse
# "Dá para seguir: depois do contrato a gente ajuda a buscar os documentos"; desqualificou na resposta seguinte e, no
# Desqualificado, pediu desculpas e voltou atrás ("não ter documento, por si só, não é motivo"). Com a opção ligada, a
# IA nunca promete seguir sem documento; no Desqualificado, nunca desfaz a decisão sem o lead corrigir o motivo.
_SEGUE_SEM_DOCUMENTO = re.compile(
    r"\bda (?:pra|para) seguir\b|\b(?:podemos|conseguimos|vamos) seguir\b|\b(?:a gente|nos|o escritorio|a equipe) (?:te )?"
    r"ajuda\w* a (?:buscar|conseguir|levantar|providenciar|pedir|procurar)\b|\b(?:ajudamos|posso (?:te )?ajudar|vou (?:te )?"
    r"ajudar) a (?:buscar|conseguir|levantar|procurar)\b|\bnao impede (?:a busca|de seguir|o pedido|o caso)\b|"
    r"\bnao precisa (?:de |ter )?(?:documento|laudo|atestado|ir ao medico)\b")
ORIENTACAO_SEGUIR_SEM_DOCUMENTO = (
    "O lead disse que não tem documento médico da época do acidente e, neste escritório, isso desqualifica. Não diga que "
    "dá para seguir nem que o escritório ajuda a buscar os documentos. Se ele ainda não confirmou, confirme uma vez, numa "
    "pergunta curta: \"Só pra eu não errar: você não tem nenhum documento médico da época do acidente, nem atestado, "
    "exame ou registro no hospital ou posto?\". Se ele já confirmou, marque transferir_para = \"desqualificado\".")
_DESFAZ_DESQUALIFICACAO = re.compile(
    r"\bdesculp\w* (?:pela|por) (?:a )?(?:informacao|resposta|mensagem) anterior\b|\bme enganei\b|"
    r"\b(?:informacao|resposta) anterior (?:estava )?(?:errada|incorreta|equivocada)\b|\bpor si so,? nao e motivo\b|"
    r"\bnao e motivo (?:para|pra) (?:dizer|desqualificar|encerrar|desistir)\b|\balguma (?:dessas|destas) informacoes "
    r"mudou\b|\b(?:ainda )?(?:da|podemos|conseguimos) (?:pra |para )?seguir com (?:o|seu|o seu) (?:pedido|caso)\b")
ORIENTACAO_DESFAZ_DESQUALIFICACAO = (
    "O caso já foi desqualificado pelo motivo do roteiro e o lead não trouxe informação nova que mude esse motivo. Não "
    "peça desculpas pela resposta anterior, não diga que ainda dá para seguir e não reabra a qualificação. Responda com "
    "acolhimento, em 1 ou 2 frases, mantendo a decisão; se ele tiver algo novo do caso, pode contar.")
# Teste do GPT-6 Luna (14/12, período de graça): saiu da carteira 7 meses antes do acidente, com seguro-desemprego; a
# conta já dizia "coberta", mas a IA perguntou de novo do seguro e recusou o contrato 3 vezes ("primeiro preciso concluir
# a conferência do seu vínculo"). Com a conta fechada em "dentro", a conferência acabou: segue para o Closer.
_CONFERE_VINCULO = re.compile(
    r"\bconferencia\b|\bconferir (?:o |seu |o seu )?vinculo\b|\bseguro[ -]?desemprego\b|\bquando (?:voce )?saiu\b|"
    r"\bdata (?:da|de) (?:sua )?(?:saida|demissao)\b|\bconcluir\b.{0,40}\bvinculo\b|\bvinculo com o inss\b")
ORIENTACAO_PERIODO_COBERTO_PARADO = (
    "Pelos FATOS DO SISTEMA a pessoa estava coberta pelo INSS na data do acidente: a conferência do vínculo está "
    "concluída. Não pergunte de novo datas, seguro-desemprego nem vínculo e não diga que ainda está conferindo. Se não "
    "falta outra pergunta do roteiro, passe o lead para o Closer agora (transferir_para = \"closer\", com a frase de "
    "passagem).")


def _promete_seguir_sem_documento(produto: Any, saida: Saida, textos: list[str]) -> bool:
    from app.cerebro import catalogo

    return (catalogo.sem_documento_desqualifica(getattr(produto, "config", {}) or {}, saida.fatos_depois)
            and str(saida.fatos_depois.get("documento_medico") or "") == "nao"
            and any(_SEGUE_SEM_DOCUMENTO.search(normalizar_texto(t or "")) for t in textos))


def _desfaz_desqualificacao(entrada: Entrada, produto: Any, saida: Saida, textos: list[str]) -> bool:
    return (any(_DESFAZ_DESQUALIFICACAO.search(normalizar_texto(t or "")) for t in textos)
            and not _corrigiu_o_motivo(entrada, produto, saida))


def _periodo_coberto_parado(entrada: Entrada, produto: Any, saida: Saida, textos: list[str]) -> bool:
    if not any(_CONFERE_VINCULO.search(normalizar_texto(t or "")) for t in textos):
        return False
    cobertura = contexto.cobertura_na_data_do_acidente(saida.fatos_depois, _regras_do_periodo(entrada, produto))
    return bool(cobertura) and cobertura[0] == "dentro"


_NOME_DO_AUXILIO_ACIDENTE = re.compile(r"\bauxilio[ -]?(?:de |do )?acidente\b|\bb ?36\b|\bb ?94\b")


def _ja_recebe_aa_dito_com_clareza(fato: dict[str, Any]) -> bool:
    """Fato ja_recebe_auxilio_acidente = sim cujo trecho diz o nome do benefício ("recebo o auxílio-acidente", B36):
    não precisa confirmar. Pecúlio, meio salário ou "ajuda do INSS" ainda são confirmados uma vez."""
    return (str(fato.get("chave") or "") == "ja_recebe_auxilio_acidente"
            and str(fato.get("valor") or "").strip().lower() == "sim"
            and bool(_NOME_DO_AUXILIO_ACIDENTE.search(normalizar_texto(str(fato.get("trecho") or "")))))


MARCA_DESQ_DO_SDR_CONFERIDA = "_desq_do_sdr_conferida"   # motivo vindo do SDR que o Closer já conferiu com o lead


def _motivo_que_veio_do_sdr(entrada: Entrada, config: dict[str, Any], saida: Saida) -> str | None:
    """Varredura de 13/12 (Coelho c21da191): "eu já recebo um auxílio de acidente" ficou gravado no SDR, o lead foi ao
    Closer e assinou contrato. O Closer só olhava os fatos novos do turno. Motivo que já estava nos fatos e ainda não foi
    conferido: o Closer confirma uma vez com o lead (nunca desqualifica direto; o fato pode ter sido mal lido)."""
    from app.cerebro import catalogo

    motivo = catalogo.motivo_de_desqualificar(config, saida.fatos_depois)
    if not motivo or entrada.fatos.get(MARCA_DESQ_DO_SDR_CONFERIDA) == motivo[0]:
        return None
    chave = motivo[0]
    _gravar_controle(saida, MARCA_DESQ_DO_SDR_CONFERIDA, chave)
    _gravar_controle(saida, MARCA_DESQ_A_CONFIRMAR, chave)
    saida.contexto["desqualificacao_no_closer"] = "confirmar"
    saida.contexto["desqualificacao_a_confirmar"] = chave
    return ORIENTACAO_CONFIRMAR_DO_SDR.format(
        rotulo=ROTULO_DO_MOTIVO.get(chave, chave.replace("_", " ")),
        pergunta=PERGUNTA_DO_MOTIVO.get(chave, "é isso mesmo?"))


# 16/12 (noite, dono: "resolva"): travas do juiz Claude de 08-16/12 (350 conversas) e da leitura da noite.
ORIENTACAO_JA_MANDOU_IGUAL = (
    "Você já mandou esta mesma mensagem antes (\"{pergunta}\") e o lead respondeu (\"{resposta}\"). Não mande de novo: "
    "use a resposta dele e siga para o próximo passo do roteiro. Se a sua mensagem anunciava uma passagem, faça a "
    "passagem agora (transferir_para); se a resposta dele não respondeu, pergunte com outras palavras, uma vez.")


def _ja_mandou_igual(entrada: Entrada, textos: list[str]) -> tuple[str, str] | None:
    """Elson 61a8ba67 (16/12): "Agora vou confirmar algumas informações importantes sobre seu vínculo com o INSS, tudo
    bem?" 6 vezes, o lead dizendo "Sim" a cada uma; Alves/Gasparotto: "Essas vantagens fariam diferença no seu dia a
    dia?" de novo depois de respondida. Pergunta igual (> 0,9) a uma já mandada e respondida pelo lead. Listas e resumos
    de dados ficam de fora (o resumo corrigido é reenviado de propósito)."""
    hist = entrada.historico or []
    for t in textos:
        if "?" not in (t or "") or _LINHA_DE_LISTA.search(t or ""):
            continue
        atual = normalizar_texto(t)
        if len(atual) < 25:
            continue
        for i in range(len(hist) - 1, -1, -1):
            m = hist[i]
            if m.get("autor") != "você":
                continue
            antes = normalizar_texto(str(m.get("texto") or ""))
            if not antes or (atual not in antes and difflib.SequenceMatcher(None, atual, antes).ratio() <= 0.9):
                continue
            respostas = [str(x.get("texto") or "") for x in hist[i + 1:] if x.get("autor") == "lead"]
            resposta = next((r for r in respostas if _responde_de_verdade(r)), "")
            novas = [str(n or "") for n in entrada.novas or [] if str(n or "").strip()]
            if resposta and all(_responde_de_verdade(n) for n in novas):
                return t, resposta
            break
    return None


# Não é resposta à pergunta (a IA pode e deve repetir): cumprimento, pedido de reenvio, "não entendi", figurinha ou mídia
# sem conteúdo, pergunta do lead.
_NAO_E_RESPOSTA = re.compile(r"\b(?:bom dia|boa tarde|boa noite|oi|ola|opa|nao entendi|como assim|de novo|novamente|"
                             r"reenvi\w*|outra vez|nao chegou|nao apareceu|manda (?:de novo|outra)|o lead enviou|figurinha|"
                             r"nao consegui (?:ver|ouvir|abrir))\b")


def _responde_de_verdade(fala: str) -> bool:
    n = normalizar_texto(fala or "")
    return bool(n) and "?" not in (fala or "") and not _NAO_E_RESPOSTA.search(n) and not (fala or "").lstrip().startswith("[")


_ACEITE = re.compile(r"\b(?:sim|s|pode|vamos|vamo|bora|quero|ok|okay|certo|claro|com certeza|ta bom|beleza|blz|fechado|"
                     r"aceito|isso|perfeito|show|otimo|entendi|intendi|entendido|compreendi|faz sentido|tudo certo|"
                     r"concordo|combinado|top|manda|segue|gostei)\b")
# Hesitação explícita (sc cenário 01: "não sei te dizer" responde a outra pergunta e não é recusa).
_NEGA_ACEITE = re.compile(r"\b(?:vou pensar|preciso pensar|deixa eu (?:ver|pensar)|vou ver|depois (?:eu )?(?:vejo|falo|"
                          r"respondo)|nao quero|nao tenho interesse|ainda nao|agora nao|nao posso)\b")
# Só a afirmação "Vamos avançar para a formalização": "Posso começar sua ficha?" já pede licença ao lead (sc01, 16/12).
_FALA_DE_FORMALIZAR = re.compile(r"\bvamos avancar para a formalizacao\b")
ORIENTACAO_FORMALIZA_SEM_ACEITE = (
    "O lead ainda não aceitou seguir (a última fala dele foi: \"{fala}\"). Não vá para a formalização nem peça dados "
    "agora: responda ao que ele disse em 1 ou 2 frases e termine perguntando se pode seguir. Só depois do sim dele "
    "comece a coleta.")


def _formaliza_sem_aceite(entrada: Entrada, etapa: str, textos: list[str]) -> str | None:
    """Juiz 08-16/12: "Vamos avançar para a formalização... Podemos iniciar a coleta dos dados?" quando o lead só
    perguntou "demora?" ou mandou um áudio ininteligível (Meire 63a9d6c1, 50134432, 264f78ca)."""
    if etapa != "closer" or not any(_FALA_DE_FORMALIZAR.search(normalizar_texto(t)) for t in textos):
        return None
    falas = [str(f or "").strip() for f in (entrada.novas or []) if str(f or "").strip()]
    if not falas:
        return None
    ultima = falas[-1]
    if "?" in ultima or _NEGA_ACEITE.search(normalizar_texto(ultima)):
        return ultima
    return None


_VEREDITO_DA_EQUIPE = re.compile(r"\b(?:nao tem (?:o )?direito|nao (?:conseguimos|consigo|vamos conseguir|podemos) "
                                 r"(?:te |lhe |le )?(?:ajudar|auxiliar|seguir|atender)|nao (?:da|vai dar) (?:pra|para) "
                                 r"(?:seguir|entrar)|caso nao (?:se )?enquadra|nao se enquadra|nao tem como (?:entrar|"
                                 r"seguir|fazer))\b")
# 20/12 (Gasparotto ad23a252, Elson b25aa6e2): chamava-se _PEDE_DADO_DO_CONTRATO, o nome da regra da coleta (lá em cima), e
# tomava o lugar dela: "Já tenho seu nome completo" contava como pedido, a frase de entrada não saía e a conversa parava
# (também 289c334c, abc99b6a).
_FALA_DE_DADO_DO_CONTRATO = re.compile(r"\b(?:cpf|nome completo|estado civil|endereco|cep|rg)\b")
ORIENTACAO_EQUIPE_DISSE_QUE_NAO_SEGUE = (
    "A equipe do escritório já disse ao lead que o caso não segue (\"{fala}\"). Não contradiga a equipe: não diga que "
    "pode ajudar, não peça dados nem fale de contrato. Responda com gentileza, em 1 ou 2 frases, que a equipe já "
    "orientou sobre o caso, e marque notificacao = \"analise_humana\".")


def _equipe_disse_que_nao_segue(entrada: Entrada) -> str | None:
    """Coelho cc992b08 (16/12): a equipe disse duas vezes "não tem direito" (sem carteira na data do acidente) e a IA
    seguiu pedindo nome e CPF para o contrato."""
    for m in reversed(entrada.historico or []):
        if m.get("autor") == "atendente" and _VEREDITO_DA_EQUIPE.search(normalizar_texto(str(m.get("texto") or ""))):
            return str(m.get("texto") or "")
    return None


# 17/12 (Gasparotto 96287c78): "Vou considerar o número que você já informou" sem número nenhum na conversa.
_PRESUNCAO = re.compile(r"\bvou (?:considerar|assumir) (?:que|o|a|os|as|esse|essa|esses|essas|seu|sua|seus|suas)\b|"
                        r"\bvou entender que\b")
_JA_PEDIU_NA_FALA = re.compile(r"\bcomo (?:voce|vc) ja (?:pediu|deu entrada|fez o pedido|entrou com o pedido)\b")
_LEAD_FALOU_DE_PEDIDO = re.compile(r"\b(?:pedi|pedimos|dei entrada|demos entrada|entrei com|entramos com|fiz o pedido|"
                                   r"fizemos o pedido|ja pedi|negad\w*|indeferid\w*|em analise)\b")
_NEGOU_PEDIDO = re.compile(r"\b(?:nunca|nao|ainda nao)\s+(?:\w+\s+)?(?:pedi\w*|dei entrada|entrei com|fiz o pedido)\b")
ORIENTACAO_PRESUMIU = (
    "Você afirmou algo que o lead não disse (\"{frase}\"). Não presuma nem atribua a ele o que não está na conversa: "
    "se a informação é necessária e não ficou clara, pergunte de forma simples; se ele disse com clareza, use sem "
    "\"vou considerar\".")


def _presume_o_que_o_lead_nao_disse(entrada: Entrada, textos: list[str]) -> str | None:
    """Juiz 08-16/12: "Vou considerar que você recebeu auxílio-doença até 2018" (Elson 02a480b3) e "Como você já
    pediu, vou te explicar" para quem disse que não pediu (Elson 3683ae25)."""
    falas = normalizar_texto(" ".join([str(m.get("texto") or "") for m in entrada.historico or []
                                       if m.get("autor") == "lead"] + list(entrada.novas or [])))
    for t in textos:
        n = normalizar_texto(t or "")
        if _PRESUNCAO.search(n):
            return t
        if _JA_PEDIU_NA_FALA.search(n) and not _LEAD_FALOU_DE_PEDIDO.search(_NEGOU_PEDIDO.sub(" ", falas)):
            return t
    return None


# Dono, 16/12 (noite): doença sem acidente desqualifica no Auxílio-Acidente. O roteiro do catálogo já separa: doença
# causada ou piorada pelo trabalho (hérnia por peso, LER/DORT) segue; coração, AVC, câncer e doença sem ligação com o
# trabalho não. Juiz 08-16/12 (Coelho cf9b9ec8): problema na válvula do coração tratado como acidente.
_DOENCA_SEM_LIGACAO = re.compile(r"\b(?:infart\w*|avc|derrame|coracao|cardiac\w*|valvula|marca ?passo|cancer|tumor\w*|"
                                 r"leucemia|cisto\w*|rim|rins|renal|hemodialise|dialise)\b")
_HOUVE_ACIDENTE = re.compile(r"\b(?:cai|caiu|queda|bati|bateu|batida|acident\w*|atropel\w*|cortei|corte|fratur\w*|quebr\w*|"
                             r"torci|torceu|machuquei|esmag\w*|moto|carro|bicicleta|agress\w*|estalo|levantando peso)\b")
ORIENTACAO_DOENCA_SEM_ACIDENTE = (
    "Pelo que o lead contou, é um problema de saúde (coração, AVC, câncer ou doença sem ligação com o trabalho) e não "
    "um acidente: pelo roteiro isso não é Auxílio-Acidente. Não passe para o Closer nem diga que pode ajudar neste "
    "benefício. Se ele quer tratar desse problema de saúde (auxílio-doença, aposentadoria por incapacidade), siga "
    "ASSUNTOS FORA DO AUXÍLIO-ACIDENTE (outrobeneficio); se não, marque transferir_para = \"desqualificado\".")


ORIENTACAO_DOENCA_SEM_ACIDENTE_NO_SDR = (
    "Pelo que o lead contou até aqui, é um problema de saúde (coração, AVC, câncer ou doença sem ligação com o trabalho) "
    "e ele não falou de nenhum acidente. Não pergunte data, carteira nem profissão \"na época do acidente\" como se "
    "houvesse um. Se você ainda não perguntou, pergunte uma vez, curto, se aconteceu algum acidente (queda, batida, "
    "acidente no trabalho ou de trânsito) ou se o problema veio do trabalho. Se ele já disse que não, siga ASSUNTOS FORA "
    "DO AUXÍLIO-ACIDENTE (outrobeneficio) se ele quer tratar desse problema de saúde; se não, transferir_para = "
    "\"desqualificado\".")
_TRIAGEM_DO_ACIDENTE = re.compile(r"\b(?:epoca do acidente|data do acidente|quando (?:foi|aconteceu) o acidente|"
                                  r"(?:mes|ano) (?:e (?:o )?ano )?(?:que )?aconteceu o acidente|o acidente deixou)\b")
_PERGUNTA_SE_HOUVE_ACIDENTE = re.compile(r"\b(?:teve|houve|aconteceu|sofreu) (?:algum|um) acidente\b")


def _segue_triagem_do_acidente(textos: list[str]) -> bool:
    texto = normalizar_texto(" ".join(t or "" for t in textos))
    return bool(_TRIAGEM_DO_ACIDENTE.search(texto)) and not _PERGUNTA_SE_HOUVE_ACIDENTE.search(texto)


# 17/12 (Fabrício 50134432): "seu nome, CPF e endereço já estão aqui" sem o CPF anotado; minutos depois a IA pediu o
# nome completo e o CPF, e o lead já reclamava de repetir os dados.
_DIZ_QUE_JA_TEM = re.compile(r"\b(?:nome|cpf|endereco|dados)\b[^.?!]{0,60}\bja (?:estao|esta|tenho|temos|foram|foi|"
                             r"recebi|anotei|registrei)\b(?! (?:faltando|pendente))")
_DADO_E_FATO = (("nome", ("nome_completo", "nome")), ("cpf", ("cpf",)), ("endereco", ("endereco", "cep")))
ORIENTACAO_DIZ_QUE_JA_TEM = (
    "Você disse ao lead que já tem {dado}, mas isso NÃO está anotado nos fatos. Não diga que já tem; se precisar desse "
    "dado, peça uma vez, de forma simples (\"Pra eu não errar no contrato, me confirma {dado}?\").")


def _diz_que_ja_tem_dado(saida: Saida, textos: list[str]) -> str | None:
    fatos = saida.fatos_depois
    for t in textos:
        n = normalizar_texto(t or "")
        if not _DIZ_QUE_JA_TEM.search(n):
            continue
        falta = [rotulo for rotulo, chaves in _DADO_E_FATO
                 if re.search(rf"\b{rotulo}\b", n) and not any(fatos.get(c) not in (None, "") for c in chaves)]
        if re.search(r"\bdados\b", n) and not any(re.search(rf"\b{r}\b", n) for r, _ in _DADO_E_FATO):
            falta = [r for r, chaves in _DADO_E_FATO if not any(fatos.get(c) not in (None, "") for c in chaves)]
        if falta:
            return ", ".join("o CPF" if f == "cpf" else f"o {f}" for f in falta)
    return None


def _doenca_sem_acidente(entrada: Entrada) -> bool:
    falas = normalizar_texto(" ".join([str(m.get("texto") or "") for m in entrada.historico or []
                                       if m.get("autor") == "lead"] + list(entrada.novas or [])))
    return bool(_DOENCA_SEM_LIGACAO.search(falas)) and not _HOUVE_ACIDENTE.search(falas)


ORIENTACAO_MOTIVO_NA_PASSAGEM = (
    "Ficou anotado que o lead disse {rotulo}, o que desqualifica o caso pelo roteiro. Não passe para o Closer e não "
    "diga que o escritório pode ajudar (nada de \"Maravilha\", \"podemos te ajudar\" ou \"boas chances\"). Deixe "
    "transferir_para vazio e confirme uma vez, numa pergunta curta: \"Só pra eu não errar: {pergunta}\". Se ele já "
    "confirmou isso com clareza antes, marque transferir_para = \"desqualificado\" e siga a regra de desqualificação.")


def _motivo_na_passagem(entrada: Entrada, produto: Any, saida: Saida) -> str | None:
    """Juiz de 08-16/12 (Claude, 350 conversas): a qualificação errada mais comum é a passagem para o Closer ("Maravilha!
    Nós podemos te ajudar") com um motivo de desqualificar já anotado (Coelho 2afa02ff: aposentado). O Closer conferia
    depois, mas o lead já tinha ouvido que o caso é bom. O motivo é conferido antes da passagem."""
    from app.cerebro import catalogo

    config = getattr(produto, "config", {}) or {}
    motivo = catalogo.motivo_de_desqualificar(config, saida.fatos_depois)
    if not motivo:
        return None
    chave = motivo[0]
    return ORIENTACAO_MOTIVO_NA_PASSAGEM.format(rotulo=ROTULO_DO_MOTIVO.get(chave, chave.replace("_", " ")),
                                                pergunta=PERGUNTA_DO_MOTIVO.get(chave, "é isso mesmo?"))


ORIENTACAO_CONFIRMAR_DO_SDR = (
    "Ficou anotado na qualificação que o lead disse {rotulo}, o que desqualifica o caso pelo roteiro. Antes de seguir "
    "com a venda, confirme uma vez, numa pergunta curta (ex.: \"Só pra eu não errar: {pergunta}\"), sem explicar o "
    "motivo. Se ele confirmar, a desqualificação segue o roteiro; se negar ou corrigir, siga a venda normalmente.")


def exigir_confirmacao_contrato(config: dict[str, Any] | None) -> bool:
    """Pedir ao modelo o resumo confirmado antes do zapsign (uma CORRIJA). Padrão: sim; "confirmar_dados_contrato":
    false desliga."""
    return _opcao_do_agente(config, "confirmar_dados_contrato") is not False


def corrigir_desqualificacao_esquecida(config: dict[str, Any] | None) -> bool:
    """Lembrar a IA de desqualificar quando os fatos já desqualificam (uma CORRIJA). Padrão: desligado (a IA pode estar
    confirmando o dado com o lead, ex.: "sou aposentado" -> "você tem advogado?"); "corrigir_desqualificacao_esquecida":
    true liga."""
    return _opcao_do_agente(config, "corrigir_desqualificacao_esquecida") is True


ORIENTACAO_SEM_CONFIRMACAO = ("O lead ainda não confirmou os dados do contrato. Deixe ferramenta vazia nesta resposta: "
                              "mostre o resumo dos dados (nome completo, CPF, endereço com número, bairro, cidade, "
                              "estado e CEP) e pergunte se está tudo certo para gerar o contrato.")
# Resposta curta que confirma ("sim", "isso mesmo", "tá certo, pode gerar"). Negação ou correção no texto: não confirma.
_PALAVRAS_DO_SIM = {"sim", "s", "isso", "mesmo", "exato", "exatamente", "correto", "corretos", "certo", "certos",
                    "certinho", "ta", "to", "esta", "estao", "tudo", "confirmo", "confirmado", "confirmados", "pode",
                    "gerar", "mandar", "seguir", "fazer", "ok", "okay", "perfeito", "beleza", "blz", "positivo", "obrigado",
                    "obrigada", "e", "ai", "os", "dados", "todos", "sao", "esses", "estes", "favor", "por", "agora",
                    "entao", "ja", "pronto", "manda", "gera", "bora", "vamos", "ss", "sss", "simm", "obg", "tudinho",
                    "contrato", "o", "certinho", "bem", "claro", "uhum", "aham", "com", "certeza", "eu", "so", "isso",
                    "sim,", "tranquilo", "show", "top", "certissimo", "corretissimo",
                    "td", "t",                # 20/12: "TD certo" (a0db253d) e "T ok" (6792fb3c)
                    # Vocativo junto do sim (reteste real B0607 r38: "Sim doutora pode gerar" não valia como sim).
                    "doutora", "doutor", "dra", "dr", "moca", "senhora", "senhor", "querida", "amiga"}
_SIM_FORTE = {"sim", "s", "isso", "exato", "exatamente", "correto", "corretos", "certo", "certos", "certinho", "confirmo",
              "confirmado", "confirmados", "pode", "ok", "okay", "perfeito", "positivo", "ss", "sss", "simm", "gera",
              "manda", "claro", "uhum", "aham", "beleza", "blz", "tranquilo", "show", "certissimo", "corretissimo", "bem", "certeza"}


def _e_um_sim(normal: str) -> bool:
    """Resposta curta que confirma ("sim", "isso mesmo", "tá tudo certo, pode gerar"), sobre o texto normalizado."""
    palavras = [re.sub(r"^s+i+m+$", "sim", p) for p in normal.split()]      # "Simmm" (Elson 61a8ba67)
    return bool(palavras) and len(palavras) <= 10 and set(palavras) <= _PALAVRAS_DO_SIM and bool(set(palavras) & _SIM_FORTE)


_NAO_CONFIRMA = re.compile(r"\b(?:nao|errad\w*|corrig\w*|mud\w*|troc\w*|falta\w*)\b")
# Baixinho (Fernando, 12/12): "É isso aí mesmo tá certo muito obrigado por enquanto se tiver mais alguma tem que esperar"
# passava de 10 palavras e não valia como sim: o resumo saiu de novo. O sim no começo vale quando o resto não traz
# dado, ressalva nem "vou conferir".
_SIM_DO_COMECO = {"sim", "isso", "exato", "exatamente", "correto", "corretos", "certo", "certos", "certinho", "confirmo",
                  "confirmado", "confirmados", "perfeito", "positivo", "certissimo", "corretissimo", "simm", "ss"}
_TUDO_CERTO = re.compile(r"\b(?:(?:esta|ta|tao|estao) (?:tudo |td )?|tudo |td )(?:certo|certinho|certos|correto|corretos|ok)\b")
_RESSALVA = re.compile(r"\b(?:mas|porem|so que|exceto|menos|alias|confer\w*|verific\w*|olhar|revis\w*|depois)\b")


def _confirma_o_resumo(normal: str) -> bool:
    """Um "sim" ao resumo: a resposta curta inteira, ou um sim claro no começo seguido de agradecimento/conversa."""
    if _NAO_CONFIRMA.search(normal):
        return False
    if _e_um_sim(normal):
        return True
    palavras = normal.split()
    if re.search(r"\d", normal) or _RESSALVA.search(normal):
        return False
    if len(palavras) <= 8 and _TUDO_CERTO.search(normal):
        return True             # 13/12 (Alves): "Sempre está tudo certo" (ditado: "Sim, está tudo certo") reenviou o resumo
    for k in range(min(len(palavras), 7), 0, -1):
        inicio = palavras[:k]
        if set(inicio) <= _PALAVRAS_DO_SIM and set(inicio) & _SIM_DO_COMECO:
            return True
    return False


_JOINHA = re.compile(r"\bjoinha\b|\bpolegar (?:para cima|levantado)\b|\bsinal de positivo\b")
_SO_EMOJI_DE_SIM = re.compile("^[\\s👍👌✅🤝\U0001F3FB-\U0001F3FF\ufe0f]*[👍👌✅][\\s👍👌✅🤝\U0001F3FB-\U0001F3FF\ufe0f]*$")


_SO_CUMPRIMENTO = re.compile(r"^(?:oi+|ola|bom dia|boa tarde|boa noite|obrigad[oa]|muito obrigad[oa]|amem|deus abencoe)"
                            r"(?: (?:doutora?|dra?|moca|a todos|voces?|vcs?))*$")


def _falas_ao_resumo(novas: list[str]) -> list[str]:
    """O que o lead respondeu ao resumo, sem a descrição das imagens: "Sim" + duas fotos não valia como sim, porque a
    descrição da foto tem "não" (Sousa & Costa c49c07c0, 20/12). Joinha, em emoji ou foto, é sim (Gasparotto be4cda00)."""
    from app.cerebro.extrator import sem_conteudo_de_midia

    falas = []
    for texto in (str(t or "") for t in novas or []):
        escrito = sem_conteudo_de_midia(texto).strip()
        if _SO_EMOJI_DE_SIM.match(texto) or (not escrito and _JOINHA.search(normalizar_texto(texto))):
            escrito = "sim"
        if escrito:
            falas.append(escrito)
    return falas


def _confirma_no_lote(novas: list[str]) -> bool:
    """16/12 (Elson 43f4a13c): "Certo" + "Qual procedimento depois do contrato?" em duas mensagens não valia como sim
    (o "depois" da pergunta era lido como ressalva) e o resumo saiu de novo. O sim sozinho numa das mensagens vale, se as
    outras não pedem correção nem trazem dado novo."""
    from app.cerebro.extrator import normalizar

    textos = _falas_ao_resumo(novas)
    if _confirma_o_resumo(normalizar(" ".join(textos))):
        return True
    if len(textos) < 2 or any(_NAO_CONFIRMA.search(normalizar(t)) for t in textos):
        return False
    if _confirma_o_resumo(normalizar(textos[0])):
        return True
    # O sim depois de outra fala só vale se ela for pergunta ou cumprimento. Revisão 20/12: "Meu nome é Joel Souza Lima" +
    # "Sim", "Espera um pouco" + "ok" e "Preciso falar com minha esposa" + "Ok" geravam o contrato.
    sins = [_e_um_sim(normalizar(t)) for t in textos]
    return any(sins) and all(sim or (("?" in t or _SO_CUMPRIMENTO.match(normalizar(t)))
                                     and not re.search(r"\d|@", t) and not _RESSALVA.search(normalizar(t)))
                             for sim, t in zip(sins, textos))


def _dados_validos(entrada: Entrada, saida: Saida) -> dict[str, str]:
    from app.contrato import dados as cdados

    dados, _ = cdados.validar_dados(cdados.dados_dos_fatos(saida.fatos_depois), entrada.fatos_sistema.get("telefone"),
                                    entrada.obrigatorios_contrato or cdados.OBRIGATORIOS_PADRAO, fatos=saida.fatos_depois)
    return dados


def _parece_resumo(textos: list[str], dados: dict[str, str]) -> bool:
    """O bloco da IA mostra os dados do contrato: dois ou mais valores dos dados (nome, CPF, rua, cidade, CEP)."""
    from app.cerebro.extrator import normalizar

    tudo = normalizar(" ".join(textos))
    digitos = _so_digitos(" ".join(textos))
    achados = 0
    for campo in ("nome", "nomecompletomenor", "endereco", "cidade", "bairro"):
        if dados.get(campo) and normalizar(dados[campo]) in tudo:
            achados += 1
    for campo in ("cpf", "cpfdomenor", "cep"):
        if dados.get(campo) and _so_digitos(dados[campo]) in digitos:
            achados += 1
    return achados >= 2


_PERGUNTA_SE_GERA = re.compile(r"\b(?:gerar|finalizar|geracao d[oe]|seguir com (?:o|a geracao do)) (?:o |seu |o seu )?contrato\b")


def _resumo_sem_correcao_depois(historico: list[dict[str, Any]]) -> str:
    """O último resumo dos dados que a IA mostrou, se depois dele o lead não corrigiu nem trouxe dado novo."""
    from app.contrato import resumo_confirmado

    blocos: list[tuple[str, str]] = []
    for m in historico or []:
        autor, texto = str(m.get("autor") or ""), str(m.get("texto") or "")
        if autor == "lead" and not (texto := " ".join(_falas_ao_resumo([texto]))):
            continue                          # só a foto: não é correção do resumo
        if blocos and blocos[-1][0] == autor:
            blocos[-1] = (autor, blocos[-1][1] + "\n" + texto)
        else:
            blocos.append((autor, texto))
    ultimo = max((i for i, (autor, t) in enumerate(blocos) if autor == "você" and resumo_confirmado.parece_resumo(t)), default=-1)
    if ultimo < 0:
        return ""
    for autor, texto in blocos[ultimo + 1:]:
        fala = normalizar_texto(texto)
        if autor == "lead" and "lead enviou" not in fala and (re.search(r"\d|@", fala) or _NAO_CONFIRMA.search(fala)):
            return ""
    return blocos[ultimo][1]


def _bloco_do_resumo(entrada: Entrada) -> str:
    """A última resposta da IA, ou o resumo de antes quando ela só repetiu a pergunta ("Posso gerar o seu contrato?")."""
    from app.contrato import resumo_confirmado

    bloco = "\n".join(_ultima_resposta_da_ia(entrada.historico))
    if not resumo_confirmado.parece_resumo(bloco) and any(
            _PERGUNTA_SE_GERA.search(normalizar_texto(q)) for q in _PERGUNTA.findall(bloco)):
        # 19/12 (Gasparotto be4cda00): resumo / 👍 / "Está tudo certo para eu gerar?" / "com certeza" / "Posso gerar?" /
        # "pode": a pergunta vinha sem o resumo no mesmo bloco, nenhum sim valia e o contrato não saiu.
        bloco = _resumo_sem_correcao_depois(entrada.historico) or bloco
    return bloco


_LINHA_DO_ENDERECO = re.compile(r"(?i)^\s*(?:endere[çc]o\s*:\s*)?(.+?/\s*[a-z]{2}\b.*)$")
_PARTE_QUE_NAO_E_BAIRRO = re.compile(r"\b(?:quadra|qd|lote|lt|apto|apartamento|ap|bloco|bl|casa|fundos|complemento|cep|km|"
                                     r"numero|perto|proximo|ao lado|em frente|nao informad[oa]|edificio|condominio|sala|"
                                     r"andar|torre|sobrado|esquina|pendente|sem bairro|sem complemento)\b")


def _endereco_do_resumo(bloco: str) -> dict[str, str]:
    """20/12 (c49c07c0, 8bb0e820, 5e0389be, 50134432): o resumo confirmado dizia "Rua Divinópolis, Residencial Fernando
    Costa, São Joaquim de Bicas/MG" e o motor pedia o bairro de novo, porque só lia o bairro com a palavra "bairro" (e o
    número só com o rótulo "Número:"). Na linha "rua, [número], bairro, Cidade/UF", sai o que estava nela."""
    achados: dict[str, str] = {}
    for linha in (l.strip() for l in (bloco or "").split("\n")):
        achado = _LINHA_DO_ENDERECO.match(linha)
        if not achado:
            continue
        partes = [p.strip(" .") for p in re.split(r"[,;]", achado.group(1)) if p.strip(" .")]
        cidade = next((i for i, p in enumerate(partes) if re.fullmatch(r"(?i)[^\d/:]{3,40}/\s*[a-z]{2}", p)), 0)
        if not cidade or ":" in partes[0] or not (re.match(r"(?i)endere", linha) or _E_VIA.match(partes[0])):
            continue
        achados["endereco"] = partes[0]
        sem_rotulo = []
        for parte in partes[1:cidade]:
            normal = normalizar_texto(parte)
            if numero := re.fullmatch(r"(?:n|no|numero)?\s*(\d{1,5}\s?[a-z]?)", normal):
                achados["numero_casa"] = numero.group(1).upper().replace(" ", "")
            elif re.fullmatch(r"s ?n|sem numero", normal):
                achados["numero_casa"] = "S/N"
            elif com_rotulo := re.match(r"(?i)bairro\s+(.+)$", parte):
                achados["bairro"] = com_rotulo.group(1)
            elif not _PARTE_QUE_NAO_E_BAIRRO.search(normal) and not re.search(r"\d{3}", normal):
                sem_rotulo.append(parte)
        if len(sem_rotulo) == 1:
            achados.setdefault("bairro", sem_rotulo[0])
        break
    return achados


def _lead_confirmou_dados(entrada: Entrada, saida: Saida) -> bool:
    """Cat. 23. O lead confirmou o resumo dos dados do contrato: pela intenção do extrator, por um "sim" respondendo à
    última mensagem de resumo da IA, ou já confirmou estes mesmos dados antes (marca com o hash). Depois de uma
    correção pedida pelo sistema (o contrato já tinha sido pedido com os dados confirmados), vale o dado corrigido."""
    from app.cerebro.extrator import normalizar
    from app.contrato import dados as cdados
    from app.contrato import resumo_confirmado

    # O resumo que a IA mostrou e o lead confirmou vale (pedido do dono, 07/12): preenche e corrige os dados do contrato
    # antes da conferência, em qualquer produto. Ver app/contrato/resumo_confirmado.py.
    bloco = _bloco_do_resumo(entrada)
    confirmou_o_resumo = _confirma_no_lote(entrada.novas) and resumo_confirmado.parece_resumo(bloco)
    if confirmou_o_resumo:
        do_resumo = {**_endereco_do_resumo(bloco), **resumo_confirmado.dados_do_resumo(bloco)}
        _aplicar_resumo_confirmado(saida, _resumo_no_modelo(do_resumo, entrada.obrigatorios_contrato))
    dados = _dados_validos(entrada, saida)
    assinatura = cdados.hash_dados(dados)
    pedido_de_correcao = normalizar("Para finalizar seu contrato, preciso confirmar")
    confirmou = bool(
        confirmou_o_resumo
        or saida.intencoes.get("confirmou_dados")
        or entrada.fatos.get(MARCA_DADOS_CONFIRMADOS) == assinatura
        or any(pedido_de_correcao in normalizar(m.get("texto") or "") for m in entrada.historico if m.get("autor") != "lead")
        or (_confirma_no_lote(entrada.novas) and _parece_resumo(_ultima_resposta_da_ia(entrada.historico), dados)))
    if confirmou and dados and entrada.fatos.get(MARCA_DADOS_CONFIRMADOS) != assinatura:
        _gravar_controle(saida, MARCA_DADOS_CONFIRMADOS, assinatura)
    return confirmou


# Baixinho (Fernando, 12/12): o modelo LOAS do BPC idoso tem um CONTRATANTE só (sem campos de criança). O resumo
# "Titular do contrato" (a beneficiária) + "Representante legal" (a mãe) gravava a titular em nome_menor, que o modelo
# não usa, e o contrato saiu no nome de quem conversava (o padrasto). Modelo sem campo de menor: com representante no
# resumo, assina ele (com os dados dele); sem representante, o titular é quem assina (idoso falando pelo filho).
def _modelo_sem_menor(obrigatorios: Any) -> bool:
    return bool(obrigatorios) and not any("menor" in str(c) for c in obrigatorios)


def _resumo_no_modelo(resumo: dict[str, str], obrigatorios: Any) -> dict[str, str]:
    if not _modelo_sem_menor(obrigatorios) or not resumo.get("nome_menor"):
        return resumo
    if resumo.get("nome_completo"):
        # Titular + representante (criança com mãe, adulto com curador): no modelo de uma parte só, assina o
        # representante; os dados do titular ficam fora (não há campo para eles).
        return {k: v for k, v in resumo.items() if not k.endswith("_menor")}
    saida = {k: v for k, v in resumo.items() if k not in ("nome_completo", "cpf", "estado_civil", "profissao", "rg")}
    for menor, assina in (("nome_menor", "nome_completo"), ("cpf_menor", "cpf"), ("filiacao_menor", "filiacao"),
                          ("nacionalidade_menor", "nacionalidade"), ("naturalidade_menor", "naturalidade")):
        if menor in saida:
            saida[assina] = saida.pop(menor)
    return saida


def _aplicar_resumo_confirmado(saida: Saida, resumo: dict[str, str]) -> None:
    from app.contrato import resumo_confirmado

    trocas = resumo_confirmado.mudancas(resumo, saida.fatos_depois)
    if not trocas:
        return
    antes = {k: saida.fatos_depois.get(k) for k in trocas}
    for chave, valor in trocas.items():
        saida.fatos_novos[:] = [f for f in saida.fatos_novos if f.get("chave") != chave]
        saida.fatos_novos.append({"chave": chave, "valor": valor, "trecho": "(resumo confirmado pelo lead)",
                                  "fonte": "sistema"})
        saida.fatos_depois[chave] = valor
    saida.eventos.append(_evento(
        "dados_do_resumo_confirmado", "info", "lawchat",
        "O lead confirmou o resumo dos dados: o contrato usa o que estava nele ("
        + ", ".join(f"{k}: {antes[k] or 'vazio'} → {v}" for k, v in trocas.items()) + ").",
        campos=sorted(trocas)))


# ---------------------------------------------------------------------------- contrato do BPC infantil
# Rodada real (26/11): a mãe respondeu "Qual o nome completo do seu filho?" e o extrator gravou o nome da criança em
# nome_completo (de quem ASSINA); a filiação da mãe não foi gravada e o contrato entrou em laço de correção. No fluxo
# da Karina (n8n) quem assina é sempre quem conversa e a criança vai em campos próprios ("Qual o nome completo do(a)
# menor?", "filiação do(a) menor", "filiação da mae"). Aqui o código usa a ÚLTIMA PERGUNTA DA IA para decidir de quem é o
# dado: pergunta sobre o filho/a criança -> campos _menor; pergunta sobre "seus pais"/"sua filiação" -> campos sem _menor.
_SOBRE_A_CRIANCA = re.compile(r"\b(filh[oa]s?|crian[çc]a|menor|beb[eê]|dele|dela|do\(a\)|da\(o\))\b", re.I)
_SOBRE_QUEM_FALA = re.compile(r"\b(seu|sua|voc[eê]|seus pais|sua m[aã]e|seu pai|respons[aá]vel|quem (?:vai )?assina)\b", re.I)
_TROCA_PARA_O_MENOR = {"nome_completo": "nome_menor", "cpf": "cpf_menor", "nacionalidade": "nacionalidade_menor",
                       "naturalidade": "naturalidade_menor", "filiacao": "filiacao_menor"}
_TROCA_PARA_QUEM_ASSINA = {v: k for k, v in _TROCA_PARA_O_MENOR.items() if k != "nome_completo"}


def _ultima_pergunta_da_ia(entrada: Entrada) -> str:
    """O último balão de texto da resposta mais recente da IA (o pedido a que o lead está respondendo), com ou sem "?".

    Antes buscava a última mensagem com "?" no histórico todo: os pedidos da coleta ("me fala o CPF do Pedro, por
    favor.") não têm "?", e o motor lia uma pergunta antiga ("nome completo do seu filho"). O nome da mãe ia para o
    campo da criança e o contrato pedia o nome de quem assina sem parar (reteste com leads reais de 26/11)."""
    for mensagem in reversed(entrada.historico or []):
        if mensagem.get("autor") == "lead":
            break
        texto = _sem_marca_de_midia(mensagem.get("texto")).strip()
        if texto and not texto.lower().startswith(("http://", "https://")):
            return texto
    return ""


def _trecho_do_pedido(pergunta: str) -> str:
    """A frase do pedido: a última pergunta ("...?") ou, sem "?", a última frase do balão."""
    if "?" in pergunta:
        return re.split(r"(?<=[.!?])\s+", pergunta.rsplit("?", 1)[0] + "?")[-1]
    frases = [f for f in re.split(r"(?<=[.!])\s+", pergunta.strip()) if f.strip()]
    return frases[-1] if frases else pergunta


def _dono_pelo_nome(trecho: str, fatos: dict[str, Any]) -> str:
    """'crianca' ou 'assina' pelo primeiro nome (já gravado) que aparece antes no pedido; '' se nenhum aparece. O
    vocativo do começo ("Cláudia, qual o CPF do Sebastião?") é com quem se fala, não de quem é o dado."""
    trecho = re.sub(r"^\s*[A-Za-zÀ-ÿ]+\s*,\s*", "", trecho)
    achados = []
    da_crianca = "nome_menor" if fatos.get("nome_menor") else "beneficiario_nome"
    for chave, dono in ((da_crianca, "crianca"), ("nome_completo", "assina")):
        primeiro = (str(fatos.get(chave) or "").split() or [""])[0]
        if len(primeiro) >= 3:
            achado = re.search(rf"\b{re.escape(primeiro)}\b", trecho, re.I)
            if achado:
                achados.append((achado.start(), dono))
    if not achados or (len(achados) == 2 and achados[0][0] == achados[1][0]):
        return ""  # nenhum nome, ou a mãe e a criança com o mesmo primeiro nome: não dá para saber
    return min(achados)[1]


def _dados_da_crianca_pela_pergunta(entrada: Entrada, produto: Any, extracao: Any, saida: Saida) -> None:
    from app.cerebro import catalogo

    from app.contrato.dados import idade_do_titular

    familia = catalogo.familia_do_produto(getattr(produto, "config", {}))
    fatos_agora = {**entrada.fatos, **{f.chave: f.valor for f in extracao.fatos}}
    idade = idade_do_titular(fatos_agora)
    if idade is not None and idade >= 18:
        return                  # B0749: com 18 anos ou mais a beneficiária é a titular (nada vai para os campos _menor)
    if familia != "bpc_infantil" and not (familia == "bpc_geral" and _titular_crianca(fatos_agora)):
        # Reteste real (B0607, BPC geral): a mãe respondeu pelo filho de 11 anos e o nome e o CPF dele ficaram nos
        # campos de quem assina; a mãe sobrescreveu os dois e o contrato pedia os dados do(a) menor sem parar.
        return
    pergunta = _ultima_pergunta_da_ia(entrada)
    trecho_da_pergunta = _trecho_do_pedido(pergunta)
    so_pelo_nome = False
    pedido_de_correcao = "preciso confirmar uma informação" in pergunta.lower()
    _resposta_do_pedido_de_correcao(entrada, extracao, pergunta)
    # "do responsável que vai assinar" ganha de "do Pedro"/"dele" na mesma pergunta: é sobre quem assina.
    # "avós do Pedro" = os pais de quem assina (a filiação dele, não a da criança).
    sobre_quem_assina = bool(re.search(r"respons[aá]vel|quem (?:vai )?assina|\bav[ôóo]s?\b", trecho_da_pergunta, re.I))
    sobre_crianca = bool(_SOBRE_A_CRIANCA.search(trecho_da_pergunta)) and not sobre_quem_assina
    if not sobre_quem_assina and not sobre_crianca:
        # Sem "seu"/"dele" na frase, vale o primeiro nome citado: "o CPF do Pedro" é da criança; "a profissão da
        # Joana" é de quem assina.
        dono = _dono_pelo_nome(trecho_da_pergunta, entrada.fatos)
        sobre_crianca, sobre_quem_assina = dono == "crianca", dono == "assina"
        # Sem nome_menor gravado, o nome em nome_completo pode ser o da criança (a IA pediu os dados dela primeiro).
        so_pelo_nome = bool(dono) and not entrada.fatos.get("nome_menor")
    if not sobre_quem_assina and not sobre_crianca and not _SOBRE_QUEM_FALA.search(trecho_da_pergunta):
        # "Me passa o nome completo dessa pessoa": quem é "essa pessoa" está no resto da resposta (B0607 r17 e r29: "o
        # contrato fica no nome de quem vai receber o benefício" / "os dados de quem vai assinar como responsável").
        bloco = " ".join(_ultima_resposta_da_ia(entrada.historico))
        if re.search(r"respons[aá]vel|quem (?:vai )?assina", bloco, re.I):
            sobre_quem_assina = True
        elif re.search(r"quem vai receber|\btitular\b|benefici[aá]ri", bloco, re.I):
            sobre_crianca = True
    if sobre_quem_assina:
        sobre_crianca = False
    # "seus pais" com "do seu filho" na mesma pergunta é sobre a criança: a criança ganha.
    sobre_quem_fala = (bool(_SOBRE_QUEM_FALA.search(trecho_da_pergunta)) or sobre_quem_assina) and not sobre_crianca
    nome_menor = str(entrada.fatos.get("nome_menor") or "").strip().lower()
    # "o nome completo da mãe do Pedro", "do seu pai, que é o avô do Pedro": o nome pedido é de um parente (filiação),
    # não o da criança citada na frase. Reteste 2 de 26/11: o nome da mãe ia para nome_menor e o contrato travava.
    de_parente = bool(re.search(r"\bnome\b[^.?!]*\b(?:m[ãa]e|pai|pais|av[ôóo]s?)\b", trecho_da_pergunta, re.I)) \
        and not re.search(r"respons[aá]vel|quem (?:vai )?assina", trecho_da_pergunta, re.I)
    pede_nome = bool(re.search(r"\bnome\b", trecho_da_pergunta, re.I)) and not de_parente
    for fato in extracao.fatos:
        destino = None
        if fato.chave in ("cpf", "cpf_menor"):
            # O lead disse de quem é o CPF ("meu CPF é...", "o CPF do Anthony é..."): vale a fala, não a pergunta.
            dono = _dono_do_cpf_na_fala(entrada, fato.valor, fatos_agora)
            certo = "cpf_menor" if dono == "crianca" else "cpf" if dono == "assina" else None
            if not certo:
                # Sem dono dito: o CPF da criança já gravado não é trocado por outro número (09/12: o CPF da mãe, mandado
                # junto com o nome dela, apagou o do filho). O número novo é de quem assina.
                menor_antes = re.sub(r"\D", "", str(entrada.fatos.get("cpf_menor") or ""))
                novo = re.sub(r"\D", "", str(fato.valor or ""))
                vai_para_menor = fato.chave == "cpf_menor" or (sobre_crianca and fato.chave == "cpf")
                if vai_para_menor and menor_antes and novo and novo != menor_antes:
                    certo = "cpf"
            if certo:
                if certo != fato.chave:
                    saida.eventos.append(_evento("dado_do_contrato_realocado", "info", "lawchat",
                                                 f"{fato.chave} → {certo} pelo que o lead disse (de quem é o CPF).",
                                                 pergunta=trecho_da_pergunta[-160:]))
                    fato.chave = certo
                continue
        e_nome = fato.chave in ("nome_completo", "nome_menor")
        if e_nome and not pede_nome and not pedido_de_correcao:
            # O pedido não é de nome ("o estado civil dela"): o nome que o extrator repetiu não troca de dono.
            valor = str(fato.valor or "").strip().lower()
            if nome_menor and ((fato.chave == "nome_menor" and valor != nome_menor)
                               or (fato.chave == "nome_completo" and valor == nome_menor)):
                destino = "descartar"
        elif sobre_crianca and fato.chave in _TROCA_PARA_O_MENOR:
            destino = _TROCA_PARA_O_MENOR[fato.chave]
        elif sobre_quem_fala and fato.chave in _TROCA_PARA_QUEM_ASSINA and not so_pelo_nome:
            # 07/12: "qual é o CPF do Heitor?" com o nome da criança ainda gravado como o de quem assina (a IA pediu os
            # dados dela primeiro): o nome apontava para quem assina e o cpf_menor certo do extrator virou o cpf. Só pelo
            # nome não se tira um dado do campo da criança.
            destino = _TROCA_PARA_QUEM_ASSINA[fato.chave]
        elif (sobre_quem_assina and fato.chave == "nome_menor"
              and str(fato.valor or "").strip().lower() != nome_menor):
            # "o nome completo do responsável que vai assinar": é o nome de quem assina, nunca o da criança.
            destino = "nome_completo"
        elif (fato.chave == "nome_completo" and nome_menor and not pedido_de_correcao
              and str(fato.valor or "").strip().lower() == nome_menor):
            # O nome da criança (já gravado) não pode virar o nome de quem assina.
            destino = "descartar"
        if not destino:
            continue
        saida.eventos.append(_evento("dado_do_contrato_realocado", "info", "lawchat",
                                     f"{fato.chave} → {destino} pela última pergunta da IA (contrato do BPC infantil).",
                                     pergunta=trecho_da_pergunta[-160:]))
        fato.chave = destino
    extracao.fatos = [f for f in extracao.fatos if f.chave != "descartar"]
    _nome_da_crianca_guardado(entrada, extracao, saida, sobre_quem_assina and not pedido_de_correcao)


def _titular_crianca(fatos: dict[str, Any]) -> bool:
    """Quem vai receber é criança: idade abaixo de 18 ou, sem a idade, o filho de quem conversa (o contrato pergunta a
    data de nascimento depois; com 18 ou mais, dados_dos_fatos põe os dados dele(a) como titular)."""
    from app.contrato.dados import idade_do_titular

    idade = idade_do_titular(fatos)
    if idade is not None:
        return idade < 18
    return str(fatos.get("beneficiario_relacao") or "").strip().lower() == "filho"


def _nome_da_crianca_guardado(entrada: Entrada, extracao: Any, saida: Saida, sobre_quem_assina: bool) -> None:
    """O nome de quem assina chegou e o nome gravado antes (sem nome do menor) era o da criança: o nome dela vai para
    nome_menor em vez de se perder (B0607: "Sebastião" foi gravado como titular e a mãe, Cláudia, sobrescreveu)."""
    from app.cerebro.extrator import FatoExtraido

    anterior = str(entrada.fatos.get("nome_completo") or "").strip()
    novo = next((f for f in extracao.fatos if f.chave == "nome_completo"), None)
    if (not sobre_quem_assina or novo is None or not anterior or entrada.fatos.get("nome_menor")
            or any(f.chave == "nome_menor" for f in extracao.fatos)
            or normalizar_texto(str(novo.valor)) == normalizar_texto(anterior)):
        return
    extracao.fatos.append(FatoExtraido("nome_menor", anterior, "(nome do titular gravado antes)"))
    saida.eventos.append(_evento("dado_do_contrato_realocado", "info", "lawchat",
                                 "nome_completo anterior → nome_menor: chegou o nome de quem assina como responsável.",
                                 pergunta=""))


def _resposta_do_pedido_de_correcao(entrada: Entrada, extracao: Any, pergunta: str) -> None:
    """O sistema pediu UM dado do contrato ("Para finalizar seu contrato, preciso confirmar uma informação: a sua
    naturalidade...") e o extrator não gravou esse campo: a resposta do lead é esse dado. Sem isso o contrato pedia o
    mesmo dado de novo e o lead ia para a equipe (contrato_correcao_repetida), na rodada com leads reais de 26/11."""
    from app.contrato import dados as cdados
    from app.cerebro.extrator import FatoExtraido

    if "preciso confirmar uma informação" not in pergunta.lower():
        return
    pedidos = sorted((c for c, t in cdados.PEDIR.items() if t and t.lower() in pergunta.lower()),
                     key=lambda c: -len(cdados.PEDIR[c]))
    if not pedidos or pedidos[0] not in cdados.CAMPOS:
        return
    fato = cdados.CAMPOS[pedidos[0]]
    if any(f.chave == fato for f in extracao.fatos):
        return
    resposta = " ".join(str(n) for n in (entrada.novas or [])).strip()
    if 0 < len(resposta) <= 120:
        extracao.fatos.append(FatoExtraido(fato, resposta.rstrip(". "), resposta))


# ---------------------------------------------------------------------------- trava leve esgotada (bateria real, 30/11)
# Bateria real com o gpt-4.1-mini (Geral, Autismo, Maternidade): quando as duas tentativas acabavam com uma trava leve
# ainda de pé, o motor mandava ao lead o texto que a trava tinha barrado ("Você já tem advogado...?" pela 3ª vez, "Recebi,
# Luciana" sem arquivo, "OAB 123456, CNPJ 12.345.678/0001-90" de modelo). Agora, para as travas cujo conserto é tirar uma
# parte, o motor tira do texto só a frase barrada (a pergunta repetida; a 2ª pergunta; o "Recebi"; a frase com o dado de
# modelo; a promessa de análise). Se não sobrar texto, vale a outra tentativa com o mesmo conserto; se nem ela tiver
# texto, um texto de reserva neutro (TEXTO_SEM_O_BARRADO). As outras travas leves (sem pergunta no fim, emoção...) seguem
# como antes: não têm conserto por recorte, e o balão repetido já sai em _sem_baloes_ja_enviados.
TRAVAS_COM_RECORTE = ("pergunta_igual_seguida", "pergunta_pela_terceira_vez", "pergunta_de_dado_informado",
                      "duas_perguntas", "recebeu_sem_arquivo", "dado_do_escritorio_de_modelo", "promessa_de_analise",
                      "frase_proibida_bpc", "renda_falada_ao_lead", "advogado_negado", "ja_recebe_aa_negado",
                      "documento_ja_enviado", "prova_rural_sem_rural", "pensao_no_auxilio",
                      "nova_entrada_por_cima", "seguro_sem_carteira", "seguir_sem_documento",
                      "desfaz_desqualificacao")
TEXTO_SEM_O_BARRADO = "Tem mais alguma coisa sobre o seu caso que você queira me contar?"   # sem "Entendi!" (04/12)
# Balão que ficou só com vocativo ou conector depois de um recorte ("Adriana.", "Perfeito, Maria. Então."): sai.
_SO_CONECTOR = frozenset({"entao", "e", "certo", "ok", "perfeito", "otimo", "beleza", "bom", "tudo", "bem", "ta", "agora",
                          "entendi", "certinho", "combinado", "pronto", "isso", "ai", "aqui", "sim", "claro", "ah",
                          "olha", "veja", "obrigada", "obrigado", "muito", "maravilha", "show"})
# Desqualificação (ou encerramento) que promete uma análise que ninguém vai fazer (B0607, r8 e r9: "vou calcular para
# ver se conseguimos ajudar", "vou fazer uma análise para ver se o caso pode ser reavaliado").
_PROMETE_ANALISE = re.compile(r"\b(?:vou|vamos|irei|iremos|a gente vai) (?:fazer (?:uma|a) |dar uma )?(?:analis\w*|"
                              r"calcul\w*|avali\w*|reavali\w*|verific\w*|olhar com calma|estudar)\b|\breavaliad[oa]\b|"
                              r"\bvou (?:fazer|refazer) (?:a|as|uma) conta\w*\b")
ORIENTACAO_PROMESSA_DE_ANALISE = ("Não prometa análise, cálculo nem reavaliação: ninguém vai fazer isso depois. Ao "
                                  "desqualificar, explique o motivo do roteiro em 1 ou 2 frases. Se o caso ainda não tem "
                                  "um motivo claro do roteiro, não desqualifique: siga a qualificação com a próxima "
                                  "pergunta.")


# Auditoria de 10/12: a trava tirava a pergunta e o complemento dela ficava sozinho no balão ("Pode ser aproximado.",
# "Se sim, por quanto tempo?", "Se não lembrar, tudo bem."). O complemento sai junto com a pergunta barrada.
_COMPLEMENTO = re.compile(r"^(?:e |ou )?(?:se (?:sim|nao|for|lembrar|souber|tiver)|caso (?:sim|nao|tenha|lembre)|"
                          r"pode ser (?:aproximad\w*|mais ou menos|so o ano|(?:so )?(?:o )?(?:mes|ano)\b)|"
                          r"(?:mesmo )?que seja (?:aproximad\w*|mais ou menos)|mesmo que aproximad\w*|"
                          r"pode ser (?:so )?(?:uma? )?(?:estimativa|media|sim|nao)\b|preciso (?:dela|dele|disso) (?:pra|para)\b|"
                          r"nao precisa ser exat\w*|por quanto tempo|quanto tempo|quando|qual|desde quando)\b")


def _complemento_da_anterior(frase: str, outro_balao: bool = False) -> bool:
    """Frase que só completa a pergunta tirada logo antes ("Pode ser aproximado."). No balão seguinte (14/12, Alves:
    a pergunta saiu e "Pode ser aproximado." foi sozinho), só o complemento de verdade, nunca uma frase curta qualquer."""
    texto = normalizar_texto(frase)
    return bool(_COMPLEMENTO.search(texto)) or (not outro_balao and len(texto.split()) <= 3)


def _balao_quebrado(texto: str, fatos: dict[str, Any]) -> bool:
    """O texto só tem vocativo e conectores (o nome do lead, "Então.", "Perfeito,"): sozinho no balão não diz nada."""
    nomes = {p for c in ("nome", "nome_completo", "nome_menor") for p in normalizar_texto(str(fatos.get(c) or "")).split()}
    palavras = [p for p in normalizar_texto(texto).split() if p not in _SO_CONECTOR and p not in nomes]
    return not re.search(r"https?://", texto or "") and len(palavras) < 2


def _sobra_quebrada(texto: str, fatos: dict[str, Any]) -> bool:
    """Depois de tirar a frase repetida: sobrou só o vocativo ("Adriana.") ou uma abertura pendurada ("Perfeito, Maria.
    Então."). A abertura que acolhe ("Entendo.") fica."""
    nomes = {p for c in ("nome", "nome_completo", "nome_menor") for p in normalizar_texto(str(fatos.get(c) or "")).split()}
    palavras = normalizar_texto(texto).split()
    return bool(palavras) and (all(p in nomes or p in ("entao", "e", "agora", "ai") for p in palavras)
                               or palavras[-1] in ("entao", "e", "mas", "agora")
                               # "O BPC." (9f621a52), "Ele não." (59cb9119): artigo ou pronome e uma palavra só
                               or (len(palavras) == 2 and palavras[0] in ("o", "a", "os", "as", "ele", "ela", "seu", "sua")))


def _frase_barrada(entrada: Entrada, saida: Saida, frase: str, codigos: set[str], valores: dict[str, str]) -> bool:
    if "?" in frase:
        if "pergunta_igual_seguida" in codigos and _pergunta_igual_seguida(entrada, [frase]):
            return True
        if "pergunta_pela_terceira_vez" in codigos and _pergunta_pela_terceira_vez(entrada, [frase]):
            return True
        if "pergunta_de_dado_informado" in codigos and (
                _pergunta_de_dado_informado([frase], saida.fatos_depois, entrada.novas)
                or _pergunta_de_quem_e_a_renda([frase], entrada, saida)):
            return True
    if "recebeu_sem_arquivo" in codigos and _recebeu_sem_arquivo(entrada, [frase]):
        return True
    if "dado_do_escritorio_de_modelo" in codigos and _dado_do_escritorio_inventado(entrada, [frase], valores):
        return True
    if "frase_proibida_bpc" in codigos and _FRASE_PROIBIDA_BPC.search(normalizar_texto(frase)):
        return True
    if "renda_falada_ao_lead" in codigos and _FALA_DE_LIMITE.search(normalizar_texto(frase)):
        return True
    if "documento_ja_enviado" in codigos and "?" in frase and _PERGUNTA_DE_DOCUMENTO.search(normalizar_texto(frase)):
        return True
    if "prova_rural_sem_rural" in codigos and _PEDE_PROVA_RURAL.search(normalizar_texto(frase)):
        return True
    if "pensao_no_auxilio" in codigos and "?" in frase and _PERGUNTA_DE_PENSAO.search(normalizar_texto(frase)):
        return True
    if "advogado_negado" in codigos and _DIZ_QUE_TEM_ADVOGADO.search(normalizar_texto(frase)):
        return True
    if "ja_recebe_aa_negado" in codigos and _DIZ_QUE_JA_RECEBE_AA.search(normalizar_texto(frase)):
        return True
    if "nova_entrada_por_cima" in codigos and _NOVA_ENTRADA_POR_CIMA.search(normalizar_texto(frase)):
        return True
    if "seguro_sem_carteira" in codigos and "?" in frase and _PERGUNTA_DE_SAIDA_OU_SEGURO.search(normalizar_texto(frase)):
        return True
    if "seguir_sem_documento" in codigos and _SEGUE_SEM_DOCUMENTO.search(normalizar_texto(frase)):
        return True
    if "desfaz_desqualificacao" in codigos and _DESFAZ_DESQUALIFICACAO.search(normalizar_texto(frase)):
        return True
    return "promessa_de_analise" in codigos and bool(_PROMETE_ANALISE.search(normalizar_texto(frase)))


def _recortar(entrada: Entrada, saida: Saida, mensagens: list[dict[str, Any]], codigos: set[str], sistema: str,
              contrato: bool, valores: dict[str, str]) -> tuple[list[dict[str, Any]], list[str]]:
    """As mensagens sem as frases barradas e a lista do que saiu. Duas perguntas: fica a 1ª (as outras saem)."""
    tiradas: list[str] = []
    ficam: list[dict[str, Any]] = []
    ja_tem_pergunta = False
    anterior_tirada = False                  # a última frase do balão anterior saiu (o complemento dela sai junto)
    for m in mensagens:
        if m.get("tipo") != "texto":
            ficam.append(m)
            anterior_tirada = False
            continue
        texto = str(m.get("texto") or "")
        if re.search(r"(?m)^\s*(?:[-•·*]|\d+[.)]|[^\n:?]{1,30}:\s)", texto) and not (
                codigos & {"recebeu_sem_arquivo", "dado_do_escritorio_de_modelo"}):
            ficam.append(m)                  # lista ou resumo de dados ("Nome: ..."): não se recorta
            ja_tem_pergunta = ja_tem_pergunta or "?" in texto
            anterior_tirada = False
            continue
        partes = []
        tiradas_aqui = 0
        outro_balao = anterior_tirada
        # Frase = até o ponto seguido de espaço (o CNPJ "12.345.678/0001-90" e o "R$ 1.750" ficam inteiros).
        for frase in (f + " " for f in re.split(r"(?<=[.!?…])\s+|\n+", texto) if f.strip()):
            if _frase_barrada(entrada, saida, frase, codigos, valores) or (
                    anterior_tirada and _complemento_da_anterior(frase, outro_balao and not partes and not tiradas_aqui)):
                tiradas.append(frase.strip())
                tiradas_aqui += 1
                anterior_tirada = True
                continue
            anterior_tirada = False
            if "?" in frase and "duas_perguntas" in codigos and _perguntas_juntas([frase], sistema, contrato):
                if ja_tem_pergunta:
                    tiradas.append(frase.strip())
                    tiradas_aqui += 1
                    continue
                ja_tem_pergunta = True
            partes.append(frase)
        resto = re.sub(r"[ \t]{2,}", " ", "".join(partes)).strip()
        if tiradas_aqui and re.search(r"\bvoce (?:comentou|disse|falou|informou|mencionou|contou)\b",
                                      normalizar_texto(resto)):
            resto = ""                       # "Você recebeu auxílio-doença? Você comentou que não recebeu.": sai inteiro
        if tiradas_aqui and "?" not in resto:
            # "Só pra eu não errar." sem a pergunta que vinha depois (Coelho 488fce42, 20/12).
            resto = re.sub(r"(?:^|(?<=[.!]) )S[óo] (?:pra|para) (?:eu )?(?:n[ãa]o errar|confirmar|entender)[^.!?]{0,15}[.:]?$",
                           "", resto, flags=re.I).strip()
        if resto and not (tiradas_aqui and _balao_quebrado(resto, saida.fatos_depois)):
            ficam.append(m if resto == texto.strip() else {**m, "texto": resto})
    return ficam, tiradas


TEXTO_DE_SEGUIR = "Posso seguir com o próximo passo do seu caso?"
_RESUMO_DO_CONTRATO = re.compile(r"(?is)nome completo\s*:.*\bcpf\s*:")
TEXTO_GERAR_COM_OS_DADOS = "Posso gerar o seu contrato com esses dados?"


# 16/12 (Alves 76fcd673): o lead escreveu "não era registrado", um "Isso" mal lido gravou CLT e esta trava barrou o
# Período de Graça que a IA pediu (o lead informal fechou contrato). O que o próprio lead escreveu vence o CLT gravado:
# a trava não barra o Período de Graça e quem decide é a conta das datas.
_SEM_REGISTRO_PELO_LEAD = re.compile(
    r"\b(?:nao (?:era|estava|estou|fui|sou|tinha|tava) (?:registrad\w*|fichad\w*|de carteira)|sem (?:registro|carteira|"
    r"ser registrad\w*)|nao tinha carteira|informal|bico|desempregad\w*|tinha saido da empresa|tinha sido demitid\w*|"
    r"acabado de ser demitid\w*)\b")


def _lead_disse_sem_registro(entrada: Entrada) -> bool:
    textos = [str(m.get("texto") or "") for m in entrada.historico or [] if m.get("autor") == "lead"]
    return any(_SEM_REGISTRO_PELO_LEAD.search(normalizar_texto(t)) for t in [*textos, *map(str, entrada.novas or [])])


def _sem_resumo_repetido_solto(entrada: Entrada, saida: Saida, mensagens: list[dict[str, Any]],
                               etapa: str) -> list[dict[str, Any]]:
    """15/12 (Alves 76fcd673): o lead disse "o contrato aí está tudo certo" e perguntou o prazo; a IA mandou o resumo de
    novo, o "Vamos confirmar" e o "Está tudo certo?" saíram (já ditos/já respondidos) e o bloco de dados foi sozinho, duas
    vezes ("Qual o motivo que tá repetindo essa mensagem com meus dados?"). Resumo já mostrado e nenhuma pergunta na
    resposta: o bloco sai; se não sobrar texto, vai o pedido curto para gerar o contrato."""
    if not any(m.get("autor") in ("você", "ia") and _RESUMO_DO_CONTRATO.search(str(m.get("texto") or ""))
               for m in entrada.historico or []):
        return mensagens
    textos = [str(m.get("texto") or "") for m in mensagens if m.get("tipo") == "texto"]
    if not any(_RESUMO_DO_CONTRATO.search(t) for t in textos) or any("?" in t for t in textos):
        return mensagens
    ficam = [m for m in mensagens if not (m.get("tipo") == "texto" and _RESUMO_DO_CONTRATO.search(str(m.get("texto") or "")))]
    if not any(m.get("tipo") == "texto" for m in ficam):
        ficam = ficam + [{"tipo": "texto", "texto": TEXTO_GERAR_COM_OS_DADOS}]
    saida.eventos.append(_evento("resumo_repetido_retirado", "info", "lawchat",
                                 "A IA ia mandar de novo o resumo dos dados, sem pergunta; o bloco não foi enviado.",
                                 etapa=etapa))
    return ficam


TEXTO_FALTA_UM_DETALHE = "Falta só um detalhe para eu gerar o seu contrato."


def _erros_do_contrato(entrada: Entrada, saida: Saida) -> list[Any]:
    from app.contrato import dados as cdados

    return cdados.validar_dados(cdados.dados_dos_fatos(saida.fatos_depois), entrada.fatos_sistema.get("telefone"),
                                entrada.obrigatorios_contrato or cdados.OBRIGATORIOS_PADRAO, fatos=saida.fatos_depois)[1]


def _motivo_do_dado_errado(campo: str, fatos: dict[str, Any]) -> str:
    """CPF ou CEP que o lead já mandou e não confere: o motivo, com o número que ficou anotado ("" = o dado só falta)."""
    from app.contrato import dados as cdados

    valor = str(fatos.get(cdados.CAMPOS.get(campo, campo)) or "").strip()
    if not re.search(r"\d", valor) or campo not in ("cpf", "cpfdomenor", "cep"):
        return ""
    if campo == "cep":
        return f"O CEP que anotei ({valor}) não tem os 8 números."
    return f"O CPF que anotei ({valor}) não passou na conferência: deve ter algum número trocado ou faltando."


def _pedido_do_contrato(entrada: Entrada, erro: Any, fatos: dict[str, Any]) -> str:
    """20/12 (Paloma ee12eaf5): "Agora me passa o seu CPF, por favor?" três vezes a quem já tinha mandado o CPF, sem dizer
    que um número não conferia. O pedido leva o motivo; se ele já foi dito, pede a foto do documento."""
    motivo = _motivo_do_dado_errado(erro.campo, fatos)
    if not motivo:
        return f"Agora me passa {erro.pedir}, por favor?"
    if any(normalizar_texto(motivo) in normalizar_texto(str(m.get("texto") or "")) for m in entrada.historico or []
           if m.get("autor") != "lead"):
        return "Esse número ainda não confere. Pode me mandar uma foto do documento em que ele aparece?"
    return f"{motivo} Pode conferir e me mandar de novo?"


def _pergunta_de_reserva(entrada: Entrada, saida: Saida, contrato: bool, com_texto: bool, produto: Any = None,
                         etapa: str = "", atuais: list[dict[str, Any]] | None = None) -> str:
    """O que retoma a conversa quando o recorte tirou a pergunta: no contrato, o próximo dado que falta (B0607 r25: o
    "Tem mais alguma coisa sobre o seu caso?" saiu no meio da coleta); fora dele, a pergunta de reserva (sem o
    "Entendi!" quando sobrou o texto da IA)."""
    if com_texto and saida.intencoes.get("pausa_temporaria"):
        return ""                    # o lead pediu um tempo: a despedida curta fecha a resposta (19/12)
    if saida.contexto.get("recusou_dados_agora"):
        return PERGUNTA_DO_RECEIO
    if contrato:
        from app.contrato import dados as cdados

        _, erros = cdados.validar_dados(cdados.dados_dos_fatos(saida.fatos_depois), entrada.fatos_sistema.get("telefone"),
                                        entrada.obrigatorios_contrato or cdados.OBRIGATORIOS_PADRAO,
                                        fatos=saida.fatos_depois)
        pedidos = [e for e in erros if e.campo != "telefone"]
        if pedidos:
            return _pedido_do_contrato(entrada, pedidos[0], saida.fatos_depois)
        # Meire (15/12, ef937bd4): o resumo já tinha sido mostrado e confirmado; saiu "Estamos gerando o seu contrato." e
        # a reserva ofereceu o resumo de novo. Resumo já mostrado: o próximo passo é o contrato, sem pergunta.
        # 15/12 (Andre 6792fb3c): o resumo saiu nesta mesma resposta e a reserva perguntou "Posso te mostrar o resumo?".
        if any(m.get("autor") in ("você", "ia") and _RESUMO_DO_CONTRATO.search(str(m.get("texto") or ""))
               for m in entrada.historico or []) or any(
                m.get("tipo") == "texto" and _RESUMO_DO_CONTRATO.search(str(m.get("texto") or "")) for m in atuais or []):
            return ""
        return "Posso te mostrar o resumo dos dados para você conferir?"
    if etapa == "closer" or _familia(produto) in _FAMILIAS_COM_PROXIMO_PASSO:
        passo = _proximo_passo_do_roteiro(entrada, saida, produto, etapa, atuais)
        # Sem próximo passo certo (motivo de desqualificar, recusa, dúvida em aberto): o texto da IA vai sem enchimento.
        if not passo and not com_texto and _recusou_ou_vai_pensar(entrada):
            return _uma_vez(entrada, TEXTO_SEM_PRESSA) or ""
        if passo or com_texto or etapa == "closer":
            return passo or ""
        # Sem texto nenhum e com um motivo de desqualificar anotado: a confirmação do motivo (uma vez), nunca a genérica.
        from app.cerebro import catalogo
        motivo = catalogo.motivo_de_desqualificar(getattr(produto, "config", {}) or {}, saida.fatos_depois)
        if motivo and motivo[0] in PERGUNTA_DO_MOTIVO:
            confirma = (PERGUNTA_ASSINOU_COM_ADVOGADO if motivo[0] == "tem_advogado_no_caso"
                        else "Só pra eu não errar: " + PERGUNTA_DO_MOTIVO[motivo[0]])
            if not _a_casa_ja_disse(entrada, confirma):
                return confirma
        return "" if _a_casa_ja_disse(entrada, TEXTO_SEM_O_BARRADO) else TEXTO_SEM_O_BARRADO
    elif proxima := _proxima_pergunta_do_sdr(produto, etapa, saida.fatos_depois, entrada.historico):
        return proxima
    reserva = TEXTO_SEM_O_BARRADO.split("! ", 1)[-1]
    ja = normalizar_texto(" ".join(str(m.get("texto") or "") for m in entrada.historico or []
                                   if m.get("autor") in ("você", "ia")))
    if normalizar_texto(reserva)[:40] in ja:
        # 12/12 (lead 26fa782f): "Tem mais alguma coisa sobre o seu caso?" já tinha sido feita e respondida ("N"); o
        # recorte a mandou de novo. Já feita: vai a pergunta de seguir.
        # Varredura 12/12 (Elson, 9492cdc5): "Posso seguir...?" saiu 3 vezes, cada uma depois de um "Sim". Já feita
        # também: nada de reserva (a resposta vai sem ela, em vez de repetir).
        if normalizar_texto(TEXTO_DE_SEGUIR)[:40] in ja:
            return ""
        return TEXTO_DE_SEGUIR
    return reserva if com_texto else TEXTO_SEM_O_BARRADO


# Pedido do dono (09/12: "o motor trava e a IA fica repetindo, parece lerda"): quando o recorte tira a pergunta, o
# "Tem mais alguma coisa sobre o seu caso...?" desviava do roteiro. No SDR, vale a próxima pergunta que falta na ficha.
_PROXIMAS_DO_SDR: dict[str, tuple[tuple[tuple[str, ...], str], ...]] = {
    "auxilio_acidente": (
        (("acidente_ano",), "Em que mês e ano aconteceu o acidente? Pode ser aproximado."),
        (("auxilio_doenca",), "Você recebeu auxílio-doença na época do acidente?"),
        (("sequela",), "O acidente deixou alguma sequela ou limitação, mesmo que leve?"),
        (("vinculo_na_data",), "Na época do acidente, você trabalhava de carteira assinada?"),
        # 09/12 (dono): aposentadoria não é pergunta do roteiro (só vale quando o lead conta); fora da reserva.
        (("tem_advogado_no_caso",), "Você já tem advogado cuidando desse pedido?"),
    ),
    "bpc": (
        (("recebe_beneficio",), "Quem vai receber já recebe algum benefício do INSS hoje, como BPC, aposentadoria ou pensão?"),
        (("pessoas_na_casa",), "Quantas pessoas moram na mesma casa, contando com quem vai receber?"),
        (("renda_total_reais", "renda_casa"), "E dessas pessoas, quem trabalha ou recebe algum dinheiro por mês, e mais ou "
                                              "menos quanto?"),
        (("tem_advogado_no_caso",), "Você já tem advogado cuidando desse pedido?"),
    ),
}


# 11/12 (leads reais da Coelho): a reserva mandou "Você já tem advogado cuidando desse pedido?" depois de o lead dizer
# "não" (a leitura do "não" falhou) e "Em que mês e ano aconteceu o acidente?" logo depois de a IA perguntar o mesmo.
# Assunto que a IA já perguntou na conversa não volta pela reserva: a ficha pode estar vazia, mas o lead já ouviu.
_ASSUNTO_DA_RESERVA: dict[str, re.Pattern[str]] = {
    "acidente_ano": re.compile(r"\b(?:mes|ano|quando)\b.{0,40}\bacidente|\bacidente\b.{0,40}\b(?:mes|ano|quando)\b"),
    "auxilio_doenca": re.compile(r"auxilio.?doenca|\bafastad"),
    "sequela": re.compile(r"\bsequela|\blimitac"),
    "vinculo_na_data": re.compile(r"\bcarteira\b|\bclt\b|\bregistrad"),
    "tem_advogado_no_caso": re.compile(r"\badvogad|\bpor conta propria\b"),
    "recebe_beneficio": re.compile(r"\brecebe\b.{0,40}\bbeneficio"),
    "pessoas_na_casa": re.compile(r"\bquantas pessoas\b|\bmoram\b"),
    "renda_total_reais": re.compile(r"\brenda\b|\bquanto\b.{0,30}\b(?:ganha|recebe)|\btrabalha\b"),
}


_PERGUNTA_AO_PROPRIO = {
    "recebe_beneficio": "Você já recebe algum benefício do INSS hoje, como BPC, aposentadoria ou pensão?",
    "pessoas_na_casa": "Quantas pessoas moram na sua casa, contando com você?",
}


def _ia_ja_perguntou(chave: str, historico: list[dict[str, Any]] | None) -> bool:
    padrao = _ASSUNTO_DA_RESERVA.get(chave)
    if padrao is None:
        return False
    for m in historico or ():
        texto = str(m.get("texto") or "")
        if m.get("autor") in ("ia", "você", "atendente") and "?" in texto and padrao.search(normalizar_texto(texto)):
            return True
    return False


def _proxima_pergunta_do_sdr(produto: Any, etapa: str, fatos: dict[str, Any],
                             historico: list[dict[str, Any]] | None = None) -> str | None:
    if etapa != "sdr" or produto is None:
        return None
    familia = _familia(produto)
    lista = _PROXIMAS_DO_SDR.get("bpc" if _e_bpc(familia) and familia != "reativacao_bpc" else familia)
    for chaves, pergunta in lista or ():
        if all(fatos.get(c) in (None, "") for c in chaves) and not _ia_ja_perguntou(chaves[0], historico):
            # Elson 68280ae0 (16/12): "Quem vai receber já recebe...?" para quem pede para si.
            return _PERGUNTA_AO_PROPRIO.get(chaves[0], pergunta) if fatos.get("beneficiario_relacao") == "proprio" else pergunta
    return None


# Auditoria de 13 a 19/12 (1.756 leads): "Tem mais alguma coisa sobre o seu caso que você queira me contar?" saiu 120 vezes
# e "Posso seguir com o próximo passo do seu caso?" 63, no lugar do passo que faltava: o lead respondia "Sim", "Não" ou
# "Tipo o quê?" e a conversa não andava. A reserva agora é sempre o próximo passo do roteiro, pelo que já foi dito.
_FAMILIAS_COM_PROXIMO_PASSO = ("auxilio_acidente", "bpc_infantil", "bpc_idoso", "bpc_geral")
TEXTO_SEM_PRESSA = "Sem problema! Se quiser seguir, é só me chamar aqui."
PERGUNTA_ASSINOU_COM_ADVOGADO = ("Só pra eu não errar: você chegou a assinar contrato ou procuração com algum advogado para "
                                 "esse pedido?")
PERGUNTA_SEQUELA_DE_NOVO = "Só pra eu não errar: depois do acidente ficou alguma dor, perda de força ou dificuldade, mesmo que leve?"
PERGUNTA_VINCULO_DE_NOVO = "Só pra eu não errar: no dia do acidente você estava com a carteira assinada ou sem registro?"
PERGUNTA_ANO_DA_SAIDA = "Só pra eu conferir: em que ano, mais ou menos, você saiu do seu último emprego de carteira assinada?"
PERGUNTA_BENEFICIO_DE_NOVO = ("Só pra eu não errar: quem vai receber tem hoje algum benefício do INSS caindo na conta, como "
                              "aposentadoria ou pensão?")
PERGUNTA_DO_LAUDO = "Já tem algum laudo ou relatório que fale da condição de saúde? Se ainda não tiver, tudo bem."
PERGUNTA_DO_CADUNICO = "A família tem o CadÚnico, o cadastro do CRAS, atualizado?"
_RESPOSTA_NAO = re.compile(r"^(?:(?:oi|olha|bom dia|boa tarde|boa noite)\s+)?(?:(?:ainda|por enquanto) )?(?:nao|n|nunca|nenhum|"
                           r"negativo|nada)\b|^(?:to |estou )?sem advogado\b")
_CITA_ADVOGADO = re.compile(r"\b(?:a[dv]?[ei]?vogad|devogad|doutor|escritorio|defensor|procurac|contrato|processo)\w*|"
                            r"\b(?:ele|ela|outro|outra)\b(?! (?:beneficio|auxilio|coisa))")
_NEGA_O_ADVOGADO = re.compile(
    r"\b(?:nao|sem)\b.{0,15}\badvogad\w*|\b(?:ele|ela) (?:ainda )?nao (?:tem|possui)\b|"
    r"\bnao (?:\w+ )?(?:assinei|assinou|entrei|tenho|fiz|fechei)\b.{0,20}\b(?:contrato|processo|procurac)\w*")
_RECUSA_OU_PENSA = re.compile(
    r"\bnao quero(?: (?:mais|seguir|continuar|nao|isso|nada|advogad[oa]|obrigad[oa]))*$|\bnao quero (?:mais|seguir|continuar|"
    r"advogad[oa])\b|\bnao (?:tenho (?:mais )?interesse|vou querer)\b|\bsem interesse\b|\bvou (?:pensar|esperar|aguardar)\b|"
    r"\bvou (?:falar|conversar|ver) com\b(?! (?:voces?|vcs?|(?:o |a )?(?:senhora?|doutora?|shr|sra?))\b)|"
    r"\bja fechei com\b|\b(?:insistent\w*|insistenci\w*|para de (?:mandar|insistir))\b|\badvogado do estado\b|"
    r"\bvou (?:na|para a|pra|pela|procurar a) defensoria\b|\bvou (?:deixar|continuar|ficar|seguir) com "
    r"(?:(?:o|a|meu|minha|esse|essa|outr[oa]) )*(?:advogad\w*|escritorio|doutora?|ele|ela|outr[oa])\b|"
    r"\b(?:estou|to) (?:decidindo|pensando)\b(?! em\b)|\b(?:passar|depois d|esperar|apos) ?(?:\w+ ){0,2}virada d[eo] ano\b|"
    r"\b(?:so|deix\w*)\b.{0,60}\b(?:ano|mes) que vem\b|\bpassar (?:esse |o |seu )*contato\b|"
    r"\bpassar (?:pra|para) (?:ela|ele)\b")
_AUDIO_NAO_CHEGOU = re.compile(r"\bnao (?:chegou|abriu|abre|carregou|consegui (?:ouvir|abrir|escutar)|veio)\b")
_SO_AGRADECEU = re.compile(
    r"(?:(?:ok|ta|bom|bem|certo|beleza|entendi|muito|por|tudo|pela|atencao|nao)\s+)*(?:obrigad[oa]|obg|valeu)"
    r"(?:\s+(?:viu|mesmo|por|tudo|pela|atencao|doutora?|senhora?))*")


def _recusou_ou_vai_pensar(entrada: Entrada) -> bool:
    """O lead recusou, reclamou da insistência ou vai falar com alguém (Elson 6d433465 e 1736b722, Fernando 3c97bf49):
    a pergunta de seguir não entra."""
    from app.followup import agente as followup

    if any(followup.recusa_na_fala(str(t)) for t in entrada.novas or []):
        return True
    # Só o fim do lote: num áudio longo, "vou falar com o médico" ou "ano que vem" no meio do relato não é recusa.
    novas = normalizar_texto(" ".join(map(str, entrada.novas or []))).strip(" .!,;:")[-200:]
    # "Tinha um mais eu desisti" (1ec93c3a) conta o passado com outro advogado; não é desistir daqui.
    return bool(_RECUSA_OU_PENSA.search(novas) or _LEAD_DESISTIU.search(
        re.sub(r"\b(?:mais|mas|ai|entao|eles?|elas?) (?:eu )?desisti\b", " ", novas)))


def _a_casa_ja_disse(entrada: Entrada, texto: str) -> bool:
    alvo = normalizar_texto(texto)[:60]
    return any(m.get("autor") != "lead" and alvo in normalizar_texto(str(m.get("texto") or ""))
               for m in entrada.historico or [])


def _uma_vez(entrada: Entrada, pergunta: str) -> str | None:
    return None if _a_casa_ja_disse(entrada, pergunta) else pergunta


def _convite_do_closer(produto: Any) -> str:
    return f"Posso te explicar como funciona {_NOME_DO_BENEFICIO.get(_familia(produto), 'o benefício')}?"


def _falta_do_advogado(entrada: Entrada, saida: Saida) -> str | None:
    """"" = respondido que não tem; pergunta = falta saber; None = não dá para convidar. O "não" que não virou fato vale
    como resposta (Coelho, 11/12: não perguntar de novo); "tinha um mas ele deu por encerrado", "advogada sumiu" e "já
    fechei com outro" (Viana 45f5c908, Meire 1ae8603d, Coelho d64e4570) pedem uma confirmação só."""
    valor = str(saida.fatos_depois.get("tem_advogado_no_caso") or "")
    if valor == "nao":
        return ""
    if valor == "sim":
        return None
    conversa = [(m.get("autor"), str(m.get("texto") or "")) for m in entrada.historico or []]
    conversa += [("lead", str(t)) for t in entrada.novas or []]
    feitas = [i for i, (autor, texto) in enumerate(conversa) if autor != "lead" and any(
        _PERGUNTA_DO_ADVOGADO.search(normalizar_texto(q)) or "com algum advogado" in normalizar_texto(q)
        for q in _PERGUNTA.findall(texto))]
    if not feitas:
        return "Você já tem advogado cuidando desse pedido?"
    respostas = []
    for autor, texto in conversa[feitas[-1] + 1:]:
        if autor == "lead":
            respostas.append(normalizar_texto(texto))
        elif respostas:
            break
    respostas = [r for r in respostas if r]
    if respostas and any(_RESPOSTA_NAO.search(r) for r in respostas) and not any(
            _CITA_ADVOGADO.search(_NEGA_O_ADVOGADO.sub(" ", r)) for r in respostas):
        return ""
    return _uma_vez(entrada, PERGUNTA_ASSINOU_COM_ADVOGADO)


def _falta_para_o_closer(entrada: Entrada, saida: Saida, produto: Any, etapa: str) -> str | None:
    """O que falta para convidar o lead para o Closer, no SDR ou no Período de Graça: a pergunta que falta, "" quando está
    tudo respondido e nada desqualifica, ou None quando não é hora de convidar. Usa as mesmas contas das travas da
    passagem: o convite do motor nunca passa na frente delas."""
    from app.cerebro import catalogo

    fatos, familia = saida.fatos_depois, _familia(produto)
    config = getattr(produto, "config", {}) or {}
    if (catalogo.motivo_de_desqualificar(config, fatos) or fatos.get(MARCA_DESQ_A_CONFIRMAR)
            or saida.contexto.get("desqualificacao_no_closer") or fatos.get(MARCA_SERVIDOR_SEM_REGIME)
            or fatos.get(MARCA_ACIDENTE_CRIANCA) or "outro_beneficio" in saida.sinais
            or _equipe_disse_que_nao_segue(entrada) or _nao_entendeu(entrada)):
        return None
    if _assinou_com_outro_advogado(entrada) and str(fatos.get("tem_advogado_no_caso") or "") != "nao":
        return None
    if fatos.get(MARCA_OUTRO_ESCRITORIO):
        return _uma_vez(entrada, PERGUNTA_OUTRO_ESCRITORIO)
    if (advogado := _falta_do_advogado(entrada, saida)) == PERGUNTA_ASSINOU_COM_ADVOGADO:
        return advogado                  # o lead acabou de falar de um advogado sem dizer se ele cuida do caso
    if etapa == "sdr" and (proxima := _proxima_pergunta_do_sdr(produto, etapa, fatos, entrada.historico)):
        return proxima
    if familia == "auxilio_acidente":
        return _falta_para_o_closer_auxilio(entrada, saida, produto, etapa)
    return _falta_para_o_closer_bpc(entrada, saida, produto) if etapa == "sdr" else None


def _falta_para_o_closer_auxilio(entrada: Entrada, saida: Saida, produto: Any, etapa: str) -> str | None:
    fatos = saida.fatos_depois
    if _doenca_sem_acidente(entrada):
        return None
    if _causa_nao_confirmada(entrada):
        return _uma_vez(entrada, PERGUNTA_DA_CAUSA)
    vinculo, especial = str(fatos.get("vinculo_na_data") or ""), _segurado_especial(entrada, saida)
    if etapa == "periododegraca":
        if _saida_depois_do_acidente(fatos):
            return _uma_vez(entrada, PERGUNTA_SAIDA_DO_PERIODO)
        if falta := _falta_no_periodo_de_graca(entrada, saida):
            return falta
        if vinculo != "clt" and not especial and not _ano(fatos.get("demissao_ano")) \
                and fatos.get("demissao_meses_antes_do_acidente") in (None, "") \
                and str(fatos.get("demissao_ha_muitos_anos") or "") != "sim" \
                and (str(fatos.get("auxilio_doenca") or "") != "sim" or vinculo == "mei_autonomo_ci") \
                and not fatos.get(MARCA_SEM_CARTEIRA_ANTES) and not _negou_carteira_antes(entrada) \
                and not _lead_nao_sabe(entrada):
            # Alves cbf8cc9c: a IA perguntou a saída e ele contou o nome da empresa. Sem a data não há conta: outra vez só.
            return _uma_vez(entrada, PERGUNTA_ANO_DA_SAIDA)
        pelo_auxilio = str(fatos.get("auxilio_doenca") or "") == "sim" and vinculo != "mei_autonomo_ci"
        cobertura = contexto.cobertura_na_data_do_acidente(fatos, _regras_do_periodo(entrada, produto))
        # "falta_seguro": já foi perguntado e o lead não sabe; o roteiro manda seguir (a equipe confere no CNIS).
        if not (vinculo == "clt" or especial or pelo_auxilio or (cobertura and cobertura[0] in ("dentro", "falta_seguro"))):
            return None
    else:
        if fatos.get("sequela") in (None, ""):
            return _uma_vez(entrada, PERGUNTA_SEQUELA_DE_NOVO)
        if _sem_vinculo_na_data_pelo_lead(entrada, saida) and not especial:
            # Alves cbf8cc9c e 7a8a312d, Cláudio 18c77ff0: faltava a saída do emprego e saiu "Tem mais alguma coisa?".
            return None if fatos.get(MARCA_SEM_CARTEIRA_ANTES) else _falta_no_periodo_de_graca(entrada, saida)
        if vinculo in ("", "nao_sabe") and not especial:
            return _uma_vez(entrada, PERGUNTA_VINCULO_DE_NOVO)
        if (vinculo != "clt" and not especial) or (especial and fatos.get("documentos_rurais") in (None, "")):
            return None
    if _falta_o_ano_do_acidente(entrada, saida):
        return PERGUNTA_ANO_DO_ACIDENTE
    if fatos.get("documento_medico") in (None, "") and catalogo_sem_documento_desqualifica(produto, saida):
        return _uma_vez(entrada, PERGUNTA_DOCUMENTO_MEDICO)
    return _falta_do_advogado(entrada, saida)


def _falta_para_o_closer_bpc(entrada: Entrada, saida: Saida, produto: Any) -> str | None:
    fatos = saida.fatos_depois
    if (_bpc_para_equipe(produto, fatos) or _fechamento_futuro_bpc(produto, fatos) or _crianca_longe_dos_pais(fatos)
            or _faixa_da_renda_bpc(produto, fatos) in ("gastos", "acima")
            or str(fatos.get("pedido_bpc") or "") == "na_justica"
            or fatos.get("recebe_beneficio") in ("auxilio_doenca", "outro")
            or (fatos.get("beneficiario_idade") in (None, "") and fatos.get("condicao_saude") in (None, ""))):
        return None
    if fatos.get("recebe_beneficio") in (None, ""):
        return _uma_vez(entrada, PERGUNTA_BENEFICIO_DE_NOVO)
    if fatos.get("renda_total_reais") in (None, ""):
        if _RENDA_SEM_MES.search(normalizar_texto(str(fatos.get("renda_casa") or ""))):
            return _uma_vez(entrada, PERGUNTA_RENDA_DO_MES)
        if fatos.get("renda_casa") in (None, "") and str(fatos.get("renda_a_conferir") or "") != "sim":
            # Elson 1b5382ba ("faço faxina"): já perguntada demais ou já reformulada, segue com a renda "a confirmar".
            if not _renda_perguntada_demais(entrada, produto, [PERGUNTA_RENDA_DO_MES]) \
                    and not _a_casa_ja_disse(entrada, PERGUNTA_RENDA_DO_MES):
                return PERGUNTA_RENDA_DO_MES
    if _falta_pedido_bpc(produto, fatos, entrada):
        return PERGUNTA_DO_PEDIDO_BPC
    conversa = normalizar_texto(" ".join([*(str(m.get("texto") or "") for m in entrada.historico or []),
                                          *map(str, entrada.novas or [])]))
    idade = _numero(fatos.get("beneficiario_idade"))
    # Elson 68280ae0 e fb00810e: faltavam o laudo e o CadÚnico. Uma vez cada, e a resposta nunca impede de seguir.
    if fatos.get("condicao_saude") not in (None, "") and (idade is None or idade < 65) \
            and not re.search(r"\blaudo\w*|\brelatorio\w*", conversa):
        return PERGUNTA_DO_LAUDO
    if not _FALA_DE_CADUNICO.search(conversa):
        return PERGUNTA_DO_CADUNICO
    advogado = _falta_do_advogado(entrada, saida)
    if advogado == "" and str(fatos.get("beneficiario_relacao") or "") == "outro" and (idade is None or idade < 18):
        return None                      # quem assina pela criança ainda precisa ser confirmado (roteiro)
    return advogado


_PERGUNTOU_A_COLETA = re.compile(r"\b(?:iniciar|comecar) (?:a |com a )?(?:coleta|sua ficha|o seu contrato|seu contrato)\b|"
                                 r"\bseguir\w* com a (?:sua )?(?:ficha|coleta|contratacao)\b")
_PERGUNTOU_SE_ENTENDEU_O_BENEFICIO = re.compile(r"\bentende\w*\b.{0,30}\bcomo\b.{0,20}\bfunciona\b")
_PERGUNTOU_DOS_HONORARIOS = re.compile(r"\b(?:explicar|falar|mostrar)\b.{0,60}\bhonorari")
_PERGUNTOU_SE_PODE_EXPLICAR = re.compile(r"\bposso (?:te |lhe )?(?:explicar|mostrar)\b.{0,40}\bfunciona\b")
_EXPLICACAO_NO_NOME = r"como-funciona|explicando"
PERGUNTA_ENTENDEU_O_BENEFICIO = "Conseguiu entender certinho como funciona o benefício?"
PERGUNTA_ENTENDEU_OS_HONORARIOS = "Conseguiu entender certinho as condições dos honorários?"
PERGUNTA_DOS_HONORARIOS = "Posso te explicar de forma simples como funcionam os honorários?"
PERGUNTA_DA_COLETA = "Podemos iniciar a coleta dos seus dados?"
PERGUNTA_DA_FICHA = "Posso começar a sua ficha?"
PERGUNTA_FICOU_CLARO = "Ficou claro pra você?"


_NUMEROS_DO_HONORARIO = re.compile(r"%|\bpor cento\b|\b(?:\d+|tres|quatro|cinco|seis) (?:primeir\w+ )?(?:parcelas|salarios|"
                                   r"beneficios|mensalidades)\b")


def _a_casa_mostrou(textos: list[str], midia: str, texto: re.Pattern[str] | None = None) -> bool:
    """A mídia do roteiro com esse nome (ou o texto com os números) já saiu nessas falas."""
    for t in textos:
        if any(re.search(midia, normalizar_texto(m).replace(" ", "-")) for m in re.findall(r"\[[^\]]*\]|https?://\S+", t)):
            return True
        if texto is not None and texto.search(str(t).lower() if "%" in t else normalizar_texto(t)) \
                and _FALA_DE_HONORARIOS.search(normalizar_texto(t)):
            return True
    return False


def _proximo_passo_do_closer(entrada: Entrada, saida: Saida, produto: Any,
                             atuais: list[dict[str, Any]] | None) -> str | None:
    """A próxima etapa do Closer pelo que já foi dito: o benefício, o valor, os honorários e a coleta. Cada pergunta vai uma
    vez (Elson 9f621a52 e d81f7c19, Alves baeba654, Sousa & Costa b7089438: a etapa certa era a seguinte do roteiro)."""
    novas = normalizar_texto(" ".join(map(str, entrada.novas or [])))
    from app.cerebro import catalogo

    if _recusou_ou_vai_pensar(entrada) or _VAI_FAZER_DEPOIS.search(novas) or _se_despediu(list(entrada.novas or [])):
        return None
    if _linha_ok_ao_combinado(entrada) or _AUDIO_NAO_CHEGOU.search(novas) \
            or _SO_AGRADECEU.fullmatch(" ".join(re.findall(r"\w+", novas))):
        return None                              # "Ok muito obrigada" depois do combinado não é aceite (Fernando 3c97bf49)
    if saida.fatos_depois.get(MARCA_OUTRO_ESCRITORIO) or catalogo.motivo_de_desqualificar(
            getattr(produto, "config", {}) or {}, saida.fatos_depois):
        return None
    perguntas = [normalizar_texto(q) for m in entrada.historico or [] if m.get("autor") != "lead"
                 for q in _PERGUNTA.findall(str(m.get("texto") or ""))]
    atuais = list(atuais or [])
    midias = [str(m.get("url") or "").lower() for m in atuais if m.get("tipo") == "midia"]
    textos = " ".join(str(m.get("texto") or "") for m in atuais if m.get("tipo") == "texto")

    def ja(padrao: re.Pattern[str]) -> bool:
        return any(padrao.search(q) for q in perguntas)

    da_casa = [str(m.get("texto") or "") for m in entrada.historico or [] if m.get("autor") != "lead"]
    if any("honorari" in u for u in midias):
        return PERGUNTA_ENTENDEU_OS_HONORARIOS
    if any(re.search(_EXPLICACAO_NO_NOME, u) for u in midias):
        return PERGUNTA_ENTENDEU_O_BENEFICIO
    if re.search(r"[✅✔]", textos):
        return "Faz sentido pra você?"
    antes = _a_casa_mostrou(da_casa, r"honorari", _NUMEROS_DO_HONORARIO)
    if antes or _a_casa_mostrou([textos], r"honorari", _NUMEROS_DO_HONORARIO):
        if not antes or _nao_entendeu(entrada) or any("?" in str(t) for t in entrada.novas or []):
            # Dúvida do lead não é aceite, e os honorários escritos só agora esperam a resposta dele: sem pedir a coleta.
            ultima = normalizar_texto(" ".join(_ultima_resposta_da_ia(entrada.historico or [])))
            return None if normalizar_texto(PERGUNTA_FICOU_CLARO) in ultima else PERGUNTA_FICOU_CLARO
        if not ja(_PERGUNTOU_A_COLETA):
            return PERGUNTA_DA_COLETA
        return _uma_vez(entrada, PERGUNTA_DA_FICHA)
    # No Pedido em Análise e no BPC Suspenso o lead já tem o pedido: o Closer explica o trabalho, não o benefício.
    explicado = _familia(produto) in ("pedido_em_analise", "reativacao_bpc") or ja(_PERGUNTOU_SE_ENTENDEU_O_BENEFICIO) or _a_casa_mostrou(da_casa, _EXPLICACAO_NO_NOME)
    if not explicado and not ja(_PERGUNTOU_SE_PODE_EXPLICAR):
        return "Posso te explicar como funciona o benefício?"
    return None if ja(_PERGUNTOU_DOS_HONORARIOS) else PERGUNTA_DOS_HONORARIOS


def _proximo_passo_do_roteiro(entrada: Entrada, saida: Saida, produto: Any, etapa: str,
                              atuais: list[dict[str, Any]] | None = None) -> str | None:
    """A pergunta que leva ao próximo passo do roteiro (Auxílio-Acidente e BPC; no Closer, todos os produtos)."""
    if etapa == "closer":
        return _proximo_passo_do_closer(entrada, saida, produto, atuais)
    if etapa not in ("sdr", "periododegraca") or _familia(produto) not in _FAMILIAS_COM_PROXIMO_PASSO \
            or _recusou_ou_vai_pensar(entrada):
        return None
    falta = _falta_para_o_closer(entrada, saida, produto, etapa)
    return _uma_vez(entrada, _convite_do_closer(produto)) if falta == "" else falta


def _na_crise(entrada: Entrada, saida: Saida) -> bool:
    return bool(_risco_a_vida(entrada.novas) or _perigo_agora(entrada.novas)) or any(
        e.get("tipo") in ("risco_a_vida", "perigo_agora") for e in saida.eventos)


def _convidou_e_esta_pronto(entrada: Entrada, saida: Saida, produto: Any, mensagens: list[dict[str, Any]],
                            etapa: str) -> bool:
    """A resposta fecha com "Posso te explicar como funciona...?" e a qualificação está completa: a passagem para o Closer
    vai junto, como manda o roteiro. Sem ela o "sim" do lead caía de novo no SDR e não levava a nada."""
    from app.cerebro import catalogo

    if etapa not in ("sdr", "periododegraca") or _familia(produto) not in _FAMILIAS_COM_PROXIMO_PASSO \
            or entrada.novas_antes_da_pergunta or _na_crise(entrada, saida) or catalogo.portao_ligado(getattr(produto, "config", {}) or {}):
        return False
    ultima = normalizar_texto(str(mensagens[-1].get("texto") or "")) if mensagens else ""
    return bool(_PERGUNTOU_SE_PODE_EXPLICAR.search(ultima)) and "honorari" not in ultima \
        and _falta_para_o_closer(entrada, saida, produto, etapa) == ""


def _sem_o_barrado(entrada: Entrada, saida: Saida, escolhida: "_Tentativa", tentativas: list["_Tentativa"],
                   sistema: str, contrato: bool, produto: Any, etapa: str) -> list[dict[str, Any]]:
    """Trava leve que a última tentativa não resolveu: a parte barrada sai do texto (ver TRAVAS_COM_RECORTE)."""
    from app.cerebro import catalogo

    codigos = {g.codigo for g in escolhida.guardas if not g.dura} & set(TRAVAS_COM_RECORTE)
    if not codigos:
        return escolhida.mensagens
    config = getattr(produto, "config", None) or {}
    valores = catalogo.valores_das_variaveis(entrada.agente, entrada.escritorio, entrada.honorarios, config)
    mensagens, tiradas = _recortar(entrada, saida, escolhida.mensagens, codigos, sistema, contrato, valores)
    if not tiradas:
        return escolhida.mensagens
    origem = "recorte"
    sem_texto = not any(m.get("tipo") == "texto" for m in mensagens)
    # Reteste real (B0384 R18, R19): o recorte deixou só "Entendi que você mora sozinho." e a conversa parou. Sem
    # pergunta nem pedido no que sobrou (fora do encerramento e da passagem), vale o mesmo caminho de quando não sobra
    # texto: a outra tentativa recortada (se tiver pergunta), o próximo dado do contrato ou a pergunta de reserva.
    parada = (not sem_texto and not escolhida.destino and etapa not in ETAPAS_SEM_PERGUNTA_NO_FIM
              and str(escolhida.resposta.get("ferramenta") or "") != "zapsign"
              and not (mensagens and mensagens[-1].get("tipo") == "midia") and not _resposta_pede_algo(mensagens)
              and not any(_CONVITE.search(normalizar_texto(str(m.get("texto") or ""))) for m in mensagens)
              and not _VAI_FAZER_DEPOIS.search(normalizar_texto(" ".join(entrada.novas)))
              and not _se_despediu(list(entrada.novas))
              and not entrada.novas_antes_da_pergunta        # cruzadas: a última pergunta da IA continua valendo
              # o lead perguntou e a resposta dele ficou: a resposta é o próximo passo (a dúvida foi respondida)
              and not any("?" in str(t) for t in entrada.novas))
    if sem_texto or parada:
        origem = "reserva"
        for outra in tentativas:
            if outra is escolhida or outra.erros or outra.destino != escolhida.destino or any(
                    g.codigo not in TRAVAS_COM_RECORTE for g in outra.guardas):
                continue                     # a outra só vale se todo o problema dela também sai pelo recorte
            proprias = codigos | ({g.codigo for g in outra.guardas} & set(TRAVAS_COM_RECORTE))
            limpas, _ = _recortar(entrada, saida, outra.mensagens, proprias, sistema, contrato, valores)
            if any(m.get("tipo") == "texto" for m in limpas) and (sem_texto or _resposta_pede_algo(limpas)):
                mensagens, origem = limpas, "outra_tentativa"
                break
        despedida = _se_despediu(list(entrada.novas)) or any(
            _CONVITE.search(normalizar_texto(str(m.get("texto") or ""))) for m in mensagens)
        if origem == "reserva" and despedida and not contrato:
            # Varredura de 07/12 (Maria Elena, 21:53): "Obrigada por tudo" e a IA respondeu "Tem mais alguma coisa sobre
            # o seu caso...?". Com despedida, o enchimento não sai (sem texto nenhum, o turno fica em silêncio).
            origem = "sem_enchimento"
        elif origem == "reserva":
            if reserva := _pergunta_de_reserva(entrada, saida, contrato, bool(mensagens), produto, etapa, mensagens):
                mensagens = mensagens + [{"tipo": "texto", "texto": reserva}]
        if not any(m.get("tipo") == "texto" for m in mensagens) and origem != "sem_enchimento" \
                and any(m.get("tipo") == "texto" for m in escolhida.mensagens):
            # 14/12 (Alves dac3e249, Fernando 6d4ce473, Elson 6d433465/e3d0435a): o recorte tirou tudo, a reserva já tinha
            # sido usada e a resposta saiu vazia; as retomadas repetiam e o lead ficou sem resposta. Sem texto nenhum, vai
            # a resposta da IA como veio: um defeito leve é melhor do que o lead sem resposta.
            mensagens, origem = escolhida.mensagens, "original"
    saida.eventos.append(_evento("trava_esgotada_recortada", "info", "lawchat",
                                 "A trava barrou a resposta e a correção não resolveu; a parte barrada não foi enviada"
                                 + {"recorte": ".", "outra_tentativa": " (foi a outra tentativa, sem ela).",
                                    "reserva": " (não sobrou texto: foi o texto de reserva).",
                                    "sem_enchimento": " (o lead se despediu: sem texto de reserva).",
                                    "original": " (não sobrou texto e a reserva já tinha sido usada: foi a resposta da "
                                                "IA como veio, para o lead não ficar sem resposta)."}[origem],
                                 etapa=etapa, travas=sorted(codigos), tiradas=[t[:160] for t in tiradas][:4],
                                 origem=origem))
    return mensagens


# Desqualificar sem motivo dizendo que passa o pedido à equipe (B0384 r2: "Vou passar o seu pedido de auxílio-acidente
# para a equipe"): é o caso de outro benefício, que vai para a análise da equipe, não para o Desqualificado. Sem isso, a
# insistência segue como antes (há motivos do roteiro que não viram fato, como o AVC).
_PASSA_PARA_A_EQUIPE = re.compile(r"\b(?:passar|passo|encaminhar|encaminho|levar|levo)\b.{0,70}\bequipe\b|\bequipe\b.{0,30}"
                                  r"\b(?:vai|vao|pode|podem) (?:olhar|analisar|avaliar|cuidar|falar)")
_TRAVAS_DE_MIDIA = {"midia_desconhecida", "midia_repetida", "disse_que_enviou", "honorario_de_outro_beneficio",
                    "midia_de_crianca"}
_PERGUNTA_DO_GRUPO = re.compile(r"\bquem (?:mais )?mora\b|\bmora(?:m)? (?:na mesma casa|junto|com voce)\b")
_FALA_DO_LAUDO = re.compile(r"\b(?:laudo\w*|relatorio\w*|atestado\w*|cid)\b")


def _urls_do_roteiro(entrada: Entrada, permitidas: set[str], nome: re.Pattern[str]) -> list[str]:
    """URLs (normalizadas) das mídias do roteiro do escritório cujo nome casa com `nome` e que o papel pode mandar."""
    from app.cerebro import catalogo

    urls = []
    for chave, valor in (entrada.midias_roteiro or {}).items():
        url = valor.get("url") if isinstance(valor, dict) else valor
        if url and nome.search(str(chave)) and catalogo.normalizar_url(str(url)) in permitidas:
            urls.append(catalogo.normalizar_url(str(url)))
    return urls


def _linha_da_midia_do_roteiro(entrada: Entrada, produto: Any, etapa: str, permitidas: set[str],
                               ja_enviadas: set[str], outro_produto: bool,
                               fatos: dict[str, Any] | None = None) -> str | None:
    """11/12 (7 dias de produção: trava_midia_do_roteiro_faltando 23 vezes em 20 leads, quase tudo no SDR do BPC do
    Elson): a IA só ficava sabendo do áudio do laudo e do grupo familiar depois de errar (a trava refazia). "A IA manda,
    o motor auxilia": o aviso vai antes, no conteúdo, com o link exato. A trava continua como rede."""
    from app.cerebro import catalogo

    if outro_produto or etapa != "sdr" or not catalogo.e_bpc(_familia(produto)):
        return None

    def links(nome: str) -> list[str]:
        saida = []
        for chave, valor in (entrada.midias_roteiro or {}).items():
            url = str((valor.get("url") if isinstance(valor, dict) else valor) or "")
            norm = catalogo.normalizar_url(url)
            if url and re.search(nome, str(chave)) and norm in permitidas:
                if norm in ja_enviadas:
                    return []
                # 11/12 (lead 2bf3492e): só os links, sem dizer qual é qual, e a IA mandou o "já tem" a quem disse "não
                # consegui pegar o laudo". O nome do áudio vai junto.
                saida.append(f"\"{chave}\": {url}")
        return saida

    pergunta = normalizar_texto(" ".join(_ultima_resposta_da_ia(entrada.historico)))
    novas = normalizar_texto(" ".join(entrada.novas))
    partes = []
    if _FALA_DO_LAUDO.search(pergunta) and novas and (laudo := links(r"\blaudo\b")):
        opcoes = " ou ".join(laudo)
        partes.append("o lead respondeu sobre o laudo: mande agora o áudio do laudo do roteiro que combina com o que ele "
                      f"disse (pelo nome: quem tem o laudo, quem ainda não tem, quem tem um simples ou incompleto): "
                      f"{opcoes}. O link exato sozinho no balão, e siga com a próxima pergunta.")
    fatos = fatos or {}
    na_vez_do_grupo = all(fatos.get(c) not in (None, "") for c in ("beneficiario_idade", "recebe_beneficio"))
    if na_vez_do_grupo and (grupo := links(r"\bgrupo familiar\b")):
        partes.append("quando for perguntar quem mora na casa, mande antes o áudio do grupo familiar "
                      f"({grupo[0].split(': ', 1)[-1]}), o link exato sozinho no balão, e depois a pergunta.")
    return ("Mídia do roteiro: " + " Também: ".join(partes)) if partes else None


_BENEFICIO_SEM_AUDIO_DE_HONORARIO = re.compile(r"\bmaternidade\b|\breclusao\b|\bauxilio[ -]acidente\b")
_BENEFICIO_POR_INCAPACIDADE = re.compile(r"\bauxilio[ -]doenca\b|\bincapacidade\b|\binvalidez\b")
_BENEFICIO_MENSAL = re.compile(r"\bbpc\b|\bloas\b|\bpensao\b|\baposentadoria\b(?! por invalidez)")


# Explicação escrita do cenário (Closer do Pedido em Análise, ETAPA 1): só vale quando o escritório não tem o áudio.
# Com o áudio na mesma resposta, o texto sai (teste real 13/12: a IA mandou "Funciona assim..." + o áudio).
_EXPLICACAO_DO_CENARIO = ("funciona assim: primeiro a gente cobra", "como o inss ja negou antes, o seu caso",
                          "muita gente acha que precisa esperar o recurso")


def _sem_explicacao_escrita_do_cenario(mensagens: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not any(m.get("tipo") == "midia" for m in mensagens):
        return mensagens
    return [m for m in mensagens if not (m.get("tipo") == "texto" and _sem_acento_minusculo(str(m.get("texto") or ""))
                                         .lstrip().startswith(_EXPLICACAO_DO_CENARIO))]


def _itens_juntos(mensagens: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Os itens "✅ ..." do Closer saem numa mensagem só, um por linha (dono, 13/12: a IA mandava 3 balões e depois 2
    juntos, cada vez de um jeito)."""
    saida: list[dict[str, Any]] = []
    for m in mensagens:
        texto = str(m.get("texto") or "").strip()
        if m.get("tipo") == "texto" and texto.startswith("✅"):
            linhas = [linha.strip() for linha in texto.split("\n") if linha.strip()]
            anterior = saida[-1] if saida else None
            if anterior is not None and anterior.get("tipo") == "texto" and str(anterior.get("texto") or "").startswith("✅"):
                saida[-1] = {**anterior, "texto": str(anterior["texto"]) + "\n" + "\n".join(linhas)}
                continue
            m = {**m, "texto": "\n".join(linhas)}
        saida.append(m)
    return saida


def _honorario_de_outro_beneficio(entrada: Entrada, na_resposta: set[str], permitidas: set[str]) -> str | None:
    """Pedido em Análise, teste real de 13/12 (M286348, duas rodadas): o Closer mandou o áudio de honorários do
    auxílio-doença para salário-maternidade, mesmo com a tabela no prompt. Cada benefício tem o seu áudio (ou nenhum);
    pelo que o LEAD disse do benefício, refaz uma vez quando o áudio da resposta é de outro. Benefício não dito: nada."""
    incapacidade = set(_urls_do_roteiro(entrada, permitidas, re.compile(r"\bhonorarios incapacidade\b")))
    mensal = set(_urls_do_roteiro(entrada, permitidas, re.compile(r"\bhonorarios beneficio mensal\b")))
    if not na_resposta & (incapacidade | mensal):
        return None
    falas = normalizar_texto(" ".join([str(m.get("texto") or "") for m in entrada.historico if m.get("autor") == "lead"]
                                      + list(entrada.novas)))
    e_incapacidade, e_mensal = bool(_BENEFICIO_POR_INCAPACIDADE.search(falas)), bool(_BENEFICIO_MENSAL.search(falas))
    if _BENEFICIO_SEM_AUDIO_DE_HONORARIO.search(falas) and not (e_incapacidade or e_mensal):
        return ("Salário-maternidade, auxílio-reclusão e auxílio-acidente NÃO têm áudio de honorários: tire o link do "
                "áudio e mande o texto da tabela da ETAPA 3 (\"Funciona assim: não tem nenhum custo pra começar. Os "
                "honorários são 30% do total que você receber do INSS, e só depois que receber.\" e \"Ficou claro como "
                "funciona?\").")
    if na_resposta & mensal and e_incapacidade and not e_mensal and incapacidade:
        return (f"O benefício do lead é por incapacidade: o áudio de honorários certo é o {sorted(incapacidade)[0]}, "
                "não o do benefício mensal. Troque o link (exato, sozinho no balão).")
    if na_resposta & incapacidade and e_mensal and not e_incapacidade and mensal:
        return (f"O benefício do lead é BPC, pensão ou aposentadoria: o áudio de honorários certo é o {sorted(mensal)[0]}, "
                "não o do auxílio-doença. Troque o link (exato, sozinho no balão).")
    return None


def _midia_do_roteiro_faltando(entrada: Entrada, produto: Any, mensagens: list[dict[str, Any]], permitidas: set[str],
                               ja_enviadas: set[str], primeira: bool, outro_produto: bool, etapa: str = "sdr",
                               fatos: dict[str, Any] | None = None) -> str | None:
    """Bateria real (Geral, 6 conversas): o SDR do BPC nunca mandou o vídeo inicial, o áudio do laudo nem o do grupo
    familiar, mesmo com o roteiro mandando. Leve (refaz uma vez, nunca pausa), só com a mídia no roteiro deste papel e
    ainda não enviada: 1ª resposta sem o vídeo inicial; o lead respondeu sobre o laudo e o áudio do laudo não foi; a
    pergunta de quem mora na casa sem o áudio do grupo familiar antes. Reteste real: também o Closer (o áudio que
    explica o benefício e o de honorários, B0749 e B2020) e o A.3 da Maternidade (o vídeo da mudança na lei, C0450 R4).
    Turno de outro benefício (anúncio de outro produto, sinal outro_beneficio): nada é cobrado (B0384 R1)."""
    from app.cerebro import catalogo

    if outro_produto or _fala_de_crise(entrada.novas):
        return None     # 15/12 (Elson 0bae750c): "tenho medo que ele se mate" e a trava cobrando o áudio do laudo
    familia = _familia(produto)
    na_resposta = {catalogo.normalizar_url(str(m.get("url") or "")) for m in mensagens if m.get("tipo") == "midia"}
    textos = normalizar_texto(" ".join(str(m.get("texto") or "") for m in mensagens if m.get("tipo") == "texto"))

    adulto = _beneficiario_adulto_no_bpc_infantil(produto, fatos or {})

    def falta(nome: str) -> list[str]:
        urls = _urls_do_roteiro(entrada, permitidas, re.compile(nome))
        if adulto:
            # 15/12 (Elson, BPC de adulto, 4 leads): o áudio da explicação do roteiro é o "para a criança"; a trava
            # cobrava, o motor punha, o filtro de criança tirava, e todo turno do Closer voltava a explicar o BPC até a
            # resposta sair vazia e o lead ficar sem resposta. Para adulto, mídia de criança nunca é cobrada.
            urls = [u for u in urls if not _e_midia_de_crianca({"tipo": "midia", "url": u})]
        return [] if not urls or set(urls) & (ja_enviadas | na_resposta) else urls

    if primeira and not catalogo.e_bpc(familia) and falta(r"\bvideo inicial\b"):
        # 07/12: a cobrança do vídeo inicial era só do BPC; o Auxílio e a Maternidade que têm o vídeo no roteiro também.
        return ("O roteiro manda o vídeo inicial na abertura: se o lead é lead de verdade e não pediu outro benefício, "
                "mande o link do vídeo inicial do roteiro (exato, sozinho no balão) antes do texto.")
    if familia == "pedido_em_analise":
        return None     # o áudio de honorários de outro benefício é trava própria (honorario_de_outro_beneficio)
    if familia == "salario_maternidade":
        fatos = fatos or {}
        if (etapa == "sdr" and str(fatos.get("situacao") or "") == "gestante" and _MENSAGEM_2_DO_A3.search(textos)
                and re.search(r"\ba[dv]?[ei]?vogad", textos) and falta(r"\bmudanca na lei\b")):
            return ("Antes da Mensagem 2 do A.3 (a guia antes do parto e o advogado), o roteiro manda o vídeo da mudança "
                    "na lei: mande o link exato, sozinho no balão, e depois a Mensagem 2.")
        return None
    if etapa == "closer" and (catalogo.e_bpc(familia) or familia in ("auxilio_acidente", "reativacao_bpc")):
        # Teste do dono (04/12, Auxílio): os honorários saíram por texto, sem o áudio do roteiro.
        return _midia_do_closer_faltando(entrada, falta, textos)
    if not catalogo.e_bpc(familia):
        return None
    if primeira and falta(r"\bvideo inicial\b"):
        return ("O roteiro manda o vídeo inicial na abertura: se o lead é lead de verdade e não pediu outro benefício, "
                "mande o link do vídeo inicial do roteiro (exato, sozinho no balão) antes do texto.")
    pergunta = normalizar_texto(" ".join(_ultima_resposta_da_ia(entrada.historico)))
    if (_FALA_DO_LAUDO.search(pergunta) and _FALA_DO_LAUDO.search(normalizar_texto(" ".join(entrada.novas)))
            or _FALA_DO_LAUDO.search(pergunta) and re.search(r"\b(?:sim|tenho|tem|nao)\b",
                                                             normalizar_texto(" ".join(entrada.novas)))) \
            and falta(r"\blaudo\b"):
        return ("O lead respondeu sobre o laudo: mande o áudio do laudo do roteiro que combina com o que ele disse (o "
                "link exato, sozinho no balão), uma vez, com a próxima pergunta na mesma resposta.")
    if _PERGUNTA_DO_GRUPO.search(textos) and falta(r"\bgrupo familiar\b"):
        return ("Antes da pergunta de quem mora na casa, o roteiro manda o áudio do grupo familiar: mande o link exato, "
                "sozinho no balão, e depois a pergunta.")
    return None


_MENSAGEM_2_DO_A3 = re.compile(r"\b(?:antes do parto|uma (?:unica )?guia|guia paga|comecar a contribuir|"
                               r"contribuir|pagar (?:a|uma) guia)\b")
_NOME_DA_EXPLICACAO = r"\bexplicando (?:o )?benefici|\bcomo funciona"
_NOME_DOS_HONORARIOS = r"\bhonorari"
_PEDE_O_PRECO = re.compile(r"\b(?:quanto (?:voces |vcs |vc |voce )?cobra\w*|honorari\w*|quanto (?:custa|fica)|preco|"
                           r"cobram)\b")


def _midia_do_closer_faltando(entrada: Entrada, falta: Any, textos: str = "") -> str | None:
    """Closer do BPC: o áudio que explica o benefício na 1ª resposta (depois do "sim" à frase de troca, com ou sem
    dúvida junto) e o áudio de honorários depois do "sim" a "posso explicar os honorários?" (ou quando o lead pergunta
    o preço). O áudio da explicação só é cobrado enquanto o de honorários não saiu."""
    pergunta = normalizar_texto(" ".join(_ultima_resposta_da_ia(entrada.historico)))
    novas = normalizar_texto(" ".join(entrada.novas))
    honorarios = falta(_NOME_DOS_HONORARIOS)
    explicacao = falta(_NOME_DA_EXPLICACAO)
    tem_honorarios_no_roteiro = bool(_urls_do_roteiro(entrada, _todas_as_urls(entrada), re.compile(_NOME_DOS_HONORARIOS)))
    if honorarios and re.search(_NOME_DOS_HONORARIOS, pergunta):
        return ("O lead respondeu à pergunta dos honorários: mande o áudio de honorários do roteiro (o link exato, "
                "sozinho no balão) e a pergunta do roteiro depois dele.")
    if explicacao and (honorarios or not tem_honorarios_no_roteiro):
        return ("Na 1ª resposta do Closer o roteiro manda o áudio que explica o benefício: responda antes em 1 frase à "
                "dúvida do lead, se houver, e mande o link exato do áudio, sozinho no balão, com a pergunta do roteiro.")
    if honorarios and _FALA_DE_HONORARIOS.search(textos) and re.search(r"\d|\bsalario|\bpor cento\b|%", textos):
        return ("Os honorários se apresentam pelo áudio do roteiro: mande o link exato do áudio de honorários, sozinho no "
                "balão, e a pergunta do roteiro depois dele, sem escrever os números antes do áudio.")
    if honorarios and _PEDE_O_PRECO.search(novas):
        return ("O lead perguntou dos honorários: mande o áudio de honorários do roteiro (o link exato, sozinho no balão) "
                "e a pergunta do roteiro depois dele.")
    return None


def _todas_as_urls(entrada: Entrada) -> set[str]:
    from app.cerebro import catalogo

    return {catalogo.normalizar_url(str(v.get("url") if isinstance(v, dict) else v))
            for v in (entrada.midias_roteiro or {}).values() if v}


_FALA_DE_HONORARIOS = re.compile(r"\bhonorari\w*|\bcobra(?:mos|m)?\b|\batrasad\w*|\bparcela\w*")


def _honorarios_apresentados(entrada: Entrada, mensagens: list[dict[str, Any]]) -> bool:
    """O card ou o áudio de honorários já está no histórico (ou nesta resposta): o link do áudio de honorários do
    roteiro, ou um texto da IA que fala de honorários com número ou percentual."""
    from app.cerebro import catalogo

    urls = set(_urls_do_roteiro(entrada, _todas_as_urls(entrada), re.compile(_NOME_DOS_HONORARIOS)))
    falas = [str(m.get("texto") or "") for m in entrada.historico if m.get("autor") == "você"]
    falas += [str(m.get("texto") or m.get("url") or "") for m in mensagens]
    do_lead = " ".join([*(str(m.get("texto") or "") for m in entrada.historico if m.get("autor") == "lead"),
                        *map(str, entrada.novas)])
    if re.search(r"\bhonorari\w*", normalizar_texto(do_lead)):
        return True                     # o lead fala dos honorários ("aceito os honorários"): já foram apresentados
    for fala in falas:
        if any(u in catalogo.normalizar_url(fala) for u in urls if u):
            return True
        if _FALA_DE_HONORARIOS.search(normalizar_texto(fala)) and re.search(r"\d|%", fala):
            return True
    return False


ORIENTACAO_HONORARIOS_ANTES = ("Os honorários ainda não foram apresentados ao lead: não passe para Contratos. Faça agora "
                               "a etapa dos honorários do roteiro (o áudio de honorários, o link exato sozinho no balão, "
                               "ou o card) e pergunte se pode seguir nessas condições. Deixe transferir_para vazio.")


def _closer_sem_honorarios(entrada: Entrada, produto: Any, etapa: str, destino: str,
                           mensagens: list[dict[str, Any]], permitidas: set[str]) -> str | None:
    """Reteste real (B2020 r16-r17): "Quero seguir com vocês" e o Closer passou para Contratos sem nenhum número de
    honorários no histórico (a ETAPA 3 manda nunca pular). Só quando o roteiro tem o que apresentar (o áudio de
    honorários do papel ou o card)."""
    if etapa != "closer" or destino != "contratos" or not _e_bpc(_familia(produto)):
        return None
    if not (_urls_do_roteiro(entrada, permitidas, re.compile(_NOME_DOS_HONORARIOS)) or str(entrada.honorarios or "").strip()):
        return None
    return None if _honorarios_apresentados(entrada, mensagens) else ORIENTACAO_HONORARIOS_ANTES


def _texto_dos_honorarios(entrada: Entrada, permitidas: set[str]) -> list[dict[str, Any]]:
    """A IA insistiu em passar para Contratos sem os honorários: o motor apresenta (o áudio do roteiro ou o card)."""
    from app.cerebro import catalogo

    for chave, valor in (entrada.midias_roteiro or {}).items():
        url = str(valor.get("url") if isinstance(valor, dict) else valor or "")
        if url and re.search(_NOME_DOS_HONORARIOS, str(chave)) and catalogo.normalizar_url(url) in permitidas:
            return [{"tipo": "midia", "url": url},
                    {"tipo": "texto", "texto": "Antes de seguirmos, esse áudio explica os honorários do escritório. "
                                              "Podemos seguir nessas condições?"}]
    card = str(entrada.honorarios or "").strip()
    return [{"tipo": "texto", "texto": f"Antes de seguirmos, os honorários do escritório: {card}"},
            {"tipo": "texto", "texto": "Podemos seguir nessas condições?"}]


_FRASE_DE_PRECO = re.compile(r"\bso paga\w*\b.*\baprovad|\bte explico os valores\b")
_LEAD_FALA_DE_DINHEIRO = re.compile(r"\b(?:valor\w*|preco|quanto|custa\w*|cobra\w*|paga\w*|pago|honorari\w*|"
                                    r"porcentagem|por cento|de graca|gratis|gratuito|custo|taxa|dinheiro|condic\w* de pagar)\b"
                                    r"|%")


# 14/12 (Coelho, leads c9e8db83 e 1ec93c3a): o bloco de vantagens do Closer do Auxílio-Acidente tem a linha "Pode ter
# retroativo de até 5 anos se recebeu auxílio-doença" e saía para quem disse que não recebeu (a empresa pagou o
# afastamento). Com auxilio_doenca = "nao" na ficha, a linha sai do balão (o resto fica).
_LINHA_RETROATIVO_AUX_DOENCA = re.compile(r"\bretroativ\w*.*\bauxilio[ -]?doenca\b|\bauxilio[ -]?doenca\b.*\bretroativ")


def _sem_retroativo_de_auxilio_doenca(saida: Saida, mensagens: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if str(saida.fatos_depois.get("auxilio_doenca") or "") != "nao":
        return mensagens
    ficam, tirou = [], False
    for m in mensagens:
        if m.get("tipo") != "texto":
            ficam.append(m)
            continue
        linhas = str(m.get("texto") or "").split("\n")
        boas = [l for l in linhas if not _LINHA_RETROATIVO_AUX_DOENCA.search(normalizar_texto(l))]
        if len(boas) == len(linhas):
            ficam.append(m)
            continue
        tirou = True
        texto = re.sub(r"\n{3,}", "\n\n", "\n".join(boas)).strip()
        if texto:
            ficam.append({**m, "texto": texto})
    if not tirou or not any(m.get("tipo") == "texto" for m in ficam):
        return mensagens
    saida.eventos.append(_evento("retroativo_sem_auxilio_doenca_tirado", "info", "lawchat",
                                 "O lead não recebeu auxílio-doença: a vantagem do retroativo por auxílio-doença saiu."))
    return ficam


# 14/12 (Coelho, lead a52ac726): a IA disse "Quando você conseguir esses documentos do hospital, é só me chamar aqui que a
# gente continua", o lead respondeu "Ok" e a IA leu como aceite ("já que podemos seguir, vou explicar a cobrança") e
# mandou os honorários de novo. "Ok" ao combinado (resposta da IA sem pergunta, com o convite para chamar) é só ciência.
_SO_CIENCIA = re.compile(r"^(?:\s|ok|okay|ta|ta bom|ta bem|ta certo|tabom|blz|beleza|certo|combinado|entendi|entendido|"
                         r"obrigad[oa]|obg|valeu|vlw|joia|show|tudo bem|pode deixar|fechado|beleza entao|sim|amem|"
                         r"deus abencoe|tmj)+$")
# Só o combinado de o lead voltar depois ("quando conseguir, é só me chamar"); "se algo estiver errado, é só me avisar"
# (resumo do contrato) fica de fora: ali o "ok" confirma.
_VOLTA_QUANDO_PUDER = re.compile(r"\b(?:e so me chamar|me chama(?:r)? aqui|quando (?:voce )?(?:conseguir|puder|tiver|"
                                 r"estiver|achar|encontrar)\b.{0,80}\b(?:me chama\w*|me avis\w*|me mand\w*|seguimos|"
                                 r"a gente continua|continuamos))")
LINHA_OK_AO_COMBINADO = ("(sistema) O lead só confirmou o combinado da sua última mensagem (ele vai te chamar quando "
                         "puder): não é aceite nem resposta a pergunta. Responda só \"Combinado! Fico no aguardo por "
                         "aqui 😊\", sem pergunta, sem avançar o roteiro e sem passar de etapa.")


def _linha_ok_ao_combinado(entrada: Entrada) -> str | None:
    ultima = _ultima_resposta_da_ia(entrada.historico or [])
    novas = [normalizar_texto(str(t)) for t in entrada.novas or [] if str(t).strip()]
    if not ultima or not novas or any("?" in str(t) for t in ultima):
        return None
    if not _VOLTA_QUANDO_PUDER.search(normalizar_texto(" ".join(ultima))):
        return None
    return LINHA_OK_AO_COMBINADO if all(n and _SO_CIENCIA.match(n) for n in novas) else None


LINHA_HONORARIOS_JA_APRESENTADOS = (
    "(sistema) Os honorários já foram apresentados nesta conversa (o áudio ou o texto de honorários está acima): não "
    "apresente de novo nem pergunte se pode explicar a cobrança, a não ser que o lead peça. Se ele já aceitou seguir, "
    "siga para o próximo passo do roteiro.")


def _linha_honorarios_ja_apresentados(entrada: Entrada) -> str | None:
    """14/12 (a52ac726): o áudio de honorários tinha saído no dia anterior e a IA explicou a cobrança de novo por texto."""
    if _PEDE_O_PRECO.search(normalizar_texto(" ".join(map(str, entrada.novas or [])))):
        return None
    tem_no_roteiro = bool(_urls_do_roteiro(entrada, _todas_as_urls(entrada), re.compile(_NOME_DOS_HONORARIOS))) \
        or bool(str(entrada.honorarios or "").strip())
    return LINHA_HONORARIOS_JA_APRESENTADOS if tem_no_roteiro and _honorarios_apresentados(entrada, []) else None


def _sem_preco_sem_pergunta(entrada: Entrada, saida: Saida, mensagens: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """11/12 (varredura da noite, lead e99e4483): no SDR o lead perguntou "quais são os papéis que vc precisa" e a IA
    respondeu "Você só paga se o benefício for aprovado, nada antes. Já já te explico os valores". A frase de
    tranquilidade sobre pagamento só vai quando o lead falou de dinheiro; senão sai (o resto do balão fica)."""
    if _LEAD_FALA_DE_DINHEIRO.search(normalizar_texto(" ".join(entrada.novas))):
        return mensagens
    ficam, tirou = [], False
    for m in mensagens:
        if m.get("tipo") != "texto":
            ficam.append(m)
            continue
        frases = _FRASE.findall(str(m.get("texto") or ""))
        boas = [f for f in frases if not _FRASE_DE_PRECO.search(normalizar_texto(f))]
        if len(boas) == len(frases):
            ficam.append(m)
            continue
        tirou = True
        texto = " ".join(f.strip() for f in boas if f.strip())
        if texto:
            ficam.append({**m, "texto": texto})
    if not tirou or not any(m.get("tipo") == "texto" for m in ficam):
        return mensagens
    saida.eventos.append(_evento("preco_sem_pergunta_tirado", "info", "lawchat",
                                 "A IA falou de pagamento no SDR sem o lead perguntar: a frase saiu."))
    return ficam


def _com_audio_da_explicacao(entrada: Entrada, saida: Saida, mensagens: list[dict[str, Any]], permitidas: set[str],
                             ja_enviadas: set[str]) -> list[dict[str, Any]]:
    """11/12 (varredura da noite, Elson, leads 229bedcc e 20933774): a 1ª resposta do Closer saiu sem o áudio que
    explica o benefício nas duas tentativas ("Posso te explicar?" e, em seguida, "Conseguiu entender?"; o lead: "Você não
    explicou"). Na 2ª insistência o motor põe o áudio do roteiro antes do texto, uma vez."""
    from app.cerebro import catalogo

    if _honorarios_apresentados(entrada, mensagens):
        return mensagens
    na_resposta = {catalogo.normalizar_url(str(m.get("url") or "")) for m in mensagens if m.get("tipo") == "midia"}
    for chave, valor in (entrada.midias_roteiro or {}).items():
        url = str((valor.get("url") if isinstance(valor, dict) else valor) or "")
        norm = catalogo.normalizar_url(url)
        if url and re.search(_NOME_DA_EXPLICACAO, normalizar_texto(str(chave))) and norm in permitidas:
            if norm in ja_enviadas or norm in na_resposta:
                return mensagens
            saida.eventos.append(_evento("audio_da_explicacao_pelo_motor", "aviso", "lawchat",
                                         "A IA não mandou o áudio que explica o benefício na 1ª resposta do Closer, nem "
                                         "depois da correção; o sistema mandou.", url=url))
            return [{"tipo": "midia", "url": url}, *mensagens]
    return mensagens


_ASSUNTOS_DE_MIDIA = re.compile(r"laudo|grupo-familiar|honorari|explicando|caro|demora|golpe|video-de-recepcao|inicial")


def _com_midia_da_1a_tentativa(saida: Saida, mensagens: list[dict[str, Any]], escolhida: "_Tentativa",
                               tentativas: list["_Tentativa"], permitidas: set[str], ja_enviadas: set[str],
                               etapa: str) -> list[dict[str, Any]]:
    """Bateria real (Autismo B2068 r5, B2020 r4, B3014 r7): a 1ª tentativa era "Recebi aqui! <áudio do laudo> ...", a
    trava "recebeu sem arquivo" mandou refazer e a versão refeita saiu sem o áudio: o laudo-tem nunca chegou. A mídia do
    roteiro que a tentativa barrada trazia (do roteiro deste papel, ainda não enviada e não barrada por trava de mídia)
    volta na resposta, na mesma posição. Não vale quando o destino mudou entre as tentativas."""
    from app.cerebro import catalogo

    if len(tentativas) < 2 or escolhida is tentativas[0]:
        return mensagens
    primeira = tentativas[0]
    if primeira.destino != escolhida.destino or {g.codigo for g in primeira.guardas} & _TRAVAS_DE_MIDIA \
            or {g.codigo for g in escolhida.guardas} & _TRAVAS_DE_MIDIA:
        return mensagens
    tem = {catalogo.normalizar_url(str(m.get("url") or "")) for m in mensagens if m.get("tipo") == "midia"}
    assuntos = {a for u in tem for a in _ASSUNTOS_DE_MIDIA.findall(u.lower())}
    saida_msgs = list(mensagens)
    voltaram = []
    for posicao, m in enumerate(primeira.mensagens):
        url = catalogo.normalizar_url(str(m.get("url") or "")) if m.get("tipo") == "midia" else ""
        if not url or url in tem or url in ja_enviadas or url not in permitidas:
            continue
        if set(_ASSUNTOS_DE_MIDIA.findall(url.lower())) & assuntos:
            # 12/12 (lead 784a145c): a 1ª trazia o áudio "laudo ainda não tem", a refeita trouxe o "já tem o laudo", e os
            # dois saíram. Já há áudio do mesmo assunto na resposta: o da 1ª não volta.
            continue
        saida_msgs.insert(min(posicao, len(saida_msgs)), m)
        tem.add(url)
        voltaram.append(str(m.get("url")))
    if voltaram:
        saida.eventos.append(_evento("midia_mantida_no_refazer", "info", "lawchat",
                                     "A resposta foi refeita por uma trava e a nova versão perdeu a mídia do roteiro que a "
                                     "1ª trazia; a mídia foi mantida.", urls=voltaram[:3], etapa=etapa))
    return saida_msgs


# Desqualificação convertida em análise da equipe (gestante, sem motivo, promessa de análise): o texto que anuncia que
# não dá para seguir não sai (C0450 r10: "infelizmente não havia qualidade de segurada" a uma gestante).
_ANUNCIA_NEGATIVA = re.compile(r"\binfelizmente\b|\bnao (?:havia|ha|tem|tinha|teria|existe) (?:a |o )?(?:qualidade|direito|"
                               r"como)\b|\bnao (?:se )?(?:enquadra|encaixa|qualifica)\b|\bnao (?:vamos|vou|podemos|consigo|"
                               r"conseguimos|e possivel) (?:conseguir )?(?:seguir|prosseguir|continuar|ajudar|dar)\b")


# A negativa ou o motivo de renda dito como fato ("a renda da sua casa está acima do limite"): sai quando a
# desqualificação não vale.
_NEGATIVA_OU_MOTIVO = re.compile(_ANUNCIA_NEGATIVA.pattern + "|" + _MOTIVO_RENDA.pattern)


_ASSINOU_COM_ADVOGADO = re.compile(
    r"\b(?:assinei|assinou|assinamos|fiz|fechei)\b[^.!?]{0,40}\b(?:contrato|procuracao|com (?:o |um |uma |a )?"
    r"(?:advogad\w*|doutor\w*|dra?\b|escritorio))"
    r"|\b(?:advogad\w*|doutor\w*|escritorio)\b[^.!?]{0,60}\b(?:assinei|assinou|contrato assinado|procuracao)\b"
    # 10/12 (lead real, lead A): "arrumei uma advogada aqui da cidade, ela tá mexendo com isso" e o áudio encaminhado
    # "sou a advogada responsável pelo seu processo".
    r"|\b(?:arrumei|contratei|peguei|tenho|ja tenho|estou com|to com|ta com)\b (?:um |uma |o |a |meu |minha )?"
    r"(?:advogad\w*|doutor\w*|dra\b)"
    r"|\badvogad\w* responsavel pel[oa] (?:seu|meu|teu|processo)")
# Decisão do dono (10/12): quem já assinou contrato ou procuração com outro advogado para este caso é desqualificado,
# mesmo que o advogado tenha sumido e o lead queira trocar.
ORIENTACAO_ADVOGADO_COM_CONTRATO = (
    "Decisão do escritório: o lead disse que assinou contrato ou procuração com outro advogado para este caso (mesmo que o "
    "advogado tenha sumido ou ele queira trocar). Não siga para o Closer: marque transferir_para = \"desqualificado\" e "
    "explique com carinho que, como já existe um contrato com outro advogado, não podemos assumir o caso enquanto ele "
    "estiver ativo.")


def _assinou_com_outro_advogado(entrada: Entrada) -> bool:
    falas = [str(m.get("texto") or "") for m in entrada.historico or [] if m.get("autor") == "lead"]
    falas += [str(t or "") for t in entrada.novas or []]
    return any(_ASSINOU_COM_ADVOGADO.search(n) and not re.search(
        r"\bnao (?:cheguei a )?(?:assinei|assinou|fiz|fechei|tenho|arrumei|contratei|peguei|estou com|to com)\b", n)
               for n in (normalizar_texto(f) for f in falas))


# 14/12 (Paloma a3538cb3 e 6b9848ab): "uma escritória de São Paulo que solicitou... até hoje não me deram resposta" e
# "o pessoal lá dos advogados pediu pra entrar com o pedido"; a IA respondeu "não tem problema a gente fazer uma nova
# entrada pelo nosso escritório" e o lead foi ao contrato (e assinou). Regra do dono: outro escritório, advogado ou pessoal
# com um pedido -> confirmar UMA vez se ainda atua; atua -> regra do advogado. A marca fica até o lead responder.
MARCA_OUTRO_ESCRITORIO = "_outro_escritorio_a_confirmar"
_OUTRO_ESCRITORIO = re.compile(
    r"\b(?:outr[oa]s? (?:escritori\w*|advogad\w*|doutor\w*|pessoal)|(?:um|uma|num|numa) escritori\w*|"
    r"(?:pessoal|gente|equipe) (?:la )?d[oa]s? (?:advogad\w*|escritori\w*)|dois advogad\w*)")
_PEDIDO_EM_CURSO = re.compile(r"\b(?:pedid\w*|pedi|entrada|process\w*|andamento|solicit\w*|entrou com|entraram com|"
                              r"cuidando|mexendo|requer\w*)\b")
_NEGA_OUTRO_ESCRITORIO = re.compile(r"\b(?:nao|nunca) (?:tenho|tem|temos|tive|fiz|procurei|contratei|peguei)\b[^.!?]{0,30}"
                                    r"\b(?:advogad|escritori)|\bnenhum (?:advogad|escritori)")
LINHA_OUTRO_ESCRITORIO = (
    "O lead contou de um pedido com outro escritório, advogado ou pessoal. Antes de seguir, confirme UMA vez, com as "
    "palavras dele, se esse escritório ou advogado ainda cuida do pedido. Ainda cuida: vale a regra do advogado "
    "(transferir_para \"desqualificado\"). Não cuida mais (desistiu, encerrou, sumiu sem contrato): siga o roteiro. Não "
    "ofereça \"nova entrada\" por cima, não diga que não tem problema e não passe para o Closer nem para o contrato "
    "antes da resposta.")
PERGUNTA_OUTRO_ESCRITORIO = "Esse escritório ou advogado ainda está cuidando do seu pedido?"
_NOVA_ENTRADA_POR_CIMA = re.compile(r"\bnova entrada\b|\bentrada (?:nova|de novo)\b|\bnao (?:tem|ha|vai ter) problema\b"
                                    r".{0,60}\b(?:entrada|pedido|escritorio)\b|\bnao vai atrapalhar\b")


def _falou_de_outro_escritorio(textos: list[str]) -> bool:
    from app.cerebro.extrator import sem_conteudo_de_midia

    for texto in textos:
        # 19/12 (Luciene b25aa6e2): a descrição da figurinha "Blz" ("não é útil para um escritório... pedido") virou "o lead
        # falou de outro escritório". O que a IA leu da imagem não é fala do lead.
        normal = normalizar_texto(sem_conteudo_de_midia(texto))
        if _NEGA_OUTRO_ESCRITORIO.search(normal):
            continue
        for achado in _OUTRO_ESCRITORIO.finditer(normal):
            if _PEDIDO_EM_CURSO.search(normal[max(0, achado.start() - 120):achado.end() + 160]):
                return True
    return False


def _disse_que_nao_tem_advogado(entrada: Entrada) -> bool:
    """19/12 (dono, Luciene b25aa6e2): "ainda" + "não" à pergunta do advogado quer dizer que não tem, pode seguir. O fato já
    era "não", a resposta igual não virava fato novo e a trava perguntava de novo. Vale a resposta a qualquer pergunta do
    advogado feita depois de o lead falar do outro escritório. Marca que nasceu só da descrição de uma imagem também cai."""
    from app.cerebro import resposta_curta

    conversa = [(str(m.get("autor") or ""), str(m.get("texto") or "")) for m in entrada.historico or []]
    conversa += [("lead", str(t or "")) for t in entrada.novas or []]
    falas = [i for i, (autor, _) in enumerate(conversa) if autor == "lead"]
    citou = [i for i in falas if _falou_de_outro_escritorio([conversa[i][1]])]
    if not citou and any(_OUTRO_ESCRITORIO.search(normalizar_texto(conversa[i][1])) for i in falas):
        return True
    pergunta, resposta = "", []
    for autor, texto in [*conversa[(citou[-1] + 1) if citou else 0:], ("fim", "")]:
        if autor == "lead":
            resposta.append(texto)
            continue
        if pergunta and resposta:
            junta = " ".join(resposta)
            lida = resposta_curta.sim_nao(normalizar_texto(junta), junta)
            if lida and lida[0] == "nao" and not re.search(
                    r"\bainda (?:esta|ta|estao|tao|cuida\w*|tem|tenho)\b", normalizar_texto(junta)):
                return True
        if resposta:
            pergunta, resposta = "", []
        if "?" in texto:
            feita = normalizar_texto(resposta_curta.so_a_pergunta(texto))
            do_advogado = re.search(rf"\b{resposta_curta.ADVOGADO}|\bescritorio\b", feita) \
                and re.search(r"\b(?:cuid\w*|atua\w*|acompanh\w*|olhando|tem|contratou)\b", feita)
            pergunta = feita if do_advogado and not resposta_curta.pergunta_negativa(feita) else ""
    return False


def _outro_escritorio_pendente(entrada: Entrada, saida: Saida) -> bool:
    """O lead falou de pedido com outro escritório/advogado e ainda não respondeu se ele atua. Grava ou tira a marca."""
    marcada = bool(saida.fatos_depois.get(MARCA_OUTRO_ESCRITORIO))
    respondeu = any(f.get("chave") == "tem_advogado_no_caso" and f.get("fonte", "extrator") != "sistema"
                    for f in saida.fatos_novos)
    # "Era de antes" ou "é de outro acidente/assunto" (o extrator descarta o "sim"): também é a resposta.
    descartado = any(r.get("chave") == "tem_advogado_no_caso" and r.get("motivo") in (
        "advogado_de_antes", "advogado_de_outro_assunto") for r in saida.fatos_rejeitados or [])
    if marcada and (respondeu or descartado or _disse_que_nao_tem_advogado(entrada)):
        _gravar_controle(saida, MARCA_OUTRO_ESCRITORIO, False)
        return False
    if not marcada and not respondeu and _falou_de_outro_escritorio(list(entrada.novas)):
        _gravar_controle(saida, MARCA_OUTRO_ESCRITORIO, True)
        saida.eventos.append(_evento("outro_escritorio_citado", "info", "lead",
                                     "O lead contou de um pedido com outro escritório ou advogado: a IA confirma se "
                                     "ainda atua antes de seguir.", trecho=" ".join(entrada.novas)[:200]))
        return True
    return marcada


# 14/12 (Elson c7d8f895): "funcionária pública, não tem carteira"; a pergunta do contracheque foi feita, o marido não
# soube ("pergunta pra ela") e a IA passou ao Closer sem saber se era INSS ou regime próprio. A marca fica até o vínculo
# virar fato (resposta do contracheque) ou o lead dizer que não sabe (aí é análise da equipe).
MARCA_SERVIDOR_SEM_REGIME = "_servidor_sem_regime"
ORIENTACAO_SERVIDOR_SEM_REGIME = (
    "O lead disse que trabalhava no serviço público e ainda não disse se o desconto da previdência era do INSS ou de "
    "um regime próprio. Não passe para o Closer nem para o contrato: se ele não sabe ou não consegue responder, diga "
    "que a equipe vai conferir isso com ele e peça a análise da equipe (notificacao \"analise_humana\"); senão, "
    "pergunte uma vez: \"No contracheque, o desconto da previdência era do INSS ou de um regime próprio (da prefeitura "
    "ou do estado)?\"")


def _servidor_sem_regime(saida: Saida) -> bool:
    """Grava ou tira a marca do servidor sem regime; True enquanto vale."""
    motivos = {str(r.get("motivo") or "") for r in saida.fatos_rejeitados or []}
    marcada = bool(saida.fatos_depois.get(MARCA_SERVIDOR_SEM_REGIME))
    vinculo = any(f.get("chave") in ("vinculo_na_data", "categoria") and f.get("fonte", "extrator") != "sistema"
                  for f in saida.fatos_novos)
    if marcada and (vinculo or "regime_nao_sabe" in motivos):
        _gravar_controle(saida, MARCA_SERVIDOR_SEM_REGIME, False)
        return False
    if not marcada and "servidor_sem_regime" in motivos and not vinculo:
        _gravar_controle(saida, MARCA_SERVIDOR_SEM_REGIME, True)
        return True
    return marcada


# 14/12 (Coelho 320cd4a0 e 30817254): "nunca tive carteira assinada" e "quando operei eu não tinha carteira" (à pergunta
# da última carteira antes do acidente), e a IA perguntou "Depois dessa saída, você recebeu seguro-desemprego?". Sem
# carteira antes do acidente não há saída de emprego nem seguro: vale a regra do vínculo.
MARCA_SEM_CARTEIRA_ANTES = "_sem_carteira_antes"
_NUNCA_CARTEIRA = re.compile(r"\bnunca (?:tive|assinei|assinaram|trabalhei (?:de|com)|tinha|fui|teve)\b.{0,25}"
                             r"\b(?:carteira|registrad\w*|fichad\w*|clt)\b|\bnunca (?:fui|era) (?:registrad|fichad)\w*")
_SEM_CARTEIRA_NA_RESPOSTA = re.compile(r"\bnao (?:tinha|tive|tenho|era|estava)\b.{0,15}\b(?:carteira|registrad\w*|fichad\w*)")
_PERGUNTA_CARTEIRA_ANTES = re.compile(r"\b(?:ultima vez|ultimo emprego|ja (?:teve|trabalhou)|chegou a trabalhar)\b.{0,60}"
                                      r"\bcarteira\b")
_PERGUNTA_DE_SAIDA_OU_SEGURO = re.compile(r"\bseguro desemprego\b|\bparcelas do governo\b|\b(?:depois d[ae]ssa|quando)"
                                          r" (?:saida|saiu)\b|\bsaiu d[oe]ss?e? (?:ultimo )?emprego\b")
LINHA_SEM_CARTEIRA_ANTES = (
    "O lead disse que não tinha carteira assinada antes do acidente (nunca teve): não existe saída de emprego para contar "
    "e a conta do período de graça não vale. Não pergunte de saída do emprego nem de seguro-desemprego. Siga a regra do "
    "vínculo: trabalhava para patrão ou empresa sem registro, análise da equipe; MEI, autônomo ou sem trabalho, sem "
    "carteira antes, desqualifica pelo roteiro.")


def _sem_carteira_antes(entrada: Entrada, saida: Saida) -> bool:
    """Grava ou tira a marca de quem nunca teve carteira antes do acidente; True enquanto vale."""
    fatos = saida.fatos_depois
    teve = str(fatos.get("ja_foi_clt") or "") == "sim" or str(fatos.get("vinculo_na_data") or "") == "clt"
    marcada = bool(fatos.get(MARCA_SEM_CARTEIRA_ANTES))
    if teve:
        if marcada:
            _gravar_controle(saida, MARCA_SEM_CARTEIRA_ANTES, False)
        return False
    if marcada:
        return True
    novas = normalizar_texto(" ".join(entrada.novas))
    pergunta = normalizar_texto(" ".join(_ultima_resposta_da_ia(entrada.historico)))
    if (str(fatos.get("ja_foi_clt") or "") == "nao" or _NUNCA_CARTEIRA.search(novas)
            or (_PERGUNTA_CARTEIRA_ANTES.search(pergunta) and _SEM_CARTEIRA_NA_RESPOSTA.search(novas))):
        _gravar_controle(saida, MARCA_SEM_CARTEIRA_ANTES, True)
        return True
    return False


# 10/12 (lead real, lead A): à pergunta do nome, o lead encaminhou de uma vez 8 laudos, o aviso da perícia e o áudio da
# advogada dele; a IA disse "Recebi aqui os laudos" e repetiu a pergunta do roteiro. Lote grande: entender antes de seguir.
_MIDIA_NO_LOTE = re.compile(r"^\s*\[O lead enviou")
LINHA_ENXURRADA = (
    "(sistema) O lead mandou de uma vez vários documentos e/ou mensagens encaminhadas. Antes de seguir o roteiro, leia "
    "tudo e use o que mostram: diga em 1 frase o que você entendeu (ex.: \"Vi os laudos das varizes e o aviso da perícia "
    "do INSS\"). Se aparecer advogado, processo ou perícia judicial já em andamento, siga a regra do advogado. Não "
    "pergunte o que os documentos já respondem.")


def _enxurrada(entrada: Entrada) -> bool:
    novas = [str(t or "") for t in entrada.novas or []]
    midias = sum(1 for t in novas if _MIDIA_NO_LOTE.match(t))
    encaminhadas = sum(1 for t in novas if len(t) > 300 and not _MIDIA_NO_LOTE.match(t))
    return midias >= 3 or (midias + encaminhadas) >= 4


def _texto_da_analise(entrada: Entrada, mensagens: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """O que sobra da resposta (sem a negativa e sem a promessa de análise) e, sem falar da equipe, o texto fixo."""
    ficam = [m for m in mensagens if m.get("tipo") == "texto" and not (
        _NEGATIVA_OU_MOTIVO.search(normalizar_texto(str(m.get("texto") or "")))
        or _PROMETE_ANALISE.search(normalizar_texto(str(m.get("texto") or ""))))]
    if not any(re.search(r"\bequipe\b", normalizar_texto(str(m.get("texto") or ""))) for m in ficam):
        ficam.append({"tipo": "texto", "texto": _texto_fixo(entrada, "analise_manual")})
    return ficam
