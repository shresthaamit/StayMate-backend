
class HotelResponseValidator:
    """
    Validates extracted hotel responses.

    Determines whether an answer is:
    - complete
    - partial
    - unclear
    - unknown

    This class does not perform text normalisation,
    intent classification, or entity extraction.
    """

    VALID_STATUSES = {
        "complete",
        "partial",
        "unclear",
        "unknown",
    }

    def validate(self, question_key, data, intent="unclear"):
        """
        Validate extracted information for a hotel question.

        Args:
            question_key: The question being answered.
            data: Dictionary containing extracted information.
            intent: positive, negative, uncertain, or unclear.

        Returns:
            A response status string.
        """

        if not isinstance(data, dict):
            return "unclear"

        if intent == "uncertain":
            return "unknown"

        if intent == "unclear":
            return "unclear"

        if question_key == "availability":
            return self._validate_availability(data, intent)

        if question_key == "price":
            return self._validate_price(data)

        if question_key in ("breakfast", "airport_pickup"):
            return self._validate_boolean(data, question_key)

        if question_key == "check_in_out":
            return self._validate_times(data)

        return "unknown"

    def _validate_availability(self, data, intent):
        availability = data.get("availability")
        available_rooms = data.get("available_rooms")

        # A clear negative answer needs no room count.
        if availability is False or intent == "negative":
            return "complete"

        # A positive answer requires the number of rooms.
        if availability is True or intent == "positive":
            if (
                isinstance(available_rooms, int)
                and not isinstance(available_rooms, bool)
                and available_rooms > 0
            ):
                return "complete"

            return "partial"

        return "unclear"

    def _validate_price(self, data):
        amount = data.get("quoted_price_per_room_per_night")
        currency = data.get("currency")

        if amount is None:
            return "unclear"

        try:
            numeric_amount = float(amount)
        except (TypeError, ValueError):
            return "unclear"

        if numeric_amount <= 0:
            return "unclear"

        if currency in ("NPR", "USD", "INR"):
            return "complete"

        return "partial"

    def _validate_boolean(self, data, field):
        field_mapping = {
            "breakfast": "breakfast_included",
            "airport_pickup": "airport_pickup_available",
        }

        data_field = field_mapping.get(field, field)
        value = data.get(data_field)

        if isinstance(value, bool):
            return "complete"

        return "unclear"

    def _validate_times(self, data):
        check_in = data.get("check_in_time")
        check_out = data.get("check_out_time")

        if check_in and check_out:
            return "complete"

        if check_in or check_out:
            return "partial"

        return "unclear"
