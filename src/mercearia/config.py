"""Configuração de acesso ao PostgreSQL, lida do ambiente e do arquivo .env.

Variáveis de ambiente têm precedência sobre o .env. A senha fica em SecretStr
para não aparecer em logs, mensagens de erro nem no repr do objeto.
"""

from pathlib import Path

from psycopg.conninfo import make_conninfo
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# src/mercearia/config.py -> raiz do projeto. Fora da instalação editável o
# .env não existe nesse caminho, e só as variáveis de ambiente valem.
PROJECT_ROOT = Path(__file__).resolve().parents[2]


class DatabaseSettings(BaseSettings):
    """Parâmetros de conexão do banco do docker-compose (variáveis POSTGRES_*)."""

    model_config = SettingsConfigDict(
        env_prefix="POSTGRES_",
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
    )

    host: str = "127.0.0.1"
    port: int = 5433
    db: str = "mercearia"
    user: str = "merc_admin"
    password: SecretStr

    def conninfo(self, database: str | None = None) -> str:
        """Monta a string de conexão do psycopg, opcionalmente para outro banco.

        Outro banco serve aos testes e às execuções de avaliação, que usam bancos
        próprios com as mesmas credenciais. O resultado contém a senha: passe-o
        direto para a conexão e nunca o registre em log.
        """
        return make_conninfo(
            host=self.host,
            port=self.port,
            dbname=database or self.db,
            user=self.user,
            password=self.password.get_secret_value(),
        )
