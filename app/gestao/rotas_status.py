"""Superadmin > Status da plataforma (dono, 13/12): uma tela para saber, de relance, que está tudo de pé.

  GET /api/admin/status            [?fresco=1]

Quatro seções (Servidor, Banco, IA, Integrações), cada uma com verificações no formato
{codigo, nome, descricao, situacao: ok|atencao|erro|desconhecido, detalhe, ms}, mais o resumo geral.

Regras: cada verificação vive no seu try/except (uma falha vira "erro" com a mensagem, nunca 500); no banco só leitura
barata e nenhum SET de sessão (o pooler 6543 quebra com SET); nenhum segredo sai na resposta (só "configurado" ou não).
Resultado guardado por 20 s, a não ser com ?fresco=1.
"""

from __future__ import annotations

import asyncio
import os
import platform
import sys
import time
from datetime import datetime
from typing import Any, Awaitable, Callable

from fastapi import APIRouter, Depends, HTTPException, Request

from app.gestao.rotas import ADMIN, Contexto, _repo
from app.gestao.rotas_relatorios import _BRASILIA

api = APIRouter(prefix="/api/admin/status")

_INICIO = time.time()          # o módulo é importado quando o servidor sobe
_CACHE_S = 20.0
_cache: tuple[float, dict[str, Any]] | None = None
_MEMORIA_ATENCAO = 80.0
_LATENCIA_ATENCAO_MS = 500.0
_CONEXOES_ATENCAO = 40


# ------------------------------------------------------------------------------------------------ apoio
def _check(codigo: str, nome: str, descricao: str, situacao: str = "ok", detalhe: str = "",
           ms: float | None = None, **extra: Any) -> dict[str, Any]:
    item = {"codigo": codigo, "nome": nome, "descricao": descricao, "situacao": situacao, "detalhe": detalhe,
            "ms": round(ms, 1) if ms is not None else None}
    item.update(extra)
    return item


async def _medir(codigo: str, nome: str, descricao: str,
                 fn: Callable[[], Awaitable[tuple[str, str] | tuple[str, str, dict[str, Any]]]]) -> dict[str, Any]:
    """Roda uma verificação; qualquer exceção vira "erro" com a mensagem (sem derrubar a tela)."""
    t0 = time.perf_counter()
    try:
        r = await fn()
        ms = (time.perf_counter() - t0) * 1000
        extra = r[2] if len(r) > 2 else {}
        return _check(codigo, nome, descricao, r[0], r[1], ms, **extra)
    except Exception as e:  # noqa: BLE001
        ms = (time.perf_counter() - t0) * 1000
        msg = (str(e).strip().splitlines() or [""])[0].strip() or type(e).__name__
        return _check(codigo, nome, descricao, "erro", msg[:300], ms)


def _num(n: float | int) -> str:
    return f"{n:,.0f}".replace(",", ".")


def _bytes(n: float | int | None) -> str:
    if n is None:
        return "—"
    v = float(n)
    for unidade in ("B", "KB", "MB", "GB", "TB"):
        if v < 1024 or unidade == "TB":
            return f"{v:.0f} {unidade}" if unidade in ("B", "KB") else f"{v:.1f} {unidade}".replace(".", ",")
        v /= 1024
    return f"{v:.1f} TB"


def _duracao(seg: float) -> str:
    seg = int(seg)
    d, resto = divmod(seg, 86400)
    h, resto = divmod(resto, 3600)
    m = resto // 60
    if d:
        return f"{d}d {h}h"
    if h:
        return f"{h}h {m}min"
    return f"{m} min"


def _ler_arquivo(caminho: str) -> str | None:
    try:
        with open(caminho, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


# ------------------------------------------------------------------------------------------------ servidor
def _rss_processo() -> int | None:
    """Memória do processo em bytes: psutil, /proc (Linux), Windows (ctypes) ou resource."""
    try:
        import psutil  # type: ignore[import-not-found]
        return int(psutil.Process().memory_info().rss)
    except Exception:  # noqa: BLE001
        pass
    status = _ler_arquivo("/proc/self/status")
    if status:
        for linha in status.splitlines():
            if linha.startswith("VmRSS:"):
                return int(linha.split()[1]) * 1024
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            class _Mem(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                            ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
            m = _Mem()
            m.cb = ctypes.sizeof(_Mem)
            k32 = ctypes.WinDLL("kernel32")
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            ler = k32.K32GetProcessMemoryInfo
            ler.argtypes = [wintypes.HANDLE, ctypes.POINTER(_Mem), wintypes.DWORD]
            ler.restype = wintypes.BOOL
            if ler(k32.GetCurrentProcess(), ctypes.byref(m), m.cb):
                return int(m.WorkingSetSize)
        except Exception:  # noqa: BLE001
            pass
    try:
        import resource  # type: ignore[import-not-found]
        maximo = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return int(maximo if sys.platform == "darwin" else maximo * 1024)
    except Exception:  # noqa: BLE001
        return None


def _memoria_sistema() -> tuple[float, int, int, str] | None:
    """(% usado, usado, total, origem). Limite do contêiner (cgroup) primeiro, depois a máquina."""
    try:
        import psutil  # type: ignore[import-not-found]
        vm = psutil.virtual_memory()
        return float(vm.percent), int(vm.total - vm.available), int(vm.total), "máquina"
    except Exception:  # noqa: BLE001
        pass
    # cgroup v2 / v1 (Docker no easypanel)
    for limite_arq, uso_arq in (("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory.current"),
                                ("/sys/fs/cgroup/memory/memory.limit_in_bytes", "/sys/fs/cgroup/memory/memory.usage_in_bytes")):
        limite, uso = _ler_arquivo(limite_arq), _ler_arquivo(uso_arq)
        if limite and uso and limite.strip().isdigit() and uso.strip().isdigit():
            lim, usado = int(limite), int(uso)
            if 0 < lim < 1 << 60:
                return usado * 100.0 / lim, usado, lim, "contêiner"
    meminfo = _ler_arquivo("/proc/meminfo")
    if meminfo:
        valores = {}
        for linha in meminfo.splitlines():
            partes = linha.replace(":", " ").split()
            if len(partes) >= 2 and partes[1].isdigit():
                valores[partes[0]] = int(partes[1]) * 1024
        total, livre = valores.get("MemTotal"), valores.get("MemAvailable")
        if total and livre is not None:
            return (total - livre) * 100.0 / total, total - livre, total, "máquina"
    if sys.platform == "win32":
        try:
            import ctypes

            class _Status(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            s = _Status()
            s.dwLength = ctypes.sizeof(_Status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)):  # type: ignore[attr-defined]
                usado = int(s.ullTotalPhys - s.ullAvailPhys)
                return usado * 100.0 / s.ullTotalPhys, usado, int(s.ullTotalPhys), "máquina"
        except Exception:  # noqa: BLE001
            pass
    return None


async def _secao_servidor() -> tuple[dict[str, Any], float | None]:
    memoria_pct: float | None = None

    async def memoria() -> tuple[str, str, dict[str, Any]]:
        nonlocal memoria_pct
        sistema = _memoria_sistema()
        rss = _rss_processo()
        if sistema is None:
            if rss is None:
                return "desconhecido", "Não foi possível ler a memória neste servidor", {}
            return "ok", f"Processo usando {_bytes(rss)}", {"valor": None}
        pct, usado, total, origem = sistema
        memoria_pct = round(pct, 1)
        situacao = "atencao" if pct > _MEMORIA_ATENCAO else "ok"
        detalhe = f"{memoria_pct:.0f}% de {_bytes(total)} ({origem})".replace(".", ",")
        return situacao, detalhe, {"valor": memoria_pct}

    async def processo() -> tuple[str, str]:
        rss = _rss_processo()
        if rss is None:
            return "desconhecido", "Sem leitura de memória do processo"
        return "ok", f"{_bytes(rss)} em uso"

    async def cpu() -> tuple[str, str]:
        if not hasattr(os, "getloadavg"):
            return "desconhecido", f"Leitura de carga indisponível neste sistema ({os.cpu_count() or '?'} núcleos)"
        um, cinco, _quinze = os.getloadavg()
        nucleos = os.cpu_count() or 1
        situacao = "atencao" if um > nucleos * 1.5 else "ok"
        return situacao, f"Carga {um:.2f} / {cinco:.2f} (1 e 5 min) em {nucleos} núcleo(s)".replace(".", ",")

    async def no_ar() -> tuple[str, str]:
        return "ok", f"No ar há {_duracao(time.time() - _INICIO)}"

    async def versao() -> tuple[str, str]:
        return "ok", f"Python {platform.python_version()} · {platform.system()}"

    checks = [
        await _medir("memoria", "Memória do servidor", "Quanto da memória disponível está ocupada", memoria),
        await _medir("memoria_processo", "Memória da aplicação", "Memória usada pelo processo da LawChat", processo),
        await _medir("cpu", "Processador", "Carga média do processador", cpu),
        await _medir("uptime", "Tempo no ar", "Desde a última vez que o servidor reiniciou", no_ar),
        await _medir("python", "Versão do motor", "Versão do Python que roda a aplicação", versao),
    ]
    return {"codigo": "servidor", "nome": "Servidor", "checks": checks}, memoria_pct


# ------------------------------------------------------------------------------------------------ banco
async def _secao_banco(pool: Any) -> dict[str, Any]:
    tabelas: list[dict[str, Any]] = []
    if pool is None:
        checks = [_check("banco", "Conexão com o banco", "Banco de dados configurado", "erro",
                         "Banco não configurado (AGENTESIA_BANCO_URL)")]
        return {"codigo": "banco", "nome": "Banco de dados", "checks": checks, "tabelas": tabelas}

    async def latencia() -> tuple[str, str]:
        t0 = time.perf_counter()
        await pool.fetchval("select 1")
        ms = (time.perf_counter() - t0) * 1000
        return ("atencao" if ms > _LATENCIA_ATENCAO_MS else "ok"), f"Respondeu em {ms:.0f} ms"

    async def pool_conexoes() -> tuple[str, str]:
        if not hasattr(pool, "get_size"):
            return "desconhecido", "Pool sem contagem disponível"
        tamanho, livres = pool.get_size(), pool.get_idle_size()
        maximo = pool.get_max_size() if hasattr(pool, "get_max_size") else None
        em_uso = tamanho - livres
        situacao = "atencao" if maximo and em_uso >= maximo else "ok"
        return situacao, f"{em_uso} em uso, {livres} livre(s)" + (f" · máximo {maximo}" if maximo else "")

    async def conexoes() -> tuple[str, str]:
        r = await pool.fetchrow(
            "select count(*)::int as total, "
            "count(*) filter (where state = 'idle in transaction')::int as presas "
            "from pg_stat_activity where datname = current_database()")
        total, presas = int(r["total"] or 0), int(r["presas"] or 0)
        situacao = "atencao" if total > _CONEXOES_ATENCAO or presas > 5 else "ok"
        return situacao, f"{total} conexão(ões) abertas" + (f", {presas} parada(s) em transação" if presas else "")

    async def tamanho() -> tuple[str, str]:
        n = await pool.fetchval("select pg_database_size(current_database())")
        return "ok", f"{_bytes(n)} ocupados"

    async def maiores() -> tuple[str, str]:
        linhas = await pool.fetch(
            "select c.relname as nome, greatest(c.reltuples, 0)::bigint as linhas, "
            "pg_total_relation_size(c.oid) as tamanho "
            "from pg_class c join pg_namespace n on n.oid = c.relnamespace "
            "where n.nspname = 'public' and c.relkind = 'r' and c.relname like 'agentesia\\_%' "
            "order by pg_total_relation_size(c.oid) desc limit 8")
        # nome na tela sem o prefixo e sem "helena" (o produto é LawChat; a plataforma de atendimento é "plataforma")
        tabelas.extend({"nome": r["nome"].removeprefix("agentesia_").replace("helena", "plataforma"),
                        "linhas": int(r["linhas"] or 0), "tamanho": int(r["tamanho"] or 0),
                        "tamanho_texto": _bytes(r["tamanho"])} for r in linhas)
        quantas = await pool.fetchval(
            "select count(*)::int from pg_class c join pg_namespace n on n.oid = c.relnamespace "
            "where n.nspname = 'public' and c.relkind = 'r' and c.relname like 'agentesia\\_%'")
        if not quantas:
            return "erro", "Nenhuma tabela da plataforma encontrada"
        return "ok", f"{quantas} tabelas da plataforma"

    checks = [
        await _medir("latencia", "Resposta do banco", "Tempo para o banco responder a uma consulta simples", latencia),
        await _medir("pool", "Conexões da aplicação", "Conexões que a aplicação mantém abertas com o banco", pool_conexoes),
        await _medir("conexoes", "Conexões no banco", "Todas as conexões abertas no banco agora", conexoes),
        await _medir("tamanho", "Tamanho do banco", "Espaço total ocupado pelos dados", tamanho),
        await _medir("tabelas", "Tabelas", "Tabelas da plataforma presentes e as maiores", maiores),
    ]
    return {"codigo": "banco", "nome": "Banco de dados", "checks": checks, "tabelas": tabelas}


# ------------------------------------------------------------------------------------------------ IA
async def _colunas(pool: Any, tabela: str) -> set[str]:
    return {r["column_name"] for r in await pool.fetch(
        "select column_name from information_schema.columns where table_schema = 'public' and table_name = $1", tabela)}


async def _secao_ia(pool: Any) -> dict[str, Any]:
    if pool is None:
        return {"codigo": "ia", "nome": "Inteligência artificial", "checks": [
            _check("ia", "Chamadas da IA", "Leitura das chamadas da IA", "erro", "Banco não configurado")]}

    async def chamadas() -> tuple[str, str, dict[str, Any]]:
        cols = await _colunas(pool, "agentesia_chamadas_ia")
        if not cols:
            return "desconhecido", "Tabela de chamadas não encontrada", {}
        partes = ["count(*)::int as total"]
        if "sucesso" in cols:
            partes.append("count(*) filter (where not sucesso)::int as erros")
        elif "erro" in cols:
            partes.append("count(*) filter (where erro is not null)::int as erros")
        if "duracao_ms" in cols:
            partes.append("avg(duracao_ms)::float as media_ms")
        if "custo_usd" in cols:
            partes.append("coalesce(sum(custo_usd), 0)::float as custo")
        r = dict(await pool.fetchrow(
            f"select {', '.join(partes)} from agentesia_chamadas_ia where criado_em > now() - interval '24 hours'"))
        total, erros = int(r.get("total") or 0), int(r.get("erros") or 0)
        texto = f"{_num(total)} chamada(s) em 24 h"
        if "erros" in r:
            texto += f", {erros} com erro"
        if r.get("media_ms") is not None:
            texto += f" · média {r['media_ms'] / 1000:.1f} s".replace(".", ",")
        if "custo" in r:
            texto += f" · US$ {r['custo']:.2f}".replace(".", ",")
        taxa = erros / total if total else 0
        situacao = "erro" if total >= 20 and taxa > 0.25 else "atencao" if total and taxa > 0.05 else "ok"
        return situacao, texto, {"valor": total}

    async def ultima() -> tuple[str, str]:
        quando = await pool.fetchval("select max(criado_em) from agentesia_chamadas_ia "
                                     "where criado_em > now() - interval '7 days'")
        agora = datetime.now(_BRASILIA)
        if quando is None:
            return ("atencao" if 8 <= agora.hour < 20 else "ok"), "Nenhuma chamada nos últimos 7 dias"
        minutos = (agora - quando).total_seconds() / 60
        texto = f"Há {_duracao(minutos * 60)}" if minutos >= 1 else "Agora há pouco"
        texto += f" ({quando.astimezone(_BRASILIA):%d/%m %H:%M})"
        parada = minutos > 120 and 8 <= agora.hour < 20
        return ("atencao" if parada else "ok"), texto

    async def turnos() -> tuple[str, str]:
        cols = await _colunas(pool, "agentesia_turnos")
        if "situacao" not in cols:
            return "desconhecido", "Sem situação nos turnos"
        tempo = "iniciado_em" if "iniciado_em" in cols else "criado_em"
        linhas = await pool.fetch(
            f"select situacao, count(*)::int as n from agentesia_turnos "
            f"where {tempo} > now() - interval '24 hours' group by situacao")
        por = {r["situacao"]: int(r["n"]) for r in linhas}
        total = sum(por.values())
        erros = por.get("erro", 0)
        presos = await pool.fetchval(
            f"select count(*)::int from agentesia_turnos where situacao = 'processando' "
            f"and {tempo} between now() - interval '24 hours' and now() - interval '15 minutes'")
        nomes = {"respondido": "respondidos", "silencio": "em silêncio", "descartado": "descartados", "erro": "com erro",
                 "processando": "processando"}
        partes = [f"{n} {nomes.get(s, s)}" for s, n in sorted(por.items(), key=lambda x: -x[1])]
        texto = f"{_num(total)} em 24 h" + (f": {', '.join(partes)}" if partes else "")
        if presos:
            texto += f" · {presos} preso(s) há mais de 15 min"
        taxa = erros / total if total else 0
        situacao = "erro" if total >= 20 and taxa > 0.2 else "atencao" if (taxa > 0.05 or (presos or 0) > 3) else "ok"
        return situacao, texto

    async def eventos() -> tuple[str, str]:
        cols = await _colunas(pool, "agentesia_eventos")
        filtro_aberto = "and resolvido_em is null" if "resolvido_em" in cols else ""
        n = await pool.fetchval(
            f"select count(*)::int from agentesia_eventos where gravidade in ('erro', 'critico') {filtro_aberto} "
            f"and criado_em > now() - interval '24 hours'")
        criticos = await pool.fetchval(
            f"select count(*)::int from agentesia_eventos where gravidade = 'critico' {filtro_aberto} "
            f"and criado_em > now() - interval '24 hours'")
        if not n:
            return "ok", "Nenhum erro em aberto nas últimas 24 h"
        situacao = "erro" if criticos else "atencao"
        return situacao, f"{n} em aberto" + (f" ({criticos} crítico(s))" if criticos else "") + " · ver Erros da IA"

    async def followups() -> tuple[str, str]:
        cols = await _colunas(pool, "agentesia_followups")
        if not cols:
            return "desconhecido", "Tabela de follow-ups não encontrada"
        quando = "agendado_para" if "agendado_para" in cols else ("agendado_em" if "agendado_em" in cols else None)
        if quando is None or "situacao" not in cols:
            return "desconhecido", "Colunas de agendamento não encontradas"
        atrasados = await pool.fetchval(
            f"select count(*)::int from agentesia_followups where situacao = 'pendente' "
            f"and {quando} < now() - interval '15 minutes' and {quando} > now() - interval '7 days'")
        pendentes = await pool.fetchval(
            "select count(*)::int from agentesia_followups where situacao = 'pendente'")
        if not atrasados:
            return "ok", f"Em dia · {_num(pendentes or 0)} agendado(s)"
        return ("atencao" if atrasados < 50 else "erro"), f"{_num(atrasados)} atrasado(s) há mais de 15 min"

    checks = [
        await _medir("chamadas", "Chamadas da IA", "Chamadas ao modelo nas últimas 24 horas", chamadas),
        await _medir("ultima_chamada", "Última resposta da IA", "Quando a IA trabalhou pela última vez", ultima),
        await _medir("turnos", "Atendimentos (turnos)", "Turnos de conversa da IA nas últimas 24 horas", turnos),
        await _medir("eventos", "Erros em aberto", "Erros e críticos sem resolução nas últimas 24 horas", eventos),
        await _medir("followups", "Follow-ups", "Mensagens de retomada que já deviam ter saído", followups),
    ]
    return {"codigo": "ia", "nome": "Inteligência artificial", "checks": checks}


# ------------------------------------------------------------------------------------------------ integrações
async def _alcancavel(url: str) -> tuple[str, str]:
    import httpx
    t0 = time.perf_counter()
    async with httpx.AsyncClient(timeout=5.0, follow_redirects=False) as cliente:
        resposta = await cliente.get(url)
    ms = (time.perf_counter() - t0) * 1000
    if resposta.status_code >= 500:            # o endereço atende, mas o serviço está fora (502/503 aparecia verde)
        return "erro", f"Fora do ar (HTTP {resposta.status_code}, {ms:.0f} ms)"
    return "ok", f"Respondendo (HTTP {resposta.status_code}, {ms:.0f} ms)"


async def _secao_integracoes(helena_url: str) -> dict[str, Any]:
    async def plataforma() -> tuple[str, str]:
        if not helena_url:
            return "erro", "Endereço não configurado"
        return await _alcancavel(helena_url.rstrip("/") + "/")

    async def zapsign() -> tuple[str, str]:
        return await _alcancavel("https://api.zapsign.com.br")

    async def asaas() -> tuple[str, str]:
        chave = bool((os.environ.get("AGENTESIA_ASAAS_API_KEY") or "").strip())
        webhook = bool((os.environ.get("AGENTESIA_ASAAS_WEBHOOK_TOKEN") or "").strip())
        gateway = (os.environ.get("AGENTESIA_GATEWAY_RECARGA") or "manual").strip().lower()
        if gateway == "asaas" and not chave:
            return "erro", "Recarga pelo Asaas ligada, mas sem chave configurada"
        if chave and not webhook:
            return "atencao", "Chave configurada, falta o token do webhook (pagamentos não confirmam sozinhos)"
        if chave:
            return "ok", f"Configurado · recarga por {gateway}"
        return "desconhecido", "Não configurado (recarga manual)"

    async def modelo() -> tuple[str, str]:
        falso = os.environ.get("AGENTESIA_MODELO_FALSO", "").lower() in ("1", "true", "sim")
        chave = bool((os.environ.get("OPENAI_API_KEY") or "").strip())
        if falso:
            return "atencao", "Modo de demonstração: a IA não está chamando o modelo"
        if not chave:
            return "erro", "Chave do modelo de IA não configurada"
        return "ok", f"Chave configurada · modelo padrão {os.environ.get('AGENTESIA_MODELO', 'gpt-4.1')}"

    checks = await asyncio.gather(
        _medir("plataforma", "LawChat (plataforma)", "WhatsApp e CRM onde a IA atende", plataforma),
        _medir("zapsign", "ZapSign", "Assinatura digital dos contratos", zapsign),
        _medir("asaas", "Asaas", "Pagamento das recargas (Pix e cartão)", asaas),
        _medir("modelo", "Modelo de IA", "Acesso ao modelo que gera as respostas", modelo),
    )
    return {"codigo": "integracoes", "nome": "Integrações", "checks": list(checks)}


# ------------------------------------------------------------------------------------------------ rota
async def calcular(pool: Any, helena_url: str) -> dict[str, Any]:
    (servidor, memoria_pct), integracoes = await asyncio.gather(_secao_servidor(), _secao_integracoes(helena_url))
    banco = await _secao_banco(pool)      # em sequência: o pool pode ter poucas conexões
    ia = await _secao_ia(pool)
    secoes = [servidor, banco, ia, integracoes]
    todos = [c for s in secoes for c in s["checks"]]
    for s in secoes:
        sit = {c["situacao"] for c in s["checks"]}
        s["situacao"] = "erro" if "erro" in sit else "atencao" if "atencao" in sit else "ok"
    contagem = {k: sum(1 for c in todos if c["situacao"] == k) for k in ("ok", "atencao", "erro", "desconhecido")}
    geral = "erro" if contagem["erro"] else "atencao" if contagem["atencao"] else "ok"
    return {"geral": {"situacao": geral, "ok": contagem["ok"], "total": len(todos), "atencao": contagem["atencao"],
                      "erro": contagem["erro"], "desconhecido": contagem["desconhecido"], "memoria_pct": memoria_pct},
            "secoes": secoes, "verificado_em": datetime.now(_BRASILIA).isoformat()}


@api.get("")
async def status_plataforma(pedido: Request, fresco: bool = False, ctx: Contexto = Depends(ADMIN)) -> dict[str, Any]:
    global _cache
    agora = time.monotonic()
    if not fresco and _cache and agora - _cache[0] < _CACHE_S:
        return _cache[1]
    try:
        pool = _repo(pedido).pool
    except HTTPException:
        pool = None
    cfg = getattr(pedido.app.state, "config", None) or getattr(pedido.app.state, "cfg", None)
    helena_url = getattr(cfg, "helena_url", None) or os.environ.get("AGENTESIA_HELENA_URL", "https://api.helena.run")
    resultado = await calcular(pool, helena_url)
    _cache = (time.monotonic(), resultado)
    return resultado
