from sqlalchemy import Column, String, Float, DateTime, ForeignKey, JSON, Integer
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from app.core.database import Base
import uuid
from datetime import datetime

class BrowserSession(Base):
    """Model for storing browser session replay data from Stimulir Browser extension"""
    __tablename__ = "browser_sessions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # References
    task_id = Column(UUID(as_uuid=True), ForeignKey("tasks.id"), nullable=True)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=True)
    user_id = Column(UUID(as_uuid=True), nullable=True)  # From Supabase Auth
    
    # Session metadata
    title = Column(String, nullable=True)
    url = Column(String, nullable=False)
    start_time = Column(DateTime, default=datetime.utcnow)
    end_time = Column(DateTime, nullable=True)
    duration = Column(Integer, nullable=True)  # Duration in seconds
    
    # Session data stored as JSON
    actions = Column(JSON, default=[])  # List of SessionAction objects
    screenshots = Column(JSON, default=[])  # List of {timestamp, url} objects
    network_requests = Column(JSON, default=[])  # List of NetworkRequest objects
    dom_snapshots = Column(JSON, default=[])  # List of DOM snapshots at key moments
    
    # Browser metadata
    browser_info = Column(JSON, default={})  # Browser type, version, etc.
    viewport = Column(JSON, default={})  # Width, height
    
    # Status
    status = Column(String, default="recording")  # recording, completed, failed
    
    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class SessionAction(Base):
    """Individual action within a browser session"""
    __tablename__ = "session_actions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_id = Column(UUID(as_uuid=True), ForeignKey("browser_sessions.id"), nullable=False)
    
    # Action details
    action_type = Column(String, nullable=False)  # click, type, navigate, scroll, form_fill, screenshot
    timestamp = Column(Float, nullable=False)  # Seconds from session start
    description = Column(String, nullable=True)
    
    # Element info (for interactions)
    element_selector = Column(String, nullable=True)
    element_text = Column(String, nullable=True)
    
    # Action data
    value = Column(String, nullable=True)  # For type actions, the input value
    url = Column(String, nullable=True)  # For navigate actions
    coordinates = Column(JSON, nullable=True)  # {x: number, y: number} for click actions
    
    # Screenshot reference
    screenshot_url = Column(String, nullable=True)
    
    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow)

