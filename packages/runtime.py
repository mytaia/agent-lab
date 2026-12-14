from dataclasses import dataclass
from typing import AsyncIterator, Callable, Protocol


@dataclass
class Request:
    agent: dict
    model: str
    skills: list
    history: list
    message: str
    sheet: dict | None = None
    summarize: Callable[[str, str], str] | None = None
    functions: tuple[Callable, ...] = ()


class Runtime(Protocol):
    def execute(self, request: Request) -> AsyncIterator[tuple[str, str]]: ...
