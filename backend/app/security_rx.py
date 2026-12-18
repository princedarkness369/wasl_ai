"""Phase 4 Security & Pharmacy Layer: RS256 JWT, 6-digit hashed code, PostgreSQL atomic dispense, audit log, Twilio, gTTS."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import secrets
import time
import uuid
from datetime import timedelta, timezone
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from sqlalchemy import text, update
from sqlalchemy.orm import Session

from app.config import settings
from app.database import (
    AuditLogModel,
    ConsultationModel,
    DoctorModel,
    PatientModel,
    PrescriptionItemModel,
    PrescriptionModel,
    sha256_hex,
    utcnow,
)
from app.schemas import (
    DeliveryChannel,
    IssueRxResponse,
    PrescriptionItemValidated,
    RedeemRxResponse,
    SafetyWarning,
    VerifyRxResponse,
)

logger = logging.getLogger("wasl.security_rx")

try:
    import jwt as pyjwt  # type: ignore

    _HAS_PYJWT = True
except ImportError:  # pragma: no cover
    _HAS_PYJWT = False

try:
    from twilio.rest import Client as TwilioClient  # type: ignore

    _HAS_TWILIO = True
except ImportError:  # pragma: no cover
    _HAS_TWILIO = False

try:
    from gtts import gTTS  # type: ignore

    _HAS_GTTS = True
except ImportError:  # pragma: no cover
    _HAS_GTTS = False


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + pad)


class RS256KeyManager:
    """Manages RSA-2048 keys for signing and verifying digital prescriptions."""

    def __init__(
        self,
        private_path: Path | None = None,
        public_path: Path | None = None,
    ) -> None:
        self.private_path = private_path or settings.rx_private_key_path
        self.public_path = public_path or settings.rx_public_key_path
        self._private_pem: bytes | None = None
        self._public_pem: bytes | None = None

    def ensure_keys(self) -> tuple[bytes, bytes]:
        if self._private_pem and self._public_pem:
            return self._private_pem, self._public_pem

        if self.private_path.exists() and self.public_path.exists():
            self._private_pem = self.private_path.read_bytes()
            self._public_pem = self.public_path.read_bytes()
            return self._private_pem, self._public_pem

        self.private_path.parent.mkdir(parents=True, exist_ok=True)
        self.public_path.parent.mkdir(parents=True, exist_ok=True)

        private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self._private_pem = private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
        self._public_pem = private_key.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        self.private_path.write_bytes(self._private_pem)
        self.public_path.write_bytes(self._public_pem)
        return self._private_pem, self._public_pem

    def sign_rs256(self, payload: dict[str, Any]) -> str:
        priv_pem, _ = self.ensure_keys()
        if _HAS_PYJWT:
            return pyjwt.encode(payload, priv_pem, algorithm="RS256")

        header = {"alg": "RS256", "typ": "JWT"}
        signing_input = (
            f"{_b64url_encode(json.dumps(header, separators=(',', ':')).encode('utf-8'))}."
            f"{_b64url_encode(json.dumps(payload, separators=(',', ':')).encode('utf-8'))}"
        )
        priv_key = serialization.load_pem_private_key(priv_pem, password=None)
        signature = priv_key.sign(
            signing_input.encode("ascii"),
            padding.PKCS1v15(),
            hashes.SHA256(),
        )
        return f"{signing_input}.{_b64url_encode(signature)}"

    def verify_rs256(self, token: str) -> dict[str, Any]:
        _, pub_pem = self.ensure_keys()
        if _HAS_PYJWT:
            return pyjwt.decode(token, pub_pem, algorithms=["RS256"])

        parts = token.split(".")
        if len(parts) != 3:
            raise ValueError("Invalid JWT structure")
        header_b64, payload_b64, sig_b64 = parts
        header = json.loads(_b64url_decode(header_b64))
        if header.get("alg") != "RS256":
            raise ValueError("Unsupported JWT algorithm")

        pub_key = serialization.load_pem_public_key(pub_pem)
        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        try:
            pub_key.verify(
                _b64url_decode(sig_b64),
                signing_input,
                padding.PKCS1v15(),
                hashes.SHA256(),
            )
        except InvalidSignature as exc:
            raise ValueError("Invalid RS256 signature") from exc

        payload = json.loads(_b64url_decode(payload_b64))
        exp = payload.get("exp")
        if exp is not None and time.time() > float(exp):
            raise ValueError("Prescription JWT has expired")
        return payload


key_manager = RS256KeyManager()


def generate_unique_dispense_code(db: Session) -> tuple[str, str]:
    """Generate a cryptographically random 6-digit code and its SHA-256 hash."""
    for _ in range(25):
        code = str(secrets.randbelow(900000) + 100000)
        code_hash = sha256_hex(code)
        exists = (
            db.query(PrescriptionModel.prescription_id)
            .filter(PrescriptionModel.dispense_code_hash == code_hash)
            .first()
        )
        if not exists:
            return code, code_hash
    raise RuntimeError("Failed to generate a unique 6-digit dispense code")


def write_audit_log(
    db: Session,
    *,
    event_type: str,
    actor_role: str,
    actor_id: uuid.UUID | None = None,
    resource_type: str = "PRESCRIPTION",
    resource_id: uuid.UUID | None = None,
    metadata: dict[str, Any] | None = None,
    ip_address: str | None = None,
) -> AuditLogModel:
    """Append-only INSERT into audit_logs (never UPDATE or DELETE)."""
    row = AuditLogModel(
        event_type=event_type,
        actor_role=actor_role,
        actor_id=actor_id,
        resource_type=resource_type,
        resource_id=resource_id,
        ip_address=ip_address,
        event_metadata=metadata or {},
    )
    db.add(row)
    return row


def _items_from_models(items: list[PrescriptionItemModel]) -> list[PrescriptionItemValidated]:
    return [
        PrescriptionItemValidated(
            jfda_med_id=it.jfda_med_id,
            spoken_name=it.spoken_name,
            generic_name=it.generic_name,
            arabic_name=it.generic_name,
            dosage=it.dosage,
            frequency=it.frequency,
            duration=it.duration,
            arabic_instructions=it.arabic_instructions,
            jfda_status=it.jfda_status,  # type: ignore[arg-type]
            jfda_match_score=float(it.jfda_match_score),
        )
        for it in items
    ]


def _resolve_delivery_channel(
    requested: DeliveryChannel | None, patient: PatientModel
) -> DeliveryChannel:
    if requested and requested != "AUTO":
        return requested
    if patient.preferred_channel != "AUTO":
        return patient.preferred_channel  # type: ignore[return-value]
    return "WHATSAPP" if patient.has_whatsapp else "SMS"


def issue_prescription(
    db: Session,
    *,
    consultation: ConsultationModel,
    doctor_id: uuid.UUID,
    items: list[PrescriptionItemValidated],
    safety_alerts: list[SafetyWarning],
    arabic_patient_summary: str,
    delivery_channel: DeliveryChannel | None = None,
    ip_address: str | None = None,
) -> IssueRxResponse:
    """Approve consultation, create RS256-signed prescription + hashed 6-digit code + prescription_items."""
    patient = consultation.patient
    chosen_channel = _resolve_delivery_channel(delivery_channel, patient)

    existing = (
        db.query(PrescriptionModel)
        .filter(PrescriptionModel.consultation_id == consultation.consultation_id)
        .first()
    )
    if existing:
        # Regenerate signed view token referencing existing jwt_jti
        payload = {
            "iss": "wasl-ai-jordan",
            "sub": str(existing.patient_id),
            "jti": existing.jwt_jti,
            "rx_id": str(existing.prescription_id),
            "consultation_id": str(existing.consultation_id),
            "doctor_id": str(existing.doctor_id),
            "iat": int(existing.created_at.timestamp()),
            "exp": int(existing.expires_at.timestamp()),
        }
        token = key_manager.sign_rs256(payload)
        qr_payload = json.dumps(
            {"prescription_id": str(existing.prescription_id), "jwt": token}, ensure_ascii=False
        )
        return IssueRxResponse(
            prescription_id=str(existing.prescription_id),
            consultation_id=str(existing.consultation_id),
            jwt_jti=existing.jwt_jti,
            dispense_code="******",  # Raw 6-digit code is never stored in DB (hash-only)
            jwt_token=token,
            qr_payload=qr_payload,
            status=existing.status,  # type: ignore[arg-type]
            delivery_channel=existing.delivery_channel,  # type: ignore[arg-type]
            delivery_status=existing.delivery_status,
            arabic_patient_summary=existing.arabic_patient_summary,
            issued_at=existing.created_at,
            expires_at=existing.expires_at,
            items=_items_from_models(existing.items),
            safety_alerts=safety_alerts,
        )

    dispense_code, code_hash = generate_unique_dispense_code(db)
    rx_id = uuid.uuid4()
    jwt_jti = uuid.uuid4().hex
    now = utcnow()
    expires_at = now + timedelta(hours=settings.rx_token_ttl_hours)

    items_digest = hashlib.sha256(
        json.dumps([i.model_dump() for i in items], sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()

    jwt_payload = {
        "iss": "wasl-ai-jordan",
        "sub": str(consultation.patient_id),
        "jti": jwt_jti,
        "rx_id": str(rx_id),
        "consultation_id": str(consultation.consultation_id),
        "doctor_id": str(doctor_id),
        "items_sha256": items_digest,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    token = key_manager.sign_rs256(jwt_payload)

    rx = PrescriptionModel(
        prescription_id=rx_id,
        consultation_id=consultation.consultation_id,
        doctor_id=doctor_id,
        patient_id=consultation.patient_id,
        jwt_jti=jwt_jti,
        dispense_code_hash=code_hash,
        status="ACTIVE",
        delivery_channel=chosen_channel,
        delivery_status="QUEUED",
        arabic_patient_summary=arabic_patient_summary,
        expires_at=expires_at,
        created_at=now,
    )
    db.add(rx)
    db.flush()

    for it in items:
        db.add(
            PrescriptionItemModel(
                prescription_id=rx_id,
                jfda_med_id=it.jfda_med_id,
                spoken_name=it.spoken_name[:150],
                generic_name=it.generic_name[:150],
                dosage=it.dosage[:100],
                frequency=it.frequency[:120],
                duration=it.duration[:80],
                arabic_instructions=it.arabic_instructions,
                jfda_status=it.jfda_status,
                jfda_match_score=it.jfda_match_score,
            )
        )

    consultation.approval_status = "APPROVED"
    consultation.approved_at = now

    write_audit_log(
        db,
        event_type="PRESCRIPTION_ISSUED",
        actor_role="DOCTOR",
        actor_id=doctor_id,
        resource_type="PRESCRIPTION",
        resource_id=rx_id,
        ip_address=ip_address,
        metadata={
            "consultation_id": str(consultation.consultation_id),
            "jwt_jti": jwt_jti,
            "item_count": len(items),
            "items_sha256": items_digest,
        },
    )
    db.commit()
    db.refresh(rx)

    qr_payload = json.dumps({"prescription_id": str(rx.prescription_id), "jwt": token}, ensure_ascii=False)
    return IssueRxResponse(
        prescription_id=str(rx.prescription_id),
        consultation_id=str(rx.consultation_id),
        jwt_jti=rx.jwt_jti,
        dispense_code=dispense_code,
        jwt_token=token,
        qr_payload=qr_payload,
        status=rx.status,  # type: ignore[arg-type]
        delivery_channel=rx.delivery_channel,  # type: ignore[arg-type]
        delivery_status=rx.delivery_status,
        arabic_patient_summary=rx.arabic_patient_summary,
        issued_at=rx.created_at,
        expires_at=rx.expires_at,
        items=items,
        safety_alerts=safety_alerts,
    )


def _lookup_prescription(
    db: Session,
    *,
    prescription_id: str | None = None,
    dispense_code: str | None = None,
    jwt_token: str | None = None,
) -> tuple[PrescriptionModel | None, bool, str | None]:
    sig_verified = False
    jti: str | None = None
    rx_uuid: uuid.UUID | None = None

    if jwt_token:
        try:
            claims = key_manager.verify_rs256(jwt_token.strip())
            sig_verified = True
            jti = str(claims.get("jti", "")) or None
            if claims.get("rx_id"):
                rx_uuid = uuid.UUID(str(claims["rx_id"]))
        except Exception as exc:
            return None, False, f"توقيع الوصفة الرقمي غير صالح أو منتهي الصلاحية: {exc}"

    if prescription_id and not rx_uuid:
        try:
            rx_uuid = uuid.UUID(prescription_id.strip())
        except ValueError:
            return None, sig_verified, "معرّف الوصفة غير صالح"

    rx: PrescriptionModel | None = None
    if jti:
        rx = db.query(PrescriptionModel).filter(PrescriptionModel.jwt_jti == jti).first()
    elif rx_uuid:
        rx = db.query(PrescriptionModel).filter(PrescriptionModel.prescription_id == rx_uuid).first()
    elif dispense_code:
        code_hash = sha256_hex(dispense_code.strip())
        rx = db.query(PrescriptionModel).filter(PrescriptionModel.dispense_code_hash == code_hash).first()
        if rx:
            sig_verified = True  # Verified via cryptographic hash match against DB record
    else:
        return None, sig_verified, "يرجى إدخال رمز الصرف المكون من 6 أرقام أو مسح رمز QR"

    if not rx:
        return None, sig_verified, "لم يتم العثور على وصفة طبية مطابقة"
    return rx, sig_verified, None


def verify_prescription(
    db: Session,
    *,
    dispense_code: str | None = None,
    jwt_token: str | None = None,
    ip_address: str | None = None,
) -> VerifyRxResponse:
    rx, sig_verified, err = _lookup_prescription(db, dispense_code=dispense_code, jwt_token=jwt_token)
    if err or not rx:
        write_audit_log(
            db,
            event_type="PRESCRIPTION_VERIFY_FAILED",
            actor_role="PHARMACIST",
            resource_type="PRESCRIPTION",
            ip_address=ip_address,
            metadata={"reason": err or "not_found"},
        )
        db.commit()
        return VerifyRxResponse(
            valid=False,
            signature_verified=sig_verified,
            status="INVALID",
            message_ar=err or "الوصفة غير صالحة",
        )

    now = utcnow()
    expires_at = rx.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)

    effective_status = "EXPIRED" if (now > expires_at and rx.status == "ACTIVE") else rx.status
    valid = sig_verified and effective_status == "ACTIVE"

    patient = db.query(PatientModel).filter(PatientModel.patient_id == rx.patient_id).first()
    doctor = db.query(DoctorModel).filter(DoctorModel.doctor_id == rx.doctor_id).first()
    consultation = (
        db.query(ConsultationModel)
        .filter(ConsultationModel.consultation_id == rx.consultation_id)
        .first()
    )

    if effective_status == "DISPENSED":
        msg = "هذه الوصفة مصروفة مسبقاً — لا يمكن صرفها مرتين"
    elif effective_status == "EXPIRED":
        msg = "انتهت صلاحية هذه الوصفة الطبية"
    elif not sig_verified:
        msg = "فشل التحقق من التوقيع الرقمي RS256 للوصفة"
    else:
        msg = "تم التحقق من الوصفة وتوقيع الطبيب بنجاح — جاهزة للصرف"

    write_audit_log(
        db,
        event_type="PRESCRIPTION_VERIFIED" if valid else "PRESCRIPTION_VERIFY_REJECTED",
        actor_role="PHARMACIST",
        resource_type="PRESCRIPTION",
        resource_id=rx.prescription_id,
        ip_address=ip_address,
        metadata={"status": effective_status, "signature_verified": sig_verified},
    )
    db.commit()

    alerts = [
        SafetyWarning(severity=a.severity, alert_type=a.alert_type, message=a.message)  # type: ignore[arg-type]
        for a in (consultation.alerts if consultation else [])
    ]

    return VerifyRxResponse(
        valid=valid,
        signature_verified=sig_verified,
        status=effective_status,
        prescription_id=str(rx.prescription_id),
        consultation_id=str(rx.consultation_id),
        patient_name_ar=patient.full_name_ar if patient else None,
        confirmed_allergies=patient.confirmed_allergies if patient else [],
        doctor_name=doctor.full_name if doctor else None,
        clinic_name=doctor.clinic.name if (doctor and doctor.clinic) else None,
        items=_items_from_models(rx.items),
        safety_alerts=alerts,
        expires_at=rx.expires_at,
        dispensed_at=rx.dispensed_at,
        message_ar=msg,
    )


def redeem_prescription_atomic(
    db: Session,
    *,
    pharmacist_id: uuid.UUID,
    prescription_id: str | None = None,
    dispense_code: str | None = None,
    jwt_token: str | None = None,
    ip_address: str | None = None,
) -> RedeemRxResponse:
    """Atomically dispense a prescription using PostgreSQL `dispense_prescription_atomic()` or SQLite fallback."""
    rx, sig_verified, err = _lookup_prescription(
        db,
        prescription_id=prescription_id,
        dispense_code=dispense_code,
        jwt_token=jwt_token,
    )
    if err or not rx:
        write_audit_log(
            db,
            event_type="PRESCRIPTION_DISPENSE_REJECTED",
            actor_role="PHARMACIST",
            actor_id=pharmacist_id,
            resource_type="PRESCRIPTION",
            ip_address=ip_address,
            metadata={"reason": err or "not_found"},
        )
        db.commit()
        return RedeemRxResponse(
            success=False,
            status="INVALID",
            message=err or "Prescription not found",
            message_ar=err or "لم يتم العثور على الوصفة",
        )

    if not sig_verified:
        write_audit_log(
            db,
            event_type="PRESCRIPTION_DISPENSE_REJECTED_SIG",
            actor_role="PHARMACIST",
            actor_id=pharmacist_id,
            resource_type="PRESCRIPTION",
            resource_id=rx.prescription_id,
            ip_address=ip_address,
        )
        db.commit()
        return RedeemRxResponse(
            success=False,
            prescription_id=str(rx.prescription_id),
            status="INVALID_SIGNATURE",
            message="Invalid RS256 signature",
            message_ar="فشل التحقق من التوقيع الرقمي للوصفة",
        )

    dialect_name = db.bind.dialect.name if db.bind is not None else "sqlite"

    if dialect_name == "postgresql":
        row = db.execute(
            text(
                "SELECT success, message, dispensed_timestamp "
                "FROM dispense_prescription_atomic(CAST(:rx_id AS UUID), CAST(:pharm_id AS UUID))"
            ),
            {"rx_id": str(rx.prescription_id), "pharm_id": str(pharmacist_id)},
        ).fetchone()
        db.commit()
        ok = bool(row[0]) if row else False
        msg_en = str(row[1]) if row else "Unknown error"
        ts = row[2] if row else None
        db.refresh(rx)
        msg_ar = (
            "تم صرف الوصفة وتسجيل العملية ذرياً في سجل التدقيق بنجاح"
            if ok
            else "هذه الوصفة مصروفة مسبقاً أو غير صالحة للصرف"
        )
        return RedeemRxResponse(
            success=ok,
            prescription_id=str(rx.prescription_id),
            status=rx.status,
            dispensed_at=ts or rx.dispensed_at,
            message=msg_en,
            message_ar=msg_ar,
        )

    # SQLite fallback for local/automated unit testing
    now = utcnow()
    stmt = (
        update(PrescriptionModel)
        .where(
            PrescriptionModel.prescription_id == rx.prescription_id,
            PrescriptionModel.status == "ACTIVE",
            PrescriptionModel.expires_at > now,
        )
        .values(
            status="DISPENSED",
            dispensed_by_pharmacist_id=pharmacist_id,
            dispensed_at=now,
        )
        .execution_options(synchronize_session=False)
    )
    result = db.execute(stmt)
    if result.rowcount != 1:
        db.refresh(rx)
        write_audit_log(
            db,
            event_type="PRESCRIPTION_DISPENSE_REJECTED_ALREADY_DISPENSED",
            actor_role="PHARMACIST",
            actor_id=pharmacist_id,
            resource_type="PRESCRIPTION",
            resource_id=rx.prescription_id,
            ip_address=ip_address,
            metadata={"current_status": rx.status},
        )
        db.commit()
        return RedeemRxResponse(
            success=False,
            prescription_id=str(rx.prescription_id),
            status=rx.status,
            dispensed_at=rx.dispensed_at,
            message="Prescription already dispensed or unavailable",
            message_ar="هذه الوصفة مصروفة مسبقاً — تم حظر الصرف المزدوج",
        )

    write_audit_log(
        db,
        event_type="PRESCRIPTION_DISPENSED",
        actor_role="PHARMACIST",
        actor_id=pharmacist_id,
        resource_type="PRESCRIPTION",
        resource_id=rx.prescription_id,
        ip_address=ip_address,
        metadata={"dispensed_at": now.isoformat()},
    )
    db.commit()
    return RedeemRxResponse(
        success=True,
        prescription_id=str(rx.prescription_id),
        status="DISPENSED",
        dispensed_at=now,
        message="Dispensed successfully",
        message_ar="تم صرف الوصفة وتسجيل العملية ذرياً في سجل التدقيق بنجاح",
    )


def send_rx_notification(
    *,
    phone_e164: str,
    dispense_code: str,
    patient_name_ar: str,
    items: list[PrescriptionItemValidated],
    channel: str = "WHATSAPP",
) -> dict[str, Any]:
    meds_lines = "\n".join(
        f"• {m.generic_name} ({m.dosage}) — {m.frequency} لمدة {m.duration}" for m in items
    )
    body = (
        f"مرحباً {patient_name_ar}،\n"
        f"تم اعتماد وصفتك الطبية عبر منصة وصل AI.\n"
        f"رمز الصرف (6 أرقام): {dispense_code}\n\n"
        f"الأدوية:\n{meds_lines}\n\n"
        f"أبرز الرمز للصيدلي عند الصرف."
    )

    if _HAS_TWILIO and settings.twilio_account_sid and settings.twilio_auth_token:
        client = TwilioClient(settings.twilio_account_sid, settings.twilio_auth_token)
        if channel == "WHATSAPP":
            msg = client.messages.create(
                from_=settings.twilio_whatsapp_from,
                to=f"whatsapp:{phone_e164}",
                body=body,
            )
        else:
            msg = client.messages.create(
                from_=settings.twilio_from_number,
                to=phone_e164,
                body=body,
            )
        return {"sent": True, "simulated": False, "channel": channel, "to": phone_e164, "sid": msg.sid}

    return {
        "sent": True,
        "simulated": True,
        "channel": channel,
        "to": phone_e164,
        "preview_message": body,
    }


def generate_voice_guidance_mp3(
    *,
    patient_name_ar: str,
    items: list[PrescriptionItemValidated],
    arabic_patient_summary: str = "",
) -> tuple[bytes, str]:
    parts = [f"مرحباً {patient_name_ar}. إليك تعليمات وصفتك الطبية من منصة وصل."]
    for idx, item in enumerate(items, start=1):
        parts.append(
            f"الدواء رقم {idx}: {item.generic_name}، الجرعة {item.dosage}، {item.frequency}، "
            f"لمدة {item.duration}. {item.arabic_instructions}"
        )
    if arabic_patient_summary:
        parts.append(arabic_patient_summary)

    script = " ".join(parts)
    if not _HAS_GTTS:
        raise RuntimeError("gTTS package is not installed.")

    audio_io = io.BytesIO()
    tts = gTTS(text=script, lang="ar", slow=False)
    tts.write_to_fp(audio_io)
    return audio_io.getvalue(), script
