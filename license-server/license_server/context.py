from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from .clock import Clock
from .config import Settings
from .keys import KeyRegistry, Signer


@dataclass
class Context:
    settings: Settings
    signer: Signer
    registry: KeyRegistry
    clock: Clock
    engine: Engine
    sessionmaker: "sessionmaker[Session]"
