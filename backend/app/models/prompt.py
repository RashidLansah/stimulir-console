"""
Prompt Model - Version-controlled prompt management system.

Supports:
- Version-based prompt management
- Labels (production, staging, latest)
- Seed file integration for version control
- Parent-child relationships for version history
"""
import uuid
from datetime import datetime
from typing import Optional, List, Dict, Any
from enum import Enum

from sqlalchemy import (
    Column, String, Text, Integer, Boolean, DateTime,
    ForeignKey, JSON, Index, UniqueConstraint, Enum as SQLEnum
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from sqlalchemy.future import select
from sqlalchemy import func, desc

from app.core.database import Base


class PromptType(str, Enum):
    """Types of prompts."""
    SYSTEM = "system"  # System prompts for agent behavior
    UTILITY = "utility"  # Utility prompts (research, extraction, etc.)
    TASK = "task"  # Task-specific prompts

    def __str__(self):
        return self.value


class Prompt(Base):
    """
    Prompt with versioning support.

    Each prompt is identified by a unique 'key' and can have multiple versions.
    Labels (like 'production', 'latest') can be applied to specific versions.
    """
    __tablename__ = "prompts"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    # Identification
    key = Column(String(255), nullable=False, index=True)  # e.g., "browser_research_v1"
    name = Column(String(255), nullable=False)  # Human-readable name

    # Content
    content = Column(Text, nullable=False)  # The actual prompt template
    prompt_type = Column(
        SQLEnum(
            'system', 'utility', 'task',
            name='prompttype',
            create_type=False  # Already created by migration
        ),
        nullable=True
    )

    # Variables metadata - documents expected template variables
    # e.g., {"vendor_name": {"type": "string", "required": true}, ...}
    variables = Column(JSON, default=dict)

    # Versioning (Langfuse-style)
    version = Column(Integer, nullable=False, default=1)
    label = Column(String(100), nullable=True)  # e.g., "production", "staging", "latest"

    # Status
    active = Column(Boolean, default=True, nullable=False)

    # Change tracking
    change_notes = Column(Text, nullable=True)  # What changed in this version

    # Version history linking
    parent_prompt_id = Column(UUID(as_uuid=True), ForeignKey("prompts.id"), nullable=True)
    parent_prompt = relationship("Prompt", remote_side=[id], backref="child_versions")

    # Seed file protection
    seed_file = Column(String(255), nullable=True)  # If loaded from seed, the filename

    # Audit
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    created_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)

    # Constraints
    __table_args__ = (
        # Each key+version combination must be unique
        UniqueConstraint('key', 'version', name='uq_prompt_key_version'),
        # Each key can only have one prompt with a specific label (or null)
        Index('ix_prompt_key_label', 'key', 'label', unique=True, postgresql_where=(label.isnot(None))),
    )

    def __repr__(self):
        return f"<Prompt key={self.key} v{self.version} label={self.label}>"

    @property
    def is_seed_based(self) -> bool:
        """Check if this prompt was loaded from a seed file."""
        return self.seed_file is not None

    def render(self, **kwargs) -> str:
        """
        Render the prompt template with provided variables.
        Uses simple string formatting with {variable} syntax.
        """
        try:
            return self.content.format(**kwargs)
        except KeyError as e:
            raise ValueError(f"Missing required variable for prompt '{self.key}': {e}")

    @classmethod
    async def load_prompt(cls, db, key: str, label: str = None, version: int = None) -> Optional["Prompt"]:
        """
        Load a prompt by key with optional label or version filter.

        Retrieval modes:
        - If label provided: get the prompt with that label
        - If version provided: get that specific version
        - If neither: get the latest version
        - Cannot specify both label AND version
        """
        if label is not None and version is not None:
            raise ValueError("Cannot specify both label and version")

        query = select(cls).where(cls.key == key, cls.active == True)

        if label is not None:
            query = query.where(cls.label == label)
        elif version is not None:
            query = query.where(cls.version == version)
        else:
            # Get latest version
            query = query.order_by(desc(cls.version))

        result = await db.execute(query.limit(1))
        return result.scalar_one_or_none()

    @classmethod
    async def push_prompt(
        cls,
        db,
        key: str,
        content: str,
        name: str = None,
        prompt_type: PromptType = PromptType.UTILITY,
        variables: Dict[str, Any] = None,
        labels: List[str] = None,
        change_notes: str = None,
        seed_file: str = None,
        created_by: uuid.UUID = None,
    ) -> "Prompt":
        """
        Create a new version of a prompt.

        If the prompt key exists, creates a new version.
        If new key, creates version 1.
        """
        # Get current latest version
        result = await db.execute(
            select(cls)
            .where(cls.key == key)
            .order_by(desc(cls.version))
            .limit(1)
            .with_for_update()  # Lock to prevent race conditions
        )
        existing = result.scalar_one_or_none()

        new_version = (existing.version + 1) if existing else 1
        parent_id = existing.id if existing else None

        # Create new prompt
        prompt = cls(
            key=key,
            name=name or key,
            content=content,
            prompt_type=prompt_type,
            variables=variables or {},
            version=new_version,
            change_notes=change_notes,
            parent_prompt_id=parent_id,
            seed_file=seed_file,
            created_by=created_by,
        )

        db.add(prompt)
        await db.flush()

        # Apply labels if provided
        if labels:
            for label in labels:
                await cls.apply_label(db, prompt.id, label)

        return prompt

    @classmethod
    async def apply_label(cls, db, prompt_id: uuid.UUID, label: str):
        """
        Apply a label to a specific prompt version.
        Removes the label from any other version of the same key.
        """
        # Get the prompt being labeled
        result = await db.execute(select(cls).where(cls.id == prompt_id))
        prompt = result.scalar_one_or_none()
        if not prompt:
            raise ValueError(f"Prompt {prompt_id} not found")

        # Remove label from other versions of this key
        await db.execute(
            cls.__table__.update()
            .where(cls.key == prompt.key, cls.label == label)
            .values(label=None)
        )

        # Apply label to this version
        prompt.label = label
        await db.flush()

    @classmethod
    async def get_all_latest(cls, db, prompt_type: PromptType = None) -> List["Prompt"]:
        """Get the latest version of all prompts."""
        # Subquery to get max version per key
        subquery = (
            select(cls.key, func.max(cls.version).label('max_version'))
            .where(cls.active == True)
            .group_by(cls.key)
            .subquery()
        )

        query = (
            select(cls)
            .join(subquery, (cls.key == subquery.c.key) & (cls.version == subquery.c.max_version))
            .where(cls.active == True)
        )

        if prompt_type:
            query = query.where(cls.prompt_type == prompt_type)

        result = await db.execute(query.order_by(cls.key))
        return result.scalars().all()

    @classmethod
    async def get_versions(cls, db, key: str) -> List["Prompt"]:
        """Get all versions of a prompt by key."""
        result = await db.execute(
            select(cls)
            .where(cls.key == key)
            .order_by(desc(cls.version))
        )
        return result.scalars().all()
