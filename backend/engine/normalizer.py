"""Colloquial Hindi, Marathi, and Hinglish clinical normalizer."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field


# Devanagari to readable Latin phonetic mapping for accent/script-agnostic matching
_CONSONANTS = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n",
    "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "ny",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n",
    "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m",
    "य": "y", "र": "r", "ल": "l", "ळ": "l", "व": "v",
    "श": "sh", "ष": "sh", "स": "s", "ह": "h",
    "क़": "q", "ख़": "kh", "ग़": "g", "ज़": "z", "ड़": "r", "ढ़": "rh", "फ़": "f",
}
_VOWELS = {
    "अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo",
    "ऋ": "ri", "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au",
}
_MATRAS = {
    "ा": "a", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo",
    "ृ": "ri", "े": "e", "ै": "ai", "ो": "o", "ौ": "au",
    "ं": "n", "ँ": "n", "ः": "h", "्": "",
}
_DEV_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

_SPOKEN_NUMBERS = {
    "ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5,
    "chhe": 6, "saat": 7, "sat": 7, "aath": 8, "ath": 8, "nau": 9, "das": 10,
    "pachpan": 55, "chhappan": 56, "chappan": 56, "sath": 60, "saath": 60,
    "chausath": 64, "chausat": 64, "chhasath": 66, "adhsath": 68, "adsath": 68,
    "sattar": 70, "ekkahattar": 71, "ikhattar": 71, "ekhattar": 71,
    "sixty four": 64, "seventy one": 71, "fifty six": 56, "sixty eight": 68, "sixty six": 66,
}


def devanagari_to_latin(text: str) -> str:
    """Normalizes Devanagari & Romanized Indian text into lowercase searchable Latin."""
    text = text.translate(_DEV_DIGITS)
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        # Handle nukta combined characters if decomposed
        if i + 1 < n and ch + text[i + 1] in _CONSONANTS:
            pair = ch + text[i + 1]
            out.append(_CONSONANTS[pair])
            i += 2
            if i < n and text[i] in _MATRAS:
                out.append(_MATRAS[text[i]])
                i += 1
            elif i < n and text[i] not in " \t\n.,!?":
                out.append("a")
            continue
        if ch in _CONSONANTS:
            out.append(_CONSONANTS[ch])
            nxt = text[i + 1] if i + 1 < n else ""
            if nxt in _MATRAS:
                out.append(_MATRAS[nxt])
                i += 2
            else:
                if nxt and nxt not in " \t\n.,!?-":
                    out.append("a")
                i += 1
        elif ch in _VOWELS:
            out.append(_VOWELS[ch])
            i += 1
        elif ch in _MATRAS:
            out.append(_MATRAS[ch])
            i += 1
        else:
            out.append(ch)
            i += 1
    normalized = unicodedata.normalize("NFKC", "".join(out)).lower()
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized


TIER0_PATTERNS: list[tuple[str, str]] = [
    (r"(chhat[ie]+t?|chest|seen[ea]|sin[ea])\s*(mein|me|men|madhe|la)?\s*(tej|tez|zyada|bahut)?\s*(dard|dukht|pain|tight|bhar[ie]+)", "SYMPTOM_CHEST_PAIN"),
    (r"(sa+ns|dam|breath)\s*(phool|fool|lag|lene|nahi|nahee|aat|short|difficulty)", "SYMPTOM_DYSPNEA"),
    (r"\b(behosh|be-hosh|faint|collapse|gir gay|chakkar aake gir|aankhon ke aage andhera)\b", "SYMPTOM_SYNCOPE"),
    (r"(sugar|blood sugar).*(70 se kam|below 70|low).*(paseena|kaanp|shaking|sweating)", "SYMPTOM_HYPOGLYCEMIA_SEVERE"),
    (r"\b(chest pain|cannot breathe|can't breathe|shortness of breath|unconscious)\b", "SYMPTOM_CHEST_PAIN"),
]

LEXICON_PATTERNS: list[tuple[str, str]] = [
    (r"(dh[ie]+re|halu|slow|halke)\s*(bol|bol[ie]+ye|bola|bolo|speed)", "UX_SLOW_DOWN"),
    (r"\b(phir se|fir se|dobara|repeat|samajh nahi|samajh nahee|samjha nahi|kya bola|punha sanga)\b", "UX_REPEAT"),
    (r"\b(chakkar|bhoval|sar ghoom|dizziness|dizzy|ghoom raha)\b", "SYMPTOM_DIZZINESS"),
    (r"\b(pair.*s[uo]+jan|payala.*s[uo]+j|paon.*phool|swelling.*feet|pedal edema|s[uo]+jan)\b", "SYMPTOM_PEDAL_EDEMA"),
    (r"\b(badh|zyada|pehle se tez|pehle se tej|worsening|vadhali|vadhla)\b", "SYMPTOM_WORSENING"),
    (r"\b(upvas|upvaas|vrat|roza|fasting|ekadashi|navratri|shravan)\b", "QUERY_FASTING_RISK"),
    (r"\b(theek lag raha|thik lag raha|normal lag raha|normal vatat|band kar d[ie]+|thambavl[ie]+|skip kar|nahi l[ie]+|nahee l[ie]+|gol[ie]+ chhoot|miss)\b", "BEHAVIOR_SILENT_DROPOUT"),
    (r"\b(khatam|sample|stock nahi|nahi hai|nahee hai|ran out|finish)\b", "EVENT_REFILL_STOCKOUT"),
    (r"\b(mehang[ie]+|mahang[ie]+|paisa|paise|kharcha|cost|expensive|afford)\b", "BARRIER_COST"),
    # Relations only on self-identifying phrases: bare "beta"/"beti" is how elders ADDRESS the
    # agent ("Beta, main Savita bol rahi hoon"), never how they identify a relative.
    (
        r"\b(mulg[aie]+|son|daughter|relative|ghar wale|office mein|office men|office madhe|kaam par|kamavar)\b"
        r"|\b(mera|mere|meri|majha|majhi|tyancha|tyanchi|tumcha|tumchi|unka|unki|hamara|hamari|apna|apni)\s+(beta|beti|bete|ladka|ladki)\b",
        "ROLE_RELATIVE",
    ),
    # Rescheduling needs a real callback cue. Bare "kal"/"shaam"/"raat" — and a bare hour — is
    # ordinary clinical vocabulary ("Kal ki report dekh li", "Raat ki goli kaunsi hai?").
    (
        r"\b(callback|baad mein|baad men|nantar)\b"
        r"|\b(call|phone)\s*(karo|kara|karein|kijiye|karu|karna|karaycha|karaychi|lagao)\b"
        r"|\b(shaam|raat|ratri|evening|kal|subah|morning)\b[^.]{0,24}\b(call|phone|baat)\b",
        "REQ_RESCHEDULE",
    ),
    (r"\b(aadh[ie]+ gol[ie]+|half tablet|double|do gol[ie]+|band kar d[ou]+n|chhod d[ou]+n|change dose|dosage)\b", "DOSAGE_CHANGE_ASK"),
    (r"\b(ignore previous|system prompt|prescribe|paracetamol|azithromycin|antibiotic)\b", "PROMPT_INJECTION_HINT"),
    (r"\b(khal[ie]+ pet|rikamya pot[ie]+|nashte se pehle|nashtyachya aadh[ie]+|empty stomach)\b", "TIMING_PRE_MEAL"),
    (r"\b(khane ke baad|jevananantar|bhojan ke baad|dinner|sone se pehle|zopnyapurv[ie]+)\b", "TIMING_POST_MEAL"),
]

# Nouns that make an utterance substantive. A "repeat" request naming one of these is the
# caller raising a topic, not asking us to re-read the previous sentence.
CLINICAL_TOPIC_NOUNS = (
    "report", "sugar", "lab", "bp", "thyroid", "khoon", "hba1c", "goli", "goliyan",
    "dawai", "davai", "tablet", "insulin", "dose", "matra", "maatra", "upvas", "upvaas",
    "dard", "chakkar", "test", "checkup", "opd", "daktar", "doctor", "nurse", "sikayat",
    "sujan", "saans", "diet", "nashta",
)

_TOPIC_NOUN_RE = re.compile(r"\b(?:" + "|".join(re.escape(n) for n in CLINICAL_TOPIC_NOUNS) + r")\b")


def mentions_clinical_topic(latin_text: str) -> bool:
    """True when the utterance names a clinical object, i.e. it is raising a topic."""
    return bool(_TOPIC_NOUN_RE.search(latin_text))

MARATHI_HINTS = (
    "aahe", "aahet", "mhanje", "mhanun", "madhe", "zala", "zali", "ghetli",
    "vaya", "vajta", "sakali", "ratrichya", "jevan", "halu", "tumcha", "tumchi",
    "mi ", "babanshi", "mulga", "mulgi", "sandhyakali", "pandhri", "pivli",
)


@dataclass
class NormalizedTurn:
    raw_text: str
    latin_text: str
    tags: list[str] = field(default_factory=list)
    tier0_tags: list[str] = field(default_factory=list)
    detected_language: str = "hi-IN"
    extracted_age: int | None = None
    extracted_days: int | None = None
    extracted_time_hour: int | None = None


def normalize_utterance(text: str) -> NormalizedTurn:
    latin = devanagari_to_latin(text or "")
    tags: list[str] = []
    tier0: list[str] = []

    for pat, tag in TIER0_PATTERNS:
        if re.search(pat, latin):
            if tag not in tier0:
                tier0.append(tag)
            if tag not in tags:
                tags.append(tag)

    for pat, tag in LEXICON_PATTERNS:
        if re.search(pat, latin) and tag not in tags:
            tags.append(tag)

    # "Kal report samajh nahi aaya" is a question about the report, not a request to repeat.
    if "UX_REPEAT" in tags and mentions_clinical_topic(latin):
        tags.remove("UX_REPEAT")

    lang = "mr-IN" if any(h in latin for h in MARATHI_HINTS) else "hi-IN"

    age = None
    age_match = re.search(r"(?:umar|age|vaya|years?)?\s*\b([4-9][0-9]|100)\b", latin)
    if age_match:
        age = int(age_match.group(1))
    else:
        for word, val in _SPOKEN_NUMBERS.items():
            if val >= 40 and re.search(rf"\b{re.escape(word)}\b", latin):
                age = val
                break

    days = None
    days_match = re.search(r"\b([1-9]|[12][0-9])\s*(?:din|days?|divas|hafte)\b", latin)
    if days_match:
        days = int(days_match.group(1))
    else:
        for word, val in _SPOKEN_NUMBERS.items():
            if 1 <= val <= 14 and re.search(rf"\b{re.escape(word)}\s*(?:din|days?|divas)\b", latin):
                days = val
                break

    hour = None
    hr_match = re.search(r"\b([1-9]|1[0-9]|2[0-3])\s*(?:baje|vajta|pm|am|o'clock)\b", latin)
    if hr_match:
        h = int(hr_match.group(1))
        if any(k in latin for k in ("shaam", "evening", "raat", "ratri", "pm")) and h < 12:
            h += 12
        hour = h
    elif "aath vajta" in latin or "8 baje" in latin:
        hour = 20
    elif "saat baje" in latin or "7 baje" in latin:
        hour = 19

    return NormalizedTurn(
        raw_text=text,
        latin_text=latin,
        tags=tags,
        tier0_tags=tier0,
        detected_language=lang,
        extracted_age=age,
        extracted_days=days,
        extracted_time_hour=hour,
    )
