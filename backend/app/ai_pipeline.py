"""Async Phase 2 AI pipeline: Whisper STT -> RAM Purge -> PII Redaction -> Gemini 2.5 Flash."""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.config import settings
from app.formulary import FormularyValidator, JordanianDialectMapper
from app.privacy import JordanianPIIRedactor, SecureAudioBuffer
from app.schemas import (
    ClinicalExtractionOutput,
    ICD11Code,
    PrescriptionItemInput,
    PrescriptionItemValidated,
    SafetyWarning,
    SoapNoteSchema,
    TranscriptSegment,
)

logger = logging.getLogger("wasl.ai_pipeline")


class STTConfigurationError(RuntimeError):
    """Raised when live speech-to-text is requested without Groq Whisper configured."""


class NoSpeechDetectedError(ValueError):
    """Raised when STT completes but detects no intelligible speech."""


class LLMConfigurationError(RuntimeError):
    """Raised when live SOAP extraction is requested without Gemini configured or fails."""

try:
    from groq import AsyncGroq  # type: ignore

    _HAS_GROQ = True
except ImportError:  # pragma: no cover
    _HAS_GROQ = False

try:
    from google import genai  # type: ignore
    from google.genai import types as genai_types  # type: ignore

    _HAS_GENAI = True
except ImportError:  # pragma: no cover
    _HAS_GENAI = False


_SYSTEM_PROMPT = """You are a senior clinical AI co-pilot for Wasl AI (primary care clinics in Jordan).
Your task: convert the de-identified clinical consultation transcript (Arabic, English, or Arabic-English code-switched) into strict structured JSON.
Mandatory clinical rules:
1. Extract chief_complaint_en (concise medical English) and chief_complaint_ar (concise Arabic).
2. Write all four SOAP sections (subjective, objective, assessment, plan) in clear, professional medical English.
3. Extract accurate WHO ICD-11 codes (e.g., BA00 Essential hypertension, 5A11 Type 2 diabetes, 8A80.0 Tension-type headache, CA02 Acute pharyngitis).
4. Extract prescribed or recommended medications with dosage, frequency, duration, and patient-friendly arabic_instructions.
5. Extract explicitly negated clinical findings in negated_findings (e.g., "No focal neurological deficits", "No penicillin allergy").
6. Flag any unclear or ambiguous statements in low_confidence_flags and choose predicted_soap_bucket from: SUBJECTIVE, OBJECTIVE, ASSESSMENT_AND_PLAN, ALLERGY.
7. Never invent vital signs or exam findings not stated in the transcript; if vitals were not recorded, explicitly state that in objective.
8. Write a concise, patient-friendly arabic_patient_summary.
"""


@dataclass
class PipelineResult:
    stt_provider: str
    llm_provider: str
    audio_purged_ram: bool
    pii_redaction_count: int
    pii_redaction_types: list[str]
    deidentified_transcript: str
    normalized_dialect_terms: dict[str, str]
    chief_complaint_en: str
    chief_complaint_ar: str
    soap: SoapNoteSchema
    icd11_codes: list[ICD11Code]
    negated_findings: list[str]
    low_confidence_flags: list[str]
    predicted_soap_bucket: str
    ai_latency_ms: int
    validated_medications: list[PrescriptionItemValidated]
    safety_alerts: list[SafetyWarning]
    arabic_patient_summary: str


class WaslAIPipeline:
    """Orchestrates zero-retention STT, PII redaction, dialect normalization, LLM SOAP, and JFDA checks."""

    def __init__(self) -> None:
        self.dialect_mapper = JordanianDialectMapper()
        self.formulary = FormularyValidator()
        self.ensemble_config = self._load_ensemble_config()

    @staticmethod
    def _load_ensemble_config() -> dict[str, Any]:
        for candidate in (
            settings.artifacts_dir / "ensemble_config.json",
            settings.model_dir / "ensemble_config.json",
        ):
            if candidate.exists():
                return json.loads(candidate.read_text(encoding="utf-8"))
        return {}

    async def transcribe_audio_bytes(
        self,
        audio_buffer: SecureAudioBuffer,
        filename: str = "consultation.webm",
        language: str | None = None,
    ) -> tuple[str, list[TranscriptSegment], str, bool]:
        """Transcribe RAM audio via Groq Whisper, then immediately zero RAM buffer. Never returns fake text."""
        stt_provider = f"groq/{settings.whisper_model}"
        transcript = ""
        segments: list[TranscriptSegment] = []

        try:
            raw_bytes = audio_buffer.as_bytes()
            if not raw_bytes:
                raise NoSpeechDetectedError("Uploaded audio file is empty.")

            if not _HAS_GROQ or not settings.groq_api_key:
                raise STTConfigurationError(
                    "Speech-to-text service is not configured (missing GROQ_API_KEY or groq SDK)."
                )

            client = AsyncGroq(api_key=settings.groq_api_key)
            kwargs: dict[str, Any] = {
                "file": (filename, raw_bytes),
                "model": settings.whisper_model,
                "prompt": (
                    "Medical clinical consultation in English and Jordanian Arabic. "
                    "Clinical terms: hypertension, diabetes, metformin, warfarin, paracetamol, "
                    "amoxicillin, SOAP, ضغط الدم, السكري, صداع, التهاب حلق."
                ),
                "response_format": "verbose_json",
                "temperature": 0.0,
            }
            if language and language != "auto":
                kwargs["language"] = language

            response = await client.audio.transcriptions.create(**kwargs)
            transcript = (getattr(response, "text", None) or "").strip()
            raw_segments = getattr(response, "segments", None) or []
            for seg in raw_segments:
                seg_text = (seg.get("text") if isinstance(seg, dict) else getattr(seg, "text", "")) or ""
                seg_text = seg_text.strip()
                if seg_text:
                    start_s = float(seg.get("start", 0.0) if isinstance(seg, dict) else getattr(seg, "start", 0.0))
                    end_s = float(seg.get("end", 0.0) if isinstance(seg, dict) else getattr(seg, "end", 0.0))
                    segments.append(TranscriptSegment(start_sec=start_s, end_sec=end_s, text=seg_text))

            if not transcript:
                raise NoSpeechDetectedError("No speech detected — please try recording again.")

            if not segments:
                segments = [TranscriptSegment(start_sec=0.0, end_sec=0.0, text=transcript)]
        finally:
            audio_buffer.zero()

        return transcript, segments, stt_provider, audio_buffer.is_zeroed

    async def structure_clinical_note(
        self,
        raw_transcript: str,
        patient_context: dict[str, Any] | None = None,
        allow_fallback: bool = False,
    ) -> tuple[ClinicalExtractionOutput, str, dict[str, Any]]:
        ctx = patient_context or {}

        redaction = JordanianPIIRedactor.redact(raw_transcript)
        normalized_text, dialect_terms = self.dialect_mapper.normalize(redaction.redacted_text)

        extraction: ClinicalExtractionOutput | None = None
        llm_provider = f"google/{settings.gemini_model}"

        if _HAS_GENAI and settings.gemini_api_key:
            try:
                extraction = await self._call_gemini_structured(normalized_text, ctx)
            except Exception as exc:
                if not allow_fallback:
                    raise LLMConfigurationError(f"Clinical SOAP generation failed: {exc}") from exc
                logger.warning("Gemini extraction failed in benchmark mode, using local extractor: %s", exc)
        elif not allow_fallback:
            raise LLMConfigurationError(
                "Clinical SOAP generator is not configured (missing GEMINI_API_KEY)."
            )

        if extraction is None:
            extraction = self._rule_based_extract(normalized_text, ctx)
            llm_provider = "rule_fallback"

        meta = {
            "redaction_count": redaction.redaction_count,
            "redaction_types": redaction.redaction_types,
            "deidentified_transcript": redaction.redacted_text,
            "dialect_terms": dialect_terms,
        }
        return extraction, llm_provider, meta

    async def run_full_pipeline(
        self,
        *,
        transcript_text: str | None = None,
        audio_bytes: bytearray | None = None,
        filename: str = "consultation.webm",
        language: str | None = None,
        patient_context: dict[str, Any] | None = None,
        db: Session | None = None,
        allow_fallback: bool = False,
    ) -> PipelineResult:
        t0 = time.perf_counter()
        ctx = patient_context or {}
        ram_purged = True
        stt_provider = "text_input"

        if audio_bytes is not None:
            with SecureAudioBuffer(audio_bytes) as buf:
                raw_transcript, _, stt_provider, ram_purged = await self.transcribe_audio_bytes(
                    buf, filename=filename, language=language
                )
        elif transcript_text:
            raw_transcript = transcript_text
        else:
            raise ValueError("Either audio_bytes or transcript_text must be provided.")

        extraction, llm_provider, meta = await self.structure_clinical_note(
            raw_transcript, ctx, allow_fallback=allow_fallback
        )

        validation = self.formulary.validate(
            medications=extraction.medications,
            confirmed_allergies=ctx.get("confirmed_allergies", []),
            chronic_conditions=ctx.get("chronic_conditions", []),
            negated_findings=extraction.negated_findings,
            db=db,
        )
        latency_ms = max(1, int((time.perf_counter() - t0) * 1000))

        return PipelineResult(
            stt_provider=stt_provider,
            llm_provider=llm_provider,
            audio_purged_ram=ram_purged,
            pii_redaction_count=meta["redaction_count"],
            pii_redaction_types=meta["redaction_types"],
            deidentified_transcript=meta["deidentified_transcript"],
            normalized_dialect_terms=meta["dialect_terms"],
            chief_complaint_en=extraction.chief_complaint_en,
            chief_complaint_ar=extraction.chief_complaint_ar,
            soap=extraction.soap,
            icd11_codes=extraction.icd11_codes,
            negated_findings=extraction.negated_findings,
            low_confidence_flags=extraction.low_confidence_flags,
            predicted_soap_bucket=extraction.predicted_soap_bucket,
            ai_latency_ms=latency_ms,
            validated_medications=validation.validated_medications,
            safety_alerts=validation.safety_alerts,
            arabic_patient_summary=extraction.arabic_patient_summary,
        )

    @staticmethod
    def _strip_json_fences(raw_text: str | None) -> str:
        text = (raw_text or "").strip()
        if text.startswith("```"):
            text = re.sub(r"^```(?:json)?\s*\r?\n?", "", text, flags=re.IGNORECASE)
            text = re.sub(r"\r?\n?```\s*$", "", text)
        return text.strip()

    async def _call_gemini_structured(
        self, normalized_text: str, patient_ctx: dict[str, Any]
    ) -> ClinicalExtractionOutput:
        client = genai.Client(api_key=settings.gemini_api_key)
        schema_json = json.dumps(ClinicalExtractionOutput.model_json_schema(), ensure_ascii=False, indent=2)
        system_instruction = (
            f"{_SYSTEM_PROMPT}\n"
            f"JSON Schema:\n{schema_json}\n\n"
            "Return ONLY a valid JSON object matching this exact schema with no markdown code fences and no extra text."
        )
        prompt = (
            f"سياق المريض (مجهول الهوية):\n"
            f"- الحساسيات المؤكدة: {', '.join(patient_ctx.get('confirmed_allergies', [])) or 'لا يوجد'}\n"
            f"- الأمراض المزمنة والأدوية الحالية: {', '.join(patient_ctx.get('chronic_conditions', [])) or 'لا يوجد'}\n\n"
            f"نص الاستشارة المنقّح:\n{normalized_text}"
        )

        response = await client.aio.models.generate_content(
            model=settings.gemini_model,
            contents=prompt,
            config=genai_types.GenerateContentConfig(
                system_instruction=system_instruction,
                temperature=0.1,
                response_mime_type="application/json",
            ),
        )
        cleaned_json = self._strip_json_fences(response.text)
        return ClinicalExtractionOutput.model_validate_json(cleaned_json)

    def _rule_based_extract(
        self, normalized_text: str, patient_ctx: dict[str, Any]
    ) -> ClinicalExtractionOutput:
        lower = normalized_text.lower()
        allergies = patient_ctx.get("confirmed_allergies", [])
        chronic = patient_ctx.get("chronic_conditions", [])

        bp_match = re.search(r"(\d{2,3}\s*/\s*\d{2,3})", normalized_text)
        temp_match = re.search(r"(?:حرارة|temperature|temp)\s*[:：]?\s*(\d{2}(?:\.\d)?)", normalized_text, re.I)
        pulse_match = re.search(r"(?:نبض|pulse)\s*[:：]?\s*(\d{2,3})", normalized_text, re.I)

        vitals_parts = []
        if bp_match:
            vitals_parts.append(f"ضغط الدم: {bp_match.group(1).replace(' ', '')} ملم زئبق")
        if pulse_match:
            vitals_parts.append(f"النبض: {pulse_match.group(1)}/دقيقة")
        if temp_match:
            vitals_parts.append(f"الحرارة: {temp_match.group(1)}°م")
        objective_str = (
            "؛ ".join(vitals_parts) + ". المريض واعٍ ومتعاون، لا علامات خطورة حادة ظاهرة."
            if vitals_parts
            else "لم تُسجّل علامات حيوية رقمية في النص؛ يُوصى بقياس الضغط والحرارة والنبض سريرياً."
        )

        negated: list[str] = []
        for pat in [r"(لا\s+يوجد\s+[^\.,،\n]+)", r"(لا\s+توجد\s+[^\.,،\n]+)", r"(بدون\s+[^\.,،\n]+)"]:
            for m in re.findall(pat, normalized_text):
                negated.append(m.strip())

        icd11: list[ICD11Code] = []
        meds: list[PrescriptionItemInput] = []
        assessment_parts: list[str] = []
        plan_steps: list[str] = []
        cc_en_parts: list[str] = []
        cc_ar_parts: list[str] = []

        if any(k in lower for k in ["صداع", "راسي", "رأس"]):
            cc_en_parts.append("Headache")
            cc_ar_parts.append("صداع")
            icd11.append(ICD11Code(code="8A80.0", title_en="Tension-type headache", title_ar="صداع توتري", confidence=0.88))
            assessment_parts.append("صداع حاد/توتري")
            meds.append(
                PrescriptionItemInput(
                    name="Paracetamol",
                    dosage="1000 mg",
                    frequency="عند اللزوم حتى 3 مرات يومياً",
                    duration="5 أيام",
                    arabic_instructions="لا تتجاوز الجرعة الموصى بها يومياً؛ يؤخذ بعد الطعام عند الحاجة.",
                )
            )

        if any(k in lower for k in ["ضغط", "150/95", "160/", "145/"]):
            cc_en_parts.append("Elevated blood pressure")
            cc_ar_parts.append("ارتفاع ضغط الدم")
            icd11.append(ICD11Code(code="BA00", title_en="Essential hypertension", title_ar="ارتفاع ضغط الدم الأساسي", confidence=0.91))
            assessment_parts.append("احتمال ارتفاع ضغط دم غير منضبط")
            meds.append(
                PrescriptionItemInput(
                    name="Amlodipine",
                    dosage="5 mg",
                    frequency="مرة واحدة صباحاً",
                    duration="30 يوماً",
                    arabic_instructions="يؤخذ يومياً في نفس الموعد مع قياس الضغط بانتظام.",
                )
            )
            plan_steps.append("مراقبة ضغط الدم يومياً لمدة أسبوع مع تقليل الملح.")

        if any(k in lower for k in ["حلق", "زور", "لوز", "بلعوم", "سخونة", "حمى"]):
            cc_en_parts.append("Sore throat / fever")
            cc_ar_parts.append("التهاب حلق وحمى")
            icd11.append(ICD11Code(code="CA02", title_en="Acute pharyngitis", title_ar="التهاب البلعوم الحاد", confidence=0.89))
            assessment_parts.append("التهاب حاد في الحلق/البلعوم")
            has_pcn_allergy = any("بنسلين" in a or "penicillin" in a.lower() for a in allergies)
            if "أموكسيسيلين" in lower or "amoxicillin" in lower or "أوغمنتين" in lower or "augmentin" in lower:
                meds.append(
                    PrescriptionItemInput(
                        name="Amoxicillin",
                        dosage="500 mg",
                        frequency="ثلاث مرات يومياً",
                        duration="7 أيام",
                        arabic_instructions="يؤخذ بعد الطعام لإتمام الكورس العلاجي.",
                    )
                )
            elif has_pcn_allergy:
                meds.append(
                    PrescriptionItemInput(
                        name="Azithromycin",
                        dosage="500 mg",
                        frequency="مرة واحدة يومياً",
                        duration="3 أيام",
                        arabic_instructions="بديل آمن لحساسية البنسلين؛ يؤخذ قبل أو بعد الطعام بساعتين.",
                    )
                )
            else:
                meds.append(
                    PrescriptionItemInput(
                        name="Amoxicillin-Clavulanate",
                        dosage="1000 mg",
                        frequency="مرتين يومياً",
                        duration="7 أيام",
                        arabic_instructions="يؤخذ في بداية الوجبة لتقليل اضطراب المعدة.",
                    )
                )

        if any(k in lower for k in ["سكري", "عطاش", "تعدد البيلات", "السكر"]):
            cc_en_parts.append("Hyperglycemia follow-up")
            cc_ar_parts.append("متابعة سكر الدم")
            icd11.append(ICD11Code(code="5A11", title_en="Type 2 diabetes mellitus", title_ar="السكري من النوع الثاني", confidence=0.92))
            assessment_parts.append("متابعة ضبط سكر الدم (السكري النوع الثاني)")
            meds.append(
                PrescriptionItemInput(
                    name="Metformin",
                    dosage="850 mg",
                    frequency="مرتين يومياً مع الوجبات",
                    duration="60 يوماً",
                    arabic_instructions="يؤخذ مع الطعام لتقليل اضطراب المعدة مع طلب فحص HbA1c.",
                )
            )
            plan_steps.append("طلب فحص السكر التراكمي HbA1c ووظائف الكلية.")

        if any(k in lower for k in ["ضيق", "تنفس", "كتم", "أزيز", "صفير", "ربو"]):
            cc_en_parts.append("Dyspnea / wheezing")
            cc_ar_parts.append("ضيق تنفس وأزيز صدري")
            icd11.append(ICD11Code(code="CA23", title_en="Asthma / Bronchospasm", title_ar="تشنج قصبي / ربو", confidence=0.87))
            assessment_parts.append("ضيق تنفس مع اشتباه تشنج قصبي")
            meds.append(
                PrescriptionItemInput(
                    name="Salbutamol",
                    dosage="100 mcg/puff",
                    frequency="بختان عند اللزوم",
                    duration="30 يوماً",
                    arabic_instructions="يرجّ البخاخ جيداً قبل الاستنشاق ويستخدم عند ضيق التنفس.",
                )
            )

        if any(k in lower for k in ["مغص", "حرقة", "معدة", "ارتجاع", "غثيان"]):
            cc_en_parts.append("Epigastric discomfort / GERD")
            cc_ar_parts.append("أعراض هضمية وارتجاع")
            icd11.append(ICD11Code(code="DA22", title_en="Gastro-oesophageal reflux disease", title_ar="ارتجاع معدي مريئي", confidence=0.85))
            assessment_parts.append("أعراض هضمية / ارتجاع معدي")
            meds.append(
                PrescriptionItemInput(
                    name="Omeprazole",
                    dosage="20 mg",
                    frequency="مرة واحدة قبل الإفطار بنصف ساعة",
                    duration="14 يوماً",
                    arabic_instructions="يؤخذ قبل وجبة الإفطار بنصف ساعة مع تجنب الأطعمة الدسمة ليلاً.",
                )
            )

        if any(k in lower for k in ["ظهر", "مفصل", "مفاصل", "ألم أسفل الظهر"]):
            cc_en_parts.append("Low back pain")
            cc_ar_parts.append("ألم أسفل الظهر")
            icd11.append(ICD11Code(code="ME84.2", title_en="Low back pain", title_ar="ألم أسفل الظهر", confidence=0.86))
            assessment_parts.append("ألم عضلي هيكلي / أسفل الظهر")
            meds.append(
                PrescriptionItemInput(
                    name="Diclofenac",
                    dosage="1% gel",
                    frequency="3 مرات يومياً موضعياً",
                    duration="10 أيام",
                    arabic_instructions="يدهن موضعياً بلطف على المنطقة المصابة دون جروح مفتوحة.",
                )
            )

        if not icd11:
            icd11.append(ICD11Code(code="MG26", title_en="General clinical encounter", title_ar="تقييم سريري عام", confidence=0.75))
            assessment_parts.append("تقييم سريري أولي بانتظار استكمال الفحوصات")

        if not plan_steps:
            plan_steps.append("الالتزام بالعلاج الموصوف ومراجعة العيادة خلال أسبوع.")
        plan_steps.append("مراجعة الطوارئ فوراً عند ظهور أعراض إنذار.")

        subjective = (
            f"شكوى المريض الموثّقة: {normalized_text[:350]}. "
            f"الأمراض المزمنة والأدوية الحالية: {', '.join(chronic) or 'غير مذكورة'}. "
            f"الحساسيات المؤكدة: {', '.join(allergies) or 'لا توجد حساسية مسجلة'}."
        )
        low_conf = [] if vitals_parts else ["العلامات الحيوية غير مذكورة رقمياً في التسجيل"]

        return ClinicalExtractionOutput(
            chief_complaint_en=" / ".join(cc_en_parts) or "General primary care consultation",
            chief_complaint_ar=" / ".join(cc_ar_parts) or "استشارة طبية عامة",
            soap=SoapNoteSchema(
                subjective=subjective,
                objective=objective_str,
                assessment="؛ ".join(assessment_parts) + ".",
                plan="\n".join(f"{idx + 1}. {step}" for idx, step in enumerate(plan_steps)),
            ),
            icd11_codes=icd11,
            medications=meds,
            negated_findings=negated,
            low_confidence_flags=low_conf,
            predicted_soap_bucket="ASSESSMENT_AND_PLAN",
            arabic_patient_summary=(
                "يرجى الالتزام بالجرعات المحددة في وصفتك الرقمية وعدم مشاركة الدواء، "
                "ومراجعة الطبيب عند استمرار الأعراض أو ظهور أي تحسس."
            ),
        )
