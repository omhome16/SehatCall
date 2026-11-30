import { useEffect, useState } from 'react';
import { FileUp, PhoneOutgoing, Sparkles, Check } from 'lucide-react';
import type { Medicine, PatientRecord } from '../types/sehatcall';

interface OpdUploaderProps {
  onSavedAndCall: (patient: PatientRecord) => Promise<void> | void;
}

interface DraftProfile {
  name: string;
  age: number;
  gender: string;
  preferred_language: 'hi-IN' | 'mr-IN';
  shared_phone_owner: string;
  conditions: string[];
  next_opd_date_iso: string;
  next_opd_date_display: string;
  nearest_jan_aushadhi: string;
  medicines: Medicine[];
  latest_lab: PatientRecord['latest_lab'];
}

export function OpdUploader({ onSavedAndCall }: OpdUploaderProps) {
  const [samples, setSamples] = useState<{ id: string; title: string; raw_text: string }[]>([]);
  const [rawText, setRawText] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [extracting, setExtracting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [providerUsed, setProviderUsed] = useState('');
  const [notice, setNotice] = useState('');
  const [draft, setDraft] = useState<DraftProfile | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    fetch('/api/prescriptions/samples')
      .then((r) => r.json())
      .then(setSamples)
      .catch(() => {});
  }, []);

  const handleExtract = async (overrideText?: string) => {
    setError('');
    setNotice('');
    setExtracting(true);
    try {
      const form = new FormData();
      form.append('raw_text', overrideText ?? rawText);
      if (file && !overrideText) {
        form.append('file', file);
      }
      const res = await fetch('/api/prescriptions/ingest', { method: 'POST', body: form });
      if (!res.ok) {
        const body = await res.json();
        throw new Error(body.detail || 'Extraction failed');
      }
      const data = await res.json();
      setProviderUsed(data.provider);
      setNotice(data.notice || '');
      setDraft(data.profile);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to extract prescription');
    } finally {
      setExtracting(false);
    }
  };

  const handleSaveAndCall = async () => {
    if (!draft) return;
    setSaving(true);
    setError('');
    try {
      const res = await fetch('/api/patients', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ profile: draft }),
      });
      if (!res.ok) throw new Error('Failed to save profile to SQLite');
      const data = await res.json();
      setDraft(null);
      await onSavedAndCall(data.patient);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Save failed');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="rounded-2xl border border-[#D6E2DF] bg-white p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-bold text-[#102421]">AI OPD Prescription & Lab Slip Uploader</h3>
            <p className="text-xs text-[#4F6B66]">
              Upload an English OPD slip image/PDF or paste text. Gemini Vision extracts meal anchors & visual cues into an editable preview before saving.
            </p>
          </div>
          <span className="rounded-full bg-[#F5F3FF] px-2.5 py-0.5 text-[11px] font-semibold text-[#6D28D9]">
            Human Preview Gate Active
          </span>
        </div>

        {/* One-Click Sample Buttons */}
        <div className="mt-3 flex flex-wrap gap-2">
          {samples.map((s) => (
            <button
              key={s.id}
              onClick={() => {
                setRawText(s.raw_text);
                setFile(null);
                handleExtract(s.raw_text);
              }}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[#D6E2DF] bg-[#FAFDFC] px-3 py-1.5 text-xs font-semibold text-[#102421] hover:border-[#0B6E68] hover:bg-[#E6F4F1]"
            >
              <Sparkles className="h-3.5 w-3.5 text-[#0B6E68]" />
              {s.title}
            </button>
          ))}
        </div>

        {/* File + Text Input */}
        <div className="mt-3 grid gap-3 md:grid-cols-2">
          <label className="flex cursor-pointer flex-col items-center justify-center rounded-xl border border-dashed border-[#B7CCC7] bg-[#F8FBFA] p-4 text-center hover:border-[#0B6E68]">
            <FileUp className="mb-1.5 h-6 w-6 text-[#0B6E68]" />
            <span className="text-xs font-semibold text-[#102421]">
              {file ? file.name : 'Upload OPD Photo / Lab PDF'}
            </span>
            <span className="mt-0.5 text-[11px] text-[#4F6B66]">PNG, JPG, WEBP or PDF</span>
            <input
              type="file"
              accept="image/*,.pdf"
              className="hidden"
              onChange={(e) => setFile(e.target.files?.[0] || null)}
            />
          </label>

          <textarea
            value={rawText}
            onChange={(e) => setRawText(e.target.value)}
            rows={4}
            placeholder="Or paste OPD prescription / lab text (e.g. Patient: Kamla Devi | Age: 67 | Tab Metformin 500mg OD AC)..."
            className="w-full rounded-xl border border-[#D6E2DF] bg-white p-3 text-xs text-[#102421] outline-none focus:border-[#0B6E68]"
          />
        </div>

        <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            {error && <span className="text-xs font-semibold text-[#B91C1C]">{error}</span>}
            {!error && notice && (
              <span className="rounded-lg bg-[#FEF3C7] px-2.5 py-1 text-[11px] font-medium text-[#92400E]">
                {notice}
              </span>
            )}
          </div>
          <button
            onClick={() => handleExtract()}
            disabled={extracting || (!rawText.trim() && !file)}
            className="rounded-xl bg-[#1E4E8C] px-4 py-2 text-xs font-semibold text-white hover:bg-[#173E70] disabled:opacity-50"
          >
            {extracting ? 'Extracting Structured JSON...' : 'Extract Prescription Preview'}
          </button>
        </div>
      </div>

      {/* Editable Preview Gate */}
      {draft && (
        <div className="rounded-2xl border-2 border-[#0B6E68] bg-white p-4">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E5EEEC] pb-2.5">
            <div className="flex items-center gap-2">
              <Check className="h-4 w-4 text-[#0B6E68]" />
              <h4 className="text-sm font-bold text-[#102421]">Review Extracted Synthetic Profile</h4>
            </div>
            <span className="rounded bg-[#EBF2FA] px-2 py-0.5 font-mono text-[11px] text-[#1E4E8C]">
              Extractor: {providerUsed}
            </span>
          </div>

          <div className="mt-3 grid gap-3 md:grid-cols-4">
            <label className="text-xs">
              <span className="font-semibold text-[#4F6B66]">Patient Name</span>
              <input
                value={draft.name}
                onChange={(e) => setDraft({ ...draft, name: e.target.value })}
                className="mt-1 w-full rounded-lg border border-[#D6E2DF] px-2.5 py-1.5 text-sm"
              />
            </label>
            <label className="text-xs">
              <span className="font-semibold text-[#4F6B66]">Age</span>
              <input
                type="number"
                value={draft.age}
                onChange={(e) => setDraft({ ...draft, age: Number(e.target.value) })}
                className="mt-1 w-full rounded-lg border border-[#D6E2DF] px-2.5 py-1.5 text-sm"
              />
            </label>
            <label className="text-xs">
              <span className="font-semibold text-[#4F6B66]">Language</span>
              <select
                value={draft.preferred_language}
                onChange={(e) => setDraft({ ...draft, preferred_language: e.target.value as 'hi-IN' | 'mr-IN' })}
                className="mt-1 w-full rounded-lg border border-[#D6E2DF] px-2.5 py-1.5 text-sm"
              >
                <option value="hi-IN">Hindi (hi-IN)</option>
                <option value="mr-IN">Marathi (mr-IN)</option>
              </select>
            </label>
            <label className="text-xs">
              <span className="font-semibold text-[#4F6B66]">Next OPD</span>
              <input
                value={draft.next_opd_date_display}
                onChange={(e) => setDraft({ ...draft, next_opd_date_display: e.target.value })}
                className="mt-1 w-full rounded-lg border border-[#D6E2DF] px-2.5 py-1.5 text-sm"
              />
            </label>
          </div>

          <div className="mt-3 space-y-2">
            <div className="text-xs font-semibold text-[#4F6B66]">Extracted Medicines (Visual Cues & Meal Anchors)</div>
            {draft.medicines.map((m, idx) => (
              <div key={idx} className="grid gap-2 rounded-xl bg-[#F7FAF9] p-2.5 text-xs md:grid-cols-3">
                <input
                  value={m.generic_name}
                  onChange={(e) => {
                    const meds = [...draft.medicines];
                    meds[idx] = { ...meds[idx], generic_name: e.target.value };
                    setDraft({ ...draft, medicines: meds });
                  }}
                  className="rounded border border-[#D6E2DF] bg-white px-2 py-1 font-semibold"
                />
                <input
                  value={m.visual_cue_hi}
                  onChange={(e) => {
                    const meds = [...draft.medicines];
                    meds[idx] = { ...meds[idx], visual_cue_hi: e.target.value };
                    setDraft({ ...draft, medicines: meds });
                  }}
                  className="rounded border border-[#D6E2DF] bg-white px-2 py-1"
                />
                <input
                  value={m.meal_anchor_hi}
                  onChange={(e) => {
                    const meds = [...draft.medicines];
                    meds[idx] = { ...meds[idx], meal_anchor_hi: e.target.value };
                    setDraft({ ...draft, medicines: meds });
                  }}
                  className="rounded border border-[#D6E2DF] bg-white px-2 py-1"
                />
              </div>
            ))}
          </div>

          <div className="mt-4 flex justify-end gap-2">
            <button
              onClick={() => setDraft(null)}
              className="rounded-xl border border-[#D6E2DF] px-4 py-2 text-xs font-semibold text-[#4F6B66]"
            >
              Discard
            </button>
            <button
              onClick={handleSaveAndCall}
              disabled={saving}
              className="inline-flex items-center gap-1.5 rounded-xl bg-[#0B6E68] px-4 py-2 text-xs font-semibold text-white hover:bg-[#095954] disabled:opacity-50"
            >
              <PhoneOutgoing className="h-3.5 w-3.5" />
              {saving ? 'Saving...' : 'Save to SQLite & Call Patient Now'}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
