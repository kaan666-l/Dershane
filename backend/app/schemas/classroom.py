import uuid
from pydantic import BaseModel, ConfigDict, Field

class ClassroomCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    capacity: int = Field(..., gt=0)
    grade_level: int = Field(default=0)

class ClassroomOut(BaseModel):
    id: uuid.UUID
    name: str
    capacity: int
    grade_level: int
    

    model_config = ConfigDict(from_attributes=True)