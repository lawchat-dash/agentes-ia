"""Trava de publicação (dono, 18/12: "preciso que o erro não aconteça mais").

Em 16/12 um commit partiu de uma cópia antiga do turno.py e apagou duas regras; o teste delas acusou por dois dias e
ninguém viu, porque nada rodava os testes antes do main. Este script é chamado pelo gancho pre-push (só para o main):

  1. o commit tem de partir do main atual;
  2. função, classe ou constante do motor que existia no main e sumiu do código barra o envio, a menos que a mensagem de
     um dos commits diga de propósito: "REMOVE: nome" (vale lista separada por vírgula);
  3. os testes principais do motor (sem banco) têm de passar.

Uso:  python scripts/antes_de_publicar.py [commit] [--sem-testes]
Instalar o gancho:  python scripts/antes_de_publicar.py --instalar
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

PASTAS = ("app/cerebro", "app/followup", "app/canal", "app/contrato", "app/pipeline.py", "app/automacoes.py", "app/acoes.py", "app/ia_controle.py")
TESTES = """test_regras_que_sumiram_18_12 test_juiz_18_12 test_juiz_17_12 test_lead_suspeito test_regras_enxutas
test_profissao_no_contrato test_catalogo test_qualifica_14_12 test_noite_motor_2 test_noite_motor_5 test_avaliacao_motor
test_familias_catalogo test_followup_agente test_turno test_insistencia_14_12 test_coelho_14_12""".split()
_NOME = re.compile(r"^(?:async def|def|class) (\w+)|^([A-Za-z_]\w*)\s*(?::[^=\n]+)?=(?!=)", re.M)
_REMOVE = re.compile(r"^REMOVE:\s*(.+)$", re.M | re.I)


def git(*partes: str) -> str:
    feito = subprocess.run(["git", *partes], capture_output=True, encoding="utf-8", errors="replace")
    if feito.returncode:
        raise RuntimeError(f"git {' '.join(partes)}: {feito.stderr.strip()[:300]}")
    return feito.stdout


def nomes(texto: str) -> set[str]:
    return {a or b for a, b in _NOME.findall(texto.replace("\r\n", "\n"))}


def sumiram(antes: dict[str, str], depois: dict[str, str], mensagens: str = "") -> dict[str, list[str]]:
    """Nomes que existiam nos arquivos de antes e não existem em lugar nenhum de depois (mudar de arquivo não conta)."""
    restantes = set().union(*(nomes(t) for t in depois.values())) if depois else set()
    avisados = {n.strip() for linha in _REMOVE.findall(mensagens.replace("\r\n", "\n")) for n in linha.split(",")}
    fora = {arquivo: sorted(nomes(texto) - restantes - avisados) for arquivo, texto in antes.items()}
    return {arquivo: lista for arquivo, lista in fora.items() if lista}


def _arquivos(commit: str, caminhos: list[str] | None = None) -> dict[str, str]:
    lista = caminhos if caminhos is not None else [
        a for a in git("ls-tree", "-r", "--name-only", commit, "--", *PASTAS).splitlines() if a.endswith(".py")]
    return {a: git("show", f"{commit}:{a}") for a in lista}


def conferir(commit: str, base: str, testes: bool = True) -> list[str]:
    erros: list[str] = []
    if subprocess.run(["git", "merge-base", "--is-ancestor", base, commit]).returncode:
        return ["O commit não parte do main atual. Rode: git fetch origin && git rebase origin/main"]
    mudados = [a for a in git("diff", "--name-only", "--no-renames", "--diff-filter=MD", base, commit, "--", *PASTAS).splitlines()
               if a.endswith(".py")]
    if mudados:
        perdidos = sumiram(_arquivos(base, mudados), _arquivos(commit), git("log", "--format=%B", f"{base}..{commit}"))
        for arquivo, lista in perdidos.items():
            erros.append(f"Sumiu de {arquivo}: {', '.join(lista[:12])}. Se foi de propósito, ponha na mensagem do commit "
                         f"uma linha \"REMOVE: {', '.join(lista[:12])}\".")
    if erros or not testes or not git("diff", "--name-only", base, commit, "--", *PASTAS, "tests").strip():
        return erros
    if git("rev-parse", "HEAD").strip() != git("rev-parse", commit).strip() \
            or git("status", "--porcelain", "--untracked-files=no", "--", *PASTAS, "tests").strip():
        return ["Os testes rodam nos arquivos da pasta, e ela está diferente do commit enviado. Guarde ou commite as "
                "mudanças soltas em app/ e tests/ (ou publique de uma cópia limpa)."]
    existentes = [f"tests/{t}.py" for t in TESTES if Path(f"tests/{t}.py").exists()]
    ambiente = {k: v for k, v in os.environ.items() if k != "AGENTESIA_TESTE_PG_URL" and not k.startswith("GIT_")}
    feito = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *existentes],
                           capture_output=True, encoding="utf-8", errors="replace",
                           env={**ambiente, "PYTHONIOENCODING": "utf-8"})
    if feito.returncode:
        falhas = [l for l in feito.stdout.splitlines() if l.startswith(("FAILED", "ERROR"))][:15]
        erros.append("Testes do motor falharam:\n  " + "\n  ".join(falhas or feito.stdout.splitlines()[-5:]))
    return erros


GANCHO = """#!/bin/sh
# Trava de publicação (scripts/antes_de_publicar.py): só age em envio para o main.
raiz=$(git rev-parse --show-toplevel)
while read ref_local commit ref_remoto antigo; do
  [ "$ref_remoto" = "refs/heads/main" ] || continue
  if [ ! -f "$raiz/scripts/antes_de_publicar.py" ]; then
    echo "Publicação barrada: esta cópia é antiga (sem a trava). Rode: git fetch origin && git rebase origin/main" >&2
    exit 1
  fi
  cd "$raiz" && "{python}" scripts/antes_de_publicar.py "$commit" --base "$antigo" || exit 1
done
exit 0
"""


def instalar() -> None:
    pasta = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir").strip()) / "hooks"
    pasta.mkdir(exist_ok=True)
    destino = pasta / "pre-push"
    if destino.exists() and "antes_de_publicar" not in destino.read_text(encoding="utf-8", errors="replace"):
        raise SystemExit(f"Já existe outro gancho em {destino}; não mexi nele.")
    destino.write_text(GANCHO.replace("{python}", Path(sys.executable).as_posix()), encoding="utf-8", newline="\n")
    print(f"Gancho instalado em {destino}")


def principal(argumentos: list[str]) -> int:
    if "--instalar" in argumentos:
        instalar()
        return 0
    base = "origin/main"
    if "--base" in argumentos:
        i = argumentos.index("--base")
        base = argumentos[i + 1]
        del argumentos[i:i + 2]
    soltos = [a for a in argumentos if not a.startswith("--")]
    try:
        erros = conferir(soltos[0] if soltos else "HEAD", base, "--sem-testes" not in argumentos)
    except RuntimeError as erro:
        erros = [f"Não deu para conferir ({erro}). Rode: git fetch origin"]
    for e in erros:
        print("PUBLICAÇÃO BARRADA: " + e, file=sys.stderr)
    if not erros:
        print("Trava de publicação: tudo certo.")
    return 1 if erros else 0


if __name__ == "__main__":
    for saida in (sys.stdout, sys.stderr):
        saida.reconfigure(encoding="utf-8")
    raise SystemExit(principal(sys.argv[1:]))
