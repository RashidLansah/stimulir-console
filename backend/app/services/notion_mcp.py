"""
Notion MCP Integration Service

Handles workspace setup, artifact publishing, and syncing with Notion via MCP protocol.
Uses the official Notion MCP server for structured data operations.
"""

import httpx
import json
import logging
from typing import Optional, Dict, Any, List
from datetime import datetime
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.config import settings
from app.models.growth import (
    GrowthNotionConfig,
    GrowthArtifact,
    GrowthLead,
    GrowthPlaybook,
    GrowthICP,
    ArtifactType,
    ArtifactStatus,
    PipelineStage,
)

logger = logging.getLogger(__name__)


# Default workspace structure for Growth Engine
DEFAULT_WORKSPACE_STRUCTURE = {
    "growth_hub": {
        "name": "Growth Hub",
        "icon": "rocket",
        "children": {
            "dashboard": {
                "name": "Dashboard",
                "icon": "chart_with_upwards_trend",
                "type": "database",
                "properties": {
                    "Metric": {"type": "title"},
                    "Value": {"type": "number"},
                    "Change": {"type": "rich_text"},
                    "Period": {"type": "select", "options": ["Daily", "Weekly", "Monthly"]},
                    "Updated": {"type": "date"},
                }
            },
            "pipeline": {
                "name": "Pipeline",
                "icon": "funnel",
                "type": "database",
                "properties": {
                    "Name": {"type": "title"},
                    "Company": {"type": "rich_text"},
                    "Stage": {"type": "select", "options": [
                        "Discovery", "Qualified", "Engaged", "Demo", "Proposal", "Negotiation", "Closed Won", "Closed Lost"
                    ]},
                    "ICP": {"type": "select"},
                    "Value": {"type": "number"},
                    "Owner": {"type": "people"},
                    "Last Contact": {"type": "date"},
                    "Source": {"type": "select", "options": ["LinkedIn", "Twitter", "Reddit", "HN", "Inbound", "Referral"]},
                }
            },
            "leads": {
                "name": "Leads",
                "icon": "bust_in_silhouette",
                "type": "database",
                "properties": {
                    "Name": {"type": "title"},
                    "Company": {"type": "rich_text"},
                    "Title": {"type": "rich_text"},
                    "Email": {"type": "email"},
                    "LinkedIn": {"type": "url"},
                    "Score": {"type": "number"},
                    "ICP Match": {"type": "select"},
                    "Status": {"type": "select", "options": ["New", "Contacted", "Qualified", "Disqualified"]},
                    "Assignee": {"type": "people"},
                    "Notes": {"type": "rich_text"},
                }
            },
        }
    },
    "content_factory": {
        "name": "Content Factory",
        "icon": "factory",
        "children": {
            "playbooks": {
                "name": "Playbooks",
                "icon": "book",
                "type": "database",
                "properties": {
                    "Name": {"type": "title"},
                    "ICP": {"type": "select"},
                    "Stage": {"type": "select", "options": ["Awareness", "Consideration", "Decision"]},
                    "Status": {"type": "select", "options": ["Draft", "Active", "Archived"]},
                    "Conversion Rate": {"type": "number"},
                    "Last Updated": {"type": "date"},
                }
            },
            "artifacts": {
                "name": "Artifacts",
                "icon": "package",
                "type": "database",
                "properties": {
                    "Title": {"type": "title"},
                    "Type": {"type": "select", "options": [
                        "Cold Email", "LinkedIn Message", "Blog Post", "Case Study",
                        "One-Pager", "Battlecard", "ROI Calculator", "Demo Script"
                    ]},
                    "Playbook": {"type": "relation"},
                    "ICP": {"type": "select"},
                    "Status": {"type": "select", "options": ["Draft", "Review", "Published", "Archived"]},
                    "Performance": {"type": "number"},
                    "Created": {"type": "date"},
                }
            },
            "templates": {
                "name": "Templates",
                "icon": "page_facing_up",
                "type": "page",
            }
        }
    },
    "research": {
        "name": "Research",
        "icon": "mag",
        "children": {
            "signals": {
                "name": "Demand Signals",
                "icon": "satellite_antenna",
                "type": "database",
                "properties": {
                    "Signal": {"type": "title"},
                    "Source": {"type": "select", "options": ["Reddit", "Twitter", "LinkedIn", "HN", "G2", "Product Hunt"]},
                    "Topic": {"type": "select"},
                    "Sentiment": {"type": "select", "options": ["Positive", "Neutral", "Negative", "Question"]},
                    "Intent Score": {"type": "number"},
                    "URL": {"type": "url"},
                    "Captured": {"type": "date"},
                    "Status": {"type": "select", "options": ["New", "Qualified", "Converted", "Dismissed"]},
                }
            },
            "icps": {
                "name": "ICPs",
                "icon": "dart",
                "type": "database",
                "properties": {
                    "Name": {"type": "title"},
                    "Description": {"type": "rich_text"},
                    "Company Size": {"type": "multi_select", "options": ["1-10", "11-50", "51-200", "201-1000", "1000+"]},
                    "Industries": {"type": "multi_select"},
                    "Job Titles": {"type": "multi_select"},
                    "Pain Points": {"type": "rich_text"},
                    "Lead Count": {"type": "number"},
                    "Conversion Rate": {"type": "number"},
                }
            },
            "experiments": {
                "name": "Experiments",
                "icon": "test_tube",
                "type": "database",
                "properties": {
                    "Name": {"type": "title"},
                    "Hypothesis": {"type": "rich_text"},
                    "Type": {"type": "select", "options": ["Message", "Channel", "Audience", "Offer"]},
                    "Status": {"type": "select", "options": ["Draft", "Running", "Completed", "Cancelled"]},
                    "Results": {"type": "rich_text"},
                    "Confidence": {"type": "number"},
                    "Started": {"type": "date"},
                    "Completed": {"type": "date"},
                }
            }
        }
    }
}


class NotionMCPClient:
    """
    Minimal Notion REST API client.

    This is used for scoped ops sync (Growth: Artifacts + Playbooks, Finance: close checklist).
    Despite the name, it does not speak MCP/JSON-RPC.
    """
    
    def __init__(self, integration_token: Optional[str] = None, api_base_url: Optional[str] = None):
        self.integration_token = integration_token or settings.NOTION_INTEGRATION_TOKEN
        self.api_base_url = (
            (api_base_url or getattr(settings, "NOTION_API_BASE_URL", "") or "https://api.notion.com").rstrip("/")
        )
        self.timeout = httpx.Timeout(30.0, connect=10.0)
    
    def _headers(self) -> Dict[str, str]:
        if not self.integration_token:
            raise ValueError("Notion integration token not configured")
        return {
            "Authorization": f"Bearer {self.integration_token}",
            "Content-Type": "application/json",
            "Notion-Version": "2022-06-28",
            "User-Agent": "stimulir-console",
        }

    async def _request(self, method: str, path: str, *, json: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        url = f"{self.api_base_url}{path}"
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.request(method, url, json=json, headers=self._headers())
        try:
            data: Any = resp.json() if resp.text else {}
        except Exception:
            data = {}
        if resp.status_code >= 400:
            msg = ""
            if isinstance(data, dict):
                msg = str(data.get("message") or data.get("error") or "")
            msg = (msg or resp.text or "").strip().replace("\n", " ")
            msg = msg[:200] if msg else ""
            raise ValueError(f"Notion API error: HTTP {resp.status_code}{(': ' + msg) if msg else ''}")
        return data if isinstance(data, dict) else {}

    async def get_me(self) -> Dict[str, Any]:
        """Fetch the current user. Useful for validating the token."""
        return await self._request("GET", "/v1/users/me")
    
    async def search(self, query: Optional[str] = None, filter_type: Optional[str] = None) -> List[Dict[str, Any]]:
        """Search for pages or databases in Notion.

        Notion's search API supports omitting the query to return a default set of results
        (typically recently edited items) scoped to what the integration token can access.
        """

        params: Dict[str, Any] = {
            "page_size": 20,
            "sort": {"direction": "descending", "timestamp": "last_edited_time"},
        }
        q = (query or "").strip()
        if q:
            params["query"] = q
        if filter_type:
            params["filter"] = {"property": "object", "value": filter_type}

        result = await self._request("POST", "/v1/search", json=params)
        results = result.get("results")
        return results if isinstance(results, list) else []
    
    async def create_page(
        self,
        parent_id: str,
        title: str,
        icon: Optional[str] = None,
        properties: Optional[Dict[str, Any]] = None,
        children: Optional[List[Dict[str, Any]]] = None,
        is_database: bool = False
    ) -> Dict[str, Any]:
        """Create a new page or database in Notion."""
        params: Dict[str, Any] = {"parent": {"page_id": parent_id} if not is_database else {"database_id": parent_id}, "properties": properties or {}}
        
        # Set title based on whether it's a database or page
        if is_database:
            params["properties"]["Name"] = {"title": [{"text": {"content": title}}]}
        else:
            params["properties"]["title"] = {"title": [{"text": {"content": title}}]}
        
        if icon:
            params["icon"] = {"type": "emoji", "emoji": self._get_emoji(icon)}
        
        if children:
            params["children"] = children

        if is_database:
            # Notion DB creation uses /v1/databases, not /v1/pages.
            return await self._request("POST", "/v1/databases", json=params)
        return await self._request("POST", "/v1/pages", json=params)
    
    async def create_database(
        self,
        parent_id: str,
        title: str,
        properties: Dict[str, Any],
        icon: Optional[str] = None
    ) -> Dict[str, Any]:
        """Create a new database in Notion."""
        # Convert our simplified property format to Notion's format
        notion_properties = {}
        for prop_name, prop_config in properties.items():
            notion_properties[prop_name] = self._convert_property(prop_config)
        
        params = {
            "parent": {"page_id": parent_id},
            "title": [{"type": "text", "text": {"content": title[:2000]}}],
            "properties": notion_properties
        }
        
        if icon:
            params["icon"] = {"type": "emoji", "emoji": self._get_emoji(icon)}
        
        return await self._request("POST", "/v1/databases", json=params)
    
    async def add_database_item(
        self,
        database_id: str,
        properties: Dict[str, Any],
        children: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Add an item to a Notion database."""
        params: Dict[str, Any] = {
            "parent": {"database_id": database_id},
            "properties": properties,
        }

        if children:
            params["children"] = children

        return await self._request("POST", "/v1/pages", json=params)
    
    async def update_page(
        self,
        page_id: str,
        properties: Optional[Dict[str, Any]] = None,
        children: Optional[List[Dict[str, Any]]] = None
    ) -> Dict[str, Any]:
        """Update an existing page."""
        if properties:
            await self._request("PATCH", f"/v1/pages/{page_id}", json={"properties": properties})
        if children:
            await self._request("PATCH", f"/v1/blocks/{page_id}/children", json={"children": children})
        return await self.get_page(page_id)
    
    async def get_page(self, page_id: str) -> Dict[str, Any]:
        """Get a page by ID."""
        return await self._request("GET", f"/v1/pages/{page_id}")
    
    async def get_database(self, database_id: str) -> Dict[str, Any]:
        """Get a database by ID."""
        return await self._request("GET", f"/v1/databases/{database_id}")
    
    async def query_database(
        self,
        database_id: str,
        filter_obj: Optional[Dict[str, Any]] = None,
        sorts: Optional[List[Dict[str, Any]]] = None
    ) -> List[Dict[str, Any]]:
        """Query a database with optional filters and sorts."""
        params: Dict[str, Any] = {}
        
        if filter_obj:
            params["filter"] = filter_obj
        if sorts:
            params["sorts"] = sorts
        
        result = await self._request("POST", f"/v1/databases/{database_id}/query", json=params)
        results = result.get("results")
        return results if isinstance(results, list) else []
    
    def _convert_property(self, prop_config: Dict[str, Any]) -> Dict[str, Any]:
        """Convert simplified property config to Notion format."""
        prop_type = prop_config.get("type", "rich_text")
        
        if prop_type == "title":
            return {"title": {}}
        elif prop_type == "rich_text":
            return {"rich_text": {}}
        elif prop_type == "number":
            return {"number": {"format": "number"}}
        elif prop_type == "select":
            options = [{"name": opt} for opt in prop_config.get("options", [])]
            return {"select": {"options": options}}
        elif prop_type == "multi_select":
            options = [{"name": opt} for opt in prop_config.get("options", [])]
            return {"multi_select": {"options": options}}
        elif prop_type == "date":
            return {"date": {}}
        elif prop_type == "url":
            return {"url": {}}
        elif prop_type == "email":
            return {"email": {}}
        elif prop_type == "people":
            return {"people": {}}
        elif prop_type == "relation":
            return {"relation": {"database_id": prop_config.get("database_id", "")}}
        elif prop_type == "checkbox":
            return {"checkbox": {}}
        else:
            return {"rich_text": {}}
    
    def _get_emoji(self, icon_name: str) -> str:
        """Convert icon name to emoji."""
        emoji_map = {
            "rocket": "🚀",
            "chart_with_upwards_trend": "📈",
            "funnel": "🔻",
            "bust_in_silhouette": "👤",
            "factory": "🏭",
            "book": "📖",
            "package": "📦",
            "page_facing_up": "📄",
            "mag": "🔍",
            "satellite_antenna": "📡",
            "dart": "🎯",
            "test_tube": "🧪",
            "sparkles": "✨",
            "fire": "🔥",
            "star": "⭐",
            "lightning": "⚡",
            "check": "✅",
            "warning": "⚠️",
            "bulb": "💡",
            "gear": "⚙️",
        }
        return emoji_map.get(icon_name, "📌")


class NotionWorkspaceService:
    """Service for managing Notion workspace structure for Growth Engine."""
    
    def __init__(self, db: AsyncSession):
        self.db = db
        self.client = NotionMCPClient()
    
    async def get_config(self, business_profile_id: str) -> Optional[GrowthNotionConfig]:
        """Get Notion configuration for a business."""
        result = await self.db.execute(
            select(GrowthNotionConfig)
            .where(GrowthNotionConfig.business_profile_id == business_profile_id)
        )
        return result.scalar_one_or_none()
    
    async def setup_workspace(
        self,
        business_profile_id: str,
        root_page_id: str,
        integration_token: Optional[str] = None
    ) -> GrowthNotionConfig:
        """
        Set up the complete Growth Engine workspace structure in Notion.
        
        Creates the full hierarchy of pages and databases needed for:
        - Growth Hub (Dashboard, Pipeline, Leads)
        - Content Factory (Playbooks, Artifacts, Templates)
        - Research (Signals, ICPs, Experiments)
        """
        if integration_token:
            self.client = NotionMCPClient(integration_token=integration_token)
        
        # Check for existing config
        existing_config = await self.get_config(business_profile_id)
        if existing_config:
            # Update existing config
            existing_config.root_page_id = root_page_id
            existing_config.setup_completed_at = None  # Reset for re-setup
            config = existing_config
        else:
            # Create new config
            config = GrowthNotionConfig(
                business_profile_id=business_profile_id,
                root_page_id=root_page_id,
                integration_token=integration_token,
            )
            self.db.add(config)
        
        await self.db.flush()
        
        # Store created page/database IDs
        page_ids = {}
        
        try:
            # Create workspace structure
            for section_key, section_config in DEFAULT_WORKSPACE_STRUCTURE.items():
                section_page = await self.client.create_page(
                    parent_id=root_page_id,
                    title=section_config["name"],
                    icon=section_config.get("icon"),
                )
                section_id = section_page["id"]
                page_ids[section_key] = section_id
                
                # Create children (databases or pages)
                if "children" in section_config:
                    for child_key, child_config in section_config["children"].items():
                        if child_config.get("type") == "database":
                            db_result = await self.client.create_database(
                                parent_id=section_id,
                                title=child_config["name"],
                                properties=child_config.get("properties", {}),
                                icon=child_config.get("icon"),
                            )
                            page_ids[f"{section_key}_{child_key}"] = db_result["id"]
                        else:
                            page_result = await self.client.create_page(
                                parent_id=section_id,
                                title=child_config["name"],
                                icon=child_config.get("icon"),
                            )
                            page_ids[f"{section_key}_{child_key}"] = page_result["id"]
            
            # Update config with page IDs
            config.page_ids = page_ids
            config.setup_completed_at = datetime.utcnow()
            
            await self.db.commit()
            await self.db.refresh(config)
            
            logger.info(f"Notion workspace setup completed for business {business_profile_id}")
            return config
            
        except Exception as e:
            await self.db.rollback()
            logger.error(f"Failed to setup Notion workspace: {str(e)}")
            raise
    
    async def get_workspace_status(self, business_profile_id: str) -> Dict[str, Any]:
        """Get the current status of the Notion workspace."""
        config = await self.get_config(business_profile_id)
        
        if not config:
            return {
                "configured": False,
                "setup_completed": False,
                "root_page_id": None,
                "page_ids": {},
                "last_sync": None,
            }
        
        return {
            "configured": True,
            "setup_completed": config.setup_completed_at is not None,
            "root_page_id": config.root_page_id,
            "page_ids": config.page_ids or {},
            "last_sync": config.last_sync_at.isoformat() if config.last_sync_at else None,
            "setup_completed_at": config.setup_completed_at.isoformat() if config.setup_completed_at else None,
        }


class NotionPublishService:
    """Service for publishing Growth Engine data to Notion."""
    
    def __init__(self, db: AsyncSession):
        self.db = db
        self.client = NotionMCPClient()
    
    async def _get_config(self, business_profile_id: str) -> GrowthNotionConfig:
        """Get and validate Notion configuration."""
        result = await self.db.execute(
            select(GrowthNotionConfig)
            .where(GrowthNotionConfig.business_profile_id == business_profile_id)
            .where(GrowthNotionConfig.setup_completed_at.isnot(None))
        )
        config = result.scalar_one_or_none()
        
        if not config:
            raise ValueError("Notion workspace not configured or setup incomplete")
        
        if config.integration_token:
            self.client = NotionMCPClient(integration_token=config.integration_token)
        
        return config
    
    async def publish_artifact(
        self,
        business_profile_id: str,
        artifact_id: str
    ) -> Dict[str, Any]:
        """Publish an artifact to Notion."""
        config = await self._get_config(business_profile_id)
        
        # Get the artifact
        result = await self.db.execute(
            select(GrowthArtifact)
            .where(GrowthArtifact.id == artifact_id)
            .where(GrowthArtifact.business_profile_id == business_profile_id)
        )
        artifact = result.scalar_one_or_none()
        
        if not artifact:
            raise ValueError(f"Artifact {artifact_id} not found")
        
        # Get artifacts database ID
        artifacts_db_id = config.page_ids.get("content_factory_artifacts")
        if not artifacts_db_id:
            raise ValueError("Artifacts database not found in Notion workspace")
        
        # Prepare properties for Notion
        properties = {
            "Title": {"title": [{"text": {"content": artifact.title}}]},
            "Type": {"select": {"name": artifact.artifact_type.value}},
            "Status": {"select": {"name": "Published"}},
            "Created": {"date": {"start": artifact.created_at.isoformat()}},
        }
        
        if artifact.icp_id:
            # Get ICP name
            icp_result = await self.db.execute(
                select(GrowthICP).where(GrowthICP.id == artifact.icp_id)
            )
            icp = icp_result.scalar_one_or_none()
            if icp:
                properties["ICP"] = {"select": {"name": icp.name}}
        
        # Create content blocks
        children = []
        
        # Add metadata section
        children.append({
            "object": "block",
            "type": "callout",
            "callout": {
                "icon": {"type": "emoji", "emoji": "📋"},
                "rich_text": [{"text": {"content": f"Type: {artifact.artifact_type.value} | Status: Published"}}]
            }
        })
        
        # Add main content
        if artifact.content:
            # Split content into paragraphs
            paragraphs = artifact.content.split("\n\n")
            for para in paragraphs:
                if para.strip():
                    children.append({
                        "object": "block",
                        "type": "paragraph",
                        "paragraph": {
                            "rich_text": [{"text": {"content": para.strip()[:2000]}}]  # Notion limit
                        }
                    })
        
        # Create the page in Notion
        if artifact.notion_page_id:
            # Update existing page
            await self.client.update_page(
                page_id=artifact.notion_page_id,
                properties=properties,
                children=children
            )
            notion_result = {"id": artifact.notion_page_id}
        else:
            # Create new page
            notion_result = await self.client.add_database_item(
                database_id=artifacts_db_id,
                properties=properties
            )
            
            # Update artifact with Notion page ID
            artifact.notion_page_id = notion_result["id"]
        
        # Update artifact status
        artifact.status = ArtifactStatus.PUBLISHED
        artifact.published_at = datetime.utcnow()
        
        await self.db.commit()
        
        logger.info(f"Published artifact {artifact_id} to Notion page {notion_result['id']}")
        
        return {
            "artifact_id": artifact_id,
            "notion_page_id": notion_result["id"],
            "status": "published"
        }
    
    async def publish_lead(
        self,
        business_profile_id: str,
        lead_id: str
    ) -> Dict[str, Any]:
        """Publish a lead to Notion."""
        config = await self._get_config(business_profile_id)
        
        # Get the lead
        result = await self.db.execute(
            select(GrowthLead)
            .where(GrowthLead.id == lead_id)
            .where(GrowthLead.business_profile_id == business_profile_id)
        )
        lead = result.scalar_one_or_none()
        
        if not lead:
            raise ValueError(f"Lead {lead_id} not found")
        
        # Get leads database ID
        leads_db_id = config.page_ids.get("growth_hub_leads")
        if not leads_db_id:
            raise ValueError("Leads database not found in Notion workspace")
        
        # Prepare properties
        properties = {
            "Name": {"title": [{"text": {"content": lead.name}}]},
            "Company": {"rich_text": [{"text": {"content": lead.company_name or ""}}]},
            "Title": {"rich_text": [{"text": {"content": lead.title or ""}}]},
            "Score": {"number": lead.score or 0},
            "Status": {"select": {"name": lead.stage.value.replace("_", " ").title()}},
        }
        
        if lead.email:
            properties["Email"] = {"email": lead.email}
        
        if lead.linkedin_url:
            properties["LinkedIn"] = {"url": lead.linkedin_url}
        
        # Get ICP name if set
        if lead.icp_id:
            icp_result = await self.db.execute(
                select(GrowthICP).where(GrowthICP.id == lead.icp_id)
            )
            icp = icp_result.scalar_one_or_none()
            if icp:
                properties["ICP Match"] = {"select": {"name": icp.name}}
        
        # Create or update in Notion
        if lead.notion_page_id:
            await self.client.update_page(
                page_id=lead.notion_page_id,
                properties=properties
            )
            notion_result = {"id": lead.notion_page_id}
        else:
            notion_result = await self.client.add_database_item(
                database_id=leads_db_id,
                properties=properties
            )
            lead.notion_page_id = notion_result["id"]
        
        await self.db.commit()
        
        return {
            "lead_id": lead_id,
            "notion_page_id": notion_result["id"],
            "status": "synced"
        }
    
    async def sync_all(
        self,
        business_profile_id: str,
        sync_leads: bool = True,
        sync_artifacts: bool = True,
        sync_playbooks: bool = True
    ) -> Dict[str, Any]:
        """Sync all Growth Engine data to Notion."""
        config = await self._get_config(business_profile_id)
        
        results = {
            "leads_synced": 0,
            "artifacts_synced": 0,
            "playbooks_synced": 0,
            "errors": []
        }
        
        # Sync leads
        if sync_leads:
            leads_result = await self.db.execute(
                select(GrowthLead)
                .where(GrowthLead.business_profile_id == business_profile_id)
            )
            leads = leads_result.scalars().all()
            
            for lead in leads:
                try:
                    await self.publish_lead(business_profile_id, str(lead.id))
                    results["leads_synced"] += 1
                except Exception as e:
                    results["errors"].append(f"Lead {lead.id}: {str(e)}")
        
        # Sync artifacts
        if sync_artifacts:
            artifacts_result = await self.db.execute(
                select(GrowthArtifact)
                .where(GrowthArtifact.business_profile_id == business_profile_id)
                .where(GrowthArtifact.status != ArtifactStatus.DRAFT)
            )
            artifacts = artifacts_result.scalars().all()
            
            for artifact in artifacts:
                try:
                    await self.publish_artifact(business_profile_id, str(artifact.id))
                    results["artifacts_synced"] += 1
                except Exception as e:
                    results["errors"].append(f"Artifact {artifact.id}: {str(e)}")
        
        # Update last sync time
        config.last_sync_at = datetime.utcnow()
        await self.db.commit()
        
        logger.info(
            f"Notion sync completed for business {business_profile_id}: "
            f"{results['leads_synced']} leads, {results['artifacts_synced']} artifacts"
        )
        
        return results


# Convenience functions for use in API endpoints

async def setup_notion_workspace(
    db: AsyncSession,
    business_profile_id: str,
    root_page_id: str,
    integration_token: Optional[str] = None
) -> GrowthNotionConfig:
    """Set up Notion workspace for Growth Engine."""
    service = NotionWorkspaceService(db)
    return await service.setup_workspace(business_profile_id, root_page_id, integration_token)


async def get_notion_status(
    db: AsyncSession,
    business_profile_id: str
) -> Dict[str, Any]:
    """Get Notion workspace status."""
    service = NotionWorkspaceService(db)
    return await service.get_workspace_status(business_profile_id)


async def publish_artifact_to_notion(
    db: AsyncSession,
    business_profile_id: str,
    artifact_id: str
) -> Dict[str, Any]:
    """Publish an artifact to Notion."""
    service = NotionPublishService(db)
    return await service.publish_artifact(business_profile_id, artifact_id)


async def sync_all_to_notion(
    db: AsyncSession,
    business_profile_id: str,
    sync_leads: bool = True,
    sync_artifacts: bool = True,
    sync_playbooks: bool = True
) -> Dict[str, Any]:
    """Sync all data to Notion."""
    service = NotionPublishService(db)
    return await service.sync_all(
        business_profile_id,
        sync_leads=sync_leads,
        sync_artifacts=sync_artifacts,
        sync_playbooks=sync_playbooks
    )
