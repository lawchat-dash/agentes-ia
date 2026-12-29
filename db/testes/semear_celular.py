"""Demonstração para revisar o painel no celular: gestor e atendente, contas com nomes compridos, erros, logs, recargas
e consumo, para ver as telas cheias. Só para teste local: nomes, documentos e valores são inventados.

Roda depois de `semear_demo usuario` e `semear_demo painel`, com o servidor do painel DESLIGADO (o PGlite aceita uma
conexão por vez):
  python -m db.testes.semear_celular
DEMO_BANCO muda o endereço do banco (padrão: o da semear_demo). Rodar de novo não duplica as contas.
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import uuid

import asyncpg

from db.testes import semear_demo

BANCO = os.environ.get("DEMO_BANCO", semear_demo.BANCO)
SENHA_GESTOR = "demo-gestor-local-2026"                 # só vale neste banco em memória
PESSOAS = (("gestor@demo.local", "Maria Aparecida dos Santos Albuquerque", "gestor"),
           ("atendente@demo.local", "Carlos Eduardo Lima", "atendente"))
CONTAS = ("Albuquerque, Vasconcelos & Montenegro Advogados Associados", "Escritório Fictício Horizonte", "Nogueira Previdenciário",
          "Sociedade Individual de Advocacia Exemplo do Vale do Paraíba", "Castro & Filhos", "Previ Modelo", "Lima Advocacia (teste)",
          "Moura e Teixeira Advogados", "Advocacia Exemplo Zona Norte", "Ferraz Direito do Trabalhador", "Escritório Sem Agente",
          "Duarte Modelo Advocacia", "Barros & Barros (teste)", "Escritório Pausado por Saldo")


async def semear() -> dict[str, int]:
    from app.gestao import seguranca
    sorteio = random.Random(11)
    c = await asyncpg.connect(BANCO, statement_cache_size=0)
    try:
        demo = await c.fetchval("select id from agentesia_escritorios where nome = 'Escritório Demo'")
        agente = await c.fetchrow("select id from agentesia_agentes where id_escritorio = $1 limit 1", demo)
        for email, nome, papel in PESSOAS:
            await c.execute(
                """insert into agentesia_usuarios (email, nome, senha_hash, papel, id_escritorio, trocar_senha)
                   values ($1, $2, $3, $4, $5, false) on conflict (email) do nothing""",
                email, nome, seguranca.gerar_hash(SENHA_GESTOR), papel, demo)
        # Guia do primeiro acesso concluído: senão ele cobre todas as telas do gestor
        await c.execute(
            """update agentesia_escritorios set config = coalesce(config, '{}'::jsonb)
               || jsonb_build_object('guia', jsonb_build_object('concluido_em', now()::text)) where id = $1""", demo)
        planos = [r["id"] for r in await c.fetch("select id from agentesia_planos order by 1")]
        contas = [demo]
        for i, nome in enumerate(CONTAS):
            ja = await c.fetchval("select id from agentesia_escritorios where nome = $1", nome)
            if ja:
                contas.append(ja)
                continue
            novo = await c.fetchval(
                "insert into agentesia_escritorios (nome, id_conta_helena, ia_desligada, criado_em) values ($1, $2, $3, now() - make_interval(days => $4)) returning id",
                nome, uuid.uuid4(), i == 9, sorteio.randint(3, 60))
            contas.append(novo)
        for i, conta in enumerate(contas):
            saldo = [412.35, -18.2, 1580.9, 73.1, 0, 25.44, 960, -6.75, 310.02, 88.8, 0, 45.9, 1204.5, 219.99, -20][i % 15]
            await c.execute(
                """insert into agentesia_carteiras (id_escritorio, id_plano, modo, saldo_brl, bonus_brl, pausado_por_saldo)
                   values ($1, $2, 'pre_pago', $3, $4, $5)
                   on conflict (id_escritorio) do update set id_plano = excluded.id_plano, saldo_brl = excluded.saldo_brl""",
                conta, planos[i % len(planos)] if planos else None, saldo, 50 if i % 3 == 0 else 0, i == len(contas) - 1)
            for d in range(6):
                await c.execute(
                    """insert into agentesia_carteira_movimentos (id_escritorio, tipo, valor_brl, parte_saldo, saldo_depois, bonus_depois, motivo, criado_em)
                       values ($1, $2, $3, $3, $4, 0, $5, now() - make_interval(days => $6))""",
                    conta, "recarga" if d == 0 else "consumo", 500 if d == 0 else -round(sorteio.uniform(3, 60), 2), saldo,
                    "Recarga por Pix" if d == 0 else "Consumo da IA no dia", d * 2)
            await c.execute(
                "insert into agentesia_chamadas_ia (id_escritorio, papel, modelo, custo_usd, sucesso, criado_em) values ($1, 'etapa', 'gpt-6-luna', $2, true, now() - make_interval(hours => $3))",
                conta, round(sorteio.uniform(0.5, 9), 2), sorteio.randint(1, 200))
        leads = [r["id"] for r in await c.fetch("select id from agentesia_leads where id_escritorio = $1 order by criado_em desc limit 12", demo)]
        tipos = (("erro_helena", "critico", "provedor", "A plataforma recusou o envio da mensagem: número sem WhatsApp ou bloqueado pelo destinatário"),
                 ("erro_zapsign", "erro", "cliente", "Não deu para gerar o contrato: o modelo ligado ao agente foi excluído na ZapSign"),
                 ("trava_honorarios", "aviso", "lawchat", "A IA escreveu um valor diferente do cadastrado e refez a resposta"),
                 ("lead_sem_resposta", "erro", "lawchat", "O lead mandou mensagem e ficou 14 minutos sem resposta"))
        for i, lead in enumerate(leads):
            tipo, gravidade, resp, texto = tipos[i % len(tipos)]
            await c.execute(
                "insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao, detalhe, criado_em) values ($1, $2, $3, $4, $5, $6, $7::jsonb, now() - make_interval(mins => $8))",
                demo, lead, tipo, gravidade, resp, texto, json.dumps({"tentativas": i}), i * 23)
        for i in range(14):
            await c.execute(
                "insert into agentesia_log_plataforma (id_escritorio, papel, funcao, rotulo, referencia, status, erro, duracao_ms, criado_em) values ($1, 'gestor', $2, $3, $4, $5, $6, $7, now() - make_interval(mins => $8))",
                contas[i % len(contas)], "conta.recarga" if i % 2 else "agente.ativado", "Recarga confirmada" if i % 2 else "Produto ativado para a conta",
                "auxilio-acidente", "erro" if i % 5 == 0 else "ok", "A plataforma respondeu 502 ao criar a etiqueta" if i % 5 == 0 else None, 300 + i * 90, i * 37)
        return {"contas": len(contas), "eventos": len(leads), "agente": 1 if agente else 0}
    finally:
        c.terminate()                                   # o close() do PGlite não responde


if __name__ == "__main__":
    print(asyncio.run(semear()))
