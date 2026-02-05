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
    try:
        from choreo import Choreo, ChoreoConfig
        return Choreo, ChoreoConfig
    except Exception:
        for path in _candidate_sdk_paths():
            if os.path.isdir(path):
                if path not in sys.path:
                    sys.path.insert(0, path)
                try:
                    from choreo import Choreo, ChoreoConfig
                    logger.warning("Using Choreo SDK from local path: %s", path)
                    return Choreo, ChoreoConfig
                except Exception:
                    continue
        raise


Choreo, ChoreoConfig = _try_import()

__all__ = ["Choreo", "ChoreoConfig"]
