from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Index, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship

from app.core.database import Base


class BusinessContact(Base):
    """
    A recognized individual within a business tenant.

    Auto-populated from inbound messages and manually editable.
    One contact can have multiple platform identities (WhatsApp, Slack, etc.).
    """

    __tablename__ = "business_contacts"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    display_name = Column(String(255), nullable=False)
    normalized_name = Column(String(255), nullable=True, index=True)
    notes = Column(Text, nullable=True)
    tags = Column(JSONB, default=list, nullable=False)
    preferred_channel = Column(String(32), nullable=True)
    linked_user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    merged_into_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_contacts.id", ondelete="SET NULL"),
        nullable=True,
    )
    is_active = Column(Boolean, nullable=False, default=True)
    metadata_json = Column("metadata", JSONB, default=dict, nullable=False)
    first_seen_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    last_seen_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    business_profile = relationship("app.models.task.BusinessProfile")
    linked_user = relationship("app.models.user.User")
    merged_into = relationship("BusinessContact", remote_side="BusinessContact.id")
    identities = relationship(
        "BusinessContactIdentity",
        back_populates="contact",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    __table_args__ = (
        Index("ix_business_contacts_business_normalized_name", "business_profile_id", "normalized_name"),
        Index("ix_business_contacts_linked_user", "linked_user_id", postgresql_where=text("linked_user_id IS NOT NULL")),
    )


class BusinessContactIdentity(Base):
    """
    A platform identity belonging to a contact.

    One contact can have identities on multiple platforms:
    WhatsApp (+447xxx), Slack (U123 in T456), Telegram (@handle), etc.
    """

    __tablename__ = "business_contact_identities"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    contact_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_contacts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    provider = Column(String(32), nullable=False)
    account_id = Column(String(255), nullable=True)
    peer_id = Column(String(255), nullable=False)
    display_name = Column(String(255), nullable=True)
    route_link_id = Column(
        UUID(as_uuid=True),
        ForeignKey("communication_route_links.id", ondelete="SET NULL"),
        nullable=True,
    )
    is_primary = Column(Boolean, nullable=False, default=False)
    verified = Column(Boolean, nullable=False, default=False)
    metadata_json = Column("metadata", JSONB, default=dict, nullable=False)
    last_seen_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    contact = relationship("BusinessContact", back_populates="identities")
    business_profile = relationship("app.models.task.BusinessProfile")
    route_link = relationship("app.models.communication.CommunicationRouteLink")

    __table_args__ = (
        Index(
            "uq_bci_provider_peer_business",
            "business_profile_id",
            "provider",
            "account_id",
            "peer_id",
            unique=True,
        ),
        Index("ix_bci_provider_peer_lookup", "provider", "peer_id"),
        Index("ix_bci_business_profile_provider", "business_profile_id", "provider"),
    )
