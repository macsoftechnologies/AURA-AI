from typing import Literal, Optional, Union
from pydantic import BaseModel, Field


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    message: str = Field(
        ...,
        min_length=1,
        max_length=10000
    )

    history: list[ChatMessage] = Field(
        default_factory=list
    )


class RecommendedProduct(BaseModel):
    id: str
    name: str
    category: Optional[str] = None
    pack_size: Optional[str] = None
    price: Optional[Union[float, int, str]] = None
    image_url: Optional[str] = None
    reason: str
    url: str


class ChatResponse(BaseModel):
    response: str
    model: str
    products: list[RecommendedProduct] = Field(default_factory=list)