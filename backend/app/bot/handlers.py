"""What the bot does with each Telegram update. Messages are in Malay and English.

Fixed messages live here, in code. The bot never sends AI text unless it is an auto-reply with a quoted
house rule, or a reply that staff approved (docs/WORKFLOWS.md, section 2).
"""

import asyncio
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text

from app.ai.rules import find_emergencies
from app import bookings
from app.ai.workflow import process_complaint
from app.audit import audit
from app.bot.telegram_api import FileTooLarge, download_file, send_message, send_typing
from app.config import load_settings
from app.db import get_engine
from app.feedback import parse_feedback, record_feedback
from app.photos import delete_photo, image_type, save_photo
from app.ratelimit import check_message, codes_blocked, record_wrong_code
from app.renovation import check_renovation
from app.security.codes import code_matches
from app.sla import sla_due

# Mock guardhouse number for the demo. Replace with the condo's real number in a real deployment.
GUARDHOUSE_PHONE = "03-0000 0000"

MESSAGES = {
    "welcome": (
        "Selamat datang ke FixFlow. Sila hantar nombor unit dan kod pendaftaran anda, contoh: A-12-03 K7QM-3XPA\n"
        "Welcome to FixFlow. Please send your unit number and registration code, e.g. A-12-03 K7QM-3XPA"
    ),
    "registered": (
        "Pendaftaran berjaya untuk unit {unit}. Taip aduan anda bila-bila masa.\n"
        "Registration complete for unit {unit}. Type your complaint any time."
    ),
    "wrong_code": (
        "Nombor unit atau kod tidak betul, atau kod sudah digunakan. Semak slip dari pejabat pengurusan.\n"
        "The unit number or code is wrong, or the code was already used. Check the slip from the management office."
    ),
    "already_registered": (
        "Anda sudah berdaftar untuk unit {unit}. Taip aduan anda, atau /status untuk tiket anda.\n"
        "You are already registered for unit {unit}. Type your complaint, or /status for your tickets."
    ),
    "not_registered": (
        "Anda belum berdaftar. Hantar nombor unit dan kod anda, contoh: A-12-03 K7QM-3XPA\n"
        "You are not registered yet. Send your unit number and code, e.g. A-12-03 K7QM-3XPA"
    ),
    "received": (
        "Aduan anda telah diterima: {ticket}. Pejabat pengurusan akan mengemas kini anda di sini.\n"
        "Your complaint has been received: {ticket}. The management office will update you here."
    ),
    "linked": (
        "Masalah ini sudah dilaporkan oleh penduduk lain: {main}. Aduan anda ({ticket}) telah digabungkan dengannya, "
        "dan anda akan menerima kemas kini yang sama di sini.\n"
        "This problem was already reported by other residents: {main}. Your report ({ticket}) was added to it, "
        "and you will get the same updates here."
    ),
    "unlinked": (
        "Pejabat mendapati aduan {ticket} ialah masalah yang berlainan, jadi ia kini tiket tersendiri.\n"
        "The office found that {ticket} is a different problem, so it is now a ticket of its own."
    ),
    "emergency": (
        "KECEMASAN {ticket}: pejabat telah dimaklumkan. Hubungi pondok pengawal sekarang: {phone}\n"
        "EMERGENCY {ticket}: the office has been told. Call the guardhouse now: {phone}"
    ),
    "decision": (
        "Jawapan pengurusan untuk {ticket} / Management reply for {ticket}:\n\n{reply}"
    ),
    "assigned": (
        "Kontraktor {company} telah dilantik untuk {ticket}. Kami akan maklumkan bila kerja bermula.\n"
        "{company} has been assigned to {ticket}. We will tell you when the work starts."
    ),
    "job_in_progress": (
        "Kerja untuk {ticket} sedang dijalankan oleh {company}.\n"
        "{company} has started work on {ticket}."
    ),
    "job_done": (
        "{company} telah menyiapkan kerja untuk {ticket}. Pejabat akan memeriksa dan menutup tiket.\n"
        "{company} has finished the work on {ticket}. The office will check it and close the ticket."
    ),
    "closed": (
        "Tiket {ticket} telah ditutup oleh pejabat pengurusan. / Ticket {ticket} has been closed by the management office."
    ),
    # FR-33: asked after "closed"; the answer is handled by app/feedback.py
    "ask_feedback": (
        "Adakah masalah ini sudah selesai? Balas 1 = Ya, selesai / 2 = Belum selesai.\n"
        "Is the problem fixed? Reply 1 = Yes, fixed / 2 = Not fixed. "
        "You can add what is wrong, e.g. \"2 air masih bocor\"."
    ),
    "feedback_fixed": (
        "Terima kasih! Maklum balas anda untuk {ticket} telah direkodkan.\n"
        "Thank you! Your feedback for {ticket} has been saved."
    ),
    "feedback_reopened": (
        "Maaf, masalah belum selesai. {ticket} telah dibuka semula dan pejabat pengurusan akan menyusul.\n"
        "Sorry it is not fixed. {ticket} has been reopened and the management office will follow up."
    ),
    "feedback_already_open": (
        "{ticket} sudah dibuka semula. Anda akan menerima kemas kini di sini.\n"
        "{ticket} is already open again. You will get the updates here."
    ),
    "feedback_limit": (
        "Maaf, masalah {ticket} masih belum selesai. Pejabat pengurusan akan menghubungi anda.\n"
        "Sorry, {ticket} is still not fixed. The management office will contact you."
    ),
    "auto_reply_footer": (
        "Bukan jawapan yang anda perlukan? Taip /staff {ticket}\n"
        "Not what you need? Type /staff {ticket} to reach the office."
    ),
    "sent_to_staff": (
        "{ticket} telah dihantar kepada staf pejabat.\n"
        "{ticket} has been sent to the office staff."
    ),
    "renovate_start": (
        "Permohonan ubah suai (kontraktor anda sendiri). Salin mesej di bawah, isi, dan hantar semula dalam SATU mesej.\n"
        "Renovation application (your own contractor). Copy the message below, fill it in, and send it back as ONE message.\n\n"
        "/renovate\n"
        "Kerja / Work: \n"
        "Kontraktor / Contractor: \n"
        "Mula / Start: DD/MM/YYYY\n"
        "Tamat / End: DD/MM/YYYY\n"
        "Pekerja / Workers: "
    ),
    "renovate_missing": (
        "Permohonan belum lengkap. Sila isi: {fields}. Taip /renovate untuk borang.\n"
        "The application is not complete. Please fill in: {fields}. Type /renovate for the form."
    ),
    "renovate_too_long": (
        "Terlalu panjang: kerja maksimum 1000 aksara, kontraktor maksimum 150.\n"
        "Too long: work at most 1,000 characters, contractor at most 150."
    ),
    "renovate_problems": (
        "Permohonan belum dihantar. Sila betulkan dan hantar semula:\n"
        "The application was not sent. Please fix this and send it again:\n{problems}"
    ),
    "renovate_received": (
        "Permohonan {number} diterima ({start} hingga/to {end}) dan akan disemak oleh pengurusan.\n"
        "Application {number} received ({start} to {end}). The management will review it."
    ),
    "renovate_approved": (
        "Permohonan {number} DILULUSKAN. Nombor permit: {permit}\n"
        "Application {number} APPROVED. Permit number: {permit}\n\n"
        "- Waktu kerja / Working hours: Isnin-Jumaat / Mon-Fri 9am-5pm, Sabtu / Sat 9am-1pm. "
        "Tiada kerja pada Ahad dan cuti umum / No work on Sundays and public holidays (Rule 1.1)\n"
        "- Bayar deposit RM 1,000 di pejabat pengurusan sebelum kerja bermula / "
        "Pay the RM 1,000 refundable deposit at the management office before work starts (Rule 1.3)\n"
        "- Pekerja tunjuk nombor permit di pondok pengawal setiap hari / "
        "Workers show the permit number at the guardhouse every day (Rule 1.4)\n"
        "- Sisa binaan dibungkus dan dibuang oleh kontraktor / "
        "Debris must be bagged and removed by your contractor (Rule 1.6)"
    ),
    "renovate_rejected": (
        "Permohonan {number} tidak diluluskan. / Application {number} was not approved.\n\n{reason}"
    ),
    "renovate_completed": (
        "Pemeriksaan untuk {number} selesai. Kawasan bersama telah diperiksa. / "
        "The inspection for {number} is done: the common areas were checked."
    ),
    "renovate_refund": (
        "Deposit untuk {number} akan dipulangkan. Sila hubungi pejabat pengurusan. / "
        "The deposit for {number} will be refunded. Please contact the management office."
    ),
    "staff_usage": (
        "Taip /staff dengan nombor tiket, contoh: /staff FF-000123\n"
        "Type /staff with the ticket number, e.g. /staff FF-000123"
    ),
    "ticket_not_found": (
        "Tiket {ticket} tidak dijumpai dalam tiket anda. Taip /status untuk senarai.\n"
        "Ticket {ticket} is not one of your tickets. Type /status for the list."
    ),
    "already_with_staff": (
        "{ticket} sudah bersama staf pejabat. Taip /status untuk melihat kemajuan.\n"
        "{ticket} is already with the office staff. Type /status to see its progress."
    ),
    "help": (
        "Taip aduan anda dalam satu mesej. Arahan: /status (tiket anda), /staff FF-000123, /renovate, "
        "/book (tempah kemudahan), /bookings\n"
        "Type your complaint in one message. Commands: /status (your tickets), /staff FF-000123, /renovate, "
        "/book (book a facility), /bookings"
    ),
    "text_only": (
        "Sila taip aduan anda sebagai teks, atau hantar gambar dengan keterangan.\n"
        "Please type your complaint as text, or send a photo with a caption."
    ),
    "photo_added": (
        "Gambar ditambah pada {ticket}.\n"
        "Photo added to {ticket}."
    ),
    "photo_needs_text": (
        "Sila hantar gambar bersama keterangan masalah (caption), atau taip aduan dahulu dan hantar gambar dalam masa 30 minit.\n"
        "Please send the photo with a caption describing the problem, or type the complaint first and send the photo within 30 minutes."
    ),
    "photo_too_big": (
        "Gambar terlalu besar (maksimum 5 MB).\n"
        "The photo is too big (maximum 5 MB)."
    ),
    "photo_bad_type": (
        "Hanya gambar JPEG atau PNG diterima.\n"
        "Only JPEG or PNG photos are accepted."
    ),
    "send_as_photo": (
        "Sila hantar gambar sebagai 'Photo', bukan 'File'.\n"
        "Please send the picture as a 'Photo', not as a 'File'."
    ),
    "too_long": (
        "Mesej terlalu panjang (maksimum {limit} aksara). Sila ringkaskan.\n"
        "Message too long (maximum {limit} characters). Please shorten it."
    ),
    "no_tickets": (
        "Anda belum ada tiket. Taip aduan anda untuk membuat satu.\n"
        "You have no tickets yet. Type your complaint to make one."
    ),
    "status_header": "Tiket anda / Your tickets (unit {unit}):",
    "too_many": (
        "Terlalu banyak mesej. Sila tunggu satu minit dan cuba lagi.\n"
        "Too many messages. Please wait one minute and try again."
    ),
    "too_many_codes": (
        "Terlalu banyak kod salah. Sila cuba lagi selepas satu jam, atau hubungi pejabat pengurusan.\n"
        "Too many wrong codes. Please try again after one hour, or contact the management office."
    ),
}

# "A-12-03 K7QM-3XPA", also accepts "A-12-03,K7QM-3XPA", "a-12-3 k7qm3xpa" or "A-12-03 K7QM 3XPA"
_REGISTRATION = re.compile(
    r"^\s*([A-Za-z])\s*-\s*(\d{1,2})\s*-\s*(\d{1,2})\s*[\s,;]\s*([A-Za-z0-9]{4})[\s-]?([A-Za-z0-9]{4})\s*$"
)

# What residents see for each status in /status (Malay / English).
STATUS_LABELS = {
    "new": "Diterima / Received",
    "not_sorted": "Diterima / Received",
    "auto_replied": "Dijawab / Answered",
    "open": "Dengan pejabat / With the office",
    "waiting_approval": "Menunggu kelulusan / Waiting for approval",
    "approved": "Diluluskan / Approved",
    "rejected": "Ditolak / Rejected",
    "assigned": "Kontraktor dilantik / Contractor assigned",
    "in_progress": "Sedang dibaiki / Being fixed",
    "done": "Siap / Done",
    "closed": "Ditutup / Closed",
    "linked": "Digabung / Joined",
}
STATUS_LIMIT = 5  # newest tickets shown by /status
PHOTO_ATTACH_MINUTES = 30  # a photo without a caption joins the resident's complaint from the last 30 minutes
MALAYSIA_TIME = timezone(timedelta(hours=8))  # the database stores UTC; residents read Malaysia time
UTC_TIME = timezone.utc

# /staff FF-000123  (also "/staff ff123")
_STAFF = re.compile(r"^/staff(?:@\w+)?\s+FF-?0*(\d{1,9})\s*$", re.IGNORECASE)

# Renovation form: label words in Malay or English -> field name
RENOVATION_FIELDS = {
    "work": ("kerja", "work"),
    "contractor": ("kontraktor", "contractor"),
    "start": ("mula", "start"),
    "end": ("tamat", "end"),
    "workers": ("pekerja", "workers"),
}
RENOVATION_LABELS = {
    "work": "Kerja / Work",
    "contractor": "Kontraktor / Contractor",
    "start": "Mula / Start",
    "end": "Tamat / End",
    "workers": "Pekerja / Workers",
}
# Plain words for the code checks in app/renovation.py
PROBLEM_TEXT = {
    "start_too_soon (Rule 1.2)": "- Mula sekurang-kurangnya 7 hari dari hari ini / Start at least 7 days from today (Rule 1.2)",
    "end_before_start": "- Tarikh tamat sebelum tarikh mula / The end date is before the start date",
    "too_long (Rule 1.5)": "- Maksimum 90 hari / At most 90 days (Rule 1.5)",
    "no_workers": "- Sekurang-kurangnya 1 pekerja / At least 1 worker",
    "too_many_workers (Rule 1.4)": "- Maksimum 10 pekerja / At most 10 workers (Rule 1.4)",
}


def ticket_no(complaint_id: int) -> str:
    return f"FF-{complaint_id:06d}"


def parse_registration(message_text: str) -> tuple[str, str] | None:
    """Returns (unit_no, code) like ("A-12-03", "K7QM3XPA"), or None if the text is not a registration."""
    match = _REGISTRATION.match(message_text)
    if not match:
        return None
    block, floor, unit, code_a, code_b = match.groups()
    return f"{block.upper()}-{int(floor):02d}-{int(unit):02d}", code_a + code_b


def find_resident(conn: Connection, telegram_user_id: int) -> dict[str, Any] | None:
    row = conn.execute(
        text(
            "SELECT r.id, r.unit_id, u.unit_no FROM residents r JOIN units u ON u.id = r.unit_id "
            "WHERE r.telegram_user_id = :t"
        ),
        {"t": telegram_user_id},
    ).mappings().first()
    return dict(row) if row else None


def register(conn: Connection, telegram_user_id: int, chat_id: int, unit_no: str, code: str) -> bool:
    """FR-01: the code must belong to this unit, be unused and not expired. It works once only."""
    unit_id = conn.execute(text("SELECT id FROM units WHERE unit_no = :u"), {"u": unit_no}).scalar()
    codes = []
    if unit_id is not None:
        codes = conn.execute(
            text(
                "SELECT id, code_hash FROM registration_codes "
                "WHERE unit_id = :u AND used_at IS NULL AND expires_at > now() FOR UPDATE"
            ),
            {"u": unit_id},
        ).all()
    match = next((row for row in codes if code_matches(code, row.code_hash)), None)
    if match is None:
        audit(conn, "resident", None, "register_failed", f"unit:{unit_no}")
        return False
    conn.execute(text("UPDATE registration_codes SET used_at = now() WHERE id = :id"), {"id": match.id})
    resident_id = conn.execute(
        text(
            "INSERT INTO residents (unit_id, telegram_user_id, telegram_chat_id) VALUES (:u, :t, :c) RETURNING id"
        ),
        {"u": unit_id, "t": telegram_user_id, "c": chat_id},
    ).scalar_one()
    audit(conn, "resident", resident_id, "registered", f"unit:{unit_no}")
    return True


def renovation_no(application_id: int) -> str:
    return f"RN-{application_id:06d}"


def send_to_staff(conn: Connection, resident: dict[str, Any], message_text: str) -> str:
    """/staff FF-000123: "the auto-reply did not help". Only the resident's OWN auto-replied ticket moves to staff."""
    match = _STAFF.match(message_text)
    if not match:
        return MESSAGES["staff_usage"]
    complaint_id = int(match.group(1))
    ticket = ticket_no(complaint_id)
    row = conn.execute(
        text("SELECT id, status, urgency FROM complaints WHERE id = :c AND resident_id = :r FOR UPDATE"),
        {"c": complaint_id, "r": resident["id"]},
    ).mappings().first()
    if row is None:  # someone else's ticket gets the same answer as a missing one (no hints)
        return MESSAGES["ticket_not_found"].format(ticket=ticket)
    if row["status"] != "auto_replied":
        return MESSAGES["already_with_staff"].format(ticket=ticket)
    conn.execute(
        text(
            "UPDATE complaints SET status = 'open', route = 'staff', sla_due_at = :due, closed_at = NULL, "
            "route_reasons = array_append(COALESCE(route_reasons, '{}'), 'Resident asked for staff (/staff)') "
            "WHERE id = :c"
        ),
        {"due": sla_due(datetime.now(UTC_TIME), row["urgency"]), "c": complaint_id},
    )
    conn.execute(
        text(
            "INSERT INTO complaint_events (complaint_id, actor_type, actor_id, event) "
            "VALUES (:c, 'resident', :r, 'sent_to_staff')"
        ),
        {"c": complaint_id, "r": resident["id"]},
    )
    audit(conn, "resident", resident["id"], "send_to_staff", f"complaint:{complaint_id}")
    return MESSAGES["sent_to_staff"].format(ticket=ticket)


def parse_date(value: str) -> date | None:
    """Accepts 05/01/2027, 5-1-2027 or 2027-01-05."""
    for pattern in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value.strip(), pattern).date()
        except ValueError:
            continue
    return None


def parse_renovation(message_text: str) -> dict[str, str]:
    """Reads the "Label: value" lines of the /renovate form. Unknown lines are ignored."""
    fields: dict[str, str] = {}
    for line in message_text.splitlines()[1:]:  # line 1 is "/renovate"
        label, colon, value = line.partition(":")
        if not colon or not value.strip():
            continue
        words = re.findall(r"[a-z]+", label.lower())
        for field, aliases in RENOVATION_FIELDS.items():
            if any(word in aliases for word in words):
                fields[field] = value.strip()
                break
    return fields


def renovation_form(message_text: str) -> str | None:
    """The form from the "/renovate" line onwards, even if the resident also copied the bot's instructions above it."""
    lines = message_text.splitlines()
    for index, line in enumerate(lines):
        if line.strip().lower().startswith("/renovate"):
            return "\n".join(lines[index:])
    return None


def apply_renovation(conn: Connection, resident: dict[str, Any], message_text: str) -> str:
    """FR-26: code checks the form and the dates (Rules 1.2, 1.4, 1.5); staff approve later on the website."""
    fields = parse_renovation(message_text)
    if not fields:
        return MESSAGES["renovate_start"]  # just "/renovate": send the form

    start = parse_date(fields.get("start", ""))
    end = parse_date(fields.get("end", ""))
    workers = int(fields["workers"]) if fields.get("workers", "").isdigit() else None
    missing = [
        RENOVATION_LABELS[name]
        for name, ok in (
            ("work", bool(fields.get("work"))),
            ("contractor", bool(fields.get("contractor"))),
            ("start", start is not None),
            ("end", end is not None),
            ("workers", workers is not None),
        )
        if not ok
    ]
    if missing:
        return MESSAGES["renovate_missing"].format(fields=", ".join(missing))
    if len(fields["work"]) > 1000 or len(fields["contractor"]) > 150:
        return MESSAGES["renovate_too_long"]

    problems = check_renovation(datetime.now(MALAYSIA_TIME).date(), start, end, workers)
    if problems:
        return MESSAGES["renovate_problems"].format(problems="\n".join(PROBLEM_TEXT.get(p, p) for p in problems))

    application_id = conn.execute(
        text(
            "INSERT INTO renovation_applications "
            "(resident_id, unit_id, work_description, contractor_company, workers, start_date, end_date, code_problems) "
            "VALUES (:r, :u, :w, :c, :n, :s, :e, '{}') RETURNING id"
        ),
        {"r": resident["id"], "u": resident["unit_id"], "w": fields["work"], "c": fields["contractor"],
         "n": workers, "s": start, "e": end},
    ).scalar_one()
    audit(conn, "resident", resident["id"], "apply_renovation", f"renovation:{application_id}")
    # TODO (Day 3): the AI writes a short summary for staff (ai_summary).
    return MESSAGES["renovate_received"].format(
        number=renovation_no(application_id), start=f"{start:%d/%m/%Y}", end=f"{end:%d/%m/%Y}"
    )


def save_complaint(conn: Connection, resident_id: int, complaint_text: str, photo_name: str | None = None) -> int:
    """FR-02: one message = one ticket. The AI workflow (Day 3) will sort it; for now it waits as "new"."""
    complaint_id = conn.execute(
        text("INSERT INTO complaints (resident_id, text, photo_path) VALUES (:r, :t, :p) RETURNING id"),
        {"r": resident_id, "t": complaint_text, "p": photo_name},
    ).scalar_one()
    conn.execute(
        text(
            "INSERT INTO complaint_events (complaint_id, actor_type, actor_id, event) "
            "VALUES (:c, 'resident', :r, 'created')"
        ),
        {"c": complaint_id, "r": resident_id},
    )
    audit(conn, "resident", resident_id, "create_complaint", f"complaint:{complaint_id}")
    return complaint_id


def attach_photo(conn: Connection, resident: dict[str, Any], photo_name: str, caption: str,
                 new_complaints: list[int] | None = None) -> tuple[str, bool]:
    """FR-03. Returns (reply, photo_used). With a caption: a new complaint. Without: added to the latest one."""
    if caption:
        limit = load_settings().max_complaint_chars
        if len(caption) > limit:
            return MESSAGES["too_long"].format(limit=limit), False
        complaint_id = save_complaint(conn, resident["id"], caption, photo_name)
        if new_complaints is not None:
            new_complaints.append(complaint_id)
        return MESSAGES["received"].format(ticket=ticket_no(complaint_id)), True

    complaint_id = conn.execute(
        text(
            "SELECT id FROM complaints WHERE resident_id = :r AND photo_path IS NULL "
            "AND created_at > now() - make_interval(mins => :m) ORDER BY created_at DESC LIMIT 1 FOR UPDATE"
        ),
        {"r": resident["id"], "m": PHOTO_ATTACH_MINUTES},
    ).scalar()
    if complaint_id is None:
        return MESSAGES["photo_needs_text"], False
    conn.execute(text("UPDATE complaints SET photo_path = :p WHERE id = :c"), {"p": photo_name, "c": complaint_id})
    conn.execute(
        text(
            "INSERT INTO complaint_events (complaint_id, actor_type, actor_id, event) "
            "VALUES (:c, 'resident', :r, 'photo_added')"
        ),
        {"c": complaint_id, "r": resident["id"]},
    )
    audit(conn, "resident", resident["id"], "add_photo", f"complaint:{complaint_id}")
    return MESSAGES["photo_added"].format(ticket=ticket_no(complaint_id)), True


def status_text(conn: Connection, resident: dict[str, Any]) -> str:
    """FR-04 / NFR-01: only this resident's own tickets (resident id from the login, never from the message)."""
    rows = conn.execute(
        text(
            "SELECT c.id, c.text, c.status, c.created_at, c.same_as, m.status AS main_status FROM complaints c "
            "LEFT JOIN complaints m ON m.id = c.same_as WHERE c.resident_id = :r "
            "ORDER BY c.created_at DESC LIMIT :n"
        ),
        {"r": resident["id"], "n": STATUS_LIMIT},
    ).mappings().all()
    if not rows:
        return MESSAGES["no_tickets"]
    lines = [MESSAGES["status_header"].format(unit=resident["unit_no"])]
    for row in rows:
        preview = row["text"] if len(row["text"]) <= 40 else row["text"][:40] + "..."
        state = STATUS_LABELS.get(row["status"], row["status"])
        if row["status"] == "linked":  # FR-30: show the progress of the ticket it was joined to
            state = f"{state} {ticket_no(row['same_as'])}: {STATUS_LABELS.get(row['main_status'], row['main_status'])}"
        lines.append(
            f"\n{ticket_no(row['id'])} - {row['created_at'].astimezone(MALAYSIA_TIME):%d/%m %H:%M}\n"
            f"{state}\n\"{preview}\""
        )
    return "\n".join(lines)


def reply_for(conn: Connection, telegram_user_id: int, chat_id: int, message_text: str,
              new_complaints: list[int] | None = None) -> str:
    """Decides the reply. Works only with the database, so it can be tested without Telegram.

    When a complaint is saved, its id is added to `new_complaints`, so the caller can run the AI workflow
    after this transaction is committed (the AI is slow, and the ticket must be saved first).
    """
    resident = find_resident(conn, telegram_user_id)

    if message_text.startswith("/start"):
        if resident:
            return MESSAGES["already_registered"].format(unit=resident["unit_no"])
        return MESSAGES["welcome"]

    if resident is None:
        parsed = parse_registration(message_text)
        if parsed is None:
            return MESSAGES["not_registered"]
        if codes_blocked(telegram_user_id):
            return MESSAGES["too_many_codes"]
        unit_no, code = parsed
        if register(conn, telegram_user_id, chat_id, unit_no, code):
            return MESSAGES["registered"].format(unit=unit_no)
        record_wrong_code(telegram_user_id)
        return MESSAGES["wrong_code"]

    if message_text.startswith("/status"):
        return status_text(conn, resident)
    if message_text.startswith("/staff"):
        return send_to_staff(conn, resident, message_text)
    if message_text.startswith("/bookings"):  # FR-42: facility bookings (app/bookings.py)
        return bookings.my_bookings(conn, resident)
    if message_text.startswith("/book"):
        return bookings.handle_book(conn, resident, message_text, parse_date)
    if message_text.startswith("/cancel"):
        return bookings.cancel(conn, resident, message_text)
    form = renovation_form(message_text)
    if form is not None:
        return apply_renovation(conn, resident, form)
    if message_text.startswith("/"):
        return MESSAGES["help"]
    if not message_text:
        return MESSAGES["text_only"]  # sticker, voice note, location...
    answer = parse_feedback(message_text)  # FR-33: "1" / "2" after a ticket was closed
    if answer is not None:
        result = record_feedback(conn, resident["id"], *answer)
        if result is not None:
            outcome, ticket_id = result
            return MESSAGES[f"feedback_{outcome}"].format(ticket=ticket_no(ticket_id))

    limit = load_settings().max_complaint_chars
    if len(message_text) > limit:
        return MESSAGES["too_long"].format(limit=limit)

    complaint_id = save_complaint(conn, resident["id"], message_text)
    if new_complaints is not None:
        new_complaints.append(complaint_id)
    return MESSAGES["received"].format(ticket=ticket_no(complaint_id))


def reply_after_ai(state: dict[str, Any], ticket: str) -> str:
    """The message for the resident once the workflow has decided (docs/WORKFLOWS.md, section 2)."""
    if state.get("status") == "linked":  # FR-30: the same problem as an open ticket
        joined = MESSAGES["linked"].format(ticket=ticket, main=ticket_no(state["same_as"]))
        if state.get("urgency") == "emergency":
            return MESSAGES["emergency"].format(ticket=ticket_no(state["same_as"]), phone=GUARDHOUSE_PHONE) + \
                "\n\n" + joined
        return joined
    if state.get("urgency") == "emergency":
        return MESSAGES["emergency"].format(ticket=ticket, phone=GUARDHOUSE_PHONE)
    if state["status"] == "auto_replied":
        # AI wording, then the exact rule text from OUR database (not from the AI), then the way to a person.
        return (f"{state['draft_reply']}\n\n📘 {state['rule_quoted']}\n\n"
                + MESSAGES["auto_reply_footer"].format(ticket=ticket))
    return MESSAGES["received"].format(ticket=ticket)  # staff and approval: fixed text only


async def run_ai_and_reply(chat_id: int, complaint_id: int, complaint_text: str) -> None:
    """Runs the AI workflow for a saved complaint and sends the result. Emergencies are answered first."""
    ticket = ticket_no(complaint_id)
    told_emergency = bool(find_emergencies(complaint_text))
    if told_emergency:  # code rules: do not make someone in danger wait for the AI
        await send_message(chat_id, MESSAGES["emergency"].format(ticket=ticket, phone=GUARDHOUSE_PHONE))
    else:
        await send_typing(chat_id)
    state = await asyncio.to_thread(process_complaint, complaint_id, complaint_text)
    if told_emergency and state.get("status") == "linked":  # the emergency number was already sent
        await send_message(chat_id, MESSAGES["linked"].format(ticket=ticket, main=ticket_no(state["same_as"])))
        return
    reply = reply_after_ai(state, ticket)
    if told_emergency and state.get("urgency") == "emergency":
        return  # already sent
    await send_message(chat_id, reply)


async def handle_photo(message: dict[str, Any], telegram_user_id: int,
                       new_complaints: list[int] | None = None) -> str:
    """Checks, downloads and saves a photo, then attaches it. Returns the reply."""
    with get_engine().begin() as conn:
        resident = find_resident(conn, telegram_user_id)
    if resident is None:
        return MESSAGES["not_registered"]

    max_bytes = load_settings().max_photo_bytes
    largest = max(message["photo"], key=lambda size: size.get("file_size", 0))  # Telegram sends several sizes
    if largest.get("file_size", 0) > max_bytes:
        return MESSAGES["photo_too_big"]
    try:
        data = await download_file(largest["file_id"], max_bytes)
    except FileTooLarge:
        return MESSAGES["photo_too_big"]
    if image_type(data) is None:
        return MESSAGES["photo_bad_type"]

    caption = (message.get("caption") or "").strip()
    photo_name = save_photo(data)
    try:
        with get_engine().begin() as conn:
            reply, used = attach_photo(conn, resident, photo_name, caption, new_complaints)
    except Exception:
        delete_photo(photo_name)  # the database did not save it, so do not keep the file
        raise
    if not used:
        delete_photo(photo_name)
    return reply


async def handle_update(update: dict[str, Any]) -> None:
    message = update.get("message")
    # Only private chats with a person (the bot cannot join groups; see BotFather /setjoingroups).
    if not message or message.get("chat", {}).get("type") != "private" or "from" not in message:
        return
    chat_id = message["chat"]["id"]
    telegram_user_id = message["from"]["id"]

    # NFR-08: checked before anything touches the database.
    decision = check_message(telegram_user_id)
    if decision == "ignore":
        return
    if decision == "warn":
        await send_message(chat_id, MESSAGES["too_many"])
        return

    new_complaints: list[int] = []
    if message.get("photo"):
        reply = await handle_photo(message, telegram_user_id, new_complaints)
        if new_complaints:  # a photo with a caption is a new complaint: let the AI sort it
            await run_ai_and_reply(chat_id, new_complaints[0], (message.get("caption") or "").strip())
        else:
            await send_message(chat_id, reply)
        return
    if message.get("document"):
        await send_message(chat_id, MESSAGES["send_as_photo"])  # files are not accepted, only photos
        return

    message_text = (message.get("text") or "").strip()

    # Database work first, in one transaction; the Telegram call happens after it is saved.
    with get_engine().begin() as conn:
        reply = reply_for(conn, telegram_user_id, chat_id, message_text, new_complaints)
    if new_complaints:  # saved and committed; now the AI decides the route and the reply
        await run_ai_and_reply(chat_id, new_complaints[0], message_text)
    else:
        await send_message(chat_id, reply)
