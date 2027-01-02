
from django.db import transaction
from django.utils import timezone

from enquiries.models import HotelCall

from .providers import get_call_provider
from enquiries.calling.response_processing.processor import (
    HotelResponseProcessor,
)


def execute_hotel_call(call):
    """
    Execute a hotel call through its configured provider.
    """
    provider = get_call_provider(call.mode)
    return provider.execute(call)


def process_hotel_response(question_key, response_text):
    """
    Convert a hotel's text response into structured data.
    """
    processor = HotelResponseProcessor()

    return processor.process_response(
        question_key=question_key,
        text=response_text,
    )


@transaction.atomic
def process_and_store_hotel_response(
    call,
    question_key,
    response_text,
):
    """
    Process a hotel's text response and persist the result.

    Merge clarification responses without losing previous answers.
    """
    locked_call = HotelCall.objects.select_for_update().get(
        pk=call.pk
    )

    if not isinstance(response_text, str) or not response_text.strip():
        raise ValueError("Hotel response cannot be empty.")

    cleaned_response = response_text.strip()

    processed_result = process_hotel_response(
        question_key=question_key,
        response_text=cleaned_response,
    )

    response_data = (
        dict(locked_call.response_data)
        if isinstance(locked_call.response_data, dict)
        else {}
    )

    # Safely retrieve all previously stored answers.
    stored_answers = response_data.get("answers", {})
    answers = (
        dict(stored_answers)
        if isinstance(stored_answers, dict)
        else {}
    )

    stored_answer_status = response_data.get("answer_status", {})
    answer_status = (
        dict(stored_answer_status)
        if isinstance(stored_answer_status, dict)
        else {}
    )

    previous_answer = answers.get(question_key, {})
    if not isinstance(previous_answer, dict):
        previous_answer = {}

    # Start with previously collected information.
    merged_answer = dict(previous_answer)

    metadata_keys = {
        "question_key",
        "response_status",
        "raw_response",
     
    }

    # Merge only fields supplied by the latest response.
    # Preserve meaningful False values.
    for key, value in processed_result.items():
        if key not in metadata_keys and value is not None:
            merged_answer[key] = value

    # Preserve the history of all responses to this question.
    stored_history = previous_answer.get("response_history", [])
    response_history = (
        list(stored_history)
        if isinstance(stored_history, list)
        else []
    )

    # Include the first response when migrating from the old format.
    if not response_history and previous_answer.get("raw_response"):
        response_history.append(previous_answer["raw_response"])

    response_history.append(cleaned_response)

    merged_answer["question_key"] = question_key
    merged_answer["raw_response"] = cleaned_response
    merged_answer["response_history"] = response_history

    # Recalculate status using the combined answer.
    if question_key == "availability":
        availability = merged_answer.get("availability")
        available_rooms = merged_answer.get("available_rooms")

        if availability is False:
            response_status = "complete"

        elif availability is True and available_rooms is not None:
            response_status = "complete"

        elif availability is True or available_rooms is not None:
            response_status = "partial"

        else:
            response_status = processed_result.get(
                "response_status",
                "unknown",
            )

    elif question_key == "price":
        amount = merged_answer.get(
            "quoted_price_per_room_per_night"
        )
        currency = merged_answer.get("currency")

        if amount is not None and currency is not None:
            response_status = "complete"
        elif amount is not None or currency is not None:
            response_status = "partial"
        else:
            response_status = processed_result.get(
                "response_status", "unknown"
            )

    elif question_key in ("breakfast", "airport_pickup"):
        field = (
        "breakfast_included"
        if question_key == "breakfast"
        else "airport_pickup_available"
    )

        response_status = (
            "complete"
            if merged_answer.get(field) is not None
            else processed_result.get("response_status", "unknown")
        )

    elif question_key == "check_in_out":
        check_in = merged_answer.get("check_in_time")
        check_out = merged_answer.get("check_out_time")

        if check_in and check_out:
            response_status = "complete"
        elif check_in or check_out:
            response_status = "partial"
        else:
            response_status = processed_result.get(
                "response_status", "unknown"
            )

    else:
        response_status = processed_result.get(
            "response_status", "unknown"
        )

    merged_answer["response_status"] = response_status
    # Preserve the informational intent for completed price answers.
    if (
        question_key == "price"
        and response_status == "complete"
        and merged_answer.get(
            "quoted_price_per_room_per_night"
        ) is not None
    ):
        merged_answer["intent"] = "informational"

    # Save the merged answer without removing other questions.
    answers[question_key] = merged_answer
    answer_status[question_key] = response_status

    response_data["answers"] = answers
    response_data["answer_status"] = answer_status

    # Keep extracted information available at the top level.
    for key, value in merged_answer.items():
        if key not in {
            "question_key",
            "response_status",
            "raw_response",
            "response_history",
        }:
            response_data[key] = value

    # Preserve existing transcript entries.
    transcript = (
        list(locked_call.transcript)
        if isinstance(locked_call.transcript, list)
        else []
    )

    transcript.append({
        "role": "hotel",
        "message": cleaned_response,
        "timestamp": timezone.now().isoformat(),
    })

    locked_call.transcript = transcript
    locked_call.response_data = response_data

    locked_call.save(
        update_fields=[
            "transcript",
            "response_data",
            "updated_at",
        ]
    )

    return locked_call
