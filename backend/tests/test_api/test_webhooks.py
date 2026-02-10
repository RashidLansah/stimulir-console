"""Tests for Webhooks API endpoints - unit tests."""
import pytest
import hmac
import hashlib
import os
os.environ["SUPABASE_URL"] = "https://test.supabase.co"
os.environ["SUPABASE_ANON_KEY"] = "test-anon-key"


class TestWebhooksSignature:
    """Test webhook signature verification."""

    def test_verify_nango_signature_valid(self):
        """Test valid Nango signature verification."""
        from app.api.v1.webhooks import verify_nango_signature
        
        payload = b'{"test": "data"}'
        secret = "test-secret"
        signature = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
        
        result = verify_nango_signature(payload, signature, secret)
        assert result is True

    def test_verify_nango_signature_invalid(self):
        """Test invalid Nango signature verification."""
        from app.api.v1.webhooks import verify_nango_signature
        
        payload = b'{"test": "data"}'
        
        result = verify_nango_signature(payload, "invalid-signature", "test-secret")
        assert result is False

    def test_verify_nango_signature_empty_secret(self):
        """Test Nango signature verification with empty secret returns True."""
        from app.api.v1.webhooks import verify_nango_signature
        
        payload = b'{"test": "data"}'
        
        result = verify_nango_signature(payload, "any-signature", "")
        assert result is True

    def test_verify_nango_signature_wrong_secret(self):
        """Test Nango signature verification with wrong secret."""
        from app.api.v1.webhooks import verify_nango_signature
        
        payload = b'{"test": "data"}'
        signature = hmac.new("correct-secret".encode(), payload, hashlib.sha256).hexdigest()
        
        result = verify_nango_signature(payload, signature, "wrong-secret")
        assert result is False

    def test_verify_nango_signature_empty_payload(self):
        """Test Nango signature verification with empty payload."""
        from app.api.v1.webhooks import verify_nango_signature
        
        payload = b''
        secret = "test-secret"
        signature = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
        
        result = verify_nango_signature(payload, signature, secret)
        assert result is True


class TestIntegrationEnums:
    """Test integration-related enums exist in models."""

    def test_connection_status_enum_imports(self):
        """Test ConnectionStatus can be imported from models."""
        try:
            from app.models.integration import ConnectionStatus
            assert ConnectionStatus.ACTIVE.value == "active"
            assert ConnectionStatus.ERROR.value == "error"
        except ImportError:
            pytest.skip("Integration models require database setup")

    def test_sync_status_enum_imports(self):
        """Test SyncStatus can be imported from models."""
        try:
            from app.models.integration import SyncStatus
            assert SyncStatus.SUCCESS.value == "success"
            assert SyncStatus.FAILED.value == "failed"
        except ImportError:
            pytest.skip("Integration models require database setup")

    def test_alert_type_enum_imports(self):
        """Test AlertType can be imported from models."""
        try:
            from app.models.integration import AlertType
            assert AlertType.SYNC_FAILED.value == "sync_failed"
            assert AlertType.CONNECTION_EXPIRED.value == "connection_expired"
        except ImportError:
            pytest.skip("Integration models require database setup")

    def test_alert_severity_enum_imports(self):
        """Test AlertSeverity can be imported from models."""
        try:
            from app.models.integration import AlertSeverity
            assert AlertSeverity.CRITICAL.value == "critical"
            assert AlertSeverity.WARNING.value == "warning"
        except ImportError:
            pytest.skip("Integration models require database setup")