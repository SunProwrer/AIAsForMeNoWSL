"""Клиент LLM для OpenAI-совместимых API (включая OpenCode Go).

Не требует внешних зависимостей: используется стандартная библиотека.
Ключ и параметры читаются из переменных окружения или файла ``.env``.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol


class LLMError(RuntimeError):
    """Ошибка при обращении к LLM."""


class ChatClient(Protocol):
    """Минимальный интерфейс клиента, нужный генератору."""

    def chat_json(
        self, messages: list[dict[str, str]], **kwargs: Any
    ) -> dict:
        """Отправить сообщения и вернуть разобранный JSON."""
        ...


def load_env_file(path: str | Path = ".env") -> None:
    """Загрузить переменные из ``.env``, не перезаписывая уже заданные.

    Ищет файл по указанному пути, затем в текущей папке и её родителях.
    """
    candidate = Path(path)
    if not candidate.is_file():
        found = None
        for parent in (Path.cwd(), *Path.cwd().parents):
            current = parent / ".env"
            if current.is_file():
                found = current
                break
        if found is None:
            return
        candidate = found

    for line in candidate.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


@dataclass
class LLMConfig:
    """Параметры подключения к LLM.

    Attributes:
        base_url: Базовый URL OpenAI-совместимого API (без ``/chat/completions``).
        api_key: Ключ API; может быть пустым для локальной Ollama.
        model: Идентификатор модели.
        temperature: Температура по умолчанию.
        timeout: Таймаут запроса в секундах.
        max_retries: Число повторов при сетевых ошибках и 429/5xx.
        max_tokens: Лимит токенов ответа по умолчанию.
        user_agent: User-Agent клиента (требование OpenCode Go).
        session_id: Стабильный ID сессии для маршрутизации и кэша.
    """

    base_url: str
    api_key: str
    model: str
    temperature: float = 0.3
    timeout: float = 120.0
    max_retries: int = 2
    max_tokens: int = 3000
    user_agent: str = "pdf-question-generator/0.1"
    session_id: str = field(default_factory=lambda: str(uuid.uuid4()))

    @classmethod
    def from_env(cls, env_file: str | Path = ".env") -> "LLMConfig":
        """Собрать конфиг из окружения/``.env``.

        Обязательны ``LLM_BASE_URL`` и ``LLM_MODEL``; ``LLM_API_KEY``
        может быть пустым для локальных серверов.
        """
        load_env_file(env_file)
        base_url = os.environ.get("LLM_BASE_URL", "").rstrip("/")
        model = os.environ.get("LLM_MODEL", "")
        missing = [
            name
            for name, value in (("LLM_BASE_URL", base_url), ("LLM_MODEL", model))
            if not value
        ]
        if missing:
            raise LLMError(
                "Не заданы переменные окружения: "
                + ", ".join(missing)
                + ". Добавьте их в .env или экспортируйте в shell."
            )

        return cls(
            base_url=base_url,
            api_key=os.environ.get("LLM_API_KEY", ""),
            model=model,
            temperature=float(os.environ.get("LLM_TEMPERATURE", "0.3")),
            timeout=float(os.environ.get("LLM_TIMEOUT", "120")),
            max_retries=int(os.environ.get("LLM_MAX_RETRIES", "2")),
            max_tokens=int(os.environ.get("LLM_MAX_TOKENS", "3000")),
            user_agent=os.environ.get(
                "LLM_USER_AGENT", "pdf-question-generator/0.1"
            ),
        )


def parse_json_content(content: str) -> dict:
    """Разобрать JSON из ответа модели, срезав ```-обёртку и лишний текст."""
    text = content.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()

    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        text = text[start : end + 1]

    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        raise LLMError(
            f"Модель вернула не-JSON: {error}. Ответ: {content[:300]!r}"
        ) from error

    if not isinstance(data, dict):
        raise LLMError(f"Ожидался JSON-объект, получено: {type(data).__name__}")
    return data


class LLMClient:
    """HTTP-клиент OpenAI-совместимого ``/chat/completions``."""

    def __init__(self, config: LLMConfig):
        self.config = config
        self.usage: dict[str, float] = {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "cost": 0.0,
        }

    def _track_usage(self, usage: dict) -> None:
        """Накопить расход токенов и стоимость по ответу API."""
        if not isinstance(usage, dict):
            return
        for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
            value = usage.get(key)
            if isinstance(value, (int, float)):
                self.usage[key] += value
        opencode = usage.get("opencode")
        cost = None
        if isinstance(opencode, dict):
            cost = opencode.get("list_cost", opencode.get("cost"))
        if cost is None:
            cost = usage.get("cost")
        if isinstance(cost, (int, float)):
            self.usage["cost"] += float(cost)

    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "User-Agent": self.config.user_agent,
            "x-opencode-session": self.config.session_id,
        }
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        return headers

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        json_mode: bool = False,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str:
        """Отправить сообщения и вернуть текст ответа.

        Args:
            messages: Список сообщений в формате OpenAI.
            json_mode: Запросить JSON-объект через ``response_format``.
            temperature: Переопределить температуру.
            max_tokens: Переопределить лимит токенов.

        Returns:
            Текст ответа модели.

        Raises:
            LLMError: При сетевой ошибке, HTTP-ошибке или пустом ответе.
        """
        payload: dict[str, Any] = {
            "model": self.config.model,
            "messages": messages,
            "temperature": (
                self.config.temperature if temperature is None else temperature
            ),
            "max_tokens": (
                self.config.max_tokens if max_tokens is None else max_tokens
            ),
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        url = f"{self.config.base_url}/chat/completions"
        last_error: Exception | None = None

        for attempt in range(self.config.max_retries + 1):
            request = urllib.request.Request(
                url, data=data, headers=self._headers(), method="POST"
            )
            try:
                with urllib.request.urlopen(
                    request, timeout=self.config.timeout
                ) as response:
                    body = response.read().decode("utf-8")
                parsed = json.loads(body)
                self._track_usage(parsed.get("usage", {}))
                choice = parsed["choices"][0]
                content = choice.get("message", {}).get("content") or ""
                finish = choice.get("finish_reason")
                if finish == "length":
                    raise LLMError(
                        "Ответ модели обрезан (finish_reason='length'). "
                        "Увеличьте max_tokens."
                    )
                if not content.strip():
                    raise LLMError(
                        "Модель вернула пустой content "
                        f"(finish_reason={finish!r}). Увеличьте max_tokens."
                    )
                return content
            except urllib.error.HTTPError as error:
                body = error.read().decode("utf-8", "replace")
                last_error = LLMError(
                    f"HTTP {error.code}: {body[:500]}"
                )
                if error.code in (429, 500, 502, 503, 504) and attempt < self.config.max_retries:
                    time.sleep(2**attempt)
                    continue
                raise last_error from error
            except (urllib.error.URLError, TimeoutError, OSError) as error:
                last_error = LLMError(f"Сетевая ошибка: {error}")
                if attempt < self.config.max_retries:
                    time.sleep(2**attempt)
                    continue
                raise last_error from error

        raise last_error or LLMError("Не удалось получить ответ LLM.")

    def chat_json(
        self, messages: list[dict[str, str]], **kwargs: Any
    ) -> dict:
        """Запросить JSON-объект и вернуть его как словарь."""
        content = self.chat(messages, json_mode=True, **kwargs)
        return parse_json_content(content)


def make_client(config: LLMConfig | None = None) -> LLMClient:
    """Создать клиент из конфига или из окружения."""
    return LLMClient(config or LLMConfig.from_env())
