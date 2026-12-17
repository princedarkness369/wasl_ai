"""JFDA / WHO EML formulary validator, DDI/allergy checker, and Jordanian dialect mapper."""

from __future__ import annotations

import difflib
import json
import re
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.config import settings
from app.database import JfdaMedicationModel
from app.schemas import (
    FormularyValidateResponse,
    PrescriptionItemInput,
    PrescriptionItemValidated,
    SafetyWarning,
)

try:
    from rapidfuzz import fuzz, process as rf_process  # type: ignore

    _HAS_RAPIDFUZZ = True
except ImportError:  # pragma: no cover
    _HAS_RAPIDFUZZ = False


def _load_json(path: Path) -> dict[str, Any]:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


class JordanianDialectMapper:
    """Maps Jordanian/Levantine Arabic colloquial symptom expressions to clinical terms."""

    def __init__(self, artifacts_dir: Path | None = None) -> None:
        base = artifacts_dir or settings.artifacts_dir
        data = _load_json(base / "jordanian_dialect_map.json")
        self.mappings: list[dict[str, str]] = data.get("mappings", [])

    def normalize(self, text: str) -> tuple[str, dict[str, str]]:
        normalized_terms: dict[str, str] = {}
        annotated = text
        for entry in self.mappings:
            dialect = entry["dialect"]
            std_ar = entry["standard_ar"]
            std_en = entry["standard_en"]
            if dialect in annotated:
                normalized_terms[dialect] = f"{std_ar} ({std_en})"
                annotated = annotated.replace(dialect, f"{dialect} [{std_ar}]")
        return annotated, normalized_terms


class FormularyValidator:
    """Validates prescriptions against JFDA/WHO EML (JSON + PostgreSQL jfda_medications), checks allergies/DDIs."""

    def __init__(self, artifacts_dir: Path | None = None) -> None:
        base = artifacts_dir or settings.artifacts_dir
        data = _load_json(base / "jfda_who_formulary.json")
        self.medications: list[dict[str, Any]] = data.get("medications", [])
        self.interactions: list[dict[str, Any]] = data.get("interactions", [])
        self.allergy_classes: dict[str, list[str]] = data.get("allergy_classes", {})

        self._lookup: dict[str, dict[str, Any]] = {}
        for med in self.medications:
            candidates = [med["generic"], med["arabic"]] + med.get("brands_jo", []) + med.get("aliases", [])
            for term in candidates:
                self._lookup[self._clean_drug_token(term)] = med

    @staticmethod
    def _clean_drug_token(raw: str) -> str:
        s = raw.strip().lower()
        s = re.sub(r"\b\d+(?:\.\d+)?\s*(?:mg|g|mcg|ml|%|ملغ|مجم|غ|غرام|غم)\b", "", s)
        s = re.sub(r"\s+", " ", s).strip()
        return s

    def match_medication(self, raw_name: str) -> tuple[dict[str, Any] | None, float]:
        cleaned = self._clean_drug_token(raw_name)
        if not cleaned or not self._lookup:
            return None, 0.0

        for key, med in self._lookup.items():
            if key == cleaned or (len(key) >= 4 and key in cleaned):
                return med, 100.0

        keys = list(self._lookup.keys())
        if _HAS_RAPIDFUZZ:
            hit = rf_process.extractOne(cleaned, keys, scorer=fuzz.WRatio)
            if hit and hit[1] >= 72:
                return self._lookup[hit[0]], float(hit[1])
        else:
            best_key = None
            best_score = 0.0
            for key in keys:
                ratio = difflib.SequenceMatcher(None, cleaned, key).ratio() * 100.0
                if ratio > best_score:
                    best_score = ratio
                    best_key = key
            if best_key and best_score >= 70.0:
                return self._lookup[best_key], round(best_score, 1)

        return None, 0.0

    @staticmethod
    def _resolve_db_med_id(db: Session | None, generic_name: str) -> int | None:
        if db is None:
            return None
        row = (
            db.query(JfdaMedicationModel.med_id)
            .filter(JfdaMedicationModel.normalized_key == generic_name.strip().lower())
            .first()
        )
        return int(row[0]) if row else None

    def _extract_current_meds_from_chronic(self, chronic_conditions: list[str]) -> list[tuple[str, str]]:
        """Detect active medications mentioned inside patient chronic_conditions strings."""
        detected: list[tuple[str, str]] = []
        for entry in chronic_conditions:
            for key, med in self._lookup.items():
                if len(key) >= 4 and key in entry.lower():
                    pair = (med["generic"], med["arabic"])
                    if pair not in detected:
                        detected.append(pair)
        return detected

    def validate(
        self,
        medications: list[PrescriptionItemInput],
        confirmed_allergies: list[str] | None = None,
        chronic_conditions: list[str] | None = None,
        negated_findings: list[str] | None = None,
        db: Session | None = None,
    ) -> FormularyValidateResponse:
        allergies_norm = [a.strip().lower() for a in (confirmed_allergies or []) if a.strip()]
        current_meds = self._extract_current_meds_from_chronic(chronic_conditions or [])

        validated: list[PrescriptionItemValidated] = []
        alerts: list[SafetyWarning] = []
        prescribed_generics: list[tuple[str, str]] = []

        for item in medications:
            med_rec, score = self.match_medication(item.name)
            if med_rec:
                generic = med_rec["generic"]
                arabic = med_rec["arabic"]
                drug_class = med_rec.get("drug_class", "other")
                who_ok = bool(med_rec.get("who_eml", False))
                jfda_status = "VERIFIED" if score >= 85.0 else "REVIEW_REQUIRED"
                db_med_id = self._resolve_db_med_id(db, generic)
            else:
                generic = item.name
                arabic = item.name
                drug_class = "unlisted"
                who_ok = False
                jfda_status = "UNVERIFIED"
                db_med_id = None
                alerts.append(
                    SafetyWarning(
                        severity="MODERATE",
                        alert_type="UNVERIFIED_DRUG",
                        message=f"دواء غير مطابق لقائمة JFDA/WHO الأساسية: {item.name}. يرجى التحقق قبل الاعتماد.",
                        drugs_involved=[item.name],
                    )
                )

            validated.append(
                PrescriptionItemValidated(
                    jfda_med_id=db_med_id,
                    spoken_name=item.name,
                    generic_name=generic,
                    arabic_name=arabic,
                    dosage=item.dosage,
                    frequency=item.frequency,
                    duration=item.duration,
                    arabic_instructions=item.arabic_instructions or "اتبع إرشادات الطبيب بدقة.",
                    jfda_status=jfda_status,  # type: ignore[arg-type]
                    jfda_match_score=round(score, 2),
                    who_eml_listed=who_ok,
                    drug_class=drug_class,
                )
            )
            prescribed_generics.append((generic, arabic))
            self._check_allergy(generic, arabic, drug_class, allergies_norm, alerts)

        all_active = prescribed_generics + current_meds
        seen_pairs: set[tuple[str, str]] = set()
        for i, (g1, ar1) in enumerate(prescribed_generics):
            for g2, ar2 in all_active[i + 1 :]:
                if g1 == g2:
                    continue
                pair_key = tuple(sorted((g1, g2)))
                if pair_key in seen_pairs:
                    continue
                seen_pairs.add(pair_key)
                self._check_ddi(g1, ar1, g2, ar2, alerts)

        for neg in negated_findings or []:
            if any(tok in neg for tok in ["حساسية", "تحسس", "allergy"]):
                alerts.append(
                    SafetyWarning(
                        severity="INFO",
                        alert_type="NEGATION_CHECK",
                        message=f"تأكيد نفي سريري مسجّل في النص: {neg}",
                        drugs_involved=[],
                    )
                )

        has_critical = any(a.severity == "HIGH" for a in alerts)
        return FormularyValidateResponse(
            validated_medications=validated,
            safety_alerts=alerts,
            has_critical_alert=has_critical,
        )

    def _check_allergy(
        self,
        generic: str,
        arabic: str,
        drug_class: str,
        allergies_norm: list[str],
        alerts: list[SafetyWarning],
    ) -> None:
        if not allergies_norm:
            return

        class_triggers = [t.lower() for t in self.allergy_classes.get(drug_class, [])]
        for allergy in allergies_norm:
            direct_hit = allergy in generic.lower() or allergy in arabic.lower()
            class_hit = any(t in allergy or allergy in t for t in class_triggers)
            if direct_hit or class_hit:
                alerts.append(
                    SafetyWarning(
                        severity="HIGH",
                        alert_type="ALLERGY_CONFLICT",
                        message=(
                            f"تعارض حساسية خطير: الدواء {arabic} ({generic}) ينتمي لفئة {drug_class} "
                            f"ويتعارض مع حساسية المريض المسجلة ({allergy})."
                        ),
                        drugs_involved=[arabic, allergy],
                    )
                )
                return

            if drug_class == "cephalosporin" and any(
                p in allergy for p in self.allergy_classes.get("penicillin", [])
            ):
                alerts.append(
                    SafetyWarning(
                        severity="MODERATE",
                        alert_type="ALLERGY_CONFLICT",
                        message=f"حذر تصالب حساسية: {arabic} مع حساسية البنسلين المسجلة ({allergy}).",
                        drugs_involved=[arabic, allergy],
                    )
                )

    def _check_ddi(
        self,
        g1: str,
        ar1: str,
        g2: str,
        ar2: str,
        alerts: list[SafetyWarning],
    ) -> None:
        target = {g1.lower(), g2.lower()}
        for rule in self.interactions:
            rule_set = {d.lower() for d in rule.get("drugs", [])}
            if target == rule_set:
                sev = rule["severity"].upper()
                if sev not in {"HIGH", "MODERATE", "INFO"}:
                    sev = "MODERATE"
                alerts.append(
                    SafetyWarning(
                        severity=sev,  # type: ignore[arg-type]
                        alert_type="DRUG_INTERACTION",
                        message=f"{rule['title_ar']}: {rule['description_ar']} ({rule['recommendation_ar']})",
                        drugs_involved=[ar1, ar2],
                    )
                )
