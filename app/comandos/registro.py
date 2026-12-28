"""As bolinhas do painel, na ordem da tela. Função nova: a classe dela e uma linha aqui."""

from __future__ import annotations

from app.comandos.base import Funcao
from app.comandos.consultas import Diagnostico, Historico
from app.comandos.etapa import MudarEtapa
from app.comandos.followup import Agendar, Cancelar
from app.comandos.ia import Ativar, Desativar
from app.comandos.reexecutar import Reexecutar

FUNCOES: tuple[Funcao, ...] = (
    Reexecutar(), Ativar(), Desativar(), MudarEtapa(), Agendar(), Cancelar(),
    Diagnostico(), Historico(),
)
POR_ID: dict[str, Funcao] = {f.id: f for f in FUNCOES}
