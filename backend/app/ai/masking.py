"""Remove personal data before text is sent to the AI (FR-15, PDPA).

Names from our database are never added to the prompt in the first place; this file removes personal
data that residents type inside the complaint itself.
"""

import re

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
# Malaysian IC number: 6 digits - 2 digits - 4 digits (dashes optional)
_IC = re.compile(r"\b\d{6}-?\d{2}-?\d{4}\b")
# Malaysian phone numbers: 01x-xxx xxxx, 01x-xxxx xxxx, +60 1x..., 03-xxxx xxxx
_PHONE = re.compile(r"(?<!\d)(\+?6?0)[\s-]?\d{1,2}[\s-]?\d{3,4}[\s-]?\d{4}(?!\d)")


def mask_personal_data(text: str) -> str:
    text = _EMAIL.sub("[EMAIL]", text)
    text = _IC.sub("[IC]", text)  # before phone, so an IC number is not read as a phone number
    text = _PHONE.sub("[PHONE]", text)
    return text
