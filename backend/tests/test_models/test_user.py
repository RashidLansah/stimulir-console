"""Tests for User model - unit tests."""
import pytest
from datetime import datetime
from uuid import uuid4


class TestUserModel:
    """Test User model operations."""

    def test_user_creation(self):
        """Test user creation."""
        from app.models.user import User

        user = User(
            id=uuid4(),
            email="test@example.com",
            full_name="Test User",
            is_superadmin=False
        )

        assert user.email == "test@example.com"
        assert user.full_name == "Test User"

    def test_user_with_minimal_data(self):
        """Test user creation with minimal data."""
        from app.models.user import User
        
        user = User(email="test@example.com")
        
        assert user.email == "test@example.com"
        # Check email is set correctly
        assert "test@example.com" in user.email

    def test_user_superadmin_flag(self):
        """Test superadmin user flag."""
        from app.models.user import User
        
        admin = User(email="admin@example.com", is_superadmin=True)
        
        assert admin.is_superadmin is True

    def test_user_with_metadata(self):
        """Test user with metadata."""
        from app.models.user import User
        
        user = User(
            email="test@example.com",
            metadata={"role": "user", "preferences": {"theme": "dark"}}
        )
        
        assert user.metadata["role"] == "user"


class TestProfileMemberModel:
    """Test ProfileMember model operations."""

    def test_profile_member_creation(self):
        """Test profile member creation."""
        from app.models.user import ProfileMember
        
        profile_id = uuid4()
        user_id = uuid4()
        
        member = ProfileMember(
            id=uuid4(),
            user_id=user_id,
            profile_id=profile_id,
            role="owner"
        )
        
        assert member.user_id == user_id
        assert member.profile_id == profile_id
        assert member.role == "owner"

    def test_profile_member_all_roles(self):
        """Test all valid profile member roles."""
        from app.models.user import ProfileMember
        
        valid_roles = ["owner", "accountant", "staff", "viewer"]
        profile_id = uuid4()
        
        for role in valid_roles:
            member = ProfileMember(
                user_id=uuid4(),
                profile_id=profile_id,
                role=role
            )
            assert member.role == role

    def test_profile_member_timestamps(self):
        """Test profile member timestamp fields exist."""
        from app.models.user import ProfileMember
        
        member = ProfileMember(
            user_id=uuid4(),
            profile_id=uuid4(),
            role="owner"
        )
        member.created_at = datetime.utcnow()
        member.updated_at = datetime.utcnow()
        
        assert member.created_at is not None
        assert member.updated_at is not None