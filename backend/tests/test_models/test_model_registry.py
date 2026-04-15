from sqlalchemy.orm import configure_mappers


def test_peer_admission_device_relationship_resolves_in_runtime_registry():
    import app.models  # noqa: F401
    from app.models.device import Device
    from app.models.peer_admission import PeerAdmission

    configure_mappers()

    relationship = PeerAdmission.__mapper__.relationships["device"]
    assert relationship.mapper.class_ is Device
