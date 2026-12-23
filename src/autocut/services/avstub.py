"""Substitui o PyAV exigido pelo import do faster-whisper.

O wheel do PyAV embute libx264/libx265 (GPL). O AutoCut entrega o áudio já decodificado
como vetor NumPy, então o PyAV nunca é usado: um módulo vazio satisfaz o import e nada
sob GPL precisa ser distribuído.

O mesmo vale para o huggingface_hub: o AutoCut tem seu próprio download verificado, então a
biblioteca de rede é substituída por um módulo vazio e a transcrição não tem como acessar a internet.
"""
import sys
import types


def install():
    for name in ("av", "huggingface_hub"):
        if name not in sys.modules:
            m = types.ModuleType(name)
            m.__version__ = "0-stub"
            sys.modules[name] = m
