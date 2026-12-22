"""Pseudonymisation of the text of a suggestion before it leaves the database.

Known names (contacts, products, employees...) and personal identifiers (email,
IBAN, tax id, phone) become stable tokens such as ``[Contacto-1]``. The table
token -> original never leaves the customer's Odoo. Names nobody registered in
Odoo cannot be detected: the editable preview exists for them.
"""

import re

from ..models.xtd_ai_audit import _EMAIL_RE, _IBAN_RE, _NIF_RE, _PHONE_RE

MAX_WORDS = 8  # longest name looked up word by word
MIN_NAME = 4
_WORD_RE = re.compile(r"\S+")
_EDGES = "\"'«»“”()[]{}<>,;:!?¿¡*_`#|"
_IDENTIFIERS = (
    ("Correo", _EMAIL_RE),
    ("IBAN", _IBAN_RE),
    ("NIF", _NIF_RE),
    ("Teléfono", _PHONE_RE),
)


def candidate_names(text):
    """Lower-case word sequences of ``text`` that could be a registered name."""
    found = set()
    for line in text.splitlines():
        words = list(_WORD_RE.finditer(line))
        for i, first in enumerate(words):
            for last in words[i : i + MAX_WORDS]:
                raw = line[first.start() : last.end()].strip(_EDGES)
                for value in (raw, raw.rstrip(".")):
                    if len(value) >= MIN_NAME and not value.isdigit():
                        found.add(value.lower())
    return found


class Pseudonymizer:
    def __init__(self, names=()):
        """``names``: iterable of ``(kind, name)``."""
        self.mapping = {}  # token -> original
        self._tokens = {}  # lower-case original -> token
        self._counters = {}
        for kind, name in names:
            name = (name or "").strip()
            if len(name) >= MIN_NAME and not name.isdigit():
                self._token(kind, name)
        self._names_re = self._compile()

    @classmethod
    def resume(cls, mapping, extra=None):
        """Keep the tokens of ``mapping`` and add the names of ``extra``."""
        pseudo = cls()
        for source in (mapping or {}, extra or {}):
            for token, original in source.items():
                kind, _sep, number = token.strip("[]").rpartition("-")
                if source is mapping and number.isdigit():
                    pseudo._tokens[original.lower()] = token
                    pseudo.mapping[token] = original
                    pseudo._counters[kind] = max(
                        pseudo._counters.get(kind, 0), int(number)
                    )
                elif kind:
                    pseudo._token(kind, original)
        pseudo._names_re = pseudo._compile()
        return pseudo

    def _token(self, kind, original):
        key = original.lower()
        if key not in self._tokens:
            self._counters[kind] = self._counters.get(kind, 0) + 1
            token = f"[{kind}-{self._counters[kind]}]"
            self._tokens[key] = token
            self.mapping[token] = original
        return self._tokens[key]

    def _compile(self):
        if not self._tokens:
            return None
        # longest first: «Pepe García SL» before «Pepe García»
        names = sorted(self._tokens, key=len, reverse=True)
        return re.compile(
            r"(?<!\w)(?:" + "|".join(re.escape(n) for n in names) + r")(?!\w)",
            re.IGNORECASE,
        )

    def text(self, value):
        if not value:
            return value
        # identifiers first: an email may contain a registered name
        for kind, regex in _IDENTIFIERS:
            value = regex.sub(lambda m, k=kind: self._token(k, m.group(0)), value)
        if self._names_re:
            value = self._names_re.sub(
                lambda m: self._tokens.get(m.group(0).lower(), "[Nombre]"), value
            )
        return value

    def filename(self, value):
        """Like ``text`` for file names, where ``_`` and ``-`` separate words."""
        stem, dot, ext = (value or "").rpartition(".")
        if not dot:
            stem, ext = value or "", ""
        spaced = re.sub(r"[_\-]+", " ", stem)
        clean = self.text(spaced)
        return (stem if clean == spaced else clean) + dot + ext

    def data(self, value):
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, dict):
            return {k: self.data(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.data(v) for v in value]
        return value
