import json
import os
import tempfile
from pathlib import Path

from pydantic import BaseModel, Field, TypeAdapter


class DeviceRecord(BaseModel):
    id: str = Field(min_length=1)
    token_hash: str = Field(pattern=r'^[0-9a-f]{64}$')
    name: str = Field(min_length=1, max_length=128)
    os: str = Field(max_length=32)
    arch: str = Field(max_length=32)


def read_devices(path: Path) -> list[DeviceRecord]:
    try:
        content = path.read_bytes()
    except FileNotFoundError:
        return []
    return TypeAdapter(list[DeviceRecord]).validate_json(content)


def write_devices(path: Path, records: list[DeviceRecord]):
    # Replace the entire registry atomically. Only device identities are stored.
    with tempfile.NamedTemporaryFile(
        mode='w', dir=path.parent, prefix='.devices-', delete=False
    ) as output:
        temporary = Path(output.name)
        try:
            json.dump([record.model_dump() for record in records], output)
            output.flush()
            os.fsync(output.fileno())
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
