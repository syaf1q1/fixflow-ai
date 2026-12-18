"""Plain words instead of /commands (FR-50), so residents can type or SPEAK normally (a voice note is turned into text
first, app/ai/voice.py). "my tickets" works like /status, "berapa yuran saya" like /fees, "cancel BK-000012" like
/cancel BK-000012. Bookings in plain words go to the AI booking assistant (bookings.looks_like_booking).

Code rules, not AI: fast, free and tested. To stay safe they are strict:
- an emergency is never turned into a command (it must reach the emergency reply);
- a message that describes a problem ("my water bill is wrong", "guardhouse not answering") stays a complaint;
- only short messages are read as a question (a long message is a complaint or a booking).
Anything not recognised is handled exactly as before.
"""

import re

from app.ai.rules import find_emergencies

MAX_WORDS = 10  # longer messages are complaints, not commands

_ = re.IGNORECASE
_PROBLEM = re.compile(
    r"\b(wrong|salah|silap|error|too high|terlalu|mahal|overcharged?|broken|rosak|leak\w*|bocor|not working|tak jalan|"
    r"tak berfungsi|problem|masalah|kotor|dirty|noisy|bising|smell\w*|bau|not answer\w*|no answer|tak angkat|"
    r"tak jawab|cannot|can't|tak boleh|damaged?|pecah|stuck|tersekat|flood\w*|banjir|still|masih)\b", _)
_STOP = re.compile(r"^(stop|berhenti|tak jadi|tak payah|cancel chat|batal sembang|exit|keluar)$", _)
_HELP = re.compile(r"^(hi|hello|helo|hai|hey|salam|assalamualaikum|assalamu'?alaikum|help|bantuan|menu|"
                   r"what can you do|apa (yang )?(boleh|awak boleh) (buat|dibuat)|start|mula)$", _)
_CANCEL = re.compile(r"\b(cancel|batal|batalkan)\b.*?\b(BK)-?0*(\d{1,9})\b", _)
_STAFF = re.compile(r"\b(talk|speak|want|need|nak|mahu|hantar|send|refer|pass)\b.{0,40}"
                    r"\b(staff?|person|human|orang|manusia|officer|pegawai|pejabat|office)\b.*?\b(FF)-?0*(\d{1,9})\b"
                    r"|\b(FF)-?0*(\d{1,9})\b.{0,40}\b(to|kepada|kat)\s+(staff?|a person|orang|pegawai|pejabat|office)\b", _)
_BOOKINGS = re.compile(r"\b(my|saya|aku)\b.{0,20}\b(bookings?|tempahan|reservations?)\b"
                       r"|\b(bookings?|tempahan)\s+(saya|aku|mine)\b|\bcancel (my )?booking\b|\bbatal tempahan\b", _)
_STATUS = re.compile(r"\b(my|saya|aku)\b.{0,20}\b(tickets?|complaints?|reports?|aduan)\b"
                     r"|\b(tiket|aduan|laporan)\s+(saya|aku)\b|^status\b|\bstatus (of )?(my|aduan|tiket)\b", _)
_FEES = re.compile(r"\b(my|saya|aku)\b.{0,20}\b(fees?|yuran|bills?|bil|balance|baki|outstanding|tunggakan|hutang)\b"
                   r"|\b(fees?|yuran|bil|baki|tunggakan|hutang)\s+(saya|aku)\b"
                   r"|\bhow much\b.{0,25}\b(owe|pay|fees?|outstanding|maintenance)\b"
                   r"|\bberapa\b.{0,25}\b(yuran|bil|bayar|hutang|tunggakan)\b|^(fees?|yuran|baki|tunggakan)$", _)
_CONTACT_WHO = re.compile(r"\b(guard\w*|pengawal|security|sekuriti|office|pejabat|management|pengurusan|jmb)\b", _)
_CONTACT_ASK = re.compile(r"\b(contact|hubungi|call|telefon|phone|nombor|number|no tel|email|e-mel|hours|waktu|"
                          r"buka|open)\b", _)
_ANNOUNCEMENTS = re.compile(r"\b(announcements?|pengumuman|notices?|makluman|any news|ada berita|berita terkini)\b", _)
_ASKING = re.compile(r"\?|\b(boleh|can|could|may|kebenaran|permission|allowed|dibenarkan|benarkan|is it ok)\b", _)
_PHONE = re.compile(r"\b(link|share|connect|sambung|kongsi|hubung\w*)\b.*\b(phone|telefon|nombor|number|no)\b", _)
_RENOVATE = re.compile(r"\b(renovat\w*|ubahsuai|ubah suai)\b", _)


def to_command(message_text: str) -> str | None:
    """The /command a plain message means, or None (then it is handled as before: booking, feedback or complaint)."""
    words = message_text.strip()
    plain = re.sub(r"[\s?!.,]+$", "", words).strip()
    if not plain or plain.startswith("/") or find_emergencies(words):
        return None
    if _STOP.match(plain):
        return "/stop"
    if _HELP.match(plain):
        return "/help"
    found = _CANCEL.search(words)  # explicit booking number: clear enough even in a longer message
    if found:
        return f"/cancel BK-{int(found.group(3)):06d}"
    found = _STAFF.search(words)
    if found:
        number = found.group(4) or found.group(6)
        return f"/staff FF-{int(number):06d}"
    if len(plain.split()) > MAX_WORDS or _PROBLEM.search(words):
        return None
    if _BOOKINGS.search(plain):
        return "/bookings"
    if _STATUS.search(plain):
        return "/status"
    if _FEES.search(plain):
        return "/fees"
    if _PHONE.search(plain):  # FR-47: a resident registered by code links their profile (name, email)
        return "/phone"
    if _CONTACT_WHO.search(plain) and _CONTACT_ASK.search(plain):
        return "/contact"
    if _ANNOUNCEMENTS.search(plain):
        return "/announcements"
    if _RENOVATE.search(plain) and not _ASKING.search(words):  # "can I renovate on Sunday?" is a rules question
        return "/renovate"
    return None
