"""
Household messages: what each home hears and sees.

Channels: voice call (IVR), SMS / WhatsApp text, the meter's own display, and
a receipt after the event. English and Hindi are written here. Gujarati and
other languages should be written by native speakers on the team, then added
to TEMPLATES; never machine-translate a message people must act on.
"""
from __future__ import annotations

from typing import Dict, Optional

from fg import config as C

STAGE_WORDS = {
    "en": {s.number: s.plain_words for s in C.STAGES},
    "hi": {
        1: "एक छोटा एसी (लगभग 1 टन तक), पंखे, लाइट, टीवी और फ्रिज",
        2: "कूलर, फ्रिज, पंखे, लाइट, टीवी, और थोड़ी देर के लिए कोई एक भारी उपकरण",
        3: "कूलर, फ्रिज, पंखे, लाइट और टीवी",
        4: "फ्रिज, पंखे, लाइट, टीवी और फ़ोन चार्जिंग",
    },
}

TEMPLATES = {
    "en": {
        "notice": ("Tomorrow {start} to {end}, power on your street is limited to Lifeline Stage {stage} "
                   "({limit} kW). You can run: {words}. Switch off other heavy appliances. "
                   "Run your water pump or washing machine before {sun_end} to earn Rs {bonus}."),
        "reminder": "LIFELINE Stage {stage}: {limit} kW from {start} to {end}. {words}.",
        "over": "Over your Lifeline limit. Power returns in {minutes} minutes. Switch off a heavy appliance.",
        "receipt": "Thank you. You gave up {kwh} kWh and earned Rs {inr}. No home in your colony lost power.",
        "receipt_untouched": "Last evening's shortage did not affect your home. No home in your colony lost power.",
        "receipt_tripped": ("Your meter went over the Lifeline limit {times} last evening, so there is no "
                            "rebate this time. Next time switch off one heavy appliance and earn Rs 3 per unit saved."),
        "sun_hours": "Sun Hours tomorrow {start} to {end}: cheap clean power. Run pumps, washing and charging then.",
    },
    "hi": {
        "notice": ("कल {start} से {end} तक आपकी गली में बिजली लाइफ़लाइन स्टेज {stage} ({limit} किलोवाट) तक सीमित रहेगी। "
                   "आप चला सकते हैं: {words}। बाकी भारी उपकरण बंद रखें। "
                   "पानी की मोटर या वॉशिंग मशीन {sun_end} से पहले चलाएँ और {bonus} रुपये कमाएँ।"),
        "reminder": "लाइफ़लाइन स्टेज {stage}: {start} से {end} तक {limit} किलोवाट। {words}।",
        "over": "आप सीमा से ऊपर हैं। बिजली {minutes} मिनट में लौटेगी। कोई भारी उपकरण बंद करें।",
        "receipt": "धन्यवाद। आपने {kwh} यूनिट बचाईं और {inr} रुपये कमाए। आपकी कॉलोनी में किसी का घर अँधेरे में नहीं रहा।",
        "receipt_untouched": "कल शाम की कमी से आपके घर पर कोई असर नहीं पड़ा। आपकी कॉलोनी में किसी का घर अँधेरे में नहीं रहा।",
        "receipt_tripped": ("कल शाम आपका मीटर {trips} बार लाइफ़लाइन सीमा से ऊपर गया, इसलिए इस बार कोई छूट नहीं मिलेगी। "
                            "अगली बार कोई एक भारी उपकरण बंद रखें और हर बचाई यूनिट पर 3 रुपये कमाएँ।"),
        "sun_hours": "कल {start} से {end} तक सूरज के घंटे: सस्ती, साफ़ बिजली। मोटर, कपड़े धोना और चार्जिंग तभी करें।",
    },
}


def stage_notice(stage: int, start: str, end: str, lang: str = "en", sun_end: str = "17:00", bonus: int = 5) -> str:
    st = C.STAGES[stage - 1]
    return TEMPLATES[lang]["notice"].format(start=start, end=end, stage=stage, limit=st.limit_kw,
                                            words=STAGE_WORDS[lang][stage], sun_end=sun_end, bonus=bonus)


def reminder(stage: int, start: str, end: str, lang: str = "en") -> str:
    st = C.STAGES[stage - 1]
    words = STAGE_WORDS[lang][stage]
    if lang == "en":                     # the words start a sentence after the times
        words = words[0].upper() + words[1:]
    return TEMPLATES[lang]["reminder"].format(stage=stage, limit=st.limit_kw, start=start, end=end, words=words)


def meter_display(stage: Optional[int], over: bool = False, minutes_left: int = 0) -> str:
    """Short strings that fit a meter LCD (16 characters a line)."""
    if over:
        return f"OVER LIMIT|ON IN {minutes_left:>2} MIN"
    if stage is None:
        return "NORMAL SUPPLY"
    return f"LIFELINE S{stage}|LIMIT {C.STAGES[stage - 1].limit_kw:.1f} KW"


def receipt(kwh: float, inr: float, lang: str = "en", trips: int = 0) -> str:
    if trips > 0:
        return TEMPLATES[lang]["receipt_tripped"].format(trips=trips, times="once" if trips == 1 else f"{trips} times")
    if kwh < 0.05:
        return TEMPLATES[lang]["receipt_untouched"]
    return TEMPLATES[lang]["receipt"].format(kwh=round(kwh, 1), inr=int(round(inr)))


def sun_hours_message(start: str, end: str, lang: str = "en") -> str:
    return TEMPLATES[lang]["sun_hours"].format(start=start, end=end)


def examples() -> Dict[str, str]:
    return {
        "notice_en": stage_notice(2, "19:00", "21:00"),
        "notice_hi": stage_notice(2, "19:00", "21:00", "hi"),
        "reminder_en": reminder(2, "19:00", "21:00"),
        "meter_display": meter_display(2),
        "meter_over": meter_display(2, over=True, minutes_left=5),
        "receipt_en": receipt(1.6, 4.8),
        "receipt_untouched_hi": receipt(0.0, 0.0, "hi"),
        "sun_hours_en": sun_hours_message("11:00", "14:00"),
    }
