from dataclasses import dataclass, field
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
    inputs: dict[str, bytes] = field(default_factory=dict)
    outputs: list[tuple[str, bytes]] = field(default_factory=list)


class Runtime(Protocol):
    def execute(self, request: Request) -> AsyncIterator[tuple[str, str]]: ...
