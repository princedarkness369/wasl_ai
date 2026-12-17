"""Privacy & zero-retention utilities: RAM audio zeroing + Jordanian/Arabic PII redactor."""

from __future__ import annotations

import ctypes
import gc
import re
from dataclasses import dataclass


_ARABIC_INDIC_MAP = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def normalize_digits(text: str) -> str:
    """Convert Arabic-Indic digits (٠-٩) to ASCII digits (0-9) for reliable PII matching."""
    return text.translate(_ARABIC_INDIC_MAP)


def zero_bytearray(buf: bytearray) -> None:
    """Overwrite a mutable bytearray in-place with zeros in RAM and force GC."""
    length = len(buf)
    if length > 0:
        try:
            raw_array = (ctypes.c_char * length).from_buffer(buf)
            ctypes.memset(raw_array, 0, length)
            del raw_array
        except (TypeError, BufferError, ValueError):
            buf[:] = b"\x00" * length
        buf.clear()
    gc.collect()


class SecureAudioBuffer:
    """Context manager that holds patient audio strictly in RAM and zeroes it on exit."""

    def __init__(self, initial_bytes: bytes | bytearray = b"") -> None:
        self._buffer = bytearray(initial_bytes)
        self._zeroed = False

    @property
    def size(self) -> int:
        return len(self._buffer)

    @property
    def is_zeroed(self) -> bool:
        return self._zeroed

    def as_bytes(self) -> bytes:
        if self._zeroed:
            raise RuntimeError("Audio buffer has already been purged from RAM.")
        return bytes(self._buffer)

    def zero(self) -> None:
        if not self._zeroed:
            zero_bytearray(self._buffer)
            self._zeroed = True

    def __enter__(self) -> "SecureAudioBuffer":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.zero()


@dataclass
class RedactionResult:
    redacted_text: str
    redaction_count: int
    redaction_types: list[str]


class JordanianPIIRedactor:
    """Regex + contextual PII redactor tailored for Jordanian clinic transcripts."""

    # Jordanian mobile numbers: 077/078/079 + 7 digits, or +9627... / 009627...
    _PHONE_RE = re.compile(
        r"(?<!\d)(?:(?:\+|00)962[\s\-]?7[789]|07[789])[\s\-]?\d{3}[\s\-]?\d{4}(?!\d)"
    )

    # Jordanian National ID: 10 digits typically starting with 1, 2, or 9
    _NATIONAL_ID_RE = re.compile(r"(?<!\d)[129]\d{9}(?!\d)")

    # Emails
    _EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")

    # Jordanian IBAN: JO + 2 check digits + 4 bank letters + 22 digits
    _IBAN_RE = re.compile(r"\bJO\d{2}[A-Z0-9]{4}\d{22}\b", re.IGNORECASE)

    # Explicit Arabic patient/person self-identification phrases (captures 1-3 name tokens)
    _AR_NAME_RE = re.compile(
        r"(?:اسمي|الاسم(?:\s+الكامل)?|أنا\s+المريض|المريض\s+اسمه|المريضة\s+اسمها)\s*[:：]?\s*"
        r"([\u0621-\u064A]{2,}(?:\s+[\u0621-\u064A]{2,}){0,2})"
    )

    # Explicit English name phrases
    _EN_NAME_RE = re.compile(
        r"\b(?:my name is|patient name is|name:\s*)\s*([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2})",
        re.IGNORECASE,
    )

    # Jordanian street/neighborhood addresses
    _AR_ADDRESS_RE = re.compile(
        r"(?:ساكن\s+(?:في|ب)|العنوان|منطقة|شارع|حي)\s+([\u0621-\u064A0-9\-]{2,}(?:\s+[\u0621-\u064A0-9\-]{2,}){0,2})"
    )

    # Clinical words that must never be mistaken for names if immediately following a trigger
    _CLINICAL_STOPWORDS = {
        "يعاني", "تشكو", "يشكو", "عمره", "عمرها", "رجل", "امراة", "امرأة",
        "ذكر", "أنثى", "مصاب", "مصابة", "حامل", "متزوج", "متزوجة",
    }

    @classmethod
    def redact(cls, text: str) -> RedactionResult:
        if not text:
            return RedactionResult(redacted_text="", redaction_count=0, redaction_types=[])

        working = normalize_digits(text)
        total_count = 0
        types_found: list[str] = []

        def _apply(pattern: re.Pattern[str], label: str, replacement: str) -> None:
            nonlocal working, total_count
            working, n = pattern.subn(replacement, working)
            if n > 0:
                total_count += n
                if label not in types_found:
                    types_found.append(label)

        _apply(cls._EMAIL_RE, "email", "[REDACTED_EMAIL]")
        _apply(cls._IBAN_RE, "iban", "[REDACTED_IBAN]")
        _apply(cls._PHONE_RE, "phone_jo", "[REDACTED_PHONE]")
        _apply(cls._NATIONAL_ID_RE, "national_id_jo", "[REDACTED_NATIONAL_ID]")

        # Contextual Arabic name redaction
        def _replace_ar_name(match: re.Match[str]) -> str:
            nonlocal total_count
            captured = match.group(1).strip()
            first_word = captured.split()[0]
            if first_word in cls._CLINICAL_STOPWORDS:
                return match.group(0)
            total_count += 1
            if "name_ar" not in types_found:
                types_found.append("name_ar")
            prefix = match.group(0)[: match.start(1) - match.start(0)]
            return f"{prefix}[REDACTED_NAME]"

        working = cls._AR_NAME_RE.sub(_replace_ar_name, working)

        def _replace_en_name(match: re.Match[str]) -> str:
            nonlocal total_count
            total_count += 1
            if "name_en" not in types_found:
                types_found.append("name_en")
            prefix = match.group(0)[: match.start(1) - match.start(0)]
            return f"{prefix}[REDACTED_NAME]"

        working = cls._EN_NAME_RE.sub(_replace_en_name, working)

        def _replace_address(match: re.Match[str]) -> str:
            nonlocal total_count
            total_count += 1
            if "address_jo" not in types_found:
                types_found.append("address_jo")
            prefix = match.group(0)[: match.start(1) - match.start(0)]
            return f"{prefix}[REDACTED_ADDRESS]"

        working = cls._AR_ADDRESS_RE.sub(_replace_address, working)

        return RedactionResult(
            redacted_text=working,
            redaction_count=total_count,
            redaction_types=types_found,
        )
