"""Confirmação do painel dentro de um popup Radix (07/12).

No popup "Áudios do agente" (AudiosDoBeneficio -> RoteiroGravacao -> GravadorParte), a lixeira e o "enviar outro
arquivo" pedem confirmação (useConfirmar). A confirmação era o Modal comum (.ov, z-index 40), que abria ATRÁS do
popup Radix (z-50) e sem clique (o popup põe pointer-events: none no body): nada acontecia. A confirmação agora é um
Dialog do Radix acima dos popups. Conferido no navegador; aqui fica a trava no código-fonte.
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
UI = (RAIZ / "painel" / "src" / "componentes" / "ui.tsx").read_text(encoding="utf-8")
DIALOGO = (RAIZ / "painel" / "src" / "components" / "ui" / "dialog.tsx").read_text(encoding="utf-8")


def _confirmar_modal() -> str:
    inicio = UI.index("export function ConfirmarModal(")
    return UI[inicio:UI.index("\nexport function useConfirmar", inicio)]


def test_confirmacao_e_dialog_do_radix_e_nao_o_modal_comum():
    corpo = _confirmar_modal()
    assert "DialogPrimitive.Root" in corpo and "DialogPrimitive.Content" in corpo
    assert "<Modal" not in corpo                    # o Modal comum abre atrás de um popup Radix


def test_confirmacao_fica_acima_dos_popups():
    z_confirmar = int(re.search(r"Z_CONFIRMAR\s*=\s*(\d+)", UI).group(1))
    z_popups = [int(z) for z in re.findall(r"\bz-(\d+)\b", DIALOGO)]
    z_modal = int(re.search(r"\.ov \{[^}]*z-index:\s*(\d+)", (RAIZ / "painel" / "src" / "estilo.css").read_text(encoding="utf-8")).group(1))
    assert z_popups and z_confirmar > max(z_popups) and z_confirmar > z_modal
    corpo = _confirmar_modal()
    assert "zIndex: Z_CONFIRMAR" in corpo and 'pointerEvents: "auto"' in corpo


def test_lixeira_e_troca_do_roteiro_usam_a_confirmacao():
    gravador = (RAIZ / "painel" / "src" / "components" / "roteiro" / "GravadorParte.tsx").read_text(encoding="utf-8")
    assert "useConfirmar" in gravador and "{modalConfirmar}" in gravador
    assert '"Excluir este envio?"' in gravador and '"Trocar o envio?"' in gravador
