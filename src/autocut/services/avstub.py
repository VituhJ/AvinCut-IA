"""Substitui o PyAV exigido pelo import do faster-whisper.

O wheel do PyAV embute libx264/libx265 (GPL). O AutoCut entrega o áudio já decodificado
como vetor NumPy, então o PyAV nunca é usado: um módulo vazio satisfaz o import e nada
sob GPL precisa ser distribuído.
"""
import sys
import types


def install():
    if "av" not in sys.modules:
        m = types.ModuleType("av")
        m.__version__ = "0-stub"
        sys.modules["av"] = m
