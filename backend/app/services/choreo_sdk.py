import os
import sys
import logging
from pathlib import Path
from typing import Tuple, Type

logger = logging.getLogger(__name__)


def _candidate_sdk_paths() -> list[str]:
    paths: list[str] = []
    env_path = os.getenv("CHOREO_SDK_PATH")
    if env_path:
        paths.append(env_path)

    # Fallback to sibling repo: <workspace>/choreo/sdks/python
    try:
        repo_root = Path(__file__).resolve().parents[3]  # stimulir-console/
        workspace_root = repo_root.parent
        paths.append(str(workspace_root / "choreo" / "sdks" / "python"))
    except Exception:
        pass

    return paths


def _try_import() -> Tuple[Type, Type]:
    # Prefer local sibling SDK when available — it has the concurrent WorkerLoop
    # (asyncio.gather-based) vs the installed package which may be a sequential version.
    for path in _candidate_sdk_paths():
        local_init = Path(path) / "choreo" / "__init__.py"
        if local_init.exists():
            if path not in sys.path:
                sys.path.insert(0, path)
            try:
                from choreo import Choreo, ChoreoConfig
                logger.info("Using Choreo SDK from local path (concurrent worker): %s", path)
                return Choreo, ChoreoConfig
            except Exception:
                continue

    # Fall back to installed package
    try:
        from choreo import Choreo, ChoreoConfig
        return Choreo, ChoreoConfig
    except Exception:
        raise


Choreo, ChoreoConfig = _try_import()

__all__ = ["Choreo", "ChoreoConfig"]
