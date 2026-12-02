"""Подключение потока C к PostgreSQL из src/db/docker-compose.yml.

Переменные считываются из src/db/.env, рядом с этим файлом.
Код НЕ создаёт таблицы: schema_postgresql_v2.sql уже выполнился в Docker.
"""

from collections.abc import Iterator
from contextlib import contextmanager
import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session, sessionmaker


# Не зависит от того, из какой директории запускается Python.
ENV_PATH = Path(__file__).resolve().with_name(".env")
load_dotenv(dotenv_path=ENV_PATH, override=False)


def _required_env(name: str) -> str:
    """Получить обязательную переменную окружения или сообщить, что её нет."""
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Не задана переменная {name} в {ENV_PATH}")
    return value


def _database_url() -> URL:
    """Безопасно сформировать URL, включая пароли с @, :, / и другими символами."""
    raw_port = os.getenv("POSTGRES_PORT", "5433")
    try:
        port = int(raw_port)
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError as exc:
        raise ValueError("POSTGRES_PORT должен быть числом от 1 до 65535") from exc

    return URL.create(
        drivername="postgresql+psycopg",
        username=_required_env("POSTGRES_USER"),
        password=_required_env("POSTGRES_PASSWORD"),
        host=os.getenv("POSTGRES_HOST", "127.0.0.1"),
        port=port,
        database=_required_env("POSTGRES_DB"),
    )


# Engine управляет пулом соединений; реальное подключение произойдёт при запросе.
engine = create_engine(
    _database_url(),
    pool_pre_ping=True,
    connect_args={"connect_timeout": 5},
)

# Фабрика SQLAlchemy-сессий для будущего CRUD.
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """Выдать сессию (подойдёт также для FastAPI Depends). Не делает commit."""
    with SessionLocal() as session:
        yield session


@contextmanager
def session_scope() -> Iterator[Session]:
    """Транзакция для CRUD: commit при успехе, rollback при исключении."""
    with SessionLocal.begin() as session:
        yield session


def check_connection() -> dict[str, object]:
    """Проверить подключение и посчитать пользовательские таблицы в public."""
    with engine.connect() as connection:
        info = connection.execute(
            text("SELECT current_database() AS db_name, current_user AS db_user")
        ).mappings().one()
        count = connection.execute(
            text(
                "SELECT count(*) FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
            )
        ).scalar_one()
        return {
            "database": info["db_name"],
            "user": info["db_user"],
            "host": engine.url.host,
            "port": engine.url.port,
            "tables": count,
        }


if __name__ == "__main__":
    # Проверка не создаёт и не изменяет данные в БД.
    try:
        result = check_connection()
    except Exception as exc:
        raise SystemExit(f"Ошибка подключения к PostgreSQL: {exc}") from exc

    print("Подключение к PostgreSQL успешно!")
    print(f"Сервер: {result['host']}:{result['port']}")
    print(f"База: {result['database']}")
    print(f"Пользователь: {result['user']}")
    print(f"Таблиц в public: {result['tables']}")
