"""Contas puras do Mensagem Agendada: sem banco, sem Helena (testadas em tests/test_agendador.py).

Herdado do sistema antigo (repo Mensagem-Agendada, que rodou meses em produção):
  - cada passo da sequência conta A PARTIR DO AGENDAMENTO (do gatilho), não do passo anterior;
  - o horário cai dentro da janela útil (dias + De/Até no fuso do escritório); fora dela, vai para o próximo início;
  - janela impossível é recusada na entrada (nunca "o próximo horário válido daqui a 2 semanas" disfarçado de certo).
Corrigido: "mês" era 720 h fixas (31/01 + 1 mês caía em 02/03); aqui é mês de calendário.
"""

from __future__ import annotations

import calendar
import re
from datetime import datetime, timedelta, timezone, tzinfo
from typing import Any
from zoneinfo import ZoneInfo

FUSO_PADRAO = "America/Sao_Paulo"
UNIDADES = {"minuto": "minutos", "hora": "horas", "dia": "dias", "semana": "semanas", "mes": "meses"}
TIPOS = ("texto", "audio", "imagem", "video", "documento", "modelo_oficial")
TIPOS_MIDIA = ("audio", "imagem", "video", "documento")
SITUACOES = ("pendente", "enviando", "aguardando", "conferir", "enviada", "entregue", "lida", "falhou", "cancelada", "pausado")
ABERTAS = ("pendente", "aguardando")                 # ainda dá para cancelar sem corrida com o motor
SAIRAM = ("enviada", "entregue", "lida")
FINAIS = SAIRAM + ("falhou", "cancelada", "conferir")
MAX_PASSOS = 30
MAX_TEXTO = 4000
DIAS = ("segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo")
DIAS_CURTOS = ("Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom")
JANELA_PADRAO = {"dias": [0, 1, 2, 3, 4], "inicio": "08:00", "fim": "20:00"}
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class ErroAgenda(ValueError):
    """Pedido de agendamento inválido: a mensagem vai direto para a tela."""


def fuso(nome: str | None = None) -> tzinfo:
    """Fuso do escritório. Nome inválido vale Brasília; sem base de fusos (Windows sem tzdata), UTC-3 fixo."""
    from app.notificacoes import fuso as fuso_do_sistema
    try:
        return ZoneInfo(nome or FUSO_PADRAO)
    except Exception:  # noqa: BLE001
        return fuso_do_sistema(FUSO_PADRAO)


# ------------------------------------------------------------------------------------------------ janela útil
def janela_limpa(janela: Any) -> dict[str, Any]:
    """{} (sem restrição) ou {"dias": [...], "inicio": "HH:MM", "fim": "HH:MM"} conferida. Erro claro se impossível."""
    if not janela or not isinstance(janela, dict) or not janela.get("dias"):
        return {}
    inicio, fim = str(janela.get("inicio") or ""), str(janela.get("fim") or "")
    if not _HHMM.match(inicio):
        raise ErroAgenda(f"Horário inicial inválido ({inicio or 'vazio'}). Use HH:MM.")
    if not _HHMM.match(fim):
        raise ErroAgenda(f"Horário final inválido ({fim or 'vazio'}). Use HH:MM.")
    if inicio >= fim:
        raise ErroAgenda(f"A janela precisa começar antes de terminar ({inicio}–{fim}).")
    try:
        dias = sorted({int(d) for d in janela["dias"]})
    except (TypeError, ValueError) as erro:
        raise ErroAgenda("Dia da semana inválido na janela.") from erro
    if any(d < 0 or d > 6 for d in dias):
        raise ErroAgenda("Dia da semana inválido na janela.")
    return {"dias": dias, "inicio": inicio, "fim": fim}


def ajustar_a_janela(momento: datetime, janela: dict[str, Any] | None, nome_fuso: str | None = None) -> datetime:
    """Empurra o momento para dentro da janela (no fuso do escritório). Devolve em UTC."""
    janela = janela_limpa(janela)
    if not janela:
        return momento.astimezone(timezone.utc)
    local = momento.astimezone(fuso(nome_fuso))
    hi, mi = (int(x) for x in janela["inicio"].split(":"))
    hf, mf = (int(x) for x in janela["fim"].split(":"))
    for _ in range(15):
        inicio = local.replace(hour=hi, minute=mi, second=0, microsecond=0)
        fim = local.replace(hour=hf, minute=mf, second=0, microsecond=0)
        if local.weekday() in janela["dias"] and inicio <= local < fim:
            return local.astimezone(timezone.utc)
        if local.weekday() in janela["dias"] and local < inicio:
            local = inicio
            continue
        # dia fora da janela ou depois do fim: começo do dia seguinte (o laço confere o dia)
        amanha = (local + timedelta(days=1)).replace(hour=hi, minute=mi, second=0, microsecond=0)
        local = amanha.astimezone(fuso(nome_fuso)).replace(hour=hi, minute=mi)   # troca de horário de verão
    raise ErroAgenda("A janela de horário não tem nenhum horário válido.")       # inalcançável com janela_limpa


def somar(base: datetime, qtd: int, unidade: str) -> datetime:
    """base + qtd unidades. Mês é de calendário (31/01 + 1 mês = 28 ou 29/02)."""
    if unidade not in UNIDADES:
        raise ErroAgenda(f"Unidade de tempo inválida ({unidade}).")
    qtd = int(qtd)
    if unidade == "mes":
        mes = base.month - 1 + qtd
        ano, mes = base.year + mes // 12, mes % 12 + 1
        dia = min(base.day, calendar.monthrange(ano, mes)[1])
        return base.replace(year=ano, month=mes, day=dia)
    passo = {"minuto": timedelta(minutes=1), "hora": timedelta(hours=1), "dia": timedelta(days=1),
             "semana": timedelta(weeks=1)}[unidade]
    return base + passo * qtd


def horario_do_passo(base: datetime, passo: dict[str, Any], janela: dict[str, Any] | None,
                     nome_fuso: str | None = None) -> datetime:
    """Horário de envio de um passo: base (o agendamento) + qtd × unidade, dentro da janela. Dia e mês contam no
    calendário local (2 dias depois às 14:00 é às 14:00, mesmo com mudança de fuso)."""
    local = base.astimezone(fuso(nome_fuso))
    return ajustar_a_janela(somar(local, int(passo.get("qtd") or 0), str(passo.get("unidade") or "dia")), janela, nome_fuso)


# ------------------------------------------------------------------------------------------------ conteúdo
def conteudo_limpo(bruto: dict[str, Any], tipo_canal: str) -> dict[str, Any]:
    """O conteúdo de uma mensagem (avulsa ou passo) conferido para o tipo de canal. Erro claro para a tela."""
    tipo = str(bruto.get("tipo") or "texto")
    if tipo not in TIPOS:
        raise ErroAgenda(f"Tipo de mensagem inválido ({tipo}).")
    texto = str(bruto.get("texto") or "").strip()[:MAX_TEXTO] or None
    saida: dict[str, Any] = {"tipo": tipo, "texto": texto, "midia_url": None, "midia_nome": None,
                             "id_modelo_oficial": None, "nome_modelo_oficial": None, "parametros": {}}
    if tipo == "modelo_oficial":
        if tipo_canal != "oficial":
            raise ErroAgenda("Modelo aprovado da Meta só existe em número oficial.")
        if not bruto.get("id_modelo_oficial"):
            raise ErroAgenda("Escolha o modelo aprovado.")
        parametros = bruto.get("parametros") or {}
        if not isinstance(parametros, dict):
            raise ErroAgenda("Variáveis do modelo inválidas.")
        saida.update(id_modelo_oficial=str(bruto["id_modelo_oficial"]),
                     nome_modelo_oficial=str(bruto.get("nome_modelo_oficial") or "")[:200] or None,
                     parametros={str(k)[:60]: str(v)[:1000] for k, v in parametros.items()})
        return saida
    if tipo in TIPOS_MIDIA:
        url = str(bruto.get("midia_url") or "").strip()
        if not url.startswith(("https://", "http://")):
            raise ErroAgenda("Anexe o arquivo antes de agendar.")
        saida.update(midia_url=url, midia_nome=str(bruto.get("midia_nome") or "")[:200] or None)
        if tipo == "audio":
            saida["texto"] = None          # áudio vai sem texto (como gravado)
        return saida
    if not texto:
        raise ErroAgenda("Escreva a mensagem.")
    return saida


MARCADORES_NOME = ("{nome}", "{primeiro_nome}")


def primeiro_nome(nome: str | None) -> str:
    """Primeiro nome para o template. Nome do WhatsApp "sujo" ("N° ☝🏼", só emoji ou número) não vale: sem letras de
    verdade (2 ou mais), devolve vazio e o template usa "cliente"."""
    limpo = re.sub(r"[^\w\s'-]|[\d_]", " ", str(nome or ""))
    partes = [p for p in limpo.split() if sum(c.isalpha() for c in p) >= 2]
    return partes[0].capitalize() if partes else ""


def preencher_modelo(conteudo: dict[str, Any], nome_contato: str | None) -> dict[str, Any]:
    """Variáveis do template para ESTE contato (dono, 16/12): a sequência guarda "{nome}" e cada contato recebe o próprio
    primeiro nome. Variável de nome sem nome conhecido vira "cliente" (a Meta recusa variável vazia); outra variável vazia
    é recusada aqui, com o nome dela, em vez de falhar no envio."""
    if conteudo.get("tipo") != "modelo_oficial":
        return conteudo
    nome = primeiro_nome(nome_contato)
    valores: dict[str, str] = {}
    parametros = dict(conteudo.get("parametros") or {})
    for chave in re.findall(r"\{\{\s*(\w+)\s*\}\}", str(conteudo.get("texto") or "")):
        # Sequência salva sem a variável do nome (a tela mostrava "{nome}", mas não mandava): vale o nome do contato.
        if "nome" in chave.lower():
            parametros.setdefault(chave, "{nome}")
    for chave, valor in parametros.items():
        texto = str(valor or "")
        for marca in MARCADORES_NOME:
            texto = texto.replace(marca, nome)
        texto = texto.strip()
        if not texto and "nome" in str(chave).lower():
            texto = nome or "cliente"
        if not texto:
            raise ErroAgenda(f"O template “{conteudo.get('nome_modelo_oficial') or ''}” pede a variável {{{{{chave}}}}}: preencha.")
        valores[str(chave)] = texto
    previa = conteudo.get("texto")
    if previa:
        previa = re.sub(r"\{\{\s*(\w+)\s*\}\}", lambda m: valores.get(m.group(1), m.group(0)), str(previa))
        for marca in MARCADORES_NOME:
            previa = previa.replace(marca, nome or "cliente")
    return {**conteudo, "parametros": valores, "texto": previa}


def passos_limpos(passos: Any, tipo_canal: str) -> list[dict[str, Any]]:
    if not isinstance(passos, list) or not passos:
        raise ErroAgenda("A sequência precisa de pelo menos uma mensagem.")
    if len(passos) > MAX_PASSOS:
        raise ErroAgenda(f"No máximo {MAX_PASSOS} mensagens por sequência.")
    saida = []
    for i, p in enumerate(passos, start=1):
        if not isinstance(p, dict):
            raise ErroAgenda(f"Mensagem {i} inválida.")
        unidade = str(p.get("unidade") or "dia")
        if unidade not in UNIDADES:
            raise ErroAgenda(f"Mensagem {i}: unidade de tempo inválida.")
        try:
            qtd = int(p.get("qtd") or 0)
        except (TypeError, ValueError) as erro:
            raise ErroAgenda(f"Mensagem {i}: quantidade de tempo inválida.") from erro
        if qtd < 0 or qtd > 1000:
            raise ErroAgenda(f"Mensagem {i}: quantidade de tempo fora do limite.")
        if tipo_canal == "oficial" and p.get("tipo") != "modelo_oficial":
            # Dono, 16/12: sequência do número oficial passa das 24 h da janela, então só modelo aprovado.
            raise ErroAgenda(f"Mensagem {i}: no número oficial a sequência só usa modelo aprovado.")
        try:
            conteudo = conteudo_limpo(p, tipo_canal)
        except ErroAgenda as erro:
            raise ErroAgenda(f"Mensagem {i}: {erro}") from erro
        saida.append({"qtd": qtd, "unidade": unidade, **conteudo})
    return saida


def tempo_legivel(qtd: int, unidade: str) -> str:
    if not qtd:
        return "na hora"
    nome = {"minuto": "minuto", "hora": "hora", "dia": "dia", "semana": "semana", "mes": "mês"}[unidade]
    plural = {"mes": "meses"}.get(unidade, nome + "s")
    return f"{qtd} {nome if qtd == 1 else plural} depois"


# ------------------------------------------------------------------------------------------------ notas
RODAPE = "— registrado pelo Mensagem Agendada"


def data_legivel(momento: datetime, nome_fuso: str | None = None) -> str:
    local = momento.astimezone(fuso(nome_fuso))
    return f"{local:%d/%m/%Y} ({DIAS[local.weekday()]}) às {local:%H:%M}"


def falta_legivel(momento: datetime, agora: datetime) -> str:
    segundos = (momento - agora).total_seconds()
    if segundos < 90:
        return "agora"
    minutos = round(segundos / 60)
    if minutos < 60:
        return f"em {minutos} min"
    horas = round(minutos / 60)
    if horas < 24:
        return f"em {horas} h"
    dias = round(horas / 24)
    return f"em {dias} dia" + ("s" if dias != 1 else "")


def resumo_do_conteudo(item: dict[str, Any]) -> str:
    """O que vai ao lead, em uma linha para nota e lista. Áudio é só "um áudio" (sem repetir texto, pedido antigo)."""
    tipo = item.get("tipo")
    nome = f" ({item['midia_nome']})" if item.get("midia_nome") else ""
    if tipo == "audio":
        return f"🎙️ um áudio{nome}"
    if tipo == "modelo_oficial":
        base = f"📋 modelo aprovado “{item.get('nome_modelo_oficial') or 'sem nome'}”"
        return base + (f"\n{item['texto']}" if item.get("texto") else "")
    if tipo in TIPOS_MIDIA:
        rotulo = {"imagem": "🖼️ uma imagem", "video": "🎬 um vídeo", "documento": "📎 um documento"}[tipo]
        return rotulo + nome + (f"\nLegenda: {item['texto']}" if item.get("texto") else "")
    return str(item.get("texto") or "")


def nota_avulsa(item: dict[str, Any], agora: datetime, nome_fuso: str | None = None) -> str:
    titulo = {"audio": "🎙️ ÁUDIO AGENDADO", "modelo_oficial": "📋 MODELO AGENDADO"}.get(item.get("tipo"), "📅 MENSAGEM AGENDADA")
    quando = item["agendada_para"]
    return "\n".join([titulo, f"🗓 {data_legivel(quando, nome_fuso)}", f"⏳ {falta_legivel(quando, agora)}", "",
                      "Mensagem:", resumo_do_conteudo(item), "", RODAPE])


NUMEROS = ("1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟")


def nota_sequencia(nome: str, itens: list[dict[str, Any]], agora: datetime, *, etiqueta: str | None,
                   parar_ao_responder: bool, nome_fuso: str | None = None) -> str:
    linhas = [f"📅 SEQUÊNCIA AGENDADA — “{nome}”", f"{len(itens)} mensage{'m' if len(itens) == 1 else 'ns'}"
              + (" · pausa se o contato responder" if parar_ao_responder else "")]
    if etiqueta:
        linhas.append(f"🏷️ etiqueta: {etiqueta}")
    for i, item in enumerate(itens):
        marca = NUMEROS[i] if i < len(NUMEROS) else f"{i + 1}."
        quando = item["agendada_para"]
        linhas += ["", f"{marca} {data_legivel(quando, nome_fuso)} — {falta_legivel(quando, agora)}",
                   resumo_do_conteudo(item)[:600]]
    return "\n".join(linhas + ["", RODAPE])


def nota_cancelamento(item: dict[str, Any], *, incerto: bool = False, quem: str | None = None,
                      nome_fuso: str | None = None) -> str:
    """Só depois de cancelar de verdade. Incerto (o envio tinha começado): não afirma que não foi enviada."""
    rotulo = "O modelo agendado" if item.get("tipo") == "modelo_oficial" else "O áudio agendado" \
        if item.get("tipo") == "audio" else "A mensagem agendada"
    feminino = rotulo.startswith("A ")
    if incerto:
        frase = f"{rotulo} foi tirad{'a' if feminino else 'o'} da fila, mas o envio tinha começado: confira a conversa."
    else:
        frase = f"{rotulo} NÃO será enviad{'a' if feminino else 'o'}."
    linhas = ["🚫 AGENDAMENTO CANCELADO", frase, f"🗓 Estava marcad{'a' if feminino else 'o'} para "
              f"{data_legivel(item['agendada_para'], nome_fuso)}"]
    if quem:
        linhas.append(f"👤 por {quem}")
    return "\n".join(linhas + ["", "Mensagem:", resumo_do_conteudo(item)[:600], "", RODAPE])


def nota_fim_da_sequencia(nome: str, situacao: str, *, canceladas: int = 0, quem: str | None = None) -> str:
    if situacao == "respondeu":
        cab = f"✅ SEQUÊNCIA PARADA — “{nome}”\nO contato respondeu."
        if canceladas:
            cab += f" {canceladas} mensage{'m' if canceladas == 1 else 'ns'} que faltava{'m' if canceladas != 1 else ''} não {'serão enviadas' if canceladas != 1 else 'será enviada'}."
    elif situacao == "cancelada":
        cab = f"🚫 SEQUÊNCIA CANCELADA — “{nome}”" + (f"\n👤 por {quem}" if quem else "")
        if canceladas:
            cab += f"\n{canceladas} mensage{'m' if canceladas == 1 else 'ns'} não {'serão enviadas' if canceladas != 1 else 'será enviada'}."
    elif situacao == "com_falha":
        cab = f"⚠️ SEQUÊNCIA TERMINOU COM FALHA — “{nome}”\nAlguma mensagem não saiu: veja em Mensagens agendadas."
    else:
        cab = f"🏁 SEQUÊNCIA CONCLUÍDA — “{nome}”\n" + (
            f"{canceladas} mensage{'m cancelada' if canceladas == 1 else 'ns canceladas'} pela equipe; as outras foram enviadas."
            if canceladas else "Todas as mensagens foram enviadas.")
    return f"{cab}\n\n{RODAPE}"


def nota_pausa(nome: str, guardadas: int, *, respondeu: bool, quem: str | None = None) -> str:
    """Pausada (dono, 17/12): nada se perde; a equipe continua de onde parou."""
    cab = f"⏸️ SEQUÊNCIA PAUSADA — “{nome}”\n" + ("O contato respondeu." if respondeu else f"👤 por {quem}" if quem else "Pausada pela equipe.")
    if guardadas:
        cab += (f"\n{guardadas} mensage{'m' if guardadas == 1 else 'ns'} guardada{'s' if guardadas != 1 else ''}. Para continuar de onde "
                f"parou: Mensagens agendadas › Reativar sequência “{nome}”.")
    return f"{cab}\n\n{RODAPE}"


def nota_continuacao(nome: str, itens: list[dict[str, Any]], agora: datetime, *, quem: str | None = None,
                     nome_fuso: str | None = None) -> str:
    linhas = [f"▶️ SEQUÊNCIA REATIVADA — “{nome}”" + (f"\n👤 por {quem}" if quem else ""),
              f"Continua de onde parou: {len(itens)} mensage{'m' if len(itens) == 1 else 'ns'}, com os mesmos intervalos."]
    if itens:
        primeiro = itens[0]["agendada_para"]
        linhas.append(f"Próxima: {data_legivel(primeiro, nome_fuso)} — {falta_legivel(primeiro, agora)}")
    return "\n".join(linhas + ["", RODAPE])


# ------------------------------------------------------------------------------------------------ motivos
def motivo_legivel(item: dict[str, Any]) -> str | None:
    """O motivo técnico traduzido numa frase que diz o que fazer (a tela mostra o técnico em 'detalhe')."""
    situacao, motivo = item.get("situacao"), str(item.get("motivo") or "")
    m = motivo.lower()
    if situacao == "conferir":
        return ("Talvez tenha sido enviada: o sistema não conseguiu confirmar. Confira a conversa antes de reenviar "
                "(reenviar pode mandar em dobro).")
    if situacao == "aguardando":
        return "A LawChat estava instável. O sistema tenta de novo sozinho."
    if situacao != "falhou":
        return None
    if "janela" in m:
        return "A janela de 24 h do número oficial estava fechada: fora dela só sai modelo aprovado."
    if "atras" in m:
        return "Não enviada: o horário passou faz tempo demais. Reagende se ainda fizer sentido."
    if "token" in m:
        return "O token da LawChat do escritório foi recusado. Confira em Integrações."
    if "canal" in m or "número" in m:
        return "O número de WhatsApp não está disponível (desconectado ou removido)."
    if "400" in m or "recus" in m:
        return "O WhatsApp recusou a mensagem (número, modelo ou janela de 24 h)."
    return "Não foi enviada. Veja o detalhe técnico."


def agora_utc() -> datetime:
    return datetime.now(timezone.utc)
