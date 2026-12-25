
import re


class HotelEntityExtractor:
    """
    Extracts structured hotel information from normalised text.

    Supported entities:
    - Available room count
    - Room price and currency
    - Check-in and check-out times
    """

    NEPALI_NUMBER_WORDS = {
        "एक": 1,
        "एउटा": 1,
        "दुई": 2,
        "तीन": 3,
        "चार": 4,
        "पाँच": 5,
        "पाच": 5,
        "छ": 6,
        "सात": 7,
        "आठ": 8,
        "नौ": 9,
        "दस": 10,
        "दश": 10,
    }

    ENGLISH_NUMBER_WORDS = {
        "one": 1,
        "two": 2,
        "three": 3,
        "four": 4,
        "five": 5,
    }

    
    def extract_available_rooms(self, text):
        """Extract a room count from Nepali or English text."""

        if not isinstance(text, str):
            return None

        normalized = " ".join(text.casefold().split())

        # Support a standalone number when answering the room-count
        # clarification, e.g. "2" or "२".
        if re.fullmatch(r"\d+", normalized):
            count = int(normalized)
            return count if count > 0 else None

        # Numeric room counts: 2 rooms, २ कोठा, 2 वटा कोठा.
        numeric_pattern = (
            r"(?<!\w)(\d+)\s*"
            r"(?:(?:वटा)\s*)?"
            r"(?:rooms?|कोठा|रूम|रुम)"
        )

        match = re.search(numeric_pattern, normalized)

        if match:
            count = int(match.group(1))
            return count if count > 0 else None

        # Nepali number words.
        for word, number in self.NEPALI_NUMBER_WORDS.items():
            pattern = (
                rf"(?<!\w){re.escape(word)}"
                rf"\s*(?:वटा\s*)?"
                rf"(?:कोठा|रूम|रुम)"
            )

            if re.search(pattern, normalized):
                return number

        # English number words.
        for word, number in self.ENGLISH_NUMBER_WORDS.items():
            if re.search(rf"\b{word}\s+rooms?\b", normalized):
                return number

        return None


    def extract_price(self, text):
        """Extract price amount and currency."""

        if not isinstance(text, str):
            return {
                "quoted_price_per_room_per_night": None,
                "currency": None,
            }

        normalized = " ".join(text.casefold().split())

        currency = None

        if re.search(
            r"\bnpr\b|\brs\.?(?=\s|$)|रु|रुपैयाँ|रूपैयाँ",
            normalized,
        ):
            currency = "NPR"

        elif re.search(r"\busd\b|\$|\bdollars?\b", normalized):
            currency = "USD"

        elif re.search(r"\binr\b|₹", normalized):
            currency = "INR"

        # A standalone number can be a direct answer to a price question.
        standalone_number = re.fullmatch(
            r"\d[\d,]*(?:\.\d+)?",
            normalized,
        )

        # Require price-related context when numbers appear in a sentence.
        price_context = re.search(
            r"\b(price|cost|costs|rate|rates|night|nightly|per)\b"
            r"|रु|रुपैयाँ|रूपैयाँ|सय",
            normalized,
        )

        amount = None

        if standalone_number or currency or price_context:
            match = re.search(
                r"(?<!\d)(\d[\d,]*(?:\.\d+)?)",
                normalized,
            )

            if match:
                amount = match.group(1).replace(",", "")

            # Handle expressions such as 25 सय.
            multiplier_match = re.search(
                r"(\d+)\s*सय",
                normalized,
            )

            if multiplier_match:
                amount = str(
                    int(multiplier_match.group(1)) * 100
                )

        return {
            "quoted_price_per_room_per_night": amount,
            "currency": currency,
        }


    def _parse_time(self, match):
        """Convert a matched time to HH:MM."""

        hour = int(match.group(1))
        minute = int(match.group(2) or 0)
        period = (match.group(3) or "").replace(".", "")

        if minute > 59:
            return None

        if period:
            if not 1 <= hour <= 12:
                return None

            if period == "pm" and hour != 12:
                hour += 12

            elif period == "am" and hour == 12:
                hour = 0

        elif not 0 <= hour <= 23:
            return None

        return f"{hour:02d}:{minute:02d}"

    def extract_times(self, text):
        """Extract labelled check-in and check-out times."""

        if not isinstance(text, str):
            text = ""

        normalized = " ".join(text.casefold().split())

        time_pattern = (
            r"(?<!\d)(\d{1,2})"
            r"(?::([0-5]\d))?\s*"
            r"(a\.?m\.?|p\.?m\.?)?"
            r"(?!\d)"
        )

        labels = {
            "check_in_time": r"check[\s-]*in|चेक[\s-]*इन",
            "check_out_time": r"check[\s-]*out|चेक[\s-]*आउट",
        }

        result = {
            "check_in_time": None,
            "check_out_time": None,
        }

        for field, label_pattern in labels.items():
            label_match = re.search(label_pattern, normalized)

            if not label_match:
                continue

            following_text = normalized[
                label_match.end():label_match.end() + 45
            ]

            time_match = re.search(time_pattern, following_text)

            if time_match:
                result[field] = self._parse_time(time_match)

        return result
