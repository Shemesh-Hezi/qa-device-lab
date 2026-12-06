"""Pydantic request/response models (the API contract)."""
from datetime import datetime
from typing import Annotated

from pydantic import PlainSerializer

# Every datetime leaves the API as ISO-8601 UTC with a trailing Z, e.g. 2026-12-10T09:00:00Z
UtcDatetime = Annotated[
    datetime, PlainSerializer(lambda d: d.strftime("%Y-%m-%dT%H:%M:%SZ"), return_type=str)
]
