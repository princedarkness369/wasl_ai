import { useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  Bot,
  Check,
  CircleStop,
  ClipboardList,
  Loader2,
  Mic,
  Plus,
  ShieldCheck,
  Sparkles,
  Trash2,
  UserRound,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import { usePreferences } from '@/lib/preferences';
import { cn } from '@/lib/utils';
import type {
  AnalyzePipelineResponse,
  PageKey,
  Patient,
  TranscriptSegment,
  UserProfile,
} from '@/types';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, SectionHeader } from '@/components/ui/Card';
import { Toast, type ToastState } from '@/components/ui/Toast';

interface NewConsultationProps {
  user: UserProfile;
  token: string;
  patients: Patient[];
  selectedPatientId: string | null;
  onSelectPatient: (patientId: string) => void;
  onPatientCreated: (patient: Patient) => void;
  onAnalysisComplete: (result: AnalyzePipelineResponse) => void;
  onNavigate: (page: PageKey) => void;
}

type Phase = 'idle' | 'recording' | 'transcribing' | 'transcript_ready' | 'generating' | 'generated';

const BAR_COUNT = 28;

const soapSections: { key: keyof AnalyzePipelineResponse['soap']; label: string; hint: string; tone: string }[] = [
  { key: 'subjective', label: 'S — Subjective', hint: 'Chief complaint & history', tone: 'bg-teal-500/15 text-teal-700 dark:text-teal-300 ring-teal-500/30' },
  { key: 'objective', label: 'O — Objective', hint: 'Vitals & physical exam', tone: 'bg-slate-500/15 text-slate-700 dark:text-slate-200 ring-slate-500/30' },
  { key: 'assessment', label: 'A — Assessment', hint: 'Working diagnosis & ICD-11', tone: 'bg-amber-500/15 text-amber-700 dark:text-amber-300 ring-amber-500/30' },
  { key: 'plan', label: 'P — Plan', hint: 'Treatment & follow-up', tone: 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 ring-emerald-500/30' },
];

function pickSupportedMimeType(): { mimeType: string; extension: string } {
  const candidates = [
    { mimeType: 'audio/webm;codecs=opus', extension: 'webm' },
    { mimeType: 'audio/webm', extension: 'webm' },
    { mimeType: 'audio/ogg;codecs=opus', extension: 'ogg' },
    { mimeType: 'audio/mp4', extension: 'm4a' },
  ];
  if (typeof MediaRecorder !== 'undefined' && typeof MediaRecorder.isTypeSupported === 'function') {
    for (const c of candidates) {
      if (MediaRecorder.isTypeSupported(c.mimeType)) return c;
    }
  }
  return { mimeType: '', extension: 'webm' };
}

function formatSec(sec: number): string {
  const s = Math.max(0, Math.floor(sec));
  return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`;
}

export function NewConsultation({
  user,
  token,
  patients,
  selectedPatientId,
  onSelectPatient,
  onPatientCreated,
  onAnalysisComplete,
  onNavigate,
}: NewConsultationProps) {
  const { t, lang } = usePreferences();
  const [phase, setPhase] = useState<Phase>('idle');
  const [seconds, setSeconds] = useState(0);
  const [consentRecorded, setConsentRecorded] = useState(true);
  const [language, setLanguage] = useState<'auto' | 'ar' | 'en'>('auto');
  const [levels, setLevels] = useState<number[]>(() => Array(BAR_COUNT).fill(6));

  const [transcriptText, setTranscriptText] = useState('');
  const [segments, setSegments] = useState<TranscriptSegment[]>([]);
  const [piiCount, setPiiCount] = useState(0);
  const [ramPurged, setRamPurged] = useState(false);
  const [sttProvider, setSttProvider] = useState('');
  const [analysis, setAnalysis] = useState<AnalyzePipelineResponse | null>(null);

  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [toast, setToast] = useState<ToastState | null>(null);

  const [showAddPatient, setShowAddPatient] = useState(false);
  const [newName, setNewName] = useState('');
  const [newPhone, setNewPhone] = useState('');
  const [newNationalId, setNewNationalId] = useState('');
  const [newAllergies, setNewAllergies] = useState('');
  const [creatingPatient, setCreatingPatient] = useState(false);

  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const audioChunksRef = useRef<Blob[]>([]);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const rafRef = useRef<number | null>(null);

  const activePatient = patients.find((p) => p.patient_id === selectedPatientId) ?? patients[0] ?? null;

  const stopMediaResources = () => {
    if (rafRef.current !== null) {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
    if (audioCtxRef.current) {
      audioCtxRef.current.close().catch(() => undefined);
      audioCtxRef.current = null;
    }
    if (mediaStreamRef.current) {
      mediaStreamRef.current.getTracks().forEach((track) => track.stop());
      mediaStreamRef.current = null;
    }
    setLevels(Array(BAR_COUNT).fill(6));
  };

  useEffect(() => {
    return () => {
      if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
        mediaRecorderRef.current.stop();
      }
      stopMediaResources();
    };
  }, []);

  useEffect(() => {
    if (phase !== 'recording') return;
    const interval = setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => clearInterval(interval);
  }, [phase]);

  const startLiveMeter = (stream: MediaStream) => {
    const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    if (!AudioCtx) return;

    const ctx = new AudioCtx();
    audioCtxRef.current = ctx;
    const source = ctx.createMediaStreamSource(stream);
    const analyser = ctx.createAnalyser();
    analyser.fftSize = 64;
    source.connect(analyser);

    const data = new Uint8Array(analyser.frequencyBinCount);
    const tick = () => {
      analyser.getByteFrequencyData(data);
      const nextBars = Array.from({ length: BAR_COUNT }, (_, idx) => {
        const bin = data[idx % data.length] ?? 0;
        return Math.max(6, Math.round((bin / 255) * 34) + 6);
      });
      setLevels(nextBars);
      rafRef.current = requestAnimationFrame(tick);
    };
    rafRef.current = requestAnimationFrame(tick);
  };

  const transcribeRecordedBlob = async (blob: Blob, extension: string) => {
    setPhase('transcribing');
    setErrorMessage(null);
    try {
      const res = await api.transcribeAudio(
        blob,
        `consultation.${extension}`,
        language === 'auto' ? undefined : language,
        token
      );
      setTranscriptText(res.deidentified_transcript || res.transcript);
      setSegments(res.segments);
      setPiiCount(res.pii_redaction_count);
      setRamPurged(res.audio_purged_ram);
      setSttProvider(res.stt_provider);
      setPhase('transcript_ready');
      setToast({ message: t('ramPurged'), tone: 'success' });
    } catch (err) {
      setPhase('idle');
      const msg =
        err instanceof ApiError
          ? err.message
          : 'Failed to transcribe audio. Please verify your microphone and backend STT service.';
      setErrorMessage(msg);
      setToast({ message: msg, tone: 'error' });
    }
  };

  const startRecording = async () => {
    setErrorMessage(null);
    if (!activePatient) {
      setErrorMessage(lang === 'ar' ? 'اختر مريضاً أولاً.' : 'Select or add a patient before starting.');
      return;
    }
    if (!consentRecorded) {
      setErrorMessage(lang === 'ar' ? 'يجب تأكيد موافقة المريض أولاً.' : 'Patient consent is required before recording.');
      return;
    }
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      setErrorMessage('Browser does not support microphone audio capture.');
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      mediaStreamRef.current = stream;
      audioChunksRef.current = [];

      const { mimeType, extension } = pickSupportedMimeType();
      const recorder = mimeType
        ? new MediaRecorder(stream, { mimeType })
        : new MediaRecorder(stream);

      recorder.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) audioChunksRef.current.push(ev.data);
      };

      recorder.onerror = () => {
        stopMediaResources();
        setPhase('idle');
        setErrorMessage('Microphone recording error occurred. Please try again.');
      };

      recorder.onstop = () => {
        const blob = new Blob(audioChunksRef.current, { type: mimeType || 'audio/webm' });
        audioChunksRef.current = [];
        stopMediaResources();
        if (blob.size < 512) {
          setPhase('idle');
          setErrorMessage('Recorded audio was empty or too short. Please record again.');
          return;
        }
        void transcribeRecordedBlob(blob, extension);
      };

      mediaRecorderRef.current = recorder;
      setSeconds(0);
      setTranscriptText('');
      setSegments([]);
      setAnalysis(null);
      setPiiCount(0);
      setRamPurged(false);
      setPhase('recording');
      startLiveMeter(stream);
      recorder.start(250);
    } catch (err) {
      stopMediaResources();
      setPhase('idle');
      const name = err instanceof DOMException ? err.name : '';
      if (name === 'NotAllowedError' || name === 'PermissionDeniedError') {
        setErrorMessage('Microphone permission denied. Allow microphone access in browser settings and try again.');
      } else if (name === 'NotFoundError' || name === 'DevicesNotFoundError') {
        setErrorMessage('No microphone device was detected on this system.');
      } else {
        setErrorMessage('Unable to access microphone. Check audio device permissions.');
      }
    }
  };

  const stopRecording = () => {
    if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
      mediaRecorderRef.current.stop();
    } else {
      stopMediaResources();
      setPhase('idle');
    }
  };

  const generateSoap = async () => {
    if (!activePatient) return;
    const cleaned = transcriptText.trim();
    if (cleaned.length < 5) {
      setErrorMessage('Transcript is too short to generate SOAP notes.');
      return;
    }

    setErrorMessage(null);
    setPhase('generating');
    try {
      const result = await api.analyzeTranscript(
        {
          patient_id: activePatient.patient_id,
          doctor_id: user.id,
          consent_recorded: consentRecorded,
          transcript_text: cleaned,
        },
        token
      );
      setAnalysis(result);
      setPiiCount(result.pii_redaction_count);
      setPhase('generated');
      onAnalysisComplete(result);
      setToast({ message: t('savedPendingReview'), tone: 'success' });
    } catch (err) {
      setPhase('transcript_ready');
      const msg = err instanceof ApiError ? err.message : 'Failed to generate clinical SOAP note.';
      setErrorMessage(msg);
      setToast({ message: msg, tone: 'error' });
    }
  };

  const resetAll = () => {
    if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
      mediaRecorderRef.current.stop();
    }
    stopMediaResources();
    setPhase('idle');
    setSeconds(0);
    setTranscriptText('');
    setSegments([]);
    setAnalysis(null);
    setErrorMessage(null);
    setPiiCount(0);
    setRamPurged(false);
  };

  const handleCreatePatient = async (e: React.FormEvent) => {
    e.preventDefault();
    setCreatingPatient(true);
    setErrorMessage(null);
    try {
      const created = await api.createPatient(
        {
          full_name_ar: newName.trim(),
          phone: newPhone.trim(),
          national_id: newNationalId.trim(),
          pin_4digit: '1234',
          confirmed_allergies: newAllergies.split(',').map((s) => s.trim()).filter(Boolean),
        },
        token
      );
      onPatientCreated(created);
      onSelectPatient(created.patient_id);
      setShowAddPatient(false);
      setNewName('');
      setNewPhone('');
      setNewNationalId('');
      setNewAllergies('');
      setToast({ message: t('savePatient'), tone: 'success' });
    } catch (err) {
      setErrorMessage(err instanceof ApiError ? err.message : 'Unable to create patient.');
    } finally {
      setCreatingPatient(false);
    }
  };

  const phaseLabel =
    phase === 'recording'
      ? t('recording')
      : phase === 'transcribing'
        ? t('transcribing')
        : phase === 'transcript_ready'
          ? t('readyForSoap')
          : phase === 'generating'
            ? t('generatingSoap')
            : phase === 'generated'
              ? t('soapReady')
              : t('standby');

  return (
    <div className="space-y-6 animate-fade-up">
      <Toast toast={toast} onDone={() => setToast(null)} />

      {errorMessage && (
        <div
          role="alert"
          className="rounded-xl border border-red-500/40 bg-red-500/10 px-4 py-3 flex items-start gap-2.5 text-sm text-red-700 dark:text-red-200"
        >
          <AlertCircle size={18} className="shrink-0 mt-0.5 text-red-500" />
          <span>{errorMessage}</span>
        </div>
      )}

      <Card>
        <SectionHeader
          title={t('selectPatient')}
          subtitle={t('selectPatientSub')}
          icon={<UserRound size={18} />}
          action={
            <Button size="sm" variant="secondary" icon={<Plus size={14} />} onClick={() => setShowAddPatient((v) => !v)}>
              {t('addPatient')}
            </Button>
          }
        />

        {showAddPatient && (
          <form
            onSubmit={handleCreatePatient}
            className="mb-5 rounded-xl border border-edge bg-subtle p-4 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3"
          >
            <input
              type="text"
              required
              placeholder={t('fullName')}
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              className="rounded-lg bg-surface border border-edge px-3 py-2 text-xs text-ink placeholder:text-muted"
            />
            <input
              type="tel"
              required
              placeholder="0791234567"
              value={newPhone}
              onChange={(e) => setNewPhone(e.target.value)}
              className="rounded-lg bg-surface border border-edge px-3 py-2 text-xs text-ink placeholder:text-muted"
            />
            <input
              type="text"
              required
              placeholder="9861204571"
              value={newNationalId}
              onChange={(e) => setNewNationalId(e.target.value)}
              className="rounded-lg bg-surface border border-edge px-3 py-2 text-xs text-ink placeholder:text-muted"
            />
            <input
              type="text"
              placeholder={t('confirmedAllergies')}
              value={newAllergies}
              onChange={(e) => setNewAllergies(e.target.value)}
              className="rounded-lg bg-surface border border-edge px-3 py-2 text-xs text-ink placeholder:text-muted"
            />
            <Button type="submit" size="sm" disabled={creatingPatient}>
              {creatingPatient ? t('saving') : t('savePatient')}
            </Button>
          </form>
        )}

        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-3">
          {patients.map((p) => {
            const isActive = p.patient_id === activePatient?.patient_id;
            return (
              <button
                key={p.patient_id}
                type="button"
                onClick={() => onSelectPatient(p.patient_id)}
                className={cn(
                  'text-start rounded-xl border p-3.5 transition-all',
                  isActive ? 'border-teal-500 bg-teal-500/10' : 'border-edge bg-subtle/60 hover:border-teal-500/40'
                )}
              >
                <div className="flex items-center gap-2.5">
                  <span className="w-9 h-9 rounded-full bg-surface border border-edge text-teal-600 dark:text-teal-300 flex items-center justify-center font-display font-bold text-sm shrink-0">
                    {p.full_name_ar.charAt(0)}
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-bold text-ink truncate">{p.full_name_ar}</p>
                    <p className="num text-[11px] text-muted truncate">{p.phone_e164}</p>
                  </div>
                  {isActive && <Check size={16} className="text-teal-500 shrink-0" />}
                </div>
                {p.confirmed_allergies.length > 0 && (
                  <div className="flex flex-wrap gap-1 mt-2">
                    {p.confirmed_allergies.map((a) => (
                      <Badge key={a} tone="red">{a}</Badge>
                    ))}
                  </div>
                )}
              </button>
            );
          })}
        </div>

        <div className="mt-4 pt-4 border-t border-edge flex flex-wrap items-center justify-between gap-4">
          <label className="inline-flex items-center gap-2.5 text-xs text-ink cursor-pointer">
            <input
              type="checkbox"
              checked={consentRecorded}
              onChange={(e) => setConsentRecorded(e.target.checked)}
              className="rounded border-edge bg-subtle text-teal-500 focus:ring-teal-500"
            />
            <span>{t('consentLabel')}</span>
          </label>
          <div className="flex items-center gap-2">
            <span className="text-xs text-muted">{t('speechLanguage')}</span>
            <select
              value={language}
              onChange={(e) => setLanguage(e.target.value as 'auto' | 'ar' | 'en')}
              className="rounded-lg bg-subtle border border-edge px-2.5 py-1.5 text-xs text-ink"
            >
              <option value="auto">{t('langAuto')}</option>
              <option value="ar">{t('langAr')}</option>
              <option value="en">{t('langEn')}</option>
            </select>
          </div>
        </div>
      </Card>

      <div className="grid grid-cols-1 lg:grid-cols-5 gap-6">
        <Card className="lg:col-span-2">
          <SectionHeader
            title={t('liveCapture')}
            subtitle={t('liveCaptureSub')}
            icon={<Mic size={18} />}
            action={
              <Badge
                tone={
                  phase === 'recording'
                    ? 'red'
                    : phase === 'generated'
                      ? 'green'
                      : phase === 'transcript_ready'
                        ? 'teal'
                        : 'gray'
                }
                dot
              >
                {phaseLabel}
              </Badge>
            }
          />

          <div className="rounded-2xl bg-navy-950 border border-navy-800 p-6 sm:p-8 text-center">
            <div className="relative inline-flex items-center justify-center">
              {phase === 'recording' && (
                <>
                  <span className="absolute w-20 h-20 rounded-full bg-red-500/35 animate-pulse-ring" />
                  <span className="absolute w-20 h-20 rounded-full bg-red-500/20 animate-pulse-ring [animation-delay:0.6s]" />
                </>
              )}
              <span
                className={cn(
                  'relative w-20 h-20 rounded-full flex items-center justify-center transition-colors',
                  phase === 'recording' ? 'bg-red-600 text-slate-50' : 'bg-navy-800 text-teal-300 ring-1 ring-navy-700'
                )}
              >
                {phase === 'transcribing' || phase === 'generating' ? (
                  <Loader2 size={28} className="animate-spin" />
                ) : phase === 'recording' ? (
                  <CircleStop size={28} />
                ) : (
                  <Mic size={28} />
                )}
              </span>
            </div>

            <p className="num font-display text-3xl font-extrabold text-slate-100 mt-5 tracking-widest">
              {formatSec(seconds)}
            </p>

            <div className="flex items-end justify-center gap-1 h-12 mt-4" dir="ltr">
              {levels.map((h, i) => (
                <span
                  key={i}
                  className={cn(
                    'w-1.5 rounded-full transition-all duration-75',
                    phase === 'recording' ? 'bg-teal-400' : 'bg-navy-700'
                  )}
                  style={{ height: `${h}px` }}
                />
              ))}
            </div>
          </div>

          <div className="flex flex-col gap-2.5 mt-5">
            {phase === 'idle' && (
              <Button fullWidth size="lg" icon={<Mic size={17} />} onClick={startRecording}>
                {t('startRecording')}
              </Button>
            )}
            {phase === 'recording' && (
              <Button fullWidth size="lg" variant="danger" icon={<CircleStop size={17} />} onClick={stopRecording}>
                {t('stopAndTranscribe')}
              </Button>
            )}
            {phase === 'transcribing' && (
              <Button fullWidth size="lg" disabled>
                <Loader2 size={17} className="animate-spin" />
                {t('transcribing')}
              </Button>
            )}
            {phase === 'transcript_ready' && (
              <>
                <Button fullWidth size="lg" icon={<Sparkles size={17} />} onClick={generateSoap}>
                  {t('generateSoap')}
                </Button>
                <Button fullWidth variant="ghost" size="sm" icon={<Trash2 size={15} />} onClick={resetAll}>
                  {t('recordAgain')}
                </Button>
              </>
            )}
            {phase === 'generating' && (
              <Button fullWidth size="lg" disabled>
                <Loader2 size={17} className="animate-spin" />
                {t('generatingSoap')}
              </Button>
            )}
            {phase === 'generated' && (
              <>
                <Button fullWidth size="lg" icon={<Check size={17} />} onClick={() => onNavigate('review')}>
                  {t('proceedToReview')}
                </Button>
                <Button fullWidth variant="ghost" size="sm" icon={<Trash2 size={15} />} onClick={resetAll}>
                  {t('startNewRecording')}
                </Button>
              </>
            )}
          </div>
        </Card>

        <Card className="lg:col-span-3 flex flex-col" padding="none">
          <div className="p-5 sm:p-6 pb-3 flex items-start justify-between gap-3">
            <SectionHeader
              title={t('encounterTranscript')}
              subtitle={t('encounterTranscriptSub')}
              icon={<Bot size={18} />}
              className="mb-0"
            />
            <div className="flex flex-wrap gap-1.5 justify-end">
              {ramPurged && (
                <Badge tone="green">
                  <ShieldCheck size={11} /> {t('ramPurged')}
                </Badge>
              )}
              {piiCount > 0 && (
                <Badge tone="teal">
                  {piiCount} {t('piiRedacted')}
                </Badge>
              )}
              {sttProvider && <Badge tone="navy">{sttProvider}</Badge>}
            </div>
          </div>

          <div className="flex-1 px-5 sm:px-6 pb-5 sm:pb-6 space-y-3">
            {segments.length > 0 && (
              <div className="max-h-48 overflow-y-auto space-y-2 rounded-xl bg-subtle border border-edge p-3">
                {segments.map((seg, i) => (
                  <div key={i} className="flex gap-3 text-xs">
                    <span className="num font-semibold text-teal-600 dark:text-teal-400 shrink-0">
                      [{formatSec(seg.start_sec)}]
                    </span>
                    <p className="text-ink leading-relaxed">{seg.text}</p>
                  </div>
                ))}
              </div>
            )}

            <div>
              <label className="block text-xs font-semibold text-muted mb-1.5">
                {t('transcriptLabel')}
              </label>
              <textarea
                rows={7}
                value={transcriptText}
                onChange={(e) => {
                  setTranscriptText(e.target.value);
                  if (phase === 'idle' && e.target.value.trim().length >= 5) {
                    setPhase('transcript_ready');
                  }
                }}
                placeholder={t('transcriptPlaceholder')}
                className="w-full rounded-xl bg-subtle border border-edge p-3.5 text-sm text-ink placeholder:text-muted focus:outline-none focus:border-teal-500 leading-relaxed"
              />
            </div>
          </div>
        </Card>
      </div>

      {analysis && phase === 'generated' && (
        <Card className="animate-fade-up">
          <SectionHeader
            title={t('generatedSoapDraft')}
            subtitle={`${analysis.chief_complaint_en || ''} · ${analysis.ai_latency_ms} ms`}
            icon={<ClipboardList size={18} />}
            action={<Badge tone="green" dot>{t('savedPendingReview')}</Badge>}
          />
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {soapSections.map((s) => (
              <div key={s.key} className="rounded-xl border border-edge bg-subtle/70 p-4">
                <div className="flex items-center justify-between mb-2.5">
                  <span className={cn('rounded-lg px-2.5 py-1 text-xs font-bold ring-1 ring-inset', s.tone)}>
                    {s.label}
                  </span>
                  <span className="text-[11px] text-muted">{s.hint}</span>
                </div>
                <p className="text-sm text-ink leading-relaxed whitespace-pre-line">
                  {analysis.soap[s.key]}
                </p>
              </div>
            ))}
          </div>
        </Card>
      )}
    </div>
  );
}
