from enum import Enum
from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field

class TaskType(str, Enum):
    generate = "generate"

TOPICS = {
    "draft_in": "draft.input",
    "draft_out": "draft.output",
}

class TaskMessage(BaseModel):
    bill_id: str
    task_type: TaskType
    payload: Dict[str, Any] = Field(default_factory=dict)
    trace_id: str = ""
    attempt: int = 1

class Article(BaseModel):
    bill_id: str
    bill_title: Optional[str] = None
    sponsor_bioguide_id: Optional[str] = None
    bill_committee_ids: List[str] = Field(default_factory=list)
    article_content: str
