from datetime import UTC, datetime

from app.models.history.enums import HistoryEventReference
from app.models.history.index import HistoryEventResponse


def test_model_dump_json_camel_cases_event_data_keys():
    response = HistoryEventResponse(
        timestamp=datetime.now(UTC),
        actor="Provider",
        event_reference=HistoryEventReference.CLAIM_SUBMITTED,
        event_data={
            "claim_type": "PAYMENT_ON_ACCOUNT",
            "claim_reference": "INQC-0010-0010",
            "test_key": {"test_nested_key": "test"},
        },
    )

    result = response.model_dump(mode="json", by_alias=True)

    assert result["eventData"] == {
        "claimType": "PAYMENT_ON_ACCOUNT",
        "claimReference": "INQC-0010-0010",
        "testKey": {"testNestedKey": "test"},
    }


def test_model_dump_json_leaves_event_data_as_none_when_not_present():
    response = HistoryEventResponse(
        timestamp=datetime.now(UTC),
        actor="Provider",
        event_reference=HistoryEventReference.APPLICATION_SUBMITTED,
        event_data=None,
    )

    result = response.model_dump(mode="json", by_alias=True)

    assert result["eventData"] is None


def test_auto_rejection_reasons_are_available_in_history_response():
    response = HistoryEventResponse(
        timestamp=datetime.now(UTC),
        actor="System",
        event_reference=HistoryEventReference.POA_AUTO_REJECTED,
        event_data={
            "claim_reference": "INQC-0010-0010",
            "rejection_reasons": [
                "MAX_POA_CLAIMS_EXCEEDED",
                "CLAIM_EXCEEDS_SUBSTANTIVE_COST_LIMIT",
            ],
        },
    )

    assert response.model_dump(mode="json", by_alias=True)["eventData"] == {
        "claimReference": "INQC-0010-0010",
        "rejectionReasons": [
            "MAX_POA_CLAIMS_EXCEEDED",
            "CLAIM_EXCEEDS_SUBSTANTIVE_COST_LIMIT",
        ],
    }
