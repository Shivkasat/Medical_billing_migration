from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from .clock import Clock
from .config import Settings
from .keys import KeyRegistry


@dataclass
class Context:
    settings: Settings
    device_keys: KeyRegistry
    ops_keys: KeyRegistry | None
    clock: Clock
    engine: Engine
    sessionmaker: sessionmaker[Session]
    limiter: object | None = None
