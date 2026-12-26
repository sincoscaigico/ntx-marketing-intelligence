"""Shared Typed Schemas for Pagination."""

from __future__ import annotations

import math
from typing import Any

from pydantic import BaseModel, Field


class PaginationMeta(BaseModel):
    """Database-level pagination metadata for list endpoints."""

    page: int = Field(..., ge=1, description="Trang hiện tại (bắt đầu từ 1)")
    page_size: int = Field(..., ge=1, le=100, description="Số bản ghi tối đa mỗi trang")
    total: int = Field(..., ge=0, description="Tổng số bản ghi thuộc phạm vi quyền hiện tại")
    total_pages: int = Field(..., ge=0, description="Tổng số trang")
    has_next: bool = Field(..., description="Còn trang kế tiếp hay không")
    has_previous: bool = Field(..., description="Có trang trước đó hay không")


def build_pagination_meta(*, page: int, page_size: int, total: int) -> dict[str, Any]:
    """Compute pagination metadata from scoped SQL count."""
    safe_total = max(0, int(total))
    total_pages = math.ceil(safe_total / page_size) if safe_total > 0 else 0
    return {
        "page": page,
        "page_size": page_size,
        "total": safe_total,
        "total_pages": total_pages,
        "has_next": page < total_pages,
        "has_previous": page > 1 and total_pages > 0,
    }
