from datetime import datetime
from types import SimpleNamespace
from uuid import uuid4

from app.api.v1 import business_profiles


def test_normalize_business_profile_industry_maps_saas_to_technology():
    assert business_profiles._normalize_business_profile_industry("SaaS") == "Technology"
    assert business_profiles._normalize_business_profile_industry("Saas") == "Technology"
    assert business_profiles._normalize_business_profile_industry("Technology") == "Technology"


def test_serialize_business_profile_normalizes_legacy_saas_value():
    now = datetime.utcnow()
    profile = SimpleNamespace(
        id=uuid4(),
        name="Acme Corporation",
        industry="SaaS",
        metadata_={},
        vendor_patterns={},
        approval_workflows={},
        entity_mappings={},
        context_patterns={},
        created_at=now,
        updated_at=now,
        version=1.0,
    )

    serialized = business_profiles._serialize_business_profile(profile)

    assert serialized["industry"] == "Technology"
