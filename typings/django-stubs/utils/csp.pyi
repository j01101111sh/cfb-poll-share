from enum import StrEnum
from typing import Any, override

from django.forms.widgets import Media
from django.template.context import Context
from django.utils.functional import SimpleLazyObject
from django.utils.safestring import SafeString

CONTEXT_KEY: str

class CSP(StrEnum):
    HEADER_ENFORCE = "Content-Security-Policy"
    HEADER_REPORT_ONLY = "Content-Security-Policy-Report-Only"
    NONE = "'none'"
    REPORT_SAMPLE = "'report-sample'"
    SELF = "'self'"
    STRICT_DYNAMIC = "'strict-dynamic'"
    UNSAFE_EVAL = "'unsafe-eval'"
    UNSAFE_HASHES = "'unsafe-hashes'"
    UNSAFE_INLINE = "'unsafe-inline'"
    WASM_UNSAFE_EVAL = "'wasm-unsafe-eval'"
    NONCE = "<CSP_NONCE_SENTINEL>"

class LazyNonce(SimpleLazyObject):
    def __init__(self) -> None: ...
    @override
    def __bool__(self) -> bool: ...

def nonce_attr(context: Context, media: Media | None = None) -> SafeString | str: ...
def generate_nonce() -> str: ...
def build_policy(
    config: dict[str, Any], nonce: str | LazyNonce | None = None
) -> str: ...
