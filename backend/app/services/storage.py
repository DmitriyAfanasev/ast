"""Document storage boundary; replace LocalDocumentStorage with an S3 adapter."""

from pathlib import Path
from typing import Protocol

from app.domain.errors import InvalidDocument


class DocumentStorage(Protocol):
    def save(self, key: str, content: bytes) -> str: ...
    def resolve(self, key: str) -> Path: ...


class LocalDocumentStorage:
    def __init__(self, root: str):
        self.root = Path(root).resolve()

    def resolve(self, key: str) -> Path:
        if Path(key).name != key or not key.endswith(".pdf"):
            raise InvalidDocument("Invalid document key")
        path = (self.root / key).resolve()
        if not path.is_relative_to(self.root):
            raise InvalidDocument("Document path escapes storage")
        return path

    def save(self, key: str, content: bytes) -> str:
        self.root.mkdir(parents=True, exist_ok=True)
        path = self.resolve(key)
        with path.open("xb") as stream:
            stream.write(content)
        return str(path)
