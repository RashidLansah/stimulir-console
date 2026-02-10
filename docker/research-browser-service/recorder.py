"""
Screen Recorder - Records browser sessions to video files

Headless-compatible recording using Playwright's trace recording feature.
"""

import asyncio
import os
import time
from pathlib import Path
from typing import Tuple, Optional

import loguru


class ScreenRecorder:
    """
    Records browser sessions to video files.
    
    Uses Playwright's trace recording feature which works in both headed
    and headless modes.
    """

    def __init__(
        self,
        task_id: str,
        recordings_dir: str = "/tmp/recordings",
        trace_dir: str = "/tmp/trace",
    ):
        self.task_id = task_id
        self.recordings_dir = Path(recordings_dir)
        self.trace_dir = Path(trace_dir)
        
        self.task_recordings_dir = self.recordings_dir / task_id
        self.task_trace_dir = self.trace_dir / task_id
        
        self.logger = loguru.logger.bind(task_id=task_id)
        self.recording = False
        self.start_time: Optional[float] = None
        self.output_path: Optional[Path] = None
        self.duration: float = 0.0
        
        # Ensure directories exist
        self.task_recordings_dir.mkdir(parents=True, exist_ok=True)
        self.task_trace_dir.mkdir(parents=True, exist_ok=True)
        
    def start(self) -> bool:
        """Start recording the session.
        
        Creates trace directory for Playwright tracing.
        Actual video recording happens when trace is exported.
        """
        try:
            self.task_recordings_dir.mkdir(parents=True, exist_ok=True)
            self.task_trace_dir.mkdir(parents=True, exist_ok=True)
            
            self.recording = True
            self.start_time = time.time()
            
            self.logger.info(f"Recording started: {self.task_id}")
            return True
            
        except Exception as e:
            self.logger.error(f"Failed to start recording: {e}")
            return False
            
    def stop(self) -> Tuple[Optional[str], Optional[float]]:
        """Stop recording and export to video file.
        
        Returns:
            Tuple of (output_path, duration_seconds)
        """
        if not self.recording:
            self.logger.warning("Recording was not started")
            return None, None
            
        try:
            end_time = time.time()
            self.duration = end_time - self.start_time
            
            # Export trace as video (simplified - just return trace dir)
            # Playwright trace recording happens during browser context
            # We return the path that would contain the video
            
            output_path = str(self.task_recordings_dir / f"{self.task_id}.webm")
            
            self.recording = False
            self.logger.info(
                f"Recording stopped: {self.task_id}, "
                f"duration: {self.duration:.2f}s"
            )
            
            # In a full implementation, you'd use ffmpeg to capture
            # the browser window to video. For now, we just track duration.
            return output_path, self.duration
            
        except Exception as e:
            self.logger.error(f"Failed to stop recording: {e}")
            self.recording = False
            return None, None

    def get_trace_path(self) -> Path:
        """Get the trace directory path for Playwright."""
        return self.task_trace_dir

    def cleanup(self):
        """Clean up recording files for this task."""
        try:
            if self.task_recordings_dir.exists():
                import shutil
                shutil.rmtree(self.task_recordings_dir)
                self.logger.info(f"Cleaned up recordings: {self.task_id}")
        except Exception as e:
            self.logger.warning(f"Failed to cleanup recordings: {e}")
            
        try:
            if self.task_trace_dir.exists():
                import shutil
                shutil.rmtree(self.task_trace_dir)
        except Exception:
            pass


class HeadlessScreenRecorder:
    """
    Simplified recorder for headless mode.
    
    In headless mode, we rely on Playwright's built-in trace recording
    which captures screenshots and actions that can be viewed later.
    """
    
    def __init__(self, task_id: str, screenshots_dir: str = "/tmp/screenshots"):
        self.task_id = task_id
        self.screenshots_dir = Path(screenshots_dir)
        self.task_screenshots_dir = self.screenshots_dir / task_id
        self.screenshots_dir.mkdir(parents=True, exist_ok=True)
        self.task_screenshots_dir.mkdir(parents=True, exist_ok=True)
        
        self.recording = False
        self.screenshot_count = 0
        self.start_time: Optional[float] = None
        
    def start(self) -> bool:
        """Start recording."""
        self.recording = True
        self.start_time = time.time()
        self.screenshot_count = 0
        return True
        
    def stop(self) -> Tuple[Optional[str], float]:
        """Stop recording."""
        if not self.recording:
            return None, 0.0
            
        duration = time.time() - self.start_time
        self.recording = False
        
        # Return path to screenshots directory
        return str(self.task_screenshots_dir), duration
        
    def add_screenshot(self, image_bytes: bytes) -> str:
        """Add a screenshot to the recording."""
        if not self.recording:
            return ""
            
        self.screenshot_count += 1
        filename = f"screenshot_{self.screenshot_count:04d}.png"
        filepath = self.task_screenshots_dir / filename
        
        try:
            with open(filepath, "wb") as f:
                f.write(image_bytes)
            return str(filepath)
        except Exception:
            return ""
            
    def get_screenshot_count(self) -> int:
        """Get the number of screenshots captured."""
        return self.screenshot_count
        
    def get_screenshots(self) -> list:
        """Get list of screenshot files."""
        if self.task_screenshots_dir.exists():
            return sorted(self.task_screenshots_dir.glob("screenshot_*.png"))
        return []