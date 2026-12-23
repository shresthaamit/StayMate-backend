
import re


class HotelTextNormalizer:
    """
    Normalises English and Nepali hotel responses.

    Handles:
    - Whitespace and case normalisation.
    - Nepali digit conversion.
    - Known Whisper transcription variations.

    This class does not classify intent or extract hotel information.
    """

    NEPALI_DIGITS = str.maketrans(
        "०१२३४५६७८९",
        "0123456789",
    )

    # Only exact, known transcription variants belong here.
    NEPALI_TOKEN_CORRECTIONS = {
        "उपलब्द": "उपलब्ध",
        "उपलबध": "उपलब्ध",
        "एवड़ा": "एउटा",
        "एवटा": "एउटा",
        "एउट": "एउटा",
    }

    def normalize(self, text):
        """
        Standardise text without changing its meaning.
        """

        if not isinstance(text, str):
            return ""

        text = text.translate(self.NEPALI_DIGITS)
        text = text.casefold().strip()

        return " ".join(text.split())

    def normalize_availability(self, text):
        """
        Apply known Nepali transcription corrections
        for room availability responses.
        """

        normalized = self.normalize(text)

        if not normalized:
            return ""

        tokens = normalized.split()

        corrected_tokens = [
            self.NEPALI_TOKEN_CORRECTIONS.get(token, token)
            for token in tokens
        ]

        normalized = " ".join(corrected_tokens)

        # Handle the specific Whisper variant "छा"
        # without replacing characters inside unrelated words.
        normalized = re.sub(
            r"(?<!\S)छा(?=\s|[।,.!?]|$)",
            "छ",
            normalized,
        )

        return normalized
