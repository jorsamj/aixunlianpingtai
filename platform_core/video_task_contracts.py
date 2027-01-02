from typing import Literal

from pydantic import BaseModel, Field


class VideoFrameSelection(BaseModel):
    mode: Literal['explicit', 'filtered']
    frame_indices: list[int] = Field(default_factory=list, max_length=5000)
    excluded_frame_indices: list[int] = Field(default_factory=list, max_length=5000)


class VideoFrameIngestion(BaseModel):
    manifest_revision: str = Field(pattern=r'^[0-9a-f]{64}$')
    selection: VideoFrameSelection
    purpose: Literal['unclassified', 'positive', 'negative']
    label_codes: list[str] = Field(default_factory=list, max_length=100)
    category_ids: list[str] = Field(default_factory=list, max_length=100)
    affirmative_negative: bool = False
