"""
Prompt Manager Service - Version-controlled prompt management.

Provides:
- Seed file discovery and loading
- Non-destructive sync to database
- Prompt retrieval by key, version, or label
- Template variable rendering

Seed files are stored in backend/prompts/ as YAML files.
"""
import glob
import logging
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.prompt import Prompt, PromptType

logger = logging.getLogger(__name__)

# Default prompts directory
PROMPTS_DIR = Path(__file__).parent.parent.parent / "prompts"


class PromptManager:
    """
    Manager for version-controlled prompts.

    Follows these principles:
    - Seed files provide default prompts that can be version-controlled
    - Database stores all versions for audit trail
    - Labels (production, staging, latest) point to specific versions
    - Never destructive - only creates new versions
    """

    def __init__(self, db: AsyncSession, prompts_dir: Path = None):
        self.db = db
        self.prompts_dir = prompts_dir or PROMPTS_DIR

    # =========================================================================
    # SEED FILE DISCOVERY & LOADING
    # =========================================================================

    def discover_seed_files(self) -> List[Path]:
        """
        Discover all prompt seed files in the prompts directory.

        Returns:
            List of paths to seed files (*.yaml, *.yml)
        """
        if not self.prompts_dir.exists():
            logger.warning(f"Prompts directory does not exist: {self.prompts_dir}")
            return []

        yaml_files = list(self.prompts_dir.glob("*.yaml")) + list(self.prompts_dir.glob("*.yml"))
        return sorted(yaml_files, key=lambda p: p.name)

    def get_seed_based_keys(self) -> List[str]:
        """
        Get list of prompt keys that come from seed files.

        These prompts are "protected" - they shouldn't be deleted from the database
        since they're defined in version-controlled seed files.
        """
        keys = []
        for seed_file in self.discover_seed_files():
            try:
                data = self._load_yaml_file(seed_file)
                if isinstance(data, list):
                    for prompt_def in data:
                        if 'key' in prompt_def:
                            keys.append(prompt_def['key'])
                elif isinstance(data, dict) and 'key' in data:
                    keys.append(data['key'])
            except Exception as e:
                logger.error(f"Error reading seed file {seed_file}: {e}")
        return keys

    def is_seed_based(self, key: str) -> bool:
        """Check if a prompt key comes from a seed file."""
        return key in self.get_seed_based_keys()

    def _load_yaml_file(self, file_path: Path) -> Any:
        """Load and parse a YAML file."""
        with open(file_path, 'r', encoding='utf-8') as f:
            return yaml.safe_load(f)

    async def load_seed_file(self, file_path: Path) -> Dict[str, Any]:
        """
        Load a single seed file and sync its prompts to the database.

        Returns:
            Dictionary with results: { success: bool, prompts: list, errors: list }
        """
        result = {
            'file': file_path.name,
            'success': True,
            'prompts': [],
            'errors': []
        }

        try:
            data = self._load_yaml_file(file_path)

            # Handle both single prompt and list of prompts
            prompt_defs = data if isinstance(data, list) else [data]

            for prompt_def in prompt_defs:
                try:
                    prompt_result = await self._sync_prompt_from_def(prompt_def, file_path.name)
                    result['prompts'].append(prompt_result)
                except Exception as e:
                    result['errors'].append({
                        'key': prompt_def.get('key', 'unknown'),
                        'error': str(e)
                    })
                    result['success'] = False

        except Exception as e:
            result['success'] = False
            result['errors'].append({'file': file_path.name, 'error': str(e)})

        return result

    async def _sync_prompt_from_def(
        self,
        prompt_def: Dict[str, Any],
        seed_file: str
    ) -> Dict[str, Any]:
        """
        Sync a prompt definition to the database.

        Only creates a new version if content has changed.
        """
        key = prompt_def['key']
        content = prompt_def['content']
        name = prompt_def.get('name', key.replace('_', ' ').title())

        # Get the latest version for this key
        stmt = select(Prompt).where(Prompt.key == key).order_by(Prompt.version.desc()).limit(1)
        result = await self.db.execute(stmt)
        existing = result.scalar_one_or_none()

        # Check if content has changed
        # If content is unchanged, still enforce requested label.
        if existing and existing.content == content:
            desired_label = prompt_def.get('label')
            if desired_label and existing.label != desired_label:
                # Keep label uniqueness per key while avoiding unnecessary new versions.
                old_labeled_stmt = (
                    select(Prompt)
                    .where(Prompt.key == key)
                    .where(Prompt.label == desired_label)
                    .where(Prompt.id != existing.id)
                )
                old_labeled_result = await self.db.execute(old_labeled_stmt)
                old_labeled = old_labeled_result.scalar_one_or_none()
                if old_labeled:
                    old_labeled.label = None
                    await self.db.flush()

                existing.label = desired_label
                existing.active = True
                await self.db.flush()

                return {
                    'key': key,
                    'action': 'updated',
                    'version': existing.version,
                    'reason': f'label updated to {desired_label}'
                }

            return {
                'key': key,
                'action': 'skipped',
                'version': existing.version,
                'reason': 'content unchanged'
            }

        # Determine new version number
        new_version = (existing.version + 1) if existing else 1

        # Deactivate old label if we're creating a new version with same label
        # This avoids unique constraint violation on (key, label)
        new_label = prompt_def.get('label')
        if existing and new_label and existing.label == new_label:
            existing.label = None  # Clear old label
            existing.active = False  # Deactivate old version
            await self.db.flush()

        # Parse prompt type - convert to string value for database
        prompt_type_value = None
        if 'prompt_type' in prompt_def:
            pt = prompt_def['prompt_type']
            # Handle both string and enum input
            if isinstance(pt, PromptType):
                prompt_type_value = pt.value
            else:
                # Validate and normalize to lowercase
                prompt_type_value = str(pt).lower()
                if prompt_type_value not in ('system', 'utility', 'task'):
                    prompt_type_value = None

        # Create new prompt version
        prompt = Prompt(
            id=uuid.uuid4(),
            key=key,
            name=name,
            content=content,
            prompt_type=prompt_type_value,
            variables=prompt_def.get('variables', {}),
            version=new_version,
            label=prompt_def.get('label'),  # May be None
            active=True,
            change_notes=f"Synced from seed file: {seed_file}",
            parent_prompt_id=existing.id if existing else None,
            seed_file=seed_file,
        )

        self.db.add(prompt)
        await self.db.flush()

        return {
            'key': key,
            'action': 'created',
            'version': new_version,
            'previous_version': existing.version if existing else None
        }

    # =========================================================================
    # BULK SYNC
    # =========================================================================

    async def sync_all_prompts(self) -> Dict[str, Any]:
        """
        Sync all prompts from seed files to database.

        Non-destructive: only creates new versions if content changed.

        Returns:
            Summary of sync results
        """
        results = {
            'synced': 0,
            'skipped': 0,
            'failed': 0,
            'prompts': [],
            'errors': [],
            'synced_at': datetime.utcnow().isoformat()
        }

        seed_files = self.discover_seed_files()

        if not seed_files:
            results['errors'].append({'message': 'No seed files found'})
            return results

        for seed_file in seed_files:
            file_result = await self.load_seed_file(seed_file)

            for prompt_result in file_result['prompts']:
                if prompt_result['action'] in ('created', 'updated'):
                    results['synced'] += 1
                elif prompt_result['action'] == 'skipped':
                    results['skipped'] += 1
                results['prompts'].append(prompt_result)

            results['errors'].extend(file_result['errors'])
            if file_result['errors']:
                results['failed'] += len(file_result['errors'])

        await self.db.commit()

        logger.info(
            f"Prompt sync complete: {results['synced']} synced, "
            f"{results['skipped']} skipped, {results['failed']} failed"
        )

        return results

    # =========================================================================
    # PROMPT RETRIEVAL
    # =========================================================================

    async def load_prompt(self, key: str) -> Optional[Prompt]:
        """
        Load the latest active version of a prompt by key.

        Args:
            key: The prompt key (e.g., "gmail_invoice_search")

        Returns:
            The latest active Prompt or None
        """
        stmt = (
            select(Prompt)
            .where(Prompt.key == key)
            .where(Prompt.active == True)
            .order_by(Prompt.version.desc())
            .limit(1)
        )
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def pull_prompt(
        self,
        key: str,
        *,
        label: str = None,
        version: int = None
    ) -> Optional[Prompt]:
        """
        Pull a prompt by key with optional label or version.

        Must specify either label OR version, not both.

        Args:
            key: The prompt key
            label: Optional label (e.g., "production", "staging")
            version: Optional specific version number

        Returns:
            The matching Prompt or None

        Raises:
            ValueError: If both label and version are specified, or neither
        """
        if label and version:
            raise ValueError("Cannot specify both label and version")

        if not label and not version:
            raise ValueError("Must specify either label or version")

        if label:
            stmt = (
                select(Prompt)
                .where(Prompt.key == key)
                .where(Prompt.label == label)
                .where(Prompt.active == True)
                .order_by(Prompt.version.desc())
                .limit(1)
            )
        else:
            stmt = (
                select(Prompt)
                .where(Prompt.key == key)
                .where(Prompt.version == version)
                .where(Prompt.active == True)
                .limit(1)
            )

        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def get_versions(self, key: str) -> List[Prompt]:
        """Get all versions of a prompt by key, newest first."""
        stmt = (
            select(Prompt)
            .where(Prompt.key == key)
            .order_by(Prompt.version.desc())
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def get_all_prompts(self, active_only: bool = True) -> List[Prompt]:
        """Get the latest version of all prompts."""
        # Use a subquery to get max version per key
        subq = (
            select(Prompt.key, func.max(Prompt.version).label('max_version'))
            .group_by(Prompt.key)
            .subquery()
        )

        stmt = (
            select(Prompt)
            .join(subq, (Prompt.key == subq.c.key) & (Prompt.version == subq.c.max_version))
        )

        if active_only:
            stmt = stmt.where(Prompt.active == True)

        stmt = stmt.order_by(Prompt.key)

        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def get_prompts_by_type(self, prompt_type: PromptType) -> List[Prompt]:
        """Get latest version of all prompts of a specific type."""
        # Get all latest prompts and filter by type
        all_prompts = await self.get_all_prompts(active_only=True)
        # Compare with string value
        type_value = prompt_type.value if isinstance(prompt_type, PromptType) else str(prompt_type).lower()
        return [p for p in all_prompts if p.prompt_type == type_value]

    # =========================================================================
    # PROMPT CREATION & MANAGEMENT
    # =========================================================================

    async def push_prompt(
        self,
        key: str,
        *,
        content: str,
        name: str = None,
        prompt_type: PromptType = None,
        variables: Dict[str, Any] = None,
        label: str = None,
        change_notes: str = None,
        created_by: uuid.UUID = None
    ) -> Prompt:
        """
        Push a new version of a prompt.

        Creates a new version even if content is the same.

        Args:
            key: Prompt key
            content: Prompt content
            name: Display name (defaults to key)
            prompt_type: Type of prompt
            variables: Template variables schema
            label: Optional label for this version
            change_notes: Description of changes
            created_by: User UUID who created this version

        Returns:
            The newly created Prompt
        """
        # Get current latest version
        existing = await self.load_prompt(key)
        new_version = (existing.version + 1) if existing else 1

        # Convert prompt_type enum to string value if provided
        prompt_type_value = None
        if prompt_type is not None:
            prompt_type_value = prompt_type.value if isinstance(prompt_type, PromptType) else str(prompt_type).lower()

        prompt = Prompt(
            id=uuid.uuid4(),
            key=key,
            name=name or key.replace('_', ' ').title(),
            content=content,
            prompt_type=prompt_type_value,
            variables=variables or {},
            version=new_version,
            label=label,
            active=True,
            change_notes=change_notes,
            parent_prompt_id=existing.id if existing else None,
            created_by=created_by,
        )

        self.db.add(prompt)
        await self.db.commit()
        await self.db.refresh(prompt)

        logger.info(f"Pushed prompt {key} v{new_version}")

        return prompt

    async def apply_label(self, key: str, version: int, label: str) -> Prompt:
        """
        Apply a label to a specific version.

        Removes the label from any other version of the same key.

        Args:
            key: Prompt key
            version: Version to label
            label: Label to apply (e.g., "production")

        Returns:
            The updated Prompt

        Raises:
            ValueError: If prompt version not found
        """
        # Remove label from other versions
        stmt = (
            select(Prompt)
            .where(Prompt.key == key)
            .where(Prompt.label == label)
        )
        result = await self.db.execute(stmt)
        for prompt in result.scalars():
            prompt.label = None

        # Apply label to target version
        stmt = (
            select(Prompt)
            .where(Prompt.key == key)
            .where(Prompt.version == version)
        )
        result = await self.db.execute(stmt)
        prompt = result.scalar_one_or_none()

        if not prompt:
            raise ValueError(f"Prompt {key} version {version} not found")

        prompt.label = label
        await self.db.commit()
        await self.db.refresh(prompt)

        logger.info(f"Applied label '{label}' to {key} v{version}")

        return prompt

    async def deactivate_prompt(self, key: str, version: int) -> Prompt:
        """Soft-delete a prompt version."""
        stmt = (
            select(Prompt)
            .where(Prompt.key == key)
            .where(Prompt.version == version)
        )
        result = await self.db.execute(stmt)
        prompt = result.scalar_one_or_none()

        if not prompt:
            raise ValueError(f"Prompt {key} version {version} not found")

        prompt.active = False
        await self.db.commit()

        return prompt

    # =========================================================================
    # TEMPLATE RENDERING
    # =========================================================================

    @staticmethod
    def render(prompt: Prompt, variables: Dict[str, Any]) -> str:
        """
        Render a prompt with variable substitution.

        Supports {{variable_name}} syntax.

        Args:
            prompt: The Prompt object
            variables: Dictionary of variable values

        Returns:
            Rendered prompt content
        """
        content = prompt.content
        for var_name, value in variables.items():
            placeholder = f"{{{{{var_name}}}}}"
            content = content.replace(placeholder, str(value))
        return content

    async def load_and_render(
        self,
        key: str,
        variables: Dict[str, Any],
        *,
        label: str = None,
        version: int = None
    ) -> Optional[str]:
        """
        Load a prompt and render it with variables in one call.

        Args:
            key: Prompt key
            variables: Variable values for rendering
            label: Optional label (uses latest if not specified)
            version: Optional specific version

        Returns:
            Rendered prompt content or None if not found
        """
        if label or version:
            prompt = await self.pull_prompt(key, label=label, version=version)
        else:
            prompt = await self.load_prompt(key)

        if not prompt:
            return None

        return self.render(prompt, variables)


# =========================================================================
# CONVENIENCE FUNCTIONS
# =========================================================================

async def get_prompt_manager(db: AsyncSession) -> PromptManager:
    """Factory function to create a PromptManager instance."""
    return PromptManager(db)


async def load_prompt(db: AsyncSession, key: str, **kwargs) -> Optional[Prompt]:
    """Convenience function to load a prompt."""
    manager = PromptManager(db)
    if kwargs:
        return await manager.pull_prompt(key, **kwargs)
    return await manager.load_prompt(key)


async def render_prompt(
    db: AsyncSession,
    key: str,
    variables: Dict[str, Any],
    **kwargs
) -> Optional[str]:
    """Convenience function to load and render a prompt."""
    manager = PromptManager(db)
    return await manager.load_and_render(key, variables, **kwargs)
