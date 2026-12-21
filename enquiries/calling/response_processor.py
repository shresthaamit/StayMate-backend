
import re


class HotelResponseProcessor:
    """
    Interprets text responses from hotel conversations.

    Supports basic English and Nepali rule-based extraction.
    This processor does not process audio or use an external AI model.
    """

    NEPALI_DIGITS = str.maketrans(
        "०१२३४५६७८९",
        "0123456789",
    )
    NEPALI_NUMBER_WORDS = {
        "एक": 1,
        "दुई": 2,
        "तीन": 3,
        "चार": 4,
        "पाँच": 5,
        "पाच": 5,
        "छ": 6,
        "सात": 7,
        "आठ": 8,
        "नौ": 9,
        "दश": 10,
        "दस": 10,
    }

    UNKNOWN_TERMS = (
        "not sure",
        "don't know",
        "do not know",
        "unknown",
        "uncertain",
        "cannot confirm",
        "can't confirm",
        "पक्का छैन",
        "थाहा छैन",
        "निश्चित छैन",
        "पुष्टि गर्न सक्दैन",
        "confirm गर्न सक्दैन",
        "confirm गर्न सक्दैनौँ",
        "confirm गर्न सक्दैनौं",
        "गर्न सक्दैनौँ",
        "गर्न सक्दैनौं",
    )

    NEGATIVE_TERMS = (
        "not available",
        "unavailable",
        "no rooms",
        "don't have",
        "do not have",
        "not included",
        "not provide",
        "don't provide",
        "do not provide",
        "छैन",
        "हुँदैन",
        "उपलब्ध छैन",
        "समावेश छैन",
        "दिँदैन",
        "गर्दैन",
    )

    POSITIVE_TERMS = (
        "available",
        "we have",
        "included",
        "provide",
        "provided",
        "उपलब्ध छ",
        "समावेश छ",
        "दिन्छ",
        "गर्छ",
        "हुन्छ",
        "खाली छ",
        "खाली छन्",
        "कोठा खाली",
    )

    def normalize(self, text):
        """Normalize text and convert Nepali digits."""

        if not isinstance(text, str):
            return ""

        return " ".join(
            text.translate(self.NEPALI_DIGITS)
            .strip()
            .casefold()
            .split()
        )

    def detect_answer(self, text):
        """Detect a clear positive or negative answer."""

        normalized = self.normalize(text)

        if not normalized:
            return None

        if any(term in normalized for term in self.UNKNOWN_TERMS):
            return None

        # Negative phrases take priority.
        if any(term in normalized for term in self.NEGATIVE_TERMS):
            return False

        if re.search(r"\bno\b", normalized):
            return False

        if any(term in normalized for term in self.POSITIVE_TERMS):
            return True

        if re.search(r"\byes\b", normalized):
            return True

        # Match standalone Nepali "छ", not arbitrary substrings.
        if re.search(r"(?<!\w)छ(?!\w)", normalized):
            return True

        return None
    def detect_availability_answer(self, text):
        """Detect clear room availability responses without accepting unrelated text."""

        normalized = self.normalize(text)

        if not normalized:
            return None

        if any(term in normalized for term in self.UNKNOWN_TERMS):
            return None

        # Explicit negative answers take priority.
        if any(term in normalized for term in self.NEGATIVE_TERMS):
            return False

        if re.search(r"\bno\b", normalized):
            return False

        if re.search(r"(?<!\w)होइन(?!\w)", normalized):
            return False

        # Accept "हो" only when it is the complete answer.
        if re.fullmatch(r"\s*हो[।.!?]*\s*", normalized):
            return True

        # Explicit positive availability statements.
        positive_patterns = (
            r"\bavailable\b",
            r"\bwe have\b",
            r"\brooms?\s+available\b",
            r"कोठा\s*उपलब्ध",
            r"कोठा\s*खाली",
            r"खाली\s*(?:छ|छन्)",
            r"कोठा\s*छ",
        )

        if any(re.search(pattern, normalized) for pattern in positive_patterns):
            return True

        return None

    def extract_price(self, text):
        """Extract numeric prices and recognized currencies independently."""

        normalized = self.normalize(text)

        # Detect currency independently of the price amount.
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

        # Extract the numeric amount, if provided.
        match = re.search(
            r"(?<!\d)(\d[\d,]*(?:\.\d+)?)",
            normalized,
        )

        amount = None

        if match:
            amount = match.group(1).replace(",", "")

            # Handle Nepali price expressions such as 25 सय.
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

    def extract_available_rooms(self, text):
        """Extract room counts from English and Nepali responses."""

        normalized = self.normalize(text)

        # First, look for numeric room counts with room-related words.
        match = re.search(
            r"(?<!\w)(\d+)\s*(?:(?:वटा)\s*)?(?:rooms?|कोठा)",
            normalized,
        )

        if match:
            return int(match.group(1))

        # Then, look for Nepali number words with room-related words.
        for word, number in self.NEPALI_NUMBER_WORDS.items():
            pattern = (
                rf"{re.escape(word)}\s*(?:वटा\s*)?(?:कोठा)"
            )

            if re.search(pattern, normalized):
                return number

        # A short clarification may contain only a number, e.g. "2" or "२".
        if re.fullmatch(r"\d+", normalized):
            room_count = int(normalized)

            if room_count > 0:
                return room_count

        return None

    def _parse_time(self, match):
        """Convert a matched time to HH:MM format."""

        hour = int(match.group(1))
        minute = int(match.group(2) or 0)
        period = (match.group(3) or "").replace(".", "")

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
        """
        Extract times associated with check-in and check-out labels.

        Returns times in HH:MM format.
        Avoids treating unrelated numbers as times.
        """

        normalized = self.normalize(text)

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

            # Only inspect the text shortly after the relevant label.
            following_text = normalized[
                label_match.end():label_match.end() + 45
            ]

            time_match = re.search(time_pattern, following_text)

            if time_match:
                result[field] = self._parse_time(time_match)

        return result

    def process_response(self, question_key, text):
        """
        Interpret a hotel response based on the question asked.

        Supported keys:
        availability, price, breakfast, airport_pickup,
        check_in_out.
        """

        normalized = self.normalize(text)

        result = {
            "question_key": question_key,
            "raw_response": text if isinstance(text, str) else "",
            "response_status": "unclear",
        }

        # Initialise the expected fields before checking the response.
        if question_key == "availability":
            result["availability"] = None
            result["available_rooms"] = None

        elif question_key == "price":
            result["quoted_price_per_room_per_night"] = None
            result["currency"] = None

        elif question_key == "breakfast":
            result["breakfast_included"] = None

        elif question_key == "airport_pickup":
            result["airport_pickup"] = None

        elif question_key == "check_in_out":
            result["check_in_time"] = None
            result["check_out_time"] = None

        if not normalized:
            result["response_status"] = "unknown"
            return result

        if any(term in normalized for term in self.UNKNOWN_TERMS):
            result["response_status"] = "unknown"
            return result

        if question_key == "availability":
            availability = self.detect_availability_answer(text)

            result["availability"] = availability
            result["available_rooms"] = self.extract_available_rooms(text)

            if availability is not None:
                result["response_status"] = "complete"

        elif question_key == "price":
            price_data = self.extract_price(text)
            result.update(price_data)

            if price_data["quoted_price_per_room_per_night"] is not None:
                result["response_status"] = (
                    "complete"
                    if price_data["currency"] is not None
                    else "partial"
                )

        elif question_key == "breakfast":
            result["breakfast_included"] = self.detect_answer(text)

            if result["breakfast_included"] is not None:
                result["response_status"] = "complete"

        elif question_key == "airport_pickup":
            result["airport_pickup"] = self.detect_answer(text)

            if result["airport_pickup"] is not None:
                result["response_status"] = "complete"

        elif question_key == "check_in_out":
            result.update(self.extract_times(text))

            if result["check_in_time"] and result["check_out_time"]:
                result["response_status"] = "complete"

            elif result["check_in_time"] or result["check_out_time"]:
                result["response_status"] = "partial"

        else:
            result["response_status"] = "unknown"

        return result
