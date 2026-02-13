"""Tests for cryptographic services - keypair and context encryption tests."""
import pytest
import base64
import json
import os
os.environ["CONTEXT_ENCRYPTION_KEY"] = "YWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWE="


class TestCryptoKeypairGeneration:
    """Test RSA keypair generation."""

    def test_generate_keypair(self):
        """Test RSA keypair generation."""
        from app.services.crypto import generate_keypair
        
        public_key, private_key = generate_keypair()
        
        assert public_key.startswith("-----BEGIN PUBLIC KEY-----")
        assert private_key.startswith("-----BEGIN PRIVATE KEY-----")
        assert len(public_key) > 100
        assert len(private_key) > 200

    def test_generate_keypair_different_each_time(self):
        """Test that each keypair generation creates unique keys."""
        from app.services.crypto import generate_keypair
        
        public_key1, private_key1 = generate_keypair()
        public_key2, private_key2 = generate_keypair()
        
        assert public_key1 != public_key2
        assert private_key1 != private_key2


class TestCryptoContextEncryption:
    """Test context encryption/decryption (doesn't use server key)."""

    def test_encrypt_for_extension(self):
        """Test hybrid encryption for extension."""
        from app.services.crypto import generate_keypair, encrypt_for_extension
        
        public_key, private_key = generate_keypair()
        
        test_data = {
            "cookies": {"session": "abc123", "user_id": "user-456"},
            "localStorage": {"theme": "dark"}
        }
        encrypted = encrypt_for_extension(test_data, public_key)
        
        assert encrypted is not None
        assert len(encrypted) > 100

    def test_decrypt_context_roundtrip(self):
        """Test context encryption/decryption roundtrip."""
        from app.services.crypto import generate_keypair, encrypt_for_extension, decrypt_context
        
        public_key, private_key = generate_keypair()
        
        test_data = {"cookies": {"session": "abc123"}}
        encrypted = encrypt_for_extension(test_data, public_key)
        decrypted = decrypt_context(encrypted, private_key)
        
        assert decrypted == test_data

    def test_decrypt_with_wrong_private_key_fails(self):
        """Test decryption fails with wrong private key."""
        from app.services.crypto import generate_keypair, encrypt_for_extension, decrypt_context
        
        public_key, _ = generate_keypair()
        _, wrong_private_key = generate_keypair()
        
        test_data = {"test": "data"}
        encrypted = encrypt_for_extension(test_data, public_key)
        
        with pytest.raises(Exception):
            decrypt_context(encrypted, wrong_private_key)

    def test_encrypt_large_context(self):
        """Test encryption of larger context data."""
        from app.services.crypto import generate_keypair, encrypt_for_extension, decrypt_context
        
        public_key, private_key = generate_keypair()
        
        large_data = {
            "cookies": {f"cookie_{i}": f"value_{i}" for i in range(100)},
            "localStorage": {f"key_{i}": f"value_{i}" for i in range(100)}
        }
        encrypted = encrypt_for_extension(large_data, public_key)
        decrypted = decrypt_context(encrypted, private_key)
        
        assert decrypted == large_data


class TestCryptoEdgeCases:
    """Test edge cases and error handling."""

    def test_encrypt_empty_data(self):
        """Test encrypting empty data."""
        from app.services.crypto import generate_keypair, encrypt_for_extension, decrypt_context
        
        public_key, private_key = generate_keypair()
        
        encrypted = encrypt_for_extension({}, public_key)
        decrypted = decrypt_context(encrypted, private_key)
        
        assert decrypted == {}

    def test_encrypt_special_characters(self):
        """Test encrypting data with special characters."""
        from app.services.crypto import generate_keypair, encrypt_for_extension, decrypt_context
        
        public_key, private_key = generate_keypair()
        
        test_data = {"message": "Hello 世界! 🎉"}
        encrypted = encrypt_for_extension(test_data, public_key)
        decrypted = decrypt_context(encrypted, private_key)
        
        assert decrypted == test_data

    def test_encrypt_unicode_data(self):
        """Test encrypting unicode data."""
        from app.services.crypto import generate_keypair, encrypt_for_extension, decrypt_context
        
        public_key, private_key = generate_keypair()
        
        test_data = {"name": "日本語テスト", "emoji": "🚀"}
        encrypted = encrypt_for_extension(test_data, public_key)
        decrypted = decrypt_context(encrypted, private_key)
        
        assert decrypted == test_data

    def test_invalid_encrypted_data(self):
        """Test handling of invalid encrypted data."""
        from app.services.crypto import generate_keypair, decrypt_context

        _, private_key = generate_keypair()

        with pytest.raises(Exception):
            decrypt_context("invalid-base64-data!!!", private_key)

    def test_decrypt_context_invalid_envelope(self):
        """Test handling of invalid envelope format."""
        from app.services.crypto import generate_keypair, decrypt_context

        _, private_key = generate_keypair()

        envelope = '{"not_valid": json}'
        with pytest.raises(Exception):
            decrypt_context(envelope, private_key)


class TestCryptoPrivateKeyStorage:
    """Test private key encryption at rest."""

    def test_encrypt_decrypt_private_key_roundtrip(self):
        """Test encrypting and decrypting private key."""
        from app.services.crypto import generate_keypair, encrypt_private_key, decrypt_private_key

        _, private_key_pem = generate_keypair()
        encrypted = encrypt_private_key(private_key_pem)
        decrypted = decrypt_private_key(encrypted)

        assert decrypted == private_key_pem

    def test_encrypted_private_key_is_different(self):
        """Test that encrypted key differs from plaintext."""
        from app.services.crypto import generate_keypair, encrypt_private_key

        _, private_key_pem = generate_keypair()
        encrypted = encrypt_private_key(private_key_pem)

        assert encrypted != private_key_pem
        assert not encrypted.startswith("-----BEGIN")

    def test_server_key_from_environment(self):
        """Test that server key is loaded from environment."""
        import app.services.crypto as crypto_module

        crypto_module._SERVER_KEY = None
        os.environ["CONTEXT_ENCRYPTION_KEY"] = "YWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWE="

        try:
            key = crypto_module._get_server_key()
            assert key is not None
            assert len(key) == 32
        finally:
            crypto_module._SERVER_KEY = None
            if "CONTEXT_ENCRYPTION_KEY" in os.environ:
                del os.environ["CONTEXT_ENCRYPTION_KEY"]

    def test_server_key_caching(self):
        """Test that server key is cached after first call."""
        import app.services.crypto as crypto_module

        crypto_module._SERVER_KEY = None
        os.environ["CONTEXT_ENCRYPTION_KEY"] = "YWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWE="

        try:
            key1 = crypto_module._get_server_key()
            key2 = crypto_module._get_server_key()
            assert key1 == key2
        finally:
            crypto_module._SERVER_KEY = None
            if "CONTEXT_ENCRYPTION_KEY" in os.environ:
                del os.environ["CONTEXT_ENCRYPTION_KEY"]


class TestContextCrypto:
    """Test ContextCrypto helper class."""

    def test_context_crypto_creation(self):
        """Test ContextCrypto generates keypair on creation."""
        from app.services.crypto import ContextCrypto

        crypto = ContextCrypto()
        assert crypto.public_key.startswith("-----BEGIN PUBLIC KEY-----")
        assert crypto.encrypted_private_key is not None

    def test_context_crypto_roundtrip(self):
        """Test ContextCrypto encrypt/decrypt roundtrip."""
        from app.services.crypto import ContextCrypto, encrypt_for_extension

        crypto = ContextCrypto()
        test_data = {"test": "value", "nested": {"key": "val"}}

        encrypted = encrypt_for_extension(test_data, crypto.public_key)
        decrypted = crypto.decrypt(encrypted)

        assert decrypted == test_data

    def test_context_crypto_from_stored_key(self):
        """Test restoring ContextCrypto from stored encrypted key."""
        from app.services.crypto import ContextCrypto, encrypt_for_extension

        original = ContextCrypto()
        restored = ContextCrypto.from_stored_key(original.encrypted_private_key)

        assert restored.public_key == original.public_key

        test_data = {"data": "test"}
        encrypted = encrypt_for_extension(test_data, restored.public_key)
        decrypted = restored.decrypt(encrypted)

        assert decrypted == test_data
