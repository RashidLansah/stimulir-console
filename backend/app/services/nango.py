"""
Nango Integration Service

Handles all interactions with Nango API for unified accounting integrations.
Currently supports: Xero and QuickBooks

Key Functions:
- OAuth flow management (get auth URL, handle callback)
- Connection management (create, get, delete)
- Data fetching (bank transactions, invoices, contacts)
- Sync triggering and status tracking
"""

import httpx
from typing import Optional, Dict, Any, List
from uuid import UUID
from datetime import datetime
import logging

from app.core.config import settings
from app.models.integration import (
    NangoConnection,
    SyncTelemetry,
    IntegrationAuditLog,
    IntegrationAlert,
    ConnectionStatus,
    SyncStatus,
    SyncTrigger,
    AlertType,
    AlertSeverity,
    AlertStatus
)

logger = logging.getLogger(__name__)


class NangoError(Exception):
    """Base exception for Nango-related errors"""
    def __init__(self, message: str, status_code: int = None, details: dict = None):
        self.message = message
        self.status_code = status_code
        self.details = details or {}
        super().__init__(self.message)


class NangoService:
    """
    Service class for interacting with Nango API.

    Nango provides unified OAuth and API access to various providers.
    This service wraps Nango's REST API for use in Stimulir Console.
    """

    # Supported providers (accounting + growth platforms)
    SUPPORTED_PROVIDERS = {
        "xero": {
            "display_name": "Xero",
            "integration_id": "xero",  # Nango integration ID
            "logo": "/assets/integrations/xero.svg",
            "available": True,
            "scopes": [
                "offline_access",
                "accounting.transactions",
                "accounting.contacts",
                "accounting.settings",
            ]
        },
        "quickbooks": {
            "display_name": "QuickBooks",
            "integration_id": "quickbooks",
            "logo": "/assets/integrations/quickbooks.svg",
            "available": True,
            "scopes": []
        },
        "free_agent": {
            "display_name": "FreeAgent",
            "integration_id": "free_agent",
            "logo": "/assets/integrations/free-agent.svg",
            "available": True,
            "scopes": []
        },
    }

    def __init__(self):
        self.base_url = settings.NANGO_BASE_URL
        self.secret_key = settings.NANGO_SECRET_KEY

        if not self.secret_key:
            logger.warning("NANGO_SECRET_KEY not configured - get it from https://app.nango.dev -> Settings -> Secrets")

    @property
    def headers(self) -> Dict[str, str]:
        """Default headers for Nango API requests"""
        return {
            "Authorization": f"Bearer {self.secret_key}",
            "Content-Type": "application/json"
        }

    # =========================================================================
    # CONNECTION MANAGEMENT
    # =========================================================================

    async def get_auth_url(
        self,
        provider: str,
        end_user_id: str,
        redirect_uri: Optional[str] = None
    ) -> str:
        """
        Get the OAuth authorization URL for a provider using Nango Connect Sessions.

        IMPORTANT: Nango auto-generates the connection_id. We use end_user_id
        (business_profile_id) to identify which user/business owns the connection.

        Args:
            provider: Provider key (e.g., "xero")
            end_user_id: Unique identifier for the end user (business_profile_id)
            redirect_uri: Optional custom redirect URI after OAuth

        Returns:
            OAuth authorization URL to redirect user to
        """
        if provider not in self.SUPPORTED_PROVIDERS:
            raise NangoError(f"Unsupported provider: {provider}")

        provider_config = self.SUPPORTED_PROVIDERS[provider]
        if not provider_config["available"]:
            raise NangoError(f"Provider {provider} is not available yet")

        integration_id = provider_config["integration_id"]

        if not self.secret_key:
            raise NangoError("NANGO_SECRET_KEY not configured. Get it from https://app.nango.dev -> Settings -> Secrets")

        # Create a Connect Session via Nango API
        # Docs: https://docs.nango.dev/integrate/guides/authorize-an-api
        # IMPORTANT: Nango generates connection_id automatically
        # We track by end_user.id which should be the business_profile_id
        #
        # CRITICAL: Scopes (especially offline_access) must be configured in:
        # 1. Nango Dashboard -> Integration Settings -> Xero -> Scopes field
        # 2. Xero Developer Portal -> App -> OAuth 2.0 Scopes
        async with httpx.AsyncClient(timeout=30.0) as client:
            try:
                response = await client.post(
                    f"{self.base_url}/connect/sessions",
                    headers=self.headers,
                    json={
                        "end_user": {
                            "id": end_user_id,  # business_profile_id
                            "display_name": f"Business {end_user_id[:8]}..."
                        },
                        "allowed_integrations": [integration_id]
                    }
                )
                response.raise_for_status()
                session_data = response.json()

                # Get the connect URL from response
                connect_url = session_data.get("data", {}).get("connect_link")

                if not connect_url:
                    # Fallback: build URL with session token
                    token = session_data.get("data", {}).get("token")
                    if token:
                        connect_url = f"https://connect.nango.dev/?session_token={token}"
                    else:
                        raise NangoError("Failed to get connect URL from Nango session")

                logger.info(f"Created Nango connect session for {provider}, end_user_id={end_user_id}")
                return connect_url

            except httpx.HTTPStatusError as e:
                error_detail = e.response.text if e.response else str(e)
                logger.error(f"Nango API error: {error_detail}")
                raise NangoError(f"Failed to create Nango connect session: {error_detail}")
            except Exception as e:
                logger.error(f"Nango connect session error: {e}")
                raise NangoError(f"Failed to create connect session: {str(e)}")

    async def get_connection(
        self,
        provider: str,
        connection_id: str
    ) -> Optional[Dict[str, Any]]:
        """
        Get connection details from Nango.

        Args:
            provider: Provider key (e.g., "xero")
            connection_id: The connection ID used during OAuth

        Returns:
            Connection details including credentials, or None if not found
        """
        provider_config = self.SUPPORTED_PROVIDERS.get(provider)
        if not provider_config:
            raise NangoError(f"Unsupported provider: {provider}")

        integration_id = provider_config["integration_id"]

        async with httpx.AsyncClient() as client:
            try:
                response = await client.get(
                    f"{self.base_url}/connection/{connection_id}",
                    headers=self.headers,
                    params={"provider_config_key": integration_id}
                )

                if response.status_code == 404:
                    return None

                response.raise_for_status()
                return response.json()

            except httpx.HTTPStatusError as e:
                logger.error(f"Nango API error getting connection: {e}")
                raise NangoError(
                    f"Failed to get connection from Nango",
                    status_code=e.response.status_code,
                    details={"response": e.response.text}
                )

    async def list_connections(self, integration_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        List all connections, optionally filtered by integration.

        Args:
            integration_id: Optional filter by integration (e.g., "xero")

        Returns:
            List of connection objects
        """
        async with httpx.AsyncClient() as client:
            try:
                # Nango's /connections endpoint doesn't support query filters
                # Fetch all connections and filter client-side
                response = await client.get(
                    f"{self.base_url}/connections",
                    headers=self.headers
                )
                response.raise_for_status()
                data = response.json()
                connections = data.get("connections", [])

                # Filter by integration_id client-side if specified
                if integration_id:
                    connections = [
                        c for c in connections
                        if c.get("provider_config_key") == integration_id or c.get("provider") == integration_id
                    ]

                return connections

            except httpx.HTTPStatusError as e:
                logger.error(f"Nango API error listing connections: {e}")
                raise NangoError(
                    f"Failed to list connections from Nango",
                    status_code=e.response.status_code
                )

    async def find_connection_by_end_user(
        self,
        provider: str,
        end_user_id: str
    ) -> Optional[Dict[str, Any]]:
        """
        Find a connection by end_user_id (business_profile_id).

        This is the recommended way to find connections when using Connect Sessions,
        since Nango auto-generates the connection_id.

        Args:
            provider: Provider key (e.g., "xero")
            end_user_id: The end_user.id used when creating the session (business_profile_id)

        Returns:
            Connection details if found, None otherwise
        """
        provider_config = self.SUPPORTED_PROVIDERS.get(provider)
        if not provider_config:
            raise NangoError(f"Unsupported provider: {provider}")

        integration_id = provider_config["integration_id"]

        try:
            # List all connections for this integration
            connections = await self.list_connections(integration_id)

            # Find the one matching our end_user_id
            for conn in connections:
                # Check both possible locations for end_user_id
                conn_end_user = conn.get("end_user", {})
                conn_end_user_id = conn_end_user.get("id") if isinstance(conn_end_user, dict) else conn.get("end_user_id")

                if conn_end_user_id == end_user_id:
                    # Found it! Get full connection details
                    connection_id = conn.get("connection_id")
                    if connection_id:
                        return await self.get_connection(provider, connection_id)
                    return conn

            return None

        except NangoError:
            raise
        except Exception as e:
            logger.error(f"Error finding connection by end_user: {e}")
            return None

    async def delete_connection(self, provider: str, connection_id: str) -> bool:
        """
        Delete a connection from Nango.

        Args:
            provider: Provider key
            connection_id: The connection ID

        Returns:
            True if deleted successfully
        """
        provider_config = self.SUPPORTED_PROVIDERS.get(provider)
        if not provider_config:
            raise NangoError(f"Unsupported provider: {provider}")

        integration_id = provider_config["integration_id"]

        async with httpx.AsyncClient() as client:
            try:
                response = await client.delete(
                    f"{self.base_url}/connection/{connection_id}",
                    headers=self.headers,
                    params={"provider_config_key": integration_id}
                )
                response.raise_for_status()
                logger.info(f"Deleted connection {connection_id} for {provider}")
                return True

            except httpx.HTTPStatusError as e:
                logger.error(f"Nango API error deleting connection: {e}")
                raise NangoError(
                    f"Failed to delete connection",
                    status_code=e.response.status_code
                )

    # =========================================================================
    # XERO DATA FETCHING
    # =========================================================================

    async def proxy_request(
        self,
        method: str,
        endpoint: str,
        provider: str,
        connection_id: str,
        params: Optional[Dict] = None,
        data: Optional[Dict] = None
    ) -> Dict[str, Any]:
        """
        Make a proxied API request through Nango.

        Nango handles authentication and token refresh automatically.

        Args:
            method: HTTP method (GET, POST, PUT, DELETE)
            endpoint: API endpoint (e.g., "/api.xro/2.0/BankTransactions")
            provider: Provider key
            connection_id: Connection ID
            params: Query parameters
            data: Request body for POST/PUT

        Returns:
            API response data
        """
        provider_config = self.SUPPORTED_PROVIDERS.get(provider)
        if not provider_config:
            raise NangoError(f"Unsupported provider: {provider}")

        integration_id = provider_config["integration_id"]

        headers = {
            **self.headers,
            "Provider-Config-Key": integration_id,
            "Connection-Id": connection_id
        }

        url = f"{self.base_url}/proxy{endpoint}"

        async with httpx.AsyncClient(timeout=30.0) as client:
            try:
                response = await client.request(
                    method=method,
                    url=url,
                    headers=headers,
                    params=params,
                    json=data
                )
                response.raise_for_status()
                return response.json()

            except httpx.HTTPStatusError as e:
                logger.error(f"Nango proxy error: {e.response.status_code} - {e.response.text}")
                raise NangoError(
                    f"API request failed",
                    status_code=e.response.status_code,
                    details={"endpoint": endpoint, "response": e.response.text}
                )

    async def get_xero_credentials(self, connection_id: str) -> Dict[str, Any]:
        """
        Get Xero access token and tenant ID from Nango connection.

        Returns:
            Dict with 'access_token' and 'tenant_id'
        """
        async with httpx.AsyncClient(timeout=30.0) as client:
            try:
                response = await client.get(
                    f"{self.base_url}/connection/{connection_id}",
                    params={"provider_config_key": "xero"},
                    headers=self.headers
                )
                response.raise_for_status()
                data = response.json()

                creds = data.get("credentials", {})
                connection_config = data.get("connection_config", {})

                return {
                    "access_token": creds.get("access_token"),
                    "tenant_id": connection_config.get("tenant_id")
                }

            except httpx.HTTPStatusError as e:
                logger.error(f"Failed to get Xero credentials: {e}")
                raise NangoError(
                    "Failed to get connection credentials",
                    status_code=e.response.status_code
                )

    async def get_xero_authorized_tenants(self, connection_id: str) -> Dict[str, Any]:
        """
        Fetch the authorized Xero tenants for the current access token.

        Xero exposes this via GET https://api.xero.com/connections.
        An empty list means the token is valid but no tenant is authorized.
        """
        creds = await self.get_xero_credentials(connection_id)
        access_token = creds.get("access_token")
        configured_tenant_id = creds.get("tenant_id")

        if not access_token:
            raise NangoError("Missing access token for Xero connection")

        headers = {
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/json",
        }

        async with httpx.AsyncClient(timeout=30.0) as client:
            try:
                response = await client.get(
                    "https://api.xero.com/connections",
                    headers=headers,
                )
                response.raise_for_status()
                payload = response.json()
                rows: list[dict[str, Any]] = []
                if isinstance(payload, list):
                    rows = [item for item in payload if isinstance(item, dict)]
                elif isinstance(payload, dict):
                    nested = payload.get("connections") or payload.get("items") or []
                    if isinstance(nested, list):
                        rows = [item for item in nested if isinstance(item, dict)]
                return {
                    "configured_tenant_id": configured_tenant_id,
                    "tenants": rows,
                }

            except httpx.HTTPStatusError as e:
                logger.error(
                    "Xero /connections error: %s - %s",
                    e.response.status_code,
                    e.response.text,
                )
                raise NangoError(
                    "Failed to fetch Xero tenants",
                    status_code=e.response.status_code,
                    details={"endpoint": "/connections", "response": e.response.text},
                )

    async def xero_direct_request(
        self,
        method: str,
        endpoint: str,
        connection_id: str,
        params: Optional[Dict] = None,
        data: Optional[Dict] = None
    ) -> Dict[str, Any]:
        """
        Make a direct API request to Xero using credentials from Nango.

        This bypasses the Nango proxy and calls Xero directly.
        """
        # Get credentials from Nango
        creds = await self.get_xero_credentials(connection_id)

        if not creds.get("access_token") or not creds.get("tenant_id"):
            raise NangoError("Missing access token or tenant ID for Xero connection")

        headers = {
            "Authorization": f"Bearer {creds['access_token']}",
            "Xero-Tenant-Id": creds["tenant_id"],
            "Accept": "application/json",
            "Content-Type": "application/json"
        }

        url = f"https://api.xero.com{endpoint}"

        async with httpx.AsyncClient(timeout=60.0) as client:
            try:
                response = await client.request(
                    method=method,
                    url=url,
                    headers=headers,
                    params=params,
                    json=data
                )
                response.raise_for_status()
                return response.json()

            except httpx.HTTPStatusError as e:
                logger.error(f"Xero API error: {e.response.status_code} - {e.response.text}")
                raise NangoError(
                    f"Xero API request failed",
                    status_code=e.response.status_code,
                    details={"endpoint": endpoint, "response": e.response.text}
                )

    async def get_xero_bank_transactions(
        self,
        connection_id: str,
        page: int = 1,
        modified_since: Optional[datetime] = None
    ) -> Dict[str, Any]:
        """
        Fetch bank transactions from Xero.

        Args:
            connection_id: Nango connection ID
            page: Page number for pagination
            modified_since: Only fetch transactions modified after this date

        Returns:
            Bank transactions data from Xero
        """
        params = {"page": page}

        # Use direct Xero API call instead of Nango proxy
        return await self.xero_direct_request(
            method="GET",
            endpoint="/api.xro/2.0/BankTransactions",
            connection_id=connection_id,
            params=params
        )

    async def get_xero_bank_accounts(self, connection_id: str) -> Dict[str, Any]:
        """
        Fetch bank accounts from Xero.

        Args:
            connection_id: Nango connection ID

        Returns:
            Bank accounts data from Xero
        """
        return await self.get_xero_accounts(connection_id=connection_id, where='Type=="BANK"')

    async def get_xero_accounts(
        self,
        connection_id: str,
        where: Optional[str] = None,
        page: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Fetch chart of accounts from Xero.

        Args:
            connection_id: Nango connection ID
            where: Optional Xero where clause
            page: Optional page number

        Returns:
            Accounts data from Xero
        """
        params: Dict[str, Any] = {}
        if where:
            params["where"] = where
        if page is not None:
            params["page"] = page

        return await self.proxy_request(
            method="GET",
            endpoint="/api.xro/2.0/Accounts",
            provider="xero",
            connection_id=connection_id,
            params=params or None,
        )

    async def get_xero_invoices(
        self,
        connection_id: str,
        page: int = 1,
        status: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Fetch invoices from Xero.

        Args:
            connection_id: Nango connection ID
            page: Page number for pagination
            status: Filter by invoice status (DRAFT, SUBMITTED, AUTHORISED, etc.)

        Returns:
            Invoices data from Xero
        """
        params = {"page": page}
        if status:
            params["Statuses"] = status

        return await self.proxy_request(
            method="GET",
            endpoint="/api.xro/2.0/Invoices",
            provider="xero",
            connection_id=connection_id,
            params=params
        )

    async def get_xero_contacts(
        self,
        connection_id: str,
        page: int = 1
    ) -> Dict[str, Any]:
        """
        Fetch contacts (customers/suppliers) from Xero.

        Args:
            connection_id: Nango connection ID
            page: Page number for pagination

        Returns:
            Contacts data from Xero
        """
        return await self.proxy_request(
            method="GET",
            endpoint="/api.xro/2.0/Contacts",
            provider="xero",
            connection_id=connection_id,
            params={"page": page}
        )

    async def get_xero_tax_rates(self, connection_id: str) -> Dict[str, Any]:
        """
        Fetch tax rates from Xero.

        Args:
            connection_id: Nango connection ID

        Returns:
            Tax rates data from Xero
        """
        return await self.proxy_request(
            method="GET",
            endpoint="/api.xro/2.0/TaxRates",
            provider="xero",
            connection_id=connection_id,
        )

    async def get_xero_organisation(self, connection_id: str) -> Dict[str, Any]:
        """
        Fetch organisation details from Xero.

        Useful for getting tenant info and verifying connection.

        Args:
            connection_id: Nango connection ID

        Returns:
            Organisation data from Xero
        """
        return await self.proxy_request(
            method="GET",
            endpoint="/api.xro/2.0/Organisation",
            provider="xero",
            connection_id=connection_id
        )

    # =========================================================================
    # SYNC MANAGEMENT
    # =========================================================================

    async def trigger_sync(
        self,
        provider: str,
        connection_id: str,
        sync_types: Optional[List[str]] = None
    ) -> Dict[str, Any]:
        """
        Trigger a data sync for a connection.

        Note: Nango handles syncs differently based on your plan.
        This method triggers manual sync via Nango's API.

        Args:
            provider: Provider key
            connection_id: Connection ID
            sync_types: Optional list of specific syncs to trigger

        Returns:
            Sync status/result
        """
        provider_config = self.SUPPORTED_PROVIDERS.get(provider)
        if not provider_config:
            raise NangoError(f"Unsupported provider: {provider}")

        integration_id = provider_config["integration_id"]

        async with httpx.AsyncClient() as client:
            try:
                response = await client.post(
                    f"{self.base_url}/sync/trigger",
                    headers=self.headers,
                    json={
                        "provider_config_key": integration_id,
                        "connection_id": connection_id,
                        "syncs": sync_types or []
                    }
                )
                response.raise_for_status()
                return response.json()

            except httpx.HTTPStatusError as e:
                logger.error(f"Nango sync trigger error: {e}")
                raise NangoError(
                    f"Failed to trigger sync",
                    status_code=e.response.status_code
                )

    async def get_sync_status(
        self,
        provider: str,
        connection_id: str
    ) -> Dict[str, Any]:
        """
        Get current sync status for a connection.

        Args:
            provider: Provider key
            connection_id: Connection ID

        Returns:
            Sync status data
        """
        provider_config = self.SUPPORTED_PROVIDERS.get(provider)
        if not provider_config:
            raise NangoError(f"Unsupported provider: {provider}")

        integration_id = provider_config["integration_id"]

        async with httpx.AsyncClient() as client:
            try:
                response = await client.get(
                    f"{self.base_url}/sync/status",
                    headers=self.headers,
                    params={
                        "provider_config_key": integration_id,
                        "connection_id": connection_id
                    }
                )
                response.raise_for_status()
                return response.json()

            except httpx.HTTPStatusError as e:
                logger.error(f"Nango sync status error: {e}")
                raise NangoError(
                    f"Failed to get sync status",
                    status_code=e.response.status_code
                )

    # =========================================================================
    # UTILITY METHODS
    # =========================================================================

    def get_available_providers(self) -> List[Dict[str, Any]]:
        """
        Get list of available providers with their metadata.

        Returns:
            List of provider info dicts
        """
        return [
            {
                "key": key,
                **config,
                "scopes": config["scopes"] if config["available"] else []
            }
            for key, config in self.SUPPORTED_PROVIDERS.items()
        ]

    async def verify_connection(self, provider: str, connection_id: str) -> bool:
        """
        Verify that a connection is valid and working.

        Makes a simple API call to test the connection.

        Args:
            provider: Provider key
            connection_id: Connection ID

        Returns:
            True if connection is valid
        """
        try:
            if provider == "xero":
                await self.get_xero_organisation(connection_id)
            else:
                raise NangoError(f"Verification not implemented for {provider}")

            return True
        except NangoError:
            return False


# Singleton instance
nango_service = NangoService()
