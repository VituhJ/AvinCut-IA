"""Ponto único para habilitar recursos. Na beta tudo que existe está liberado.

Futuros módulos (licença, conta, assinatura) devem fornecer outra implementação de
`FeatureEntitlements`; nada no restante do app conhece cobrança.
"""
from typing import Protocol

FEATURES = ("auto_edit", "shorts", "captions", "batch_export", "hardware_encoding")


class FeatureEntitlements(Protocol):
    def allows(self, feature: str) -> bool: ...


class BetaEntitlements:
    def allows(self, feature: str) -> bool:
        return feature in FEATURES
