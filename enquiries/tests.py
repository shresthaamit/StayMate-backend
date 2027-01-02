from django.test import TestCase, SimpleTestCase
from datetime import date, timedelta
from decimal import Decimal
from django.contrib.auth import get_user_model
from rest_framework import status
from rest_framework.test import APITestCase
from unittest.mock import patch
from .serializers import TravellerRequirementSerializer
from .services import resolve_hotel_contact
from .models import TravellerRequirement, HotelMatch, HotelCall

from hotels.models import (
    Organisation,
    Membership,
    Hotel,
    HotelContact,
    RoomType,
    RoomAvailability,
)

from enquiries.calling.conversation import HotelConversationEngine
from enquiries.calling.controller import HotelConversationController

from enquiries.calling.response_processing.processor import (
    HotelResponseProcessor as ModularHotelResponseProcessor,
)
from enquiries.calling.response_processing.normalizer import HotelTextNormalizer
from enquiries.calling.response_processing.intent_classifier import (
    HotelIntentClassifier,
)
from enquiries.calling.response_processing.entity_extractor import (
    HotelEntityExtractor,
)
from enquiries.calling.response_processing.response_validator import (
    HotelResponseValidator,
)

from enquiries.calling.workflow import (
    process_and_store_hotel_response,
    process_hotel_response,
)

from enquiries.calling.voice_sessions import (
    verify_voice_session_token,
    create_voice_session_token,
    VoiceSessionTokenError,
)

User = get_user_model()

class TravellerRequirementSerializerTests(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            username="requirementtest",
            email="requirementtest@example.com",
            password="TestPassword123!"
        )

        self.valid_data = {
            "country": "Nepal",
            "province": "Gandaki",
            "city": "Pokhara",
            "area": "Lakeside",
            "check_in_date": date.today() + timedelta(days=10),
            "check_out_date": date.today() + timedelta(days=12),
            "adults": 2,
            "children": 1,
            "rooms": 1,
            "min_budget_per_night": Decimal("2000.00"),
            "max_budget_per_night": Decimal("8000.00"),
            "currency": "NPR",
            "preferred_hotel_types": ["hotel"],
            "minimum_star_rating": 3,
            "required_facilities": ["breakfast"],
            "special_requests": "Airport pickup preferred.",
        }

    def test_valid_requirement_data(self):
        serializer = TravellerRequirementSerializer(
            data=self.valid_data
        )

        self.assertTrue(
            serializer.is_valid(),
            serializer.errors
        )

    def test_check_out_must_be_after_check_in(self):
        data = self.valid_data.copy()
        data["check_out_date"] = data["check_in_date"]

        serializer = TravellerRequirementSerializer(data=data)

        self.assertFalse(serializer.is_valid())
        self.assertIn("check_out_date", serializer.errors)

    def test_check_out_cannot_be_before_check_in(self):
        data = self.valid_data.copy()
        data["check_out_date"] = (
            data["check_in_date"] - timedelta(days=1)
        )

        serializer = TravellerRequirementSerializer(data=data)

        self.assertFalse(serializer.is_valid())
        self.assertIn("check_out_date", serializer.errors)

    def test_maximum_budget_cannot_be_less_than_minimum(self):
        data = self.valid_data.copy()
        data["min_budget_per_night"] = Decimal("9000.00")
        data["max_budget_per_night"] = Decimal("5000.00")

        serializer = TravellerRequirementSerializer(data=data)

        self.assertFalse(serializer.is_valid())
        self.assertIn("max_budget_per_night", serializer.errors)

    def test_equal_minimum_and_maximum_budget_is_valid(self):
        data = self.valid_data.copy()
        data["min_budget_per_night"] = Decimal("5000.00")
        data["max_budget_per_night"] = Decimal("5000.00")

        serializer = TravellerRequirementSerializer(data=data)

        self.assertTrue(
            serializer.is_valid(),
            serializer.errors
        )

    def test_partial_update_validates_against_existing_dates(self):
        requirement = TravellerRequirement.objects.create(
            user=self.user,
            country="Nepal",
            province="Gandaki",
            city="Pokhara",
            area="Lakeside",
            check_in_date=date.today() + timedelta(days=10),
            check_out_date=date.today() + timedelta(days=12),
            adults=2,
            children=0,
            rooms=1,
            currency="NPR",
        )

        serializer = TravellerRequirementSerializer(
            requirement,
            data={
                "check_out_date": date.today() + timedelta(days=5)
            },
            partial=True
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("check_out_date", serializer.errors)

    def test_partial_update_validates_against_existing_budget(self):
        requirement = TravellerRequirement.objects.create(
            user=self.user,
            country="Nepal",
            province="Gandaki",
            city="Pokhara",
            check_in_date=date.today() + timedelta(days=10),
            check_out_date=date.today() + timedelta(days=12),
            adults=2,
            children=0,
            rooms=1,
            min_budget_per_night=Decimal("3000.00"),
            max_budget_per_night=Decimal("8000.00"),
            currency="NPR",
        )

        serializer = TravellerRequirementSerializer(
            requirement,
            data={
                "min_budget_per_night": Decimal("10000.00")
            },
            partial=True
        )

        self.assertFalse(serializer.is_valid())
        self.assertIn("max_budget_per_night", serializer.errors)
class HotelMatchAPITests(APITestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            username="testowner",
            email="testowner@example.com",
            password="TestPassword123!"
        )

        self.other_user = User.objects.create_user(
            username="otheruser",
            email="otheruser@example.com",
            password="TestPassword123!"
        )

        self.organisation = Organisation.objects.create(
            name="Test Organisation",
            created_by=self.user,
            status="active"
        )

        Membership.objects.create(
            organisation=self.organisation,
            user=self.user,
            role="owner",
            is_active=True
        )

        self.hotel = Hotel.objects.create(
            organisation=self.organisation,
            name="Automated Test Hotel",
            hotel_type="hotel",
            star_rating=3,
            country="Nepal",
            province="Gandaki",
            city="Pokhara",
            area="Lakeside",
            address="Test address, Pokhara, Nepal",
            contact_phone="+9779800000000",
            status="active",
            is_verified=True,
        )

        self.room_type = RoomType.objects.create(
            hotel=self.hotel,
            name="Test Double Room",
            max_occupancy=2,
            adult_capacity=2,
            child_capacity=0,
            total_rooms=2,
            bed_type="double",
            number_of_beds=1,
            base_price_per_night=Decimal("6000.00"),
            currency="NPR",
            breakfast_included=True,
            included_services=["breakfast"],
            is_active=True,
        )

        self.requirement = TravellerRequirement.objects.create(
            user=self.user,
            country="Nepal",
            province="Gandaki",
            city="Pokhara",
            area="Lakeside",
            check_in_date=date.today() + timedelta(days=10),
            check_out_date=date.today() + timedelta(days=12),
            adults=2,
            children=0,
            rooms=1,
            max_budget_per_night=Decimal("8000.00"),
            currency="NPR",
            preferred_hotel_types=["hotel"],
            required_facilities=["breakfast"],
        )

        for day_offset in range(2):
            RoomAvailability.objects.create(
                room_type=self.room_type,
                date=self.requirement.check_in_date
                + timedelta(days=day_offset),
                available_rooms=2,
                price_per_night=Decimal("6000.00"),
                is_available=True,
            )

        self.url = (
            f"/api/enquiries/{self.requirement.id}/matches/"
        )
    

    def test_owner_can_generate_matches(self):
        self.client.force_authenticate(user=self.user)

        response = self.client.post(
            self.url,
            {},
            format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.data["requirement_id"],
            self.requirement.id
        )
        self.assertEqual(response.data["total_matches"], 1)

        self.assertEqual(
            HotelMatch.objects.filter(
                requirement=self.requirement
            ).count(),
            1
        )

    def test_repeated_generation_does_not_create_duplicates(self):
        self.client.force_authenticate(user=self.user)

        first_response = self.client.post(
            self.url,
            {},
            format="json"
        )

        second_response = self.client.post(
            self.url,
            {},
            format="json"
        )

        self.assertEqual(
            first_response.status_code,
            status.HTTP_200_OK
        )
        self.assertEqual(
            second_response.status_code,
            status.HTTP_200_OK
        )

        self.assertEqual(
            HotelMatch.objects.filter(
                requirement=self.requirement
            ).count(),
            1
        )

    def test_another_user_cannot_generate_matches(self):
        self.client.force_authenticate(user=self.other_user)

        response = self.client.post(
            self.url,
            {},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_404_NOT_FOUND
        )

    def test_unauthenticated_user_cannot_generate_matches(self):
        self.client.force_authenticate(user=None)

        response = self.client.post(
            self.url,
            {},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED
        )

    def test_stale_shortlisted_match_is_deleted(self):
        self.client.force_authenticate(user=self.user)

        response = self.client.post(
            self.url,
            {},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK
        )

        self.assertTrue(
            HotelMatch.objects.filter(
                requirement=self.requirement,
                hotel=self.hotel,
                status=HotelMatch.Status.SHORTLISTED
            ).exists()
        )

        self.hotel.status = "inactive"
        self.hotel.save()

        response = self.client.post(
            self.url,
            {},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK
        )

        self.assertFalse(
            HotelMatch.objects.filter(
                requirement=self.requirement,
                hotel=self.hotel
            ).exists()
        )

    def test_stale_call_pending_match_is_preserved(self):
        existing_match = HotelMatch.objects.create(
            requirement=self.requirement,
            hotel=self.hotel,
            matched_room_type=self.room_type,
            match_score=67,
            match_reasons=["Test match"],
            estimated_price_per_night=Decimal("6000.00"),
            currency="NPR",
            status=HotelMatch.Status.CALL_PENDING
        )

        self.hotel.status = "inactive"
        self.hotel.save()

        self.client.force_authenticate(user=self.user)

        response = self.client.post(
            self.url,
            {},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK
        )

        existing_match.refresh_from_db()

        self.assertEqual(
            existing_match.status,
            HotelMatch.Status.CALL_PENDING
        )

        self.assertTrue(
            HotelMatch.objects.filter(
                pk=existing_match.pk
            ).exists()
        )


class HotelCallAPITests(APITestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            username="callowner",
            email="callowner@example.com",
            password="TestPassword123!"
        )

        self.organisation = Organisation.objects.create(
            name="Call Test Organisation",
            created_by=self.user,
            status="active"
        )

        Membership.objects.create(
            organisation=self.organisation,
            user=self.user,
            role="owner",
            is_active=True
        )

        self.hotel = Hotel.objects.create(
            organisation=self.organisation,
            name="Call Test Hotel",
            hotel_type="hotel",
            star_rating=3,
            country="Nepal",
            province="Gandaki",
            city="Pokhara",
            area="Lakeside",
            address="Test address, Pokhara, Nepal",
            contact_phone="+9779800000000",
            status="active",
            is_verified=True,
        )

        self.room_type = RoomType.objects.create(
            hotel=self.hotel,
            name="Call Test Double Room",
            max_occupancy=2,
            adult_capacity=2,
            child_capacity=0,
            total_rooms=2,
            bed_type="double",
            number_of_beds=1,
            base_price_per_night=Decimal("6000.00"),
            currency="NPR",
            breakfast_included=True,
            included_services=["breakfast", "airport_pickup"],
            is_active=True,
        )

        self.requirement = TravellerRequirement.objects.create(
            user=self.user,
            country="Nepal",
            province="Gandaki",
            city="Pokhara",
            area="Lakeside",
            check_in_date=date.today() + timedelta(days=10),
            check_out_date=date.today() + timedelta(days=12),
            adults=2,
            children=0,
            rooms=1,
            max_budget_per_night=Decimal("8000.00"),
            currency="NPR",
            preferred_hotel_types=["hotel"],
            required_facilities=["breakfast"],
        )

        for day_offset in range(2):
            RoomAvailability.objects.create(
                room_type=self.room_type,
                date=self.requirement.check_in_date
                + timedelta(days=day_offset),
                available_rooms=2,
                price_per_night=Decimal("6000.00"),
                is_available=True,
            )

        self.match = HotelMatch.objects.create(
            requirement=self.requirement,
            hotel=self.hotel,
            matched_room_type=self.room_type,
            match_score=80,
            match_reasons=["Test match"],
            estimated_price_per_night=Decimal("6000.00"),
            currency="NPR",
            status=HotelMatch.Status.SHORTLISTED,
        )

        self.client.force_authenticate(user=self.user)

        self.calls_url = (
            f"/api/enquiries/matches/{self.match.id}/calls/"
        )

    def test_stores_hotel_response_and_transcript(self):
        call_id = self.create_call()
        call = HotelCall.objects.get(pk=call_id)

        process_and_store_hotel_response(
            call,
            "availability",
            "Yes, we have 2 rooms available."
        )

        call.refresh_from_db()

        self.assertEqual(len(call.transcript), 1)
        self.assertEqual(
            call.transcript[0]["role"],
            "hotel"
        )
        self.assertEqual(
            call.transcript[0]["message"],
            "Yes, we have 2 rooms available."
        )

        self.assertEqual(
            call.response_data["availability"],
            True
        )
        self.assertEqual(
            call.response_data["available_rooms"],
            2
        )

        self.assertEqual(
            call.response_data["answer_status"]["availability"],
            "complete"
        )

    def test_preserves_previous_answers(self):
        call_id = self.create_call()
        call = HotelCall.objects.get(pk=call_id)

        process_and_store_hotel_response(
            call,
            "availability",
            "Yes, we have 2 rooms available."
        )

        call.refresh_from_db()

        process_and_store_hotel_response(
            call,
            "breakfast",
            "Yes, breakfast is included."
        )

        call.refresh_from_db()

        self.assertEqual(len(call.transcript), 2)

        self.assertIs(
            call.response_data["availability"],
            True
        )
        self.assertIs(
            call.response_data["breakfast_included"],
            True
        )

        self.assertIn(
            "availability",
            call.response_data["answers"]
        )
        self.assertIn(
            "breakfast",
            call.response_data["answers"]
        )

    def test_merges_price_currency_clarification(self):
        call_id = self.create_call()
        call = HotelCall.objects.get(pk=call_id)

        process_and_store_hotel_response(
            call,
            "price",
            "The room costs 2500."
        )

        call.refresh_from_db()

        process_and_store_hotel_response(
            call,
            "price",
            "NPR."
        )

        call.refresh_from_db()

        answer = call.response_data["answers"]["price"]

        self.assertEqual(
            answer["quoted_price_per_room_per_night"],
            "2500"
        )
        self.assertEqual(answer["currency"], "NPR")
        self.assertEqual(answer["response_status"], "complete")
        self.assertEqual(len(answer["response_history"]), 2)


    def test_merges_availability_room_count_clarification(self):
        call_id = self.create_call()
        call = HotelCall.objects.get(pk=call_id)

        process_and_store_hotel_response(
            call,
            "availability",
            "Yes, rooms are available."
        )

        call.refresh_from_db()

        process_and_store_hotel_response(
            call,
            "availability",
            "2"
        )

        call.refresh_from_db()

        answer = call.response_data["answers"]["availability"]

        self.assertIs(answer["availability"], True)
        self.assertEqual(answer["available_rooms"], 2)
        self.assertEqual(answer["response_status"], "complete")
        self.assertEqual(len(answer["response_history"]), 2)


    def test_merges_check_in_and_check_out_clarifications(self):
        call_id = self.create_call()
        call = HotelCall.objects.get(pk=call_id)

        process_and_store_hotel_response(
            call,
            "check_in_out",
            "Check-in is at 2 PM."
        )

        call.refresh_from_db()

        process_and_store_hotel_response(
            call,
            "check_in_out",
            "Check-out is at 11 AM."
        )

        call.refresh_from_db()

        answer = call.response_data["answers"]["check_in_out"]

        self.assertEqual(answer["check_in_time"], "14:00")
        self.assertEqual(answer["check_out_time"], "11:00")
        self.assertEqual(answer["response_status"], "complete")
        self.assertEqual(len(answer["response_history"]), 2)


    def test_rejects_empty_hotel_response(self):
        call_id = self.create_call()
        call = HotelCall.objects.get(pk=call_id)

        with self.assertRaises(ValueError):
            process_and_store_hotel_response(
                call,
                "availability",
                "   "
            )

        call.refresh_from_db()

        self.assertEqual(call.transcript, [])
        self.assertEqual(call.response_data, {})
    def test_api_can_start_conversation(self):
        call_id = self.create_call()

        response = self.client.post(
            f"/api/enquiries/calls/{call_id}/conversation/start/",
            {},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["status"], "in_progress")
        self.assertEqual(response.data["current_question"], "availability")

        call = HotelCall.objects.get(pk=call_id)

        self.assertEqual(call.status, HotelCall.Status.IN_PROGRESS)
        self.assertIsNotNone(call.started_at)
        self.assertGreater(len(call.transcript), 0)

    
    def test_start_conversation_clears_stale_answers_and_resets_progress(self):
        call_id = self.create_call()

        call = HotelCall.objects.get(pk=call_id)

        call.response_data = {
            "answers": {
                "availability": {
                    "availability": True,
                    "available_rooms": 3,
                },
                "price": {
                    "quoted_price_per_room_per_night": "2500",
                    "currency": "NPR",
                },
            },
            "answer_status": {
                "availability": "complete",
                "price": "complete",
            },
            "availability": True,
            "available_rooms": 3,
            "quoted_price_per_room_per_night": "2500",
            "currency": "NPR",
            "other_metadata": "preserve me",
        }

        call.transcript = [
            {
                "role": "hotel",
                "message": "Old hotel response",
                "timestamp": "2026-12-24T10:00:00+00:00",
            }
        ]

        call.save(update_fields=["response_data", "transcript"])

        response = self.client.post(
            f"/api/enquiries/calls/{call_id}/conversation/start/",
            {},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        call.refresh_from_db()

        self.assertEqual(call.status, HotelCall.Status.IN_PROGRESS)

        self.assertEqual(
            call.response_data["answers"],
            {},
        )

        self.assertEqual(
            call.response_data["answer_status"],
            {},
        )

        self.assertNotIn("availability", call.response_data)
        self.assertNotIn("available_rooms", call.response_data)
        self.assertNotIn(
            "quoted_price_per_room_per_night",
            call.response_data,
        )

        self.assertEqual(
            call.response_data["other_metadata"],
            "preserve me",
        )

        self.assertEqual(
            call.response_data["conversation"]["current_question"],
            "availability",
        )

        self.assertEqual(
            call.response_data["conversation"]["completed_questions"],
            [],
        )

        self.assertFalse(call.response_data["conversation"]["completed"])

        self.assertNotIn(
            "Old hotel response",
            [item["message"] for item in call.transcript],
        )



    def test_api_cannot_start_conversation_twice(self):
        call_id = self.create_call()

        first_response = self.client.post(
            f"/api/enquiries/calls/{call_id}/conversation/start/",
            {},
            format="json",
        )

        second_response = self.client.post(
            f"/api/enquiries/calls/{call_id}/conversation/start/",
            {},
            format="json",
        )

        self.assertEqual(
            first_response.status_code,
            status.HTTP_200_OK,
        )
        self.assertEqual(
            second_response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_api_can_submit_hotel_response(self):
        call_id = self.create_call()

        self.client.post(
            f"/api/enquiries/calls/{call_id}/conversation/start/",
            {},
            format="json",
        )

        response = self.client.post(
            f"/api/enquiries/calls/{call_id}/conversation/respond/",
            {
                "response_text": "Yes, we have 2 rooms available."
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["status"], "in_progress")
        self.assertEqual(response.data["current_question"], "price")

        call = HotelCall.objects.get(pk=call_id)

        self.assertIs(
            call.response_data["availability"],
            True,
        )
        self.assertEqual(
            call.response_data["available_rooms"],
            2,
        )

    def test_api_returns_conversation_status(self):
        call_id = self.create_call()

        self.client.post(
            f"/api/enquiries/calls/{call_id}/conversation/start/",
            {},
            format="json",
        )

        response = self.client.get(
            f"/api/enquiries/calls/{call_id}/conversation/status/",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["call_id"], call_id)
        self.assertEqual(
            response.data["status"],
            HotelCall.Status.IN_PROGRESS,
        )
        self.assertFalse(response.data["completed"])
        self.assertEqual(
            response.data["current_question"],
            "availability",
        )
        self.assertGreater(len(response.data["transcript"]), 0)

    def test_api_rejects_empty_hotel_response(self):
        call_id = self.create_call()

        self.client.post(
            f"/api/enquiries/calls/{call_id}/conversation/start/",
            {},
            format="json",
        )

        response = self.client.post(
            f"/api/enquiries/calls/{call_id}/conversation/respond/",
            {"response_text": "   "},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_api_prevents_another_traveller_accessing_call(self):
        call_id = self.create_call()

        another_user = User.objects.create_user(
            username="anothertraveller",
            email="another@example.com",
            password="TestPassword123!",
        )

        self.client.force_authenticate(user=another_user)

        response = self.client.get(
            f"/api/enquiries/calls/{call_id}/conversation/status/",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_404_NOT_FOUND,
        )
    def create_call(self):
        response = self.client.post(
            self.calls_url,
            {},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED
        )

        return response.data["id"]

    def test_owner_can_generate_voice_session_token(self):
        call_id = self.create_call()

        response = self.client.post(
            f"/api/enquiries/calls/{call_id}/voice-session/",
            {},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["call_id"], call_id)
        self.assertEqual(response.data["token_type"], "Bearer")
        self.assertEqual(response.data["expires_in"], 300)

        token = response.data["voice_session_token"]
        payload = verify_voice_session_token(token)

        self.assertEqual(payload["purpose"], "voice_session")
        self.assertEqual(payload["call_id"], call_id)
        self.assertEqual(payload["user_id"], self.user.id)

    def authenticate_with_voice_session(self, call_id):
        call = HotelCall.objects.get(pk=call_id)
        token = create_voice_session_token(call)

        self.client.force_authenticate(user=None)
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {token}"
        )

        return token

    def test_voice_session_token_can_start_conversation(self):
        call_id = self.create_call()
        self.authenticate_with_voice_session(call_id)

        response = self.client.post(
            f"/api/enquiries/voice/calls/{call_id}/conversation/start/",
            {},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
    def test_voice_session_token_can_submit_response(self):
        call_id = self.create_call()
        self.authenticate_with_voice_session(call_id)

        start_response = self.client.post(
            f"/api/enquiries/voice/calls/{call_id}/conversation/start/",
            {},
            format="json",
        )
        self.assertEqual(start_response.status_code, status.HTTP_200_OK)

        response = self.client.post(
            f"/api/enquiries/voice/calls/{call_id}/conversation/respond/",
            {"response_text": "Yes, we have rooms available."},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_voice_session_token_can_retrieve_conversation_status(self):
        call_id = self.create_call()
        self.authenticate_with_voice_session(call_id)

        response = self.client.get(
            f"/api/enquiries/voice/calls/{call_id}/conversation/status/"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["call_id"], call_id)

    def test_voice_endpoints_reject_missing_token(self):
        call_id = self.create_call()

        self.client.force_authenticate(user=None)
        self.client.credentials()

        response = self.client.get(
            f"/api/enquiries/voice/calls/{call_id}/conversation/status/"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    def test_voice_endpoints_reject_invalid_token(self):
        call_id = self.create_call()

        self.client.force_authenticate(user=None)
        self.client.credentials(
            HTTP_AUTHORIZATION="Bearer invalid-token"
        )

        response = self.client.get(
            f"/api/enquiries/voice/calls/{call_id}/conversation/status/"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )



    def test_unauthenticated_user_cannot_generate_voice_session_token(self):
        call_id = self.create_call()

        self.client.force_authenticate(user=None)

        response = self.client.post(
            f"/api/enquiries/calls/{call_id}/voice-session/",
            {},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    def test_another_traveller_cannot_generate_voice_session_token(self):
        call_id = self.create_call()

        another_user = User.objects.create_user(
            username="voiceanother",
            email="voiceanother@example.com",
            password="TestPassword123!",
        )

        self.client.force_authenticate(user=another_user)

        response = self.client.post(
            f"/api/enquiries/calls/{call_id}/voice-session/",
            {},
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_404_NOT_FOUND,
        )
    def test_voice_token_cannot_access_another_call(self):
        first_call_id = self.create_call()

        second_hotel = Hotel.objects.create(
            organisation=self.organisation,
            name="Second Call Test Hotel",
            hotel_type="hotel",
            star_rating=3,
            country="Nepal",
            province="Gandaki",
            city="Pokhara",
            area="Lakeside",
            address="Second test address, Pokhara, Nepal",
            contact_phone="+9779800000001",
            status="active",
            is_verified=True,
        )

        second_room_type = RoomType.objects.create(
            hotel=second_hotel,
            name="Second Test Double Room",
            max_occupancy=2,
            adult_capacity=2,
            child_capacity=0,
            total_rooms=2,
            bed_type="double",
            number_of_beds=1,
            base_price_per_night=Decimal("6000.00"),
            currency="NPR",
            breakfast_included=True,
            included_services=["breakfast"],
            is_active=True,
        )

        second_match = HotelMatch.objects.create(
            requirement=self.requirement,
            hotel=second_hotel,
            matched_room_type=second_room_type,
            match_score=75,
            match_reasons=["Second test match"],
            estimated_price_per_night=Decimal("6000.00"),
            currency="NPR",
            status=HotelMatch.Status.SHORTLISTED,
        )

        second_response = self.client.post(
            f"/api/enquiries/matches/{second_match.id}/calls/",
            {},
            format="json",
        )

        self.assertEqual(
            second_response.status_code,
            status.HTTP_201_CREATED,
        )

        second_call_id = second_response.data["id"]

        self.authenticate_with_voice_session(first_call_id)

        response = self.client.get(
            f"/api/enquiries/voice/calls/{second_call_id}/conversation/status/"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_404_NOT_FOUND,
        )
    def test_expired_voice_session_token_is_rejected(self):
        call_id = self.create_call()
        call = HotelCall.objects.get(pk=call_id)

        token = create_voice_session_token(call)

        with patch(
            "enquiries.calling.voice_sessions.VOICE_SESSION_TOKEN_MAX_AGE",
            -1,
        ):
            with self.assertRaises(VoiceSessionTokenError):
                verify_voice_session_token(token)

    def test_queued_call_can_be_simulated(self):
        call_id = self.create_call()

        response = self.client.post(
            f"/api/enquiries/calls/{call_id}/simulate/",
            {},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK
        )

        self.assertEqual(
            response.data["status"],
            HotelCall.Status.COMPLETED
        )

        self.assertGreater(
            len(response.data["transcript"]),
            0
        )

        self.assertTrue(
            response.data["response_data"]["availability"]
        )

        self.assertEqual(
            response.data["response_data"][
                "quoted_price_per_room_per_night"
            ],
            "6000.00"
        )

        self.match.refresh_from_db()

        self.assertEqual(
            self.match.status,
            HotelMatch.Status.RESPONDED
        )

    def test_unavailable_room_is_recorded(self):
        RoomAvailability.objects.filter(
            room_type=self.room_type,
            date=self.requirement.check_in_date + timedelta(days=1)
        ).update(is_available=False)

        call_id = self.create_call()

        response = self.client.post(
            f"/api/enquiries/calls/{call_id}/simulate/",
            {},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK
        )

        self.assertEqual(
            response.data["status"],
            HotelCall.Status.COMPLETED
        )

        self.assertFalse(
            response.data["response_data"]["availability"]
        )

        self.match.refresh_from_db()

        self.assertEqual(
            self.match.status,
            HotelMatch.Status.UNAVAILABLE
        )

    def test_conversation_engine_generates_english_questions(self):
        self.call = HotelCall.objects.create(
            hotel_match=self.match,
            attempt_number=1,
            target_language="en",
        )

        engine = HotelConversationEngine(self.call)
        questions = engine.build_questions()

        keys = [item["key"] for item in questions]

        self.assertEqual(
            keys,
            [
                "introduction",
                "dates_and_guests",
                "availability",
                "price",
                "breakfast",
                "airport_pickup",
                "check_in_out",
            ],
        )

        self.assertIn("StayMate", questions[0]["message"])
        self.assertIn("adults", questions[1]["message"])

    def test_conversation_engine_generates_nepali_questions(self):
        self.call = HotelCall.objects.create(
            hotel_match=self.match,
            attempt_number=1,
            target_language="ne",
        )

        engine = HotelConversationEngine(self.call)
        questions = engine.build_questions()

        self.assertEqual(len(questions), 7)
        self.assertIn("नमस्कार", questions[0]["message"])
        self.assertIn("विमानस्थल", questions[5]["message"])

    def test_conversation_engine_defaults_unsupported_language_to_english(self):
        self.call = HotelCall.objects.create(
            hotel_match=self.match,
            attempt_number=1,
            target_language="fr",
        )

        engine = HotelConversationEngine(self.call)
        questions = engine.build_questions()

        self.assertEqual(engine.language, "en")
        self.assertIn("Hello", questions[0]["message"])
    def test_primary_reservation_contact_is_selected(self):
        receptionist = HotelContact.objects.create(
            hotel=self.hotel,
            name="Receptionist",
            role=HotelContact.ContactRole.RECEPTIONIST,
            phone_number="+9779800000001",
        )

        reservation = HotelContact.objects.create(
            hotel=self.hotel,
            name="Reservation Manager",
            role=HotelContact.ContactRole.RESERVATION,
            phone_number="+9779800000002",
            is_primary=True,
            preferred_language="Nepali",
        )

        result = resolve_hotel_contact(self.hotel)

        self.assertTrue(result["available"])
        self.assertEqual(result["contact_id"], reservation.id)
        self.assertEqual(result["contact_name"], "Reservation Manager")
        self.assertEqual(result["phone_number"], "+9779800000002")
        self.assertEqual(result["language"], "ne")
        self.assertEqual(result["source"], "hotel_contact")

    def test_reservation_contact_has_priority_over_receptionist(self):
        receptionist = HotelContact.objects.create(
            hotel=self.hotel,
            name="Primary Receptionist",
            role=HotelContact.ContactRole.RECEPTIONIST,
            phone_number="+9779800000001",
            is_primary=True,
        )

        reservation = HotelContact.objects.create(
            hotel=self.hotel,
            name="Reservation Staff",
            role=HotelContact.ContactRole.RESERVATION,
            phone_number="+9779800000002",
        )

        result = resolve_hotel_contact(self.hotel)

        self.assertEqual(result["contact_id"], reservation.id)

    def test_hotel_alternative_phone_is_used_when_no_contacts_exist(self):
        self.hotel.alternative_phone = "+9779800000003"
        self.hotel.preferred_language = "Nepali"
        self.hotel.save()

        result = resolve_hotel_contact(self.hotel)

        self.assertTrue(result["available"])
        self.assertEqual(
            result["phone_number"],
            "+9779800000003"
        )
        self.assertEqual(result["language"], "ne")
        self.assertEqual(
            result["source"],
            "hotel_alternative_phone"
        )

    def test_main_phone_is_used_when_alternative_is_missing(self):
        self.hotel.alternative_phone = ""
        self.hotel.save()

        result = resolve_hotel_contact(self.hotel)

        self.assertTrue(result["available"])
        self.assertEqual(
            result["phone_number"],
            self.hotel.contact_phone
        )
        self.assertEqual(
            result["source"],
            "hotel_main_phone"
        )

    def test_contact_language_falls_back_to_hotel_language(self):
        self.hotel.preferred_language = "Nepali"
        self.hotel.save()

        contact = HotelContact.objects.create(
            hotel=self.hotel,
            name="Receptionist",
            role=HotelContact.ContactRole.RECEPTIONIST,
            phone_number="+9779800000004",
            preferred_language="",
        )

        result = resolve_hotel_contact(self.hotel)

        self.assertEqual(result["contact_id"], contact.id)
        self.assertEqual(result["language"], "ne")

    def test_no_available_phone_returns_unavailable(self):
        self.hotel.contact_phone = ""
        self.hotel.alternative_phone = ""
        self.hotel.save()

        result = resolve_hotel_contact(self.hotel)

        self.assertFalse(result["available"])
        self.assertIsNone(result["phone_number"])

    def test_missing_room_type_fails_call(self):
        self.match.matched_room_type = None
        self.match.save(update_fields=["matched_room_type"])

        call_id = self.create_call()

        response = self.client.post(
            f"/api/enquiries/calls/{call_id}/simulate/",
            {},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK
        )

        self.assertEqual(
            response.data["status"],
            HotelCall.Status.FAILED
        )

        self.assertEqual(
            response.data["failure_reason"],
            "No matched room type is available."
        )

    def test_completed_call_cannot_be_simulated_twice(self):
        call_id = self.create_call()

        first_response = self.client.post(
            f"/api/enquiries/calls/{call_id}/simulate/",
            {},
            format="json"
        )

        second_response = self.client.post(
            f"/api/enquiries/calls/{call_id}/simulate/",
            {},
            format="json"
        )

        self.assertEqual(
            first_response.status_code,
            status.HTTP_200_OK
        )

        self.assertEqual(
            second_response.status_code,
            status.HTTP_400_BAD_REQUEST
        )

    def test_failed_call_can_be_retried(self):
        self.match.matched_room_type = None
        self.match.save(update_fields=["matched_room_type"])

        first_call_id = self.create_call()

        first_response = self.client.post(
            f"/api/enquiries/calls/{first_call_id}/simulate/",
            {},
            format="json"
        )

        self.assertEqual(
            first_response.data["status"],
            HotelCall.Status.FAILED
        )

        second_call_id = self.create_call()

        second_call = HotelCall.objects.get(
            pk=second_call_id
        )

        self.assertEqual(
            second_call.attempt_number,
            2
        )

        self.assertEqual(
            second_call.status,
            HotelCall.Status.QUEUED
        )

        self.assertEqual(
            HotelCall.objects.filter(
                hotel_match=self.match
            ).count(),
            2
        )
    def test_call_creation_saves_primary_reservation_contact_snapshot(self):
        # A primary receptionist should not outrank a reservation contact.
        HotelContact.objects.create(
            hotel=self.hotel,
            name="Primary Receptionist",
            role=HotelContact.ContactRole.RECEPTIONIST,
            phone_number="+9779800000001",
            is_primary=True,
        )

        reservation = HotelContact.objects.create(
            hotel=self.hotel,
            name="Reservation Manager",
            role=HotelContact.ContactRole.RESERVATION,
            phone_number="+9779800000002",
            is_primary=False,
            preferred_language="Nepali",
        )

        response = self.client.post(
            self.calls_url,
            {},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED
        )

        call = HotelCall.objects.get(pk=response.data["id"])

        self.assertEqual(call.target_contact_id, reservation.id)
        self.assertEqual(
            call.target_contact_name,
            "Reservation Manager"
        )
        self.assertEqual(
            call.target_contact_role,
            HotelContact.ContactRole.RESERVATION
        )
        self.assertEqual(
            call.target_phone_number,
            "+9779800000002"
        )
        self.assertEqual(call.target_language, "ne")
        self.assertEqual(
            call.target_contact_source,
            "hotel_contact"
        )

        # Verify the API response also exposes the saved snapshot.
        self.assertEqual(
            response.data["target_phone_number"],
            "+9779800000002"
        )
        self.assertEqual(response.data["target_language"], "ne")

    def test_call_creation_uses_alternative_phone_when_no_contacts_exist(self):
        self.hotel.alternative_phone = "+9779800000003"
        self.hotel.preferred_language = "Nepali"
        self.hotel.save()

        response = self.client.post(
            self.calls_url,
            {},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED
        )

        call = HotelCall.objects.get(pk=response.data["id"])

        self.assertEqual(
            call.target_phone_number,
            "+9779800000003"
        )
        self.assertEqual(call.target_language, "ne")
        self.assertEqual(
            call.target_contact_source,
            "hotel_alternative_phone"
        )
        self.assertIsNone(call.target_contact_id)

    def test_call_creation_uses_main_phone_when_alternative_is_missing(self):
        self.hotel.alternative_phone = ""
        self.hotel.save()

        response = self.client.post(
            self.calls_url,
            {},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED
        )

        call = HotelCall.objects.get(pk=response.data["id"])

        self.assertEqual(
            call.target_phone_number,
            self.hotel.contact_phone
        )
        self.assertEqual(
            call.target_contact_source,
            "hotel_main_phone"
        )

    def test_call_creation_fails_when_no_phone_number_is_available(self):
        self.hotel.contact_phone = ""
        self.hotel.alternative_phone = ""
        self.hotel.save()

        response = self.client.post(
            self.calls_url,
            {},
            format="json"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST
        )

        self.assertEqual(
            HotelCall.objects.filter(
                hotel_match=self.match
            ).count(),
            0
        )

        self.match.refresh_from_db()

        self.assertEqual(
            self.match.status,
            HotelMatch.Status.SHORTLISTED
        )

    def test_controller_completes_english_conversation(self):
        call_id = self.create_call()
        call = HotelCall.objects.get(pk=call_id)

        controller = HotelConversationController(call)

        result = controller.start_conversation()
        call.refresh_from_db()

        self.assertEqual(
            result["current_question"],
            "availability"
        )

        responses = [
            ("Yes, we have 2 rooms available.", "price"),
            ("NPR 6000 per room per night.", "breakfast"),

            ("Yes, breakfast is included.", "airport_pickup"),
            ("No, we do not provide airport pickup.", "check_in_out"),
        ]

        for hotel_response, expected_question in responses:
            result = controller.handle_response(hotel_response)

            self.assertEqual(
                result["current_question"],
                expected_question
            )

        result = controller.handle_response(
            "Check-in is 2 PM and check-out is 11 AM."
        )

        call.refresh_from_db()

        self.assertTrue(result["completed"])
        self.assertEqual(
            call.status,
            HotelCall.Status.COMPLETED
        )
        self.assertTrue(
            call.response_data["conversation"]["completed"]
        )
        self.assertEqual(
            len(call.response_data["conversation"]["completed_questions"]),
            5
        )
        self.assertEqual(
            call.response_data["check_in_time"],
            "14:00"
        )
        self.assertEqual(
            call.response_data["check_out_time"],
            "11:00"
        )


    def test_controller_completes_nepali_conversation(self):
        call_id = self.create_call()
        call = HotelCall.objects.get(pk=call_id)

        call.target_language = "ne"
        call.save(update_fields=["target_language"])

        controller = HotelConversationController(call)

        result = controller.start_conversation()

        call.refresh_from_db()

        self.assertEqual(result["current_question"], "availability")
        self.assertIn("नमस्कार", str(call.transcript))

        responses = [
            ("२ वटा कोठा उपलब्ध छन्।", "price"),
            ("प्रति रात रु २,५०० पर्छ।", "breakfast"),
            ("हो, बिहानको खाना समावेश छ।", "airport_pickup"),
            ("विमानस्थल पिकअप उपलब्ध छैन।", "check_in_out"),
        ]

        for hotel_response, expected_question in responses:
            result = controller.handle_response(hotel_response)
            self.assertEqual(
                result["current_question"],
                expected_question
            )

        result = controller.handle_response(
            "Check-in २:०० PM and check-out ११:०० AM"
        )

        call.refresh_from_db()

        self.assertTrue(result["completed"])
        self.assertEqual(call.status, HotelCall.Status.COMPLETED)
        self.assertTrue(call.response_data["conversation"]["completed"])
        self.assertEqual(
            len(call.response_data["conversation"]["completed_questions"]),
            5
        )

    def test_controller_requests_clarification_for_unclear_availability(self):
        call_id = self.create_call()
        call = HotelCall.objects.get(pk=call_id)

        controller = HotelConversationController(call)
        controller.start_conversation()

        result = controller.handle_response("I am not sure.")

        call.refresh_from_db()

        self.assertFalse(result["completed"])
        self.assertEqual(result["current_question"], "availability")
        self.assertEqual(
            call.response_data["conversation"]["clarification_attempts"]["availability"],
            1
        )
        self.assertIn("assistant", str(call.transcript))

        
    def test_controller_accepts_corrected_availability_after_clarification(self):
        call_id = self.create_call()
        call = HotelCall.objects.get(pk=call_id)

        controller = HotelConversationController(call)
        controller.start_conversation()

        # First response is unclear.
        result = controller.handle_response("I am not sure.")

        self.assertEqual(result["current_question"], "availability")

        # Receptionist gives a clear answer after clarification.
        result = controller.handle_response(
            "Yes, we have 2 rooms available."
        )

        call.refresh_from_db()

        self.assertEqual(result["current_question"], "price")
        self.assertEqual(
            call.response_data["availability"],
            True
        )
        self.assertEqual(
            call.response_data["available_rooms"],
            2
        )
        self.assertEqual(
            call.response_data["conversation"]["clarification_attempts"]["availability"],
            0
        )


    def test_controller_marks_availability_for_review_after_max_clarifications(self):
        call_id = self.create_call()
        call = HotelCall.objects.get(pk=call_id)

        controller = HotelConversationController(call)
        controller.start_conversation()

        # First unclear response.
        result = controller.handle_response("I am not sure.")
        self.assertEqual(result["current_question"], "availability")

        # Second unclear response.
        result = controller.handle_response("Maybe, I don't know.")
        self.assertEqual(result["current_question"], "availability")

        # Third unclear response: no more clarification attempts.
        result = controller.handle_response("I cannot confirm.")

        call.refresh_from_db()

        self.assertEqual(result["current_question"], "price")
        self.assertFalse(result["completed"])

        self.assertEqual(
            call.response_data["conversation"]["unresolved_questions"],
            ["availability"]
        )

        self.assertEqual(
            call.response_data["answer_status"]["availability"],
            "needs_review"
        )

        self.assertEqual(
            call.response_data["conversation"]["clarification_attempts"]["availability"],
            2
        )
        self.assertEqual(
            call.response_data["answers"]["availability"]["response_status"],
            "needs_review"
        )


class TravellerResultsAPITests(APITestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            username="resultsowner",
            email="resultsowner@example.com",
            password="TestPassword123!"
        )

        self.other_user = User.objects.create_user(
            username="resultsother",
            email="resultsother@example.com",
            password="TestPassword123!"
        )

        self.organisation = Organisation.objects.create(
            name="Results Test Organisation",
            created_by=self.user,
            status="active"
        )

        Membership.objects.create(
            organisation=self.organisation,
            user=self.user,
            role="owner",
            is_active=True
        )

        self.hotel = Hotel.objects.create(
            organisation=self.organisation,
            name="Results Test Hotel",
            hotel_type="hotel",
            star_rating=3,
            country="Nepal",
            province="Gandaki",
            city="Pokhara",
            area="Lakeside",
            address="Results test address, Pokhara, Nepal",
            contact_phone="+9779800000000",
            status="active",
            is_verified=True,
        )

        self.room_type = RoomType.objects.create(
            hotel=self.hotel,
            name="Results Test Double Room",
            max_occupancy=2,
            adult_capacity=2,
            child_capacity=0,
            total_rooms=2,
            bed_type="double",
            number_of_beds=1,
            base_price_per_night=Decimal("6000.00"),
            currency="NPR",
            breakfast_included=True,
            included_services=["breakfast"],
            is_active=True,
        )

        self.requirement = TravellerRequirement.objects.create(
            user=self.user,
            country="Nepal",
            province="Gandaki",
            city="Pokhara",
            area="Lakeside",
            check_in_date=date.today() + timedelta(days=10),
            check_out_date=date.today() + timedelta(days=12),
            adults=2,
            children=0,
            rooms=1,
            max_budget_per_night=Decimal("8000.00"),
            currency="NPR",
            preferred_hotel_types=["hotel"],
            required_facilities=["breakfast"],
        )

        self.match = HotelMatch.objects.create(
            requirement=self.requirement,
            hotel=self.hotel,
            matched_room_type=self.room_type,
            match_score=80,
            match_reasons=[
                "Within budget",
                "Breakfast included"
            ],
            estimated_price_per_night=Decimal("6000.00"),
            currency="NPR",
            status=HotelMatch.Status.RESPONDED,
        )

        self.url = (
            f"/api/enquiries/{self.requirement.id}/results/"
        )

        self.client.force_authenticate(user=self.user)

    def create_comparison_match(self, name="Comparison Test Hotel"):
        hotel = Hotel.objects.create(
            organisation=self.organisation,
            name=name,
            hotel_type="resort",
            star_rating=4,
            country="Nepal",
            province="Gandaki",
            city="Pokhara",
            area="Lakeside",
            address="Comparison test address, Pokhara, Nepal",
            contact_phone="+9779800000001",
            status="active",
            is_verified=True,
        )

        room = RoomType.objects.create(
            hotel=hotel,
            name="Comparison Test Room",
            max_occupancy=2,
            adult_capacity=2,
            child_capacity=0,
            total_rooms=2,
            bed_type="double",
            number_of_beds=1,
            base_price_per_night=Decimal("4500.00"),
            currency="NPR",
            breakfast_included=False,
            included_services=[],
            is_active=True,
        )

        return HotelMatch.objects.create(
            requirement=self.requirement,
            hotel=hotel,
            matched_room_type=room,
            match_score=90,
            match_reasons=["Comparison test match"],
            estimated_price_per_night=Decimal("4500.00"),
            currency="NPR",
            status=HotelMatch.Status.RESPONDED,
        )
    def test_owner_can_compare_two_hotels(self):
        second_match = self.create_comparison_match()

        response = self.client.get(
            f"/api/enquiries/{self.requirement.id}/compare/",
            {"match_ids": f"{self.match.id},{second_match.id}"}
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["total_compared"], 2)
        self.assertEqual(len(response.data["results"]), 2)

    def test_comparison_preserves_selected_order(self):
        second_match = self.create_comparison_match()

        response = self.client.get(
            f"/api/enquiries/{self.requirement.id}/compare/",
            {"match_ids": f"{second_match.id},{self.match.id}"}
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            [item["id"] for item in response.data["results"]],
            [second_match.id, self.match.id]
        )

    def test_comparison_requires_at_least_two_matches(self):
        response = self.client.get(
            f"/api/enquiries/{self.requirement.id}/compare/",
            {"match_ids": str(self.match.id)}
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_comparison_allows_maximum_four_matches(self):
        second = self.create_comparison_match("Comparison Hotel 2")
        third = self.create_comparison_match("Comparison Hotel 3")
        fourth = self.create_comparison_match("Comparison Hotel 4")

        response = self.client.get(
            f"/api/enquiries/{self.requirement.id}/compare/",
            {
                "match_ids": (
                    f"{self.match.id},{second.id},"
                    f"{third.id},{fourth.id}"
                )
            }
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["total_compared"], 4)

    def test_comparison_rejects_more_than_four_matches(self):
        second = self.create_comparison_match("Comparison Hotel 2")
        third = self.create_comparison_match("Comparison Hotel 3")
        fourth = self.create_comparison_match("Comparison Hotel 4")
        fifth = self.create_comparison_match("Comparison Hotel 5")

        response = self.client.get(
            f"/api/enquiries/{self.requirement.id}/compare/",
            {
                "match_ids": (
                    f"{self.match.id},{second.id},"
                    f"{third.id},{fourth.id},{fifth.id}"
                )
            }
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_comparison_rejects_duplicate_ids(self):
        response = self.client.get(
            f"/api/enquiries/{self.requirement.id}/compare/",
            {"match_ids": f"{self.match.id},{self.match.id}"}
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_comparison_rejects_invalid_ids(self):
        response = self.client.get(
            f"/api/enquiries/{self.requirement.id}/compare/",
            {"match_ids": "abc,xyz"}
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_comparison_rejects_match_from_another_requirement(self):
        other_requirement = TravellerRequirement.objects.create(
            user=self.other_user,
            country="Nepal",
            province="Gandaki",
            city="Pokhara",
            area="Lakeside",
            check_in_date=date.today() + timedelta(days=10),
            check_out_date=date.today() + timedelta(days=12),
            adults=2,
            children=0,
            rooms=1,
            max_budget_per_night=Decimal("8000.00"),
            currency="NPR",
            preferred_hotel_types=["hotel"],
            required_facilities=["breakfast"],
        )

        other_match = HotelMatch.objects.create(
            requirement=other_requirement,
            hotel=self.hotel,
            matched_room_type=self.room_type,
            match_score=70,
            match_reasons=["Other requirement test"],
            estimated_price_per_night=Decimal("6000.00"),
            currency="NPR",
            status=HotelMatch.Status.RESPONDED,
        )

        response = self.client.get(
            f"/api/enquiries/{self.requirement.id}/compare/",
            {"match_ids": f"{self.match.id},{other_match.id}"}
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_another_user_cannot_compare_requirement(self):
        self.client.force_authenticate(user=self.other_user)

        response = self.client.get(
            f"/api/enquiries/{self.requirement.id}/compare/",
            {"match_ids": str(self.match.id) + ",999"}
        )

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_unauthenticated_user_cannot_compare_hotels(self):
        self.client.force_authenticate(user=None)

        second_match = self.create_comparison_match()

        response = self.client.get(
            f"/api/enquiries/{self.requirement.id}/compare/",
            {"match_ids": f"{self.match.id},{second_match.id}"}
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED
        )
    def create_additional_match(
        self,
        name="Second Results Hotel",
        hotel_type="resort",
        star_rating=4,
        price="4000.00",
        match_score=90,
        breakfast_included=False,
    ):
        hotel = Hotel.objects.create(
            organisation=self.organisation,
            name=name,
            hotel_type=hotel_type,
            star_rating=star_rating,
            country="Nepal",
            province="Gandaki",
            city="Pokhara",
            area="Lakeside",
            address="Second test address, Pokhara, Nepal",
            contact_phone="+9779800000001",
            status="active",
            is_verified=True,
        )

        room = RoomType.objects.create(
            hotel=hotel,
            name="Second Test Room",
            max_occupancy=2,
            adult_capacity=2,
            child_capacity=0,
            total_rooms=2,
            bed_type="double",
            number_of_beds=1,
            base_price_per_night=Decimal(price),
            currency="NPR",
            breakfast_included=breakfast_included,
            included_services=[],
            is_active=True,
        )

        return HotelMatch.objects.create(
            requirement=self.requirement,
            hotel=hotel,
            matched_room_type=room,
            match_score=match_score,
            match_reasons=["Additional test match"],
            estimated_price_per_night=Decimal(price),
            currency="NPR",
            status=HotelMatch.Status.RESPONDED,
        )


    def test_filter_by_minimum_price(self):
        response = self.client.get(
            self.url,
            {"min_price": "5000"}
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["total_matches"], 1)

    def test_filter_by_maximum_price(self):
        response = self.client.get(
            self.url,
            {"max_price": "5000"}
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["total_matches"], 0)

    def test_filter_by_price_range(self):
        self.create_additional_match(price="4000.00")

        response = self.client.get(
            self.url,
            {
                "min_price": "3000",
                "max_price": "5000",
            }
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["total_matches"], 1)
        self.assertEqual(
            response.data["results"][0]["estimated_price_per_night"],
            "4000.00"
        )

    def test_filter_by_minimum_star_rating(self):
        response = self.client.get(
            self.url,
            {"min_star_rating": "4"}
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["total_matches"], 0)

    def test_filter_by_hotel_type(self):
        response = self.client.get(
            self.url,
            {"hotel_type": "HOTEL"}
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["total_matches"], 1)

    def test_filter_by_breakfast_included(self):
        response = self.client.get(
            self.url,
            {"breakfast_included": "true"}
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["total_matches"], 1)

    def test_filter_by_airport_pickup_true(self):
        HotelCall.objects.create(
            hotel_match=self.match,
            attempt_number=1,
            response_data={"airport_pickup": True},
        )

        response = self.client.get(
            self.url,
            {"airport_pickup": "true"}
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["total_matches"], 1)

    def test_filter_by_airport_pickup_false(self):
        HotelCall.objects.create(
            hotel_match=self.match,
            attempt_number=1,
            response_data={"airport_pickup": False},
        )

        response = self.client.get(
            self.url,
            {"airport_pickup": "false"}
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["total_matches"], 1)

    def test_unknown_airport_pickup_does_not_match_false(self):
        HotelCall.objects.create(
            hotel_match=self.match,
            attempt_number=1,
            response_data={},
        )

        response = self.client.get(
            self.url,
            {"airport_pickup": "false"}
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["total_matches"], 0)

    
    def test_sort_by_price_ascending(self):
        self.create_additional_match(price="4000.00")

        response = self.client.get(
            self.url,
            {"sort_by": "price", "order": "asc"}
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        prices = [
            Decimal(item["estimated_price_per_night"])
            for item in response.data["results"]
        ]

        self.assertEqual(prices, [Decimal("4000.00"), Decimal("6000.00")])

    def test_sort_by_match_score_descending(self):
        self.create_additional_match(
            price="4000.00",
            match_score=90,
        )

        response = self.client.get(
            self.url,
            {"sort_by": "match_score", "order": "desc"}
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        scores = [
            item["match_score"]
            for item in response.data["results"]
        ]

        self.assertEqual(scores, [90, 80])

    def test_sort_by_star_rating_descending(self):
        self.create_additional_match(
            price="4000.00",
            star_rating=4,
        )

        response = self.client.get(
            self.url,
            {"sort_by": "star_rating", "order": "desc"}
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        ratings = [
            item["hotel"]["star_rating"]
            for item in response.data["results"]
        ]

        self.assertEqual(ratings, [4, 3])

    def test_invalid_sort_field_returns_bad_request(self):
        response = self.client.get(
            self.url,
            {"sort_by": "invalid"}
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_invalid_price_returns_bad_request(self):
        response = self.client.get(
            self.url,
            {"min_price": "abc"}
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_minimum_price_cannot_exceed_maximum_price(self):
        response = self.client.get(
            self.url,
            {
                "min_price": "9000",
                "max_price": "3000",
            }
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_invalid_boolean_filter_returns_bad_request(self):
        response = self.client.get(
            self.url,
            {"breakfast_included": "yes"}
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_order_requires_sort_field(self):
        response = self.client.get(
            self.url,
            {"order": "asc"}
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


    def test_owner_can_retrieve_results(self):
        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK
        )

        self.assertEqual(
            response.data["requirement_id"],
            self.requirement.id
        )

        self.assertEqual(
            response.data["total_matches"],
            1
        )

        self.assertEqual(
            len(response.data["results"]),
            1
        )

        self.assertEqual(
            response.data["results"][0]["hotel"]["name"],
            self.hotel.name
        )

    def test_results_can_be_empty(self):
        self.match.delete()

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK
        )

        self.assertEqual(
            response.data["total_matches"],
            0
        )

        self.assertEqual(
            response.data["results"],
            []
        )

    def test_another_user_cannot_access_results(self):
        self.client.force_authenticate(user=self.other_user)

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_404_NOT_FOUND
        )

    def test_unauthenticated_user_cannot_access_results(self):
        self.client.force_authenticate(user=None)

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED
        )

    def test_results_include_latest_call_attempt(self):
        first_call = HotelCall.objects.create(
            hotel_match=self.match,
            attempt_number=1,
        )

        second_call = HotelCall.objects.create(
            hotel_match=self.match,
            attempt_number=2,
        )

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK
        )

        returned_call = response.data["results"][0]["latest_call"]

        latest_call = HotelCall.objects.filter(
            hotel_match=self.match
        ).order_by("-created_at", "-id").first()

        self.assertEqual(
            returned_call["id"],
            latest_call.id
        )

        self.assertEqual(
            returned_call["attempt_number"],
            2
        )

        self.assertNotEqual(
            returned_call["id"],
            first_call.id
        )

        self.assertEqual(
            second_call.attempt_number,
            2
        )



class HotelResponseProcessorTests(SimpleTestCase):

    def setUp(self):
        self.processor = ModularHotelResponseProcessor()
        self.normalizer = HotelTextNormalizer()
        self.intent_classifier = HotelIntentClassifier()
        self.entity_extractor = HotelEntityExtractor()
        self.validator = HotelResponseValidator()

    # --------------------------------------------------
    # Intent classification
    # --------------------------------------------------

    def test_detects_english_positive_answer(self):
        text = "Yes, we have rooms available."

        self.assertEqual(
            self.intent_classifier.classify(
                self.normalizer.normalize(text)
            ),
            "positive",
        )

    def test_detects_english_negative_answer(self):
        text = "No, rooms are not available."

        self.assertEqual(
            self.intent_classifier.classify(
                self.normalizer.normalize(text)
            ),
            "negative",
        )

    def test_detects_nepali_positive_answer(self):
        text = "कोठा उपलब्ध छन्।"

        self.assertEqual(
            self.intent_classifier.classify(
                self.normalizer.normalize_availability(text)
            ),
            "positive",
        )

    def test_detects_nepali_negative_answer(self):
        text = "कोठा उपलब्ध छैन।"

        self.assertEqual(
            self.intent_classifier.classify(
                self.normalizer.normalize_availability(text)
            ),
            "negative",
        )

    def test_nepali_standalone_positive_answer(self):
        text = "कोठा छ।"

        self.assertEqual(
            self.intent_classifier.classify(
                self.normalizer.normalize_availability(text)
            ),
            "positive",
        )

    def test_unknown_answer_is_uncertain(self):
        text = "I am not sure."

        self.assertEqual(
            self.intent_classifier.classify(
                self.normalizer.normalize(text)
            ),
            "uncertain",
        )

    def test_unrelated_word_does_not_count_as_negative_answer(self):
        text = "The room is normal."

        self.assertEqual(
            self.intent_classifier.classify(
                self.normalizer.normalize(text)
            ),
            "unclear",
        )

    # --------------------------------------------------
    # Currency extraction
    # --------------------------------------------------

    def test_extracts_currency_without_price(self):
        result = self.entity_extractor.extract_price("NPR.")

        self.assertIsNone(
            result["quoted_price_per_room_per_night"]
        )
        self.assertEqual(result["currency"], "NPR")

    # --------------------------------------------------
    # Room count extraction
    # --------------------------------------------------

    def test_extracts_standalone_room_count(self):
        text = self.normalizer.normalize("2")

        result = self.entity_extractor.extract_available_rooms(text)

        self.assertEqual(result, 2)

    def test_extracts_standalone_nepali_digit_room_count(self):
        text = self.normalizer.normalize("२")

        result = self.entity_extractor.extract_available_rooms(text)

        self.assertEqual(result, 2)

    def test_extracts_room_count_from_english_response(self):
        text = self.normalizer.normalize("We have 3 rooms.")

        result = self.entity_extractor.extract_available_rooms(text)

        self.assertEqual(result, 3)

    def test_extracts_room_count_from_nepali_digits(self):
        text = self.normalizer.normalize_availability(
            "२ वटा कोठा उपलब्ध छन्।"
        )

        result = self.entity_extractor.extract_available_rooms(text)

        self.assertEqual(result, 2)

    # --------------------------------------------------
    # Price extraction
    # --------------------------------------------------

    def test_extracts_npr_price(self):
        text = self.normalizer.normalize(
            "The price is NPR 2,500 per night."
        )

        result = self.entity_extractor.extract_price(text)

        self.assertEqual(
            result["quoted_price_per_room_per_night"],
            "2500",
        )
        self.assertEqual(result["currency"], "NPR")

    def test_extracts_price_with_nepali_digits(self):
        text = self.normalizer.normalize(
            "प्रति रात रु २,५०० पर्छ।"
        )

        result = self.entity_extractor.extract_price(text)

        self.assertEqual(
            result["quoted_price_per_room_per_night"],
            "2500",
        )
        self.assertEqual(result["currency"], "NPR")

    def test_extracts_usd_currency(self):
        text = self.normalizer.normalize(
            "The room costs USD 80."
        )

        result = self.entity_extractor.extract_price(text)

        self.assertEqual(
            result["quoted_price_per_room_per_night"],
            "80",
        )
        self.assertEqual(result["currency"], "USD")

    def test_returns_none_when_price_is_missing(self):
        text = self.normalizer.normalize(
            "Please contact reception."
        )

        result = self.entity_extractor.extract_price(text)

        self.assertIsNone(
            result["quoted_price_per_room_per_night"]
        )
        self.assertIsNone(result["currency"])

    # --------------------------------------------------
    # Time extraction
    # --------------------------------------------------

    def test_extracts_times_with_am_pm(self):
        text = self.normalizer.normalize(
            "Check-in is at 2 PM and check-out is at 11 AM."
        )

        result = self.entity_extractor.extract_times(text)

        self.assertEqual(result["check_in_time"], "14:00")
        self.assertEqual(result["check_out_time"], "11:00")

    def test_unrelated_numbers_are_not_extracted_as_times(self):
        text = self.normalizer.normalize(
            "We have 2 rooms and 3 guests."
        )

        result = self.entity_extractor.extract_times(text)

        self.assertIsNone(result["check_in_time"])
        self.assertIsNone(result["check_out_time"])

    # --------------------------------------------------
    # Modular response pipeline
    # --------------------------------------------------

    def test_price_without_currency_is_partial(self):
        result = self.processor.process_response(
            "price",
            "The price is 2500 per night.",
        )

        self.assertEqual(
            result["quoted_price_per_room_per_night"],
            "2500",
        )
        self.assertIsNone(result["currency"])
        self.assertEqual(result["response_status"], "partial")

    def test_price_with_currency_is_complete(self):
        result = self.processor.process_response(
            "price",
            "The price is NPR 2500 per night.",
        )

        self.assertEqual(result["currency"], "NPR")
        self.assertEqual(result["response_status"], "complete")


    def test_price_response_has_informational_intent(self):
        result = self.processor.process_response(
            "price",
            "The price is NPR 2500 per room per night.",
        )

        self.assertEqual(result["intent"], "informational")
        self.assertEqual(result["response_status"], "complete")
        self.assertEqual(
            result["quoted_price_per_room_per_night"],
            "2500",
        )
        self.assertEqual(result["currency"], "NPR")

    def test_check_in_out_response_has_informational_intent(self):
        result = self.processor.process_response(
            "check_in_out",
            "Check-in is at 2 PM and check-out is at 11 AM.",
        )

        self.assertEqual(result["intent"], "informational")
        self.assertEqual(result["response_status"], "complete")
        self.assertEqual(result["check_in_time"], "14:00")
        self.assertEqual(result["check_out_time"], "11:00")



    
    def test_extracts_24_hour_times(self):
        text = self.normalizer.normalize(
            "Check-in is 14:00 and check-out is 11:00."
        )
        result = self.entity_extractor.extract_times(text)

        self.assertEqual(result["check_in_time"], "14:00")
        self.assertEqual(result["check_out_time"], "11:00")

    def test_extracts_times_written_with_nepali_digits(self):
        text = self.normalizer.normalize(
            "Check-in २:०० PM and check-out ११:०० AM"
        )
        result = self.entity_extractor.extract_times(text)

        self.assertEqual(result["check_in_time"], "14:00")
        self.assertEqual(result["check_out_time"], "11:00")

    def test_rejects_unrelated_nepali_sentence_as_availability(self):
        result = self.processor.process_response(
            "availability",
            "नमस्कार मलाई पोखरा को लागी एवडा राम्बरो होटेल चाहिएको छा "
            "होटेल दुई जिन को लागी मौ बुक गर्न चाहान्छू "
            "रोटल माँची उचित बेवस्ता छे हुनु परने हुँछा धन्यवाद"
        )

        self.assertIsNone(result["availability"])
        self.assertIsNone(result["available_rooms"])
        self.assertEqual(result["response_status"], "unclear")

    def test_processes_positive_airport_pickup_response(self):
        result = self.processor.process_response(
            "airport_pickup",
            "Yes, we provide airport pickup."
        )

        self.assertEqual(result["response_status"], "complete")
        self.assertIs(result["airport_pickup_available"], True)


    def test_processes_nepali_positive_availability_response(self):
        result = self.processor.process_response(
            "availability",
            "कोठा उपलब्ध छ।"
        )

        self.assertIs(result["availability"], True)
        self.assertEqual(result["response_status"], "complete")
        self.assertEqual(result["intent"], "positive")

    def test_processes_nepali_negative_availability_response(self):
        result = self.processor.process_response(
            "availability",
            "कोठा उपलब्ध छैन।"
        )

        self.assertIs(result["availability"], False)
        self.assertEqual(result["response_status"], "complete")
        self.assertEqual(result["intent"], "negative")

class HotelCallingWorkflowTests(SimpleTestCase):

    def test_workflow_processes_english_availability_response(self):
        result = process_hotel_response(
            "availability",
            "Yes, we have 2 rooms available."
        )

        self.assertEqual(result["response_status"], "complete")
        self.assertIs(result["availability"], True)
        self.assertEqual(result["available_rooms"], 2)

    def test_workflow_processes_nepali_breakfast_response(self):
        result = process_hotel_response(
            "breakfast",
            "हो, बिहानको खाना समावेश छ।"
        )

        self.assertEqual(result["response_status"], "complete")
        self.assertIs(result["breakfast_included"], True)

    def test_workflow_preserves_unknown_responses(self):
        result = process_hotel_response(
            "airport_pickup",
            "I am not sure."
        )

        self.assertEqual(result["response_status"], "unknown")
        self.assertIsNone(result.get("airport_pickup"))

class HotelResponsePersistenceTests(TestCase):

    @patch("enquiries.calling.workflow.HotelCall.objects.select_for_update")
    def test_currency_clarification_preserves_price_intent(
        self,
        mock_select_for_update,
    ):
        call = type("FakeCall", (), {})()
        call.pk = 1
        call.response_data = {}
        call.transcript = []
        call.save = lambda **kwargs: None
        mock_select_for_update.return_value.get.return_value = call

        # First response provides the price amount but no currency.
        process_and_store_hotel_response(
            call,
            "price",
            "The price is 6000 per room per night.",
        )

        # Second response provides only the currency.
        process_and_store_hotel_response(
            call,
            "price",
            "The currency is Nepalese rupees NPR.",
        )

        answer = call.response_data["answers"]["price"]

        self.assertEqual(
            answer["quoted_price_per_room_per_night"],
            "6000",
        )
        self.assertEqual(answer["currency"], "NPR")
        self.assertEqual(answer["response_status"], "complete")
        self.assertEqual(answer["intent"], "informational")

class ModularHotelResponseProcessorTests(SimpleTestCase):

    def setUp(self):
        self.processor = ModularHotelResponseProcessor()

    def test_processes_positive_availability(self):
        result = self.processor.process_response(
            "availability",
            "Yes, we have 2 rooms available."
        )

        self.assertTrue(result["availability"])
        self.assertEqual(result["available_rooms"], 2)
        self.assertEqual(result["response_status"], "complete")

    def test_processes_negative_availability(self):
        result = self.processor.process_response(
            "availability",
            "No, rooms are not available."
        )

        self.assertIs(result["availability"], False)
        self.assertEqual(result["response_status"], "complete")

    def test_processes_nepali_availability(self):
        result = self.processor.process_response(
            "availability",
            "अहिले दुईवटा कोठा खाली छन्।"
        )

        self.assertIs(result["availability"], True)
        self.assertEqual(result["available_rooms"], 2)
        self.assertEqual(result["response_status"], "complete")

    def test_processes_nepali_negative_availability(self):
        result = self.processor.process_response(
            "availability",
            "कोठा उपलब्ध छैन।"
        )

        self.assertIs(result["availability"], False)
        self.assertEqual(result["response_status"], "complete")

    def test_processes_price_with_currency(self):
        result = self.processor.process_response(
            "price",
            "The price is NPR 2500 per night."
        )

        self.assertEqual(
            result["quoted_price_per_room_per_night"],
            "2500"
        )
        self.assertEqual(result["currency"], "NPR")
        self.assertEqual(result["response_status"], "complete")

    def test_processes_nepali_price_multiplier(self):
        result = self.processor.process_response(
            "price",
            "एउटा कोठाको २५ सय रुपैयाँ पर्छ।"
        )

        self.assertEqual(
            result["quoted_price_per_room_per_night"],
            "2500"
        )
        self.assertEqual(result["currency"], "NPR")
        self.assertEqual(result["response_status"], "complete")

    def test_processes_breakfast_positive(self):
        result = self.processor.process_response(
            "breakfast",
            "Breakfast मिल्छ।"
        )

        self.assertIs(result["breakfast_included"], True)
        self.assertEqual(result["response_status"], "complete")

    def test_processes_breakfast_negative(self):
        result = self.processor.process_response(
            "breakfast",
            "No, breakfast is not included."
        )

        self.assertIs(result["breakfast_included"], False)
        self.assertEqual(result["response_status"], "complete")

    def test_processes_airport_pickup(self):
        result = self.processor.process_response(
            "airport_pickup",
            "Yes, we provide airport pickup."
        )

        self.assertIs(
            result["airport_pickup_available"],
            True
        )
        self.assertEqual(result["response_status"], "complete")

    def test_processes_check_in_and_check_out(self):
        result = self.processor.process_response(
            "check_in_out",
            "Check-in is at 2 PM and check-out is at 11 AM."
        )

        self.assertEqual(result["check_in_time"], "14:00")
        self.assertEqual(result["check_out_time"], "11:00")
        self.assertEqual(result["response_status"], "complete")

    def test_recognises_uncertain_nepali_response(self):
        result = self.processor.process_response(
            "availability",
            "अहिले confirm गर्न सक्दैनौँ।"
        )

        self.assertIsNone(result["availability"])
        self.assertEqual(result["response_status"], "unknown")

    def test_empty_response_is_unknown(self):
        result = self.processor.process_response("price", "")

        self.assertEqual(result["response_status"], "unknown")

    def test_unclear_response_remains_unclear(self):
        result = self.processor.process_response(
            "breakfast",
            "You can ask our manager."
        )

        self.assertEqual(result["response_status"], "unclear")

    def test_unsupported_question_is_unknown(self):
        result = self.processor.process_response(
            "hotel_decoration",
            "We have beautiful rooms."
        )

        self.assertEqual(result["response_status"], "unknown")

    
    def test_extracts_nepali_digit_room_count(self):
        result = self.processor.process_response(
            "availability",
            "२ वटा कोठा उपलब्ध छन्।"
        )

        self.assertEqual(result["available_rooms"], 2)
        self.assertIs(result["availability"], True)

    def test_extracts_room_count_without_confusing_guest_count(self):
        result = self.processor.process_response(
            "availability",
            "We have 2 rooms for 3 guests."
        )

        self.assertEqual(result["available_rooms"], 2)

    def test_processes_mixed_language_negative_breakfast(self):
        result = self.processor.process_response(
            "breakfast",
            "Breakfast मिल्दैन।"
        )

        self.assertIs(result["breakfast_included"], False)
        self.assertEqual(result["response_status"], "complete")

    def test_price_without_currency_is_partial(self):
        result = self.processor.process_response(
            "price",
            "The price is 2500 per night."
        )

        self.assertEqual(
            result["quoted_price_per_room_per_night"],
            "2500"
        )
        self.assertIsNone(result["currency"])
        self.assertEqual(result["response_status"], "partial")

    def test_rejects_invalid_check_in_time(self):
        result = self.processor.process_response(
            "check_in_out",
            "Check-in is at 25 PM."
        )

        self.assertIsNone(result["check_in_time"])

    def test_negative_intent_takes_priority_over_positive_intent(self):
        result = self.processor.process_response(
            "availability",
            "Yes, rooms are not available."
        )

        self.assertIs(result["availability"], False)

    def test_does_not_extract_price_from_unrelated_numbers(self):
        result = self.processor.process_response(
            "price",
            "We have 2 rooms for 3 guests."
        )

        self.assertIsNone(
            result["quoted_price_per_room_per_night"]
        )


    def test_might_have_rooms_is_uncertain(self):
        result = self.processor.process_response(
            "availability",
            "We might have rooms."
        )
        self.assertIsNone(result["availability"])
        self.assertEqual(result["response_status"], "unknown")

    def test_let_me_check_is_uncertain(self):
        result = self.processor.process_response(
            "availability",
            "Let me check with reception."
        )
        self.assertIsNone(result["availability"])
        self.assertEqual(result["response_status"], "unknown")

    def test_may_be_available_tomorrow_is_uncertain(self):
        result = self.processor.process_response(
            "availability",
            "Rooms may be available tomorrow."
        )
        self.assertIsNone(result["availability"])
        self.assertEqual(result["response_status"], "unknown")

    def test_should_have_rooms_is_uncertain(self):
        result = self.processor.process_response(
            "availability",
            "We should have rooms."
        )
        self.assertIsNone(result["availability"])
        self.assertEqual(result["response_status"], "unknown")

    def test_fully_booked_is_negative(self):
        result = self.processor.process_response(
            "availability",
            "Sorry, we are fully booked."
        )
        self.assertIs(result["availability"], False)
        self.assertEqual(result["response_status"], "complete")

    def test_nepali_uncertain_availability(self):
        result = self.processor.process_response(
            "availability",
            "सायद कोठा खाली हुन सक्छ।"
        )
        self.assertIsNone(result["availability"])
        self.assertEqual(result["response_status"], "unknown")
