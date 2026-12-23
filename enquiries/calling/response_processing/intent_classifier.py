
import re


class HotelIntentClassifier:
    """
    Classifies hotel responses into positive, negative,
    uncertain, or unclear answers.

    This class does not extract room counts or prices.
    """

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
    )

    POSITIVE_TERMS = (
        "yes",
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
    )

    def classify(self, text):
        """
        Return positive, negative, uncertain, or unclear.
        """

        if not isinstance(text, str):
            return "unclear"

        normalized = " ".join(text.casefold().split())

        if not normalized:
            return "unclear"

        # Uncertainty takes priority.
        if any(term in normalized for term in self.UNKNOWN_TERMS):
            return "uncertain"

        # Explicit negative responses take priority over positive words.
        if any(term in normalized for term in self.NEGATIVE_TERMS):
            return "negative"

        if re.search(r"\bno\b", normalized):
            return "negative"

        if any(term in normalized for term in self.POSITIVE_TERMS):
            return "positive"

        if re.fullmatch(r"हो[।.!?]*", normalized):
            return "positive"

        return "unclear"
