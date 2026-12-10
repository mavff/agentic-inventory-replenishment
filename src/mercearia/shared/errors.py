"""Erros compartilhados pelos contextos do domínio."""


class IdempotencyConflict(Exception):
    """A mesma chave chegou de novo com conteúdo diferente do já gravado."""
