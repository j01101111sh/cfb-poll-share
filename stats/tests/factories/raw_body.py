"""Factory for archived response bodies."""

import gzip
import hashlib
import json

import factory
from factory.django import DjangoModelFactory

from stats.models import RawBody


def _payload(n: int) -> bytes:
    """Return distinct JSON bytes for sequence number ``n``."""
    return json.dumps([{"id": n}]).encode()


class RawBodyFactory(DjangoModelFactory[RawBody]):
    """Build a distinct gzip-compressed JSON body each time."""

    class Meta:
        """Factory options."""

        model = RawBody
        exclude = ("payload",)

    payload = factory.Sequence(_payload)
    sha256 = factory.LazyAttribute(lambda o: hashlib.sha256(o.payload).hexdigest())
    body_gz = factory.LazyAttribute(lambda o: gzip.compress(o.payload, mtime=0))
    raw_bytes = factory.LazyAttribute(lambda o: len(o.payload))
