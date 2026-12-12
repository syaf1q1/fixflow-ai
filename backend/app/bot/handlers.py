"""What the bot does with each Telegram update (Day 2). Messages are in Malay and English.

Fixed messages live here, in code. The bot never sends AI text unless it is an auto-reply with a quoted
house rule, or a reply that staff approved (docs/WORKFLOWS.md, section 2).
"""

from typing import Any

# Mock guardhouse number for the demo. Replace with the condo's real number in a real deployment.
GUARDHOUSE_PHONE = "03-0000 0000"

MESSAGES = {
    "welcome": (
        "Selamat datang ke FixFlow. Sila hantar nombor unit dan kod pendaftaran anda, contoh: A-12-03 482913\n"
        "Welcome to FixFlow. Please send your unit number and registration code, e.g. A-12-03 482913"
    ),
    "not_registered": (
        "Anda belum berdaftar. Taip /start untuk mendaftar.\n"
        "You are not registered yet. Type /start to register."
    ),
    "received": (
        "Aduan anda telah diterima: {ticket}. Pejabat pengurusan akan mengemas kini anda di sini.\n"
        "Your complaint has been received: {ticket}. The management office will update you here."
    ),
    "emergency": (
        "KECEMASAN {ticket}: pejabat telah dimaklumkan. Hubungi pondok pengawal sekarang: {phone}\n"
        "EMERGENCY {ticket}: the office has been told. Call the guardhouse now: {phone}"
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
        "Permohonan ubah suai. Sila hantar: kerja, nama syarikat kontraktor, tarikh mula, tarikh tamat, bilangan pekerja.\n"
        "Renovation application. Please send: the work, contractor company name, start date, end date, number of workers."
    ),
    "renovate_received": (
        "Permohonan {ticket} diterima dan akan disemak oleh pengurusan.\n"
        "Application {ticket} received. The management will review it."
    ),
    "too_many": (
        "Terlalu banyak mesej. Sila cuba sebentar lagi.\n"
        "Too many messages. Please try again in a moment."
    ),
}


def ticket_no(complaint_id: int) -> str:
    return f"FF-{complaint_id:06d}"


async def handle_update(update: dict[str, Any]) -> None:
    # TODO (Day 2):
    #   message = update.get("message") or {}; telegram_user_id = message["from"]["id"]
    #   1. rate limit per telegram_user_id (Redis)                         -> MESSAGES["too_many"]
    #   2. "/start" or a registration reply                                -> register (code used once only)
    #   3. unregistered user, anything else                                -> MESSAGES["not_registered"]
    #   4. "/status"                                                       -> this resident's tickets only
    #   5. "/staff FF-000123"                                              -> only the resident's OWN auto-replied
    #                                                                         ticket; status -> open; "sent_to_staff"
    #   6. "/renovate"                                                     -> ask the questions, check dates with
    #                                                                         app.renovation.check_renovation, save,
    #                                                                         status waiting_approval
    #   7. text (max 2,000 characters)                                     -> save complaint, start AI workflow
    #                                                                         (the workflow sends the reply/ack)
    #   8. photo (JPEG/PNG, max 5 MB)                                       -> attach to the latest complaint
    raise NotImplementedError
