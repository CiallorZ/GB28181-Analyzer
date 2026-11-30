import unicodedata

from pydantic import BaseModel, Field, field_validator


class ConfirmedPair(BaseModel):
    """工程师确认的跨抓包会话配对（候选匹配不自动生效）。"""
    session_a_id: int
    session_b_id: int
    confidence: str | None = Field(default=None, pattern='^(high|medium|low)$')


class ComparisonCreate(BaseModel):
    task_a_id: int
    task_b_id: int
    label_a: str | None = Field(default=None, max_length=100)
    label_b: str | None = Field(default=None, max_length=100)
    confirmed_pairs: list[ConfirmedPair] = Field(default_factory=list, max_length=50)

    @field_validator('label_a', 'label_b')
    @classmethod
    def clean_label(cls, value):
        if value is None:
            return None
        return ''.join(c for c in value if not unicodedata.category(c).startswith('C')).strip() or None
