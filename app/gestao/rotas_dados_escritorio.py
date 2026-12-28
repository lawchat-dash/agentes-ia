"""Dados do escritório e as etapas do CRM marcadas pelo próprio cliente (Primeiros passos do Início).

Dados do escritório: informações da firma guardadas UMA vez (agentesia_escritorios.config -> 'dados_escritorio') e
aplicadas a todos os agentes: na ativação, cada campo preenche os {{...}} do prompt que pedem a mesma coisa (a lista
`campos` diz quais nomes cada um preenche). Abre pelo passo "Dados do escritório" e por Ajustes › Dados do escritório.

Salvar também leva a mudança aos agentes que já existem (pedido do dono, 01/12): as variáveis do agente
(config.variables, que o prompt usa na hora de responder) e o bloco DADOS DO ESCRITÓRIO (config.conhecimento, que a
ativação grava já com os valores: o valor antigo vira o novo; campo tirado, a linha sai). Campo marcado "Não tenho"
('dados_escritorio_nao_tem') sai do agente e não vira aviso de cadastro (config.variaveis_sem_uso).

Etapas do CRM: o cliente cria o painel na plataforma, volta e marca qual coluna é cada etapa da IA (as 6 colunas fixas
de app/gestao/painel_crm_padrao). Grava no mesmo lugar que o CRM automático e as automações leem
(integração "crm": id_painel, titulo_painel, etapas_por_tipo), via onboarding.guardar_painel.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.gestao.rotas import GESTAO, Contexto, _repo

api = APIRouter(prefix="/api")

# chave, rótulo, ajuda, exemplo, e os {{nomes}} do prompt que este campo preenche (como aparecem no catálogo).
CAMPOS: list[dict[str, Any]] = [
    {"chave": "nome", "rotulo": "Escritório", "ajuda": "Nome comercial, como o cliente conhece", "exemplo": "Silva & Associados",
     "preenche": ["NOME ESCRITORIO", "Nome do Escritório", "escritorio", "NOME DO ESCRITORIO"]},
    {"chave": "responsavel", "rotulo": "Responsável", "ajuda": "Advogado(a) responsável", "exemplo": "Dra. Ana Silva",
     "preenche": ["ADVOGADO RESPONSAVEL", "Advogado responsável", "Nome do advogado"]},
    {"chave": "cnpj", "rotulo": "CNPJ", "ajuda": "Cadastro nacional", "exemplo": "00.000.000/0000-00", "preenche": ["CNPJ"]},
    {"chave": "oab", "rotulo": "OAB", "ajuda": "Registro (se houver)", "exemplo": "OAB/SP 123456", "preenche": ["OAB"]},
    {"chave": "telefone", "rotulo": "Telefone", "ajuda": "Telefone de contato do escritório", "exemplo": "(31) 3333-4444",
     "preenche": ["Telefone", "TELEFONE"]},
    {"chave": "email", "rotulo": "E-mail", "ajuda": "E-mail de contato", "exemplo": "contato@escritorio.com.br",
     "preenche": ["E-mail", "EMAIL"]},
    {"chave": "endereco", "rotulo": "Endereço", "ajuda": "Rua, número, bairro, cidade/UF, CEP",
     "exemplo": "Rua X, 100, Centro, Belo Horizonte/MG, 30000-000",
     "preenche": ["Endereço completo, cidade/UF, CEP", "Endereço", "ENDERECO"]},
    {"chave": "cidade", "rotulo": "Cidade", "ajuda": "Cidade/UF do escritório", "exemplo": "Belo Horizonte/MG",
     "preenche": ["CIDADE DO ESCRITORIO", "Cidade"]},
    {"chave": "instagram", "rotulo": "Instagram", "ajuda": "Perfil na rede social", "exemplo": "@escritorio",
     "preenche": ["@instagram", "Instagram"]},
    {"chave": "facebook", "rotulo": "Facebook", "ajuda": "Página ou perfil", "exemplo": "https://facebook.com/...",
     "preenche": ["Facebook"]},
    {"chave": "site", "rotulo": "Site", "ajuda": "Site oficial", "exemplo": "https://...",
     "preenche": ["Site oficial do escritório", "SITE ESCRITÓRIO", "SITE ESCRITORIO", "Site"]},
    {"chave": "youtube", "rotulo": "YouTube", "ajuda": "Canal do escritório", "exemplo": "https://youtube.com/@...",
     "preenche": ["Canal no YouTube"]},
    {"chave": "google", "rotulo": "Google Meu Negócio", "ajuda": "Link do perfil no Google", "exemplo": "https://g.page/...",
     "preenche": ["Google Meu Negócio"]},
    {"chave": "avaliacao_google", "rotulo": "Link de avaliação do Google", "ajuda": "Link para o cliente avaliar",
     "exemplo": "https://g.page/r/.../review", "preenche": ["LINK AVALIACAO GOOGLE", "Link de avaliação do Google"]},
    {"chave": "logo", "rotulo": "Logo", "ajuda": "Link da imagem do logo (Biblioteca de mídia ou site)", "exemplo": "https://...",
     "preenche": []},
    # Opcionais do card de honorários (SM P06): vazios, a linha do card sai (catalogo.VARIAVEIS_OPCIONAIS).
    {"chave": "honorarios_fase_judicial", "rotulo": "Honorários na fase judicial (opcional)",
     "ajuda": "Se o escritório cobra diferente quando o caso vai para a Justiça", "exemplo": "",
     "preenche": ["HONORARIOS FASE JUDICIAL"]},
    {"chave": "condicao_desistencia", "rotulo": "Condição se o cliente desistir (opcional)",
     "ajuda": "O que acontece com os honorários se o cliente desistir no meio", "exemplo": "",
     "preenche": ["CONDICAO DESISTENCIA"]},
    # Opcionais das regras do atendimento (BPC P20, Autismo P13, BPC P21, BPC Idoso P04): vazios, a linha da regra sai e
    # vale o texto padrão (catalogo.VARIAVEIS_OPCIONAIS).
    {"chave": "areas_do_escritorio", "rotulo": "Outras áreas que o escritório atende (opcional)",
     "ajuda": "Só o que o escritório atende além dos benefícios do INSS (ex.: trabalhista, família)", "exemplo": "",
     "preenche": ["AREAS DO ESCRITORIO"]},
    {"chave": "apoio_para_laudo", "rotulo": "Apoio para conseguir laudo (opcional)",
     "ajuda": "Só se o escritório tem médico, clínica parceira ou ajuda com laudo, do jeito que a IA pode dizer",
     "exemplo": "", "preenche": ["APOIO PARA LAUDO"]},
    {"chave": "horario_de_atendimento", "rotulo": "Horário de atendimento (opcional)",
     "ajuda": "Dias e horários em que a equipe atende", "exemplo": "Segunda a sexta, das 8h às 18h",
     "preenche": ["HORARIO DE ATENDIMENTO"]},
    {"chave": "link_consulta_oab", "rotulo": "Link de consulta à OAB (opcional)",
     "ajuda": "Link do cadastro nacional da OAB para o cliente conferir", "exemplo": "https://cna.oab.org.br/",
     "preenche": ["LINK CONSULTA OAB"]},
    {"chave": "dias_pausa_luto", "rotulo": "Dias de pausa do follow-up no luto (opcional)",
     "ajuda": "Quantos dias o follow-up espera quando o lead conta que perdeu alguém (padrão 7)", "exemplo": "7",
     "preenche": ["DIAS PAUSA LUTO"]},
]
CHAVES = {c["chave"] for c in CAMPOS}
MAX_CAMPO = 300

# SM P23 (conversas reais): valor de modelo ou CNPJ com dígito verificador errado não é salvo (o campo volta com o
# alerta). A conferência é a mesma do turno (app/cerebro/dados_do_escritorio.py).
from app.cerebro.dados_do_escritorio import cnpj_valido, motivo_do_dado_invalido  # noqa: E402,F401


def _obj(valor: Any) -> dict[str, Any]:
    if isinstance(valor, str):
        try:
            valor = json.loads(valor or "{}")
        except ValueError:
            return {}
    return valor if isinstance(valor, dict) else {}


async def ler_dados(pool: Any, id_escritorio: str, *, com_agentes: bool = True) -> dict[str, str]:
    config = await pool.fetchval("select config from agentesia_escritorios where id = $1::uuid", id_escritorio)
    dados = _obj(_obj(config).get("dados_escritorio"))
    valores = {k: str(v) for k, v in dados.items() if k in CHAVES and isinstance(v, (str, int, float)) and str(v).strip()}
    # 15/12 (Renata): conta ativada antes desta tela tem os dados só nas variáveis do agente (NOME ESCRITORIO, CNPJ,
    # Endereço...). O que falta aqui vem de lá, para o cliente não ver tudo vazio nem ter de digitar de novo.
    if not com_agentes:
        return valores
    return {**await dados_dos_agentes(pool, id_escritorio, _obj(config)), **valores}


async def dados_dos_agentes(pool: Any, id_escritorio: str, config_escritorio: dict[str, Any] | None = None) -> dict[str, str]:
    """Os campos desta tela lidos das variáveis dos agentes do escritório (o mais novo primeiro). "Não tenho" não volta."""
    from app.cerebro import catalogo
    nao_tem = set((config_escritorio or {}).get("dados_escritorio_nao_tem") or [])
    linhas = await pool.fetch(
        """select config from agentesia_agentes where id_escritorio = $1::uuid and situacao <> 'arquivado'
            order by criado_em desc""", id_escritorio)
    achados: dict[str, str] = {}
    for linha in linhas:
        variaveis = _obj(_obj(linha["config"]).get("variables"))
        por_chave = {catalogo.chave_da_variavel(str(k)): str(v).strip() for k, v in variaveis.items()
                     if isinstance(v, (str, int, float)) and str(v).strip()}
        for campo in CAMPOS:
            if campo["chave"] in achados or campo["chave"] in nao_tem:
                continue
            for nome in campo["preenche"]:
                valor = por_chave.get(catalogo.chave_da_variavel(nome))
                if valor and not valor.startswith("{{"):
                    achados[campo["chave"]] = valor[:MAX_CAMPO]
                    break
    return achados


async def ler_nao_tem(pool: Any, id_escritorio: str) -> list[str]:
    """Campos que o escritório marcou como "Não tenho"."""
    config = await pool.fetchval("select config from agentesia_escritorios where id = $1::uuid", id_escritorio)
    lista = _obj(config).get("dados_escritorio_nao_tem")
    return [str(c) for c in lista if str(c) in CHAVES and c != "nome"] if isinstance(lista, list) else []


@api.get("/escritorio/dados")
async def ver_dados(pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    pool = _repo(pedido).pool
    valores = await ler_dados(pool, ctx.escritorio())
    return {"campos": CAMPOS, "valores": valores, "nao_tem": await ler_nao_tem(pool, ctx.escritorio()),
            "preenchido": bool(valores.get("nome"))}


class DadosEscritorio(BaseModel):
    valores: dict[str, str | None] = Field(default_factory=dict)
    nao_tem: list[str] = Field(default_factory=list, max_length=40)


def _sem_linhas_com(texto: str, valor: str) -> str:
    return "\n".join(linha for linha in texto.split("\n") if valor not in linha)


def levar_ao_agente(config: dict[str, Any], antes: dict[str, str], depois: dict[str, str], nao_tem: list[str]) -> dict[str, Any]:
    """Config do agente com os Dados do escritório de agora: as variáveis de cada campo (todas as grafias que o campo
    preenche) e o bloco DADOS DO ESCRITÓRIO (gravado com os valores na ativação). Devolve a config nova (ou a mesma)."""
    from app.cerebro import catalogo

    variaveis = dict(config.get("variables") or {}) if isinstance(config.get("variables"), dict) else {}
    conhecimento = dict(config.get("conhecimento") or {}) if isinstance(config.get("conhecimento"), dict) else {}
    texto = str(conhecimento.get("dados_escritorio") or "")
    sem_uso: set[str] = {str(x) for x in (config.get(catalogo.VARIAVEIS_SEM_USO) or []) if isinstance(x, str)}
    for campo in CAMPOS:
        chave, nomes = campo["chave"], campo["preenche"]
        if not nomes:
            continue
        chaves = {catalogo.chave_da_variavel(n) for n in nomes}
        no_agente = [k for k in variaveis if catalogo.chave_da_variavel(str(k)) in chaves]
        novo = (depois.get(chave) or "").strip()
        # Valores antigos que podem estar escritos no bloco: o da central e o que o agente tinha.
        velhos = {v.strip() for v in [antes.get(chave) or "", *[str(variaveis[k] or "") for k in no_agente]]
                  if len(v.strip()) >= 3 and v.strip() != novo}
        if novo:
            for k in no_agente:
                variaveis[k] = novo
            if not no_agente:
                variaveis[nomes[0]] = novo
            for velho in sorted(velhos, key=len, reverse=True):
                texto = texto.replace(velho, novo)
            sem_uso -= chaves
        elif chave in nao_tem or antes.get(chave):
            # "Não tenho", ou o campo foi apagado aqui: sai do agente (variável e linha do bloco).
            for k in no_agente:
                variaveis.pop(k, None)
            for velho in velhos:
                texto = _sem_linhas_com(texto, velho)
            sem_uso = (sem_uso | chaves) if chave in nao_tem else (sem_uso - chaves)
    texto = "\n".join(linha.rstrip() for linha in texto.split("\n"))
    while "\n\n\n" in texto:
        texto = texto.replace("\n\n\n", "\n\n")
    novo_config = dict(config)
    novo_config["variables"] = variaveis
    if conhecimento.get("dados_escritorio") is not None:
        conhecimento["dados_escritorio"] = texto.strip()
        novo_config["conhecimento"] = conhecimento
    novo_config[catalogo.VARIAVEIS_SEM_USO] = sorted(sem_uso)
    return novo_config


async def _levar_aos_agentes(pool: Any, id_escritorio: str, antes: dict[str, str], depois: dict[str, str],
                             nao_tem: list[str]) -> int:
    """Leva os Dados do escritório a todos os agentes do escritório. Devolve quantos mudaram."""
    mudaram = 0
    for linha in await pool.fetch("select id, config from agentesia_agentes where id_escritorio = $1::uuid", id_escritorio):
        config = _obj(linha["config"])
        novo = levar_ao_agente(config, antes, depois, nao_tem)
        if novo != config:
            await pool.execute("update agentesia_agentes set config = $2::jsonb where id = $1",
                               linha["id"], json.dumps(novo, ensure_ascii=False))
            texto = (novo.get("conhecimento") or {}).get("dados_escritorio")
            if texto is not None and texto != (config.get("conhecimento") or {}).get("dados_escritorio"):
                # O "Editar" abre com os dados do produto: sem isto, o próximo salvar dele trazia os antigos de volta.
                await pool.execute(
                    """update agentesia_produtos_ativados set dados_escritorio = $3
                       where id_agente = $1 and id_escritorio = $2::uuid and excluido_em is null""",
                    linha["id"], id_escritorio, texto)
            mudaram += 1
    return mudaram


@api.put("/escritorio/dados")
async def salvar_dados(dados: DadosEscritorio, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    desconhecidas = set(dados.valores) - CHAVES
    if desconhecidas:
        raise HTTPException(400, f"Campo desconhecido: {', '.join(sorted(desconhecidas))}.")
    nao_tem = sorted({c for c in dados.nao_tem if c in CHAVES and c != "nome"})
    limpos = {k: " ".join(str(v).split())[:MAX_CAMPO] for k, v in dados.valores.items()
              if v and str(v).strip() and k not in nao_tem}
    alertas = [{"campo": k, "motivo": motivo} for k, v in limpos.items() if (motivo := motivo_do_dado_invalido(k, v))]
    repo = _repo(pedido)
    antes = await ler_dados(repo.pool, ctx.escritorio(), com_agentes=False)   # só o que a tela gravou
    for alerta in alertas:
        # O campo recusado não é salvo (nem chega ao lead); o valor bom que já estava salvo continua, aqui e nos agentes.
        campo = alerta["campo"]
        limpos.pop(campo, None)
        if antes.get(campo) and not motivo_do_dado_invalido(campo, antes[campo]):
            limpos[campo] = antes[campo]
    if not limpos.get("nome"):
        raise HTTPException(400, "Preencha pelo menos o nome do escritório.")
    await repo.pool.execute(
        """update agentesia_escritorios
              set config = coalesce(config, '{}'::jsonb) || jsonb_build_object('dados_escritorio', $2::jsonb,
                                                                               'dados_escritorio_nao_tem', $3::jsonb)
            where id = $1::uuid""", ctx.escritorio(), json.dumps(limpos, ensure_ascii=False), json.dumps(nao_tem))
    agentes = await _levar_aos_agentes(repo.pool, ctx.escritorio(), antes, limpos, nao_tem)
    await repo.registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=ctx.escritorio(), tabela="agentesia_escritorios",
                                   id_registro=ctx.escritorio(), acao="alterou", resumo="Dados do escritório atualizados",
                                   antes=antes or None, depois=limpos)
    return {"campos": CAMPOS, "valores": limpos, "nao_tem": nao_tem, "preenchido": True, "alertas": alertas,
            "agentes_atualizados": agentes}


# ------------------------------------------------------------------ etapas do CRM
class EtapasCrm(BaseModel):
    id_painel: str = Field(min_length=1, max_length=100)
    titulo_painel: str = Field(default="", max_length=200)
    etapas_por_tipo: dict[str, str]
    etapas_sem_uso: list[str] = Field(default_factory=list, max_length=10)


@api.put("/integracoes/crm/etapas")
async def salvar_etapas_crm(dados: EtapasCrm, pedido: Request, ctx: Contexto = Depends(GESTAO)) -> dict[str, Any]:
    """O cliente marcou qual coluna do painel é cada etapa da IA. As colunas têm de ser do painel escolhido (lido de
    novo na plataforma). Cada etapa tem coluna ou fica marcada como "não uso" (o escritório não tem essa coluna);
    a SDR é obrigatória, porque é nela que o card do lead nasce."""
    from app.gestao import onboarding, painel_crm_padrao
    from app.gestao.rotas import paineis_crm
    tipos = set(painel_crm_padrao.TIPOS_NA_ORDEM)
    if (set(dados.etapas_por_tipo) | set(dados.etapas_sem_uso)) - tipos:
        raise HTTPException(400, "Etapa da IA desconhecida.")
    opcionais = set(painel_crm_padrao.OPCIONAIS)                 # "Análise Manual" (27/12): não trava quem ainda não tem
    sem_uso = [t for t in painel_crm_padrao.TIPOS_NA_ORDEM if t in set(dados.etapas_sem_uso) - opcionais]
    mapa = {t: str(c) for t, c in dados.etapas_por_tipo.items() if t in tipos and c and t not in sem_uso}
    if "SDR" in sem_uso or "SDR" not in mapa:
        raise HTTPException(400, "A etapa SDR precisa de uma coluna: é nela que o card do lead novo é criado.")
    if set(mapa) | set(sem_uso) | opcionais != tipos:
        raise HTTPException(400, "Marque uma coluna do painel (ou \"Não uso esta etapa\") para cada etapa.")
    if len(set(mapa.values())) != len(mapa):
        raise HTTPException(400, "Cada etapa precisa de uma coluna diferente.")
    paineis = (await paineis_crm(pedido, ctx)).get("paineis") or []
    painel = next((p for p in paineis if str(p.get("id")) == dados.id_painel), None)
    if not painel:
        raise HTTPException(404, "Painel não encontrado no CRM desta conta. Leia os painéis de novo.")
    colunas = {str(e.get("id")) for e in painel.get("etapas") or []}
    if not set(mapa.values()) <= colunas:
        raise HTTPException(400, "Alguma coluna marcada não é deste painel.")
    if "ANALISE_MANUAL" not in mapa:
        # A pessoa não marcou, mas a coluna existe com esse nome: liga sozinha (salvar de novo não pode desligar a etapa).
        from app.gestao import sincronizar_conta
        achada = sincronizar_conta.mapear_etapas(painel).get("ANALISE_MANUAL")
        if achada and achada not in mapa.values():
            mapa["ANALISE_MANUAL"] = achada
    repo = _repo(pedido)
    antes = (await repo.integracao(ctx.escritorio(), "crm") or {}).get("config")
    config = await onboarding.guardar_painel(repo, ctx.escritorio(), {"id": str(painel["id"]), "titulo": painel.get("titulo") or ""},
                                             mapa, titulo=dados.titulo_painel or painel.get("titulo"), sem_uso=sem_uso)
    await repo.registrar_alteracao(id_usuario=ctx.id_usuario, id_escritorio=ctx.escritorio(), tabela="agentesia_integracoes",
                                   id_registro=None, acao="alterou", resumo="Etapas do CRM marcadas nos Primeiros passos",
                                   antes=antes, depois=config)
    return config
