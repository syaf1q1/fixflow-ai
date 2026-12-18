"""FR-51: staff updates reach a Mandarin or Tamil resident with the same translated copy as the bot's own replies."""

import asyncio

from app.bot import resident_language


def test_staff_update_gets_the_residents_language(monkeypatch):
    monkeypatch.setattr(resident_language, "_language", lambda chat: {1: "zh", 2: "ta", 3: None, 4: "ms"}[chat])
    monkeypatch.setattr(resident_language.translate, "with_translation", lambda m, lang: f"{m}\n\n🌐 [{lang}]")
    run = asyncio.run
    assert run(resident_language.for_resident(1, "Electrician tomorrow.")) == "Electrician tomorrow.\n\n🌐 [zh]"
    assert run(resident_language.for_resident(2, "Electrician tomorrow.")).endswith("[ta]")
    assert run(resident_language.for_resident(3, "Electrician tomorrow.")) == "Electrician tomorrow."  # Malay/English
    assert run(resident_language.for_resident(4, "Electrician tomorrow.")) == "Electrician tomorrow."
    assert run(resident_language.for_resident(None, "x")) == "x"  # logged by staff: no chat
