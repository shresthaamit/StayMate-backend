
from enquiries.calling.response_processing.normalizer import (
    HotelTextNormalizer,
)
from enquiries.calling.response_processing.intent_classifier import (
    HotelIntentClassifier,
)
from enquiries.calling.response_processing.entity_extractor import (
    HotelEntityExtractor,
)
from enquiries.calling.response_processing.response_validator import (
    HotelResponseValidator,
)


class HotelResponseProcessor:
    """
    Coordinates hotel response processing.

    Processing pipeline:
    1. Normalise the hotel response.
    2. Classify the response intent.
    3. Extract relevant hotel information.
    4. Validate the extracted information.
    5. Return structured response data.
    """

    def __init__(self):
        self.normalizer = HotelTextNormalizer()
        self.intent_classifier = HotelIntentClassifier()
        self.entity_extractor = HotelEntityExtractor()
        self.validator = HotelResponseValidator()

    def process_response(self, question_key, text):
        """
        Process a hotel response for a specific question.

        Supported questions:
        - availability
        - price
        - breakfast
        - airport_pickup
        - check_in_out
        """

        if not isinstance(text, str) or not text.strip():
            return self._empty_result("unknown", "unclear")

        # Step 1: Normalise the response.
        if question_key == "availability":
            normalized_text = (
                self.normalizer.normalize_availability(text)
            )
        else:
            normalized_text = self.normalizer.normalize(text)

        # Step 2: Classify the response.
        intent = self.intent_classifier.classify(normalized_text)

        # Step 3: Prepare the structured result.
        result = {
            "availability": None,
            "available_rooms": None,
            "quoted_price_per_room_per_night": None,
            "currency": None,
            "breakfast_included": None,
            "airport_pickup_available": None,
            "check_in_time": None,
            "check_out_time": None,
            "response_status": "unclear",
            "intent": intent,
        }

        validation_intent = intent

        # Step 4: Extract information based on the question.

        if question_key == "availability":

            # Extract a room count independently of intent.
            # This supports clarification replies such as "2".
            result["available_rooms"] = (
                self.entity_extractor.extract_available_rooms(
                    normalized_text
                )
            )

            if intent == "positive":
                result["availability"] = True

            elif intent == "negative":
                result["availability"] = False

        elif question_key == "price":

            price_data = self.entity_extractor.extract_price(
                normalized_text
            )

            result.update(price_data)

            # A recognised price is an informational answer.
            if (
                price_data["quoted_price_per_room_per_night"]
                is not None
            ):
                intent = "informational"
                result["intent"] = intent
                validation_intent = "positive"

        elif question_key == "breakfast":

            if intent == "positive":
                result["breakfast_included"] = True

            elif intent == "negative":
                result["breakfast_included"] = False

        elif question_key == "airport_pickup":

            if intent == "positive":
                result["airport_pickup_available"] = True

            elif intent == "negative":
                result["airport_pickup_available"] = False

        elif question_key == "check_in_out":

            time_data = self.entity_extractor.extract_times(
                normalized_text
            )

            result.update(time_data)

            # Recognised check-in or check-out times are
            # informational answers.
            if (
                time_data["check_in_time"]
                or time_data["check_out_time"]
            ):
                intent = "informational"
                result["intent"] = intent
                validation_intent = "positive"

        else:
            result["response_status"] = "unknown"
            return result

        # Step 5: Validate the extracted information.
        result["response_status"] = self.validator.validate(
            question_key,
            result,
            validation_intent,
        )

        return result

    def _empty_result(self, status, intent):
        """Return a consistent empty response structure."""

        return {
            "availability": None,
            "available_rooms": None,
            "quoted_price_per_room_per_night": None,
            "currency": None,
            "breakfast_included": None,
            "airport_pickup_available": None,
            "check_in_time": None,
            "check_out_time": None,
            "response_status": status,
            "intent": intent,
        }
