from app.ai.masking import mask_personal_data


def test_email_is_masked() -> None:
    assert mask_personal_data("Contact me at ali.test@example.com") == "Contact me at [EMAIL]"


def test_malaysian_phone_numbers_are_masked() -> None:
    for phone in ["012-345 6789", "0123456789", "+60 12-345 6789", "011-1234 5678", "03-1234 5678"]:
        masked = mask_personal_data(f"Call me at {phone} please")
        assert masked == "Call me at [PHONE] please", phone


def test_ic_number_is_masked() -> None:
    assert mask_personal_data("My IC is 900101-14-5678") == "My IC is [IC]"


def test_unit_number_and_normal_text_are_kept() -> None:
    text = "Unit A-12-03, the toilet is leaking since 2 days"
    assert mask_personal_data(text) == text
