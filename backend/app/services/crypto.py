"""
Cryptographic services for secure context transfer between extension and backend.

This module provides RSA encryption for browser context (cookies, localStorage)
transferred from the extension to the backend for browser-use execution.

Security model:
1. Backend generates ephemeral RSA keypair per context request
2. Public key sent to extension
3. Extension encrypts context with public key using RSA-OAEP
4. Backend decrypts with private key
5. Private key stored encrypted at rest using server-side key
6. Keys and decrypted context are short-lived (5 min max)
"""
import base64
import json
import os
import logging
from typing import Tuple, Dict, Any, Optional

from cryptography.hazmat.primitives.asymmetric import rsa, padding
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.backends import default_backend

logger = logging.getLogger(__name__)

# Server-side key for encrypting private keys at rest
# In production, this should come from a secure secret manager (AWS KMS, HashiCorp Vault, etc.)
# For now, we use an environment variable or generate a persistent key
_SERVER_KEY: Optional[bytes] = None


def _get_server_key() -> bytes:
    """Get or generate the server-side encryption key."""
    global _SERVER_KEY

    if _SERVER_KEY is not None:
        return _SERVER_KEY

    # Try to get from environment
    key_b64 = os.environ.get("CONTEXT_ENCRYPTION_KEY")
    if key_b64:
        _SERVER_KEY = base64.b64decode(key_b64)
        return _SERVER_KEY

    # Generate a new key (WARNING: in production, use persistent key management!)
    logger.warning(
        "CONTEXT_ENCRYPTION_KEY not set - generating ephemeral key. "
        "This is fine for development but NOT for production!"
    )
    _SERVER_KEY = AESGCM.generate_key(bit_length=256)
    return _SERVER_KEY


def generate_keypair() -> Tuple[str, str]:
    """
    Generate an RSA keypair for context encryption.

    Returns:
        Tuple of (public_key_pem, private_key_pem) as strings
    """
    # Generate 2048-bit RSA key (good balance of security and performance)
    private_key = rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048,
        backend=default_backend()
    )

    # Serialize public key to PEM format
    public_key_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode('utf-8')

    # Serialize private key to PEM format
    private_key_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption()
    ).decode('utf-8')

    return public_key_pem, private_key_pem


def encrypt_private_key(private_key_pem: str) -> str:
    """
    Encrypt a private key for storage at rest using server-side key.

    Args:
        private_key_pem: The RSA private key in PEM format

    Returns:
        Base64-encoded encrypted private key with nonce prepended
    """
    server_key = _get_server_key()
    aesgcm = AESGCM(server_key)

    # Generate random nonce
    nonce = os.urandom(12)

    # Encrypt the private key
    ciphertext = aesgcm.encrypt(nonce, private_key_pem.encode('utf-8'), None)

    # Prepend nonce to ciphertext and encode as base64
    encrypted = base64.b64encode(nonce + ciphertext).decode('utf-8')

    return encrypted


def decrypt_private_key(encrypted_key: str) -> str:
    """
    Decrypt a private key from storage.

    Args:
        encrypted_key: Base64-encoded encrypted private key with nonce prepended

    Returns:
        The RSA private key in PEM format
    """
    server_key = _get_server_key()
    aesgcm = AESGCM(server_key)

    # Decode from base64
    data = base64.b64decode(encrypted_key)

    # Extract nonce and ciphertext
    nonce = data[:12]
    ciphertext = data[12:]

    # Decrypt
    private_key_pem = aesgcm.decrypt(nonce, ciphertext, None).decode('utf-8')

    return private_key_pem


def decrypt_context(
    encrypted_data: str,
    private_key_pem: str
) -> Dict[str, Any]:
    """
    Decrypt context data that was encrypted by the extension.

    The extension encrypts a JSON object using RSA-OAEP with the public key.
    Since RSA can only encrypt small amounts of data, the extension actually:
    1. Generates a random AES-256-GCM key
    2. Encrypts the context JSON with AES
    3. Encrypts the AES key with RSA
    4. Sends both: { "key": base64(RSA-encrypted AES key), "data": base64(AES-encrypted context) }

    Args:
        encrypted_data: Base64-encoded encrypted data from extension
        private_key_pem: The RSA private key in PEM format

    Returns:
        Decrypted context as a dictionary
    """
    # Load the private key
    private_key = serialization.load_pem_private_key(
        private_key_pem.encode('utf-8'),
        password=None,
        backend=default_backend()
    )

    # Parse the encrypted envelope
    try:
        envelope = json.loads(base64.b64decode(encrypted_data).decode('utf-8'))
    except (json.JSONDecodeError, ValueError):
        # Might be raw encrypted data (legacy format)
        envelope = {"raw": encrypted_data}

    if "raw" in envelope:
        # Legacy format: try to decrypt directly with RSA
        # This won't work for large contexts but handle gracefully
        logger.warning("Received legacy format encrypted context")
        try:
            raw_data = base64.b64decode(envelope["raw"])
            decrypted = private_key.decrypt(
                raw_data,
                padding.OAEP(
                    mgf=padding.MGF1(algorithm=hashes.SHA256()),
                    algorithm=hashes.SHA256(),
                    label=None
                )
            )
            return json.loads(decrypted.decode('utf-8'))
        except Exception as e:
            logger.error(f"Failed to decrypt legacy format: {e}")
            raise ValueError("Failed to decrypt context: invalid format") from e

    # Hybrid encryption format: RSA-encrypted AES key + AES-encrypted data
    encrypted_aes_key = base64.b64decode(envelope["key"])
    encrypted_context = base64.b64decode(envelope["data"])

    # Decrypt the AES key using RSA
    aes_key = private_key.decrypt(
        encrypted_aes_key,
        padding.OAEP(
            mgf=padding.MGF1(algorithm=hashes.SHA256()),
            algorithm=hashes.SHA256(),
            label=None
        )
    )

    # Extract nonce from encrypted context (first 12 bytes)
    nonce = encrypted_context[:12]
    ciphertext = encrypted_context[12:]

    # Decrypt context using AES-GCM
    aesgcm = AESGCM(aes_key)
    context_json = aesgcm.decrypt(nonce, ciphertext, None)

    return json.loads(context_json.decode('utf-8'))


def encrypt_for_extension(data: Dict[str, Any], public_key_pem: str) -> str:
    """
    Encrypt data to send to extension (for testing / two-way communication).
    Uses hybrid encryption: AES-256-GCM for data, RSA-OAEP for AES key.

    Args:
        data: Dictionary to encrypt
        public_key_pem: RSA public key in PEM format

    Returns:
        Base64-encoded encrypted envelope
    """
    # Load public key
    public_key = serialization.load_pem_public_key(
        public_key_pem.encode('utf-8'),
        backend=default_backend()
    )

    # Generate random AES key
    aes_key = AESGCM.generate_key(bit_length=256)
    nonce = os.urandom(12)

    # Encrypt data with AES
    aesgcm = AESGCM(aes_key)
    context_json = json.dumps(data).encode('utf-8')
    ciphertext = aesgcm.encrypt(nonce, context_json, None)

    # Encrypt AES key with RSA
    encrypted_aes_key = public_key.encrypt(
        aes_key,
        padding.OAEP(
            mgf=padding.MGF1(algorithm=hashes.SHA256()),
            algorithm=hashes.SHA256(),
            label=None
        )
    )

    # Build envelope
    envelope = {
        "key": base64.b64encode(encrypted_aes_key).decode('utf-8'),
        "data": base64.b64encode(nonce + ciphertext).decode('utf-8'),
    }

    return base64.b64encode(json.dumps(envelope).encode('utf-8')).decode('utf-8')


# Convenience class for context request crypto
class ContextCrypto:
    """Helper class for managing encryption for a single context request."""

    def __init__(self):
        """Generate a new keypair for this request."""
        self.public_key_pem, self._private_key_pem = generate_keypair()
        self._encrypted_private_key = encrypt_private_key(self._private_key_pem)

    @property
    def public_key(self) -> str:
        """Get the public key PEM to send to extension."""
        return self.public_key_pem

    @property
    def encrypted_private_key(self) -> str:
        """Get the encrypted private key for database storage."""
        return self._encrypted_private_key

    def decrypt(self, encrypted_data: str) -> Dict[str, Any]:
        """Decrypt context data from extension."""
        return decrypt_context(encrypted_data, self._private_key_pem)

    @classmethod
    def from_stored_key(cls, encrypted_private_key: str) -> 'ContextCrypto':
        """
        Restore a ContextCrypto instance from a stored encrypted private key.

        Args:
            encrypted_private_key: The encrypted private key from database

        Returns:
            ContextCrypto instance that can decrypt context
        """
        instance = cls.__new__(cls)
        instance._encrypted_private_key = encrypted_private_key
        instance._private_key_pem = decrypt_private_key(encrypted_private_key)

        # Regenerate public key from private (for completeness)
        private_key = serialization.load_pem_private_key(
            instance._private_key_pem.encode('utf-8'),
            password=None,
            backend=default_backend()
        )
        instance.public_key_pem = private_key.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo
        ).decode('utf-8')

        return instance
