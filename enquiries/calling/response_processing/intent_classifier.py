
import re


class HotelIntentClassifier:
    """
    Classifies hotel responses into positive, negative,
    uncertain, or unclear answers.

    This class does not extract room counts or prices.
    """

    UNCERTAIN_TERMS = (
        "not sure",
        "don't know",
        "do not know",
        "unknown",
        "uncertain",
        "cannot confirm",
        "can't confirm",
        "might",
        "may be",
        "maybe",
        "possibly",
        "probably",
        "could have",
        "should have",
        "subject to availability",
        "let me check",
        "let me confirm",
        "checking with reception",
        "check with reception",
        "check with the manager",
        "पक्का छैन",
        "थाहा छैन",
        "निश्चित छैन",
        "पुष्टि गर्न सक्दैन",
        "गर्न सक्दैनौँ",
        "गर्न सक्दैनौं",
        "confirm गर्न सक्दैन",
        "confirm गर्न सक्दैनौँ",
        "confirm गर्न सक्दैनौं",
        "हुन सक्छ",
        "हुनसक्छ",
        "सायद",
        "बुझेर भन्छु",
        "सोधेर भन्छु",
        "पुष्टि गरेर भन्छु",
    )

    NEGATIVE_TERMS = (
        "not available",
        "unavailable",
        "no rooms",
        "fully booked",
        "fully occupied",
        "sold out",
        "don't have",
        "do not have",
        "not included",
        "not provided",
        "don't provide",
        "do not provide",
        "छैन",
        "हुँदैन",
        "उपलब्ध छैन",
        "समावेश छैन",
        "दिँदैन",
        "गर्दैन",
        "होइन",
        "मिल्दैन",
    )

    POSITIVE_TERMS = (
        "yes",
        "we have",
        "available",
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
        "मिल्छ",
    )

    def classify(self, text):
        if not isinstance(text, str):
            return "unclear"

        normalized = " ".join(text.casefold().split())

        if not normalized:
            return "unclear"

        # Uncertainty takes priority over positive language.
        if any(term in normalized for term in self.UNCERTAIN_TERMS):
            return "uncertain"

        # Explicit negative answers take priority over positive terms.
        if any(term in normalized for term in self.NEGATIVE_TERMS):
            return "negative"

        if re.search(r"\bno\b", normalized):
            return "negative"

        # Recognise clear Nepali room availability.
        if re.search(
            r"(कोठा|रूम|रुम)\s+(छ|छन्)(?:[।.!?])?$",
            normalized,
        ):
            return "positive"

        if any(term in normalized for term in self.POSITIVE_TERMS):
            return "positive"

        if re.fullmatch(r"हो[।.!?]*", normalized):
            return "positive"

        return "unclear"
