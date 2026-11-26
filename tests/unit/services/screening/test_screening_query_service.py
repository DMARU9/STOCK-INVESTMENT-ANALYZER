"""Story 3.2: ScreeningQueryService の sort 転送テスト.

API の fake テストでは Service 内部の正規化・転送を検証できないため、
実 Service を Repository fake と組み合わせて transfers を固定する。
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.schemas.screening import ScreeningCondition
from app.services.screening.screening_query_service import ScreeningQueryService


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "sort_by,sort_dir,expected",
    [
        ("roe", "desc", ("roe", "desc")),
        ("pbr", "asc", ("pbr", "asc")),
        ("drop_table", "sideways", ("symbol", "asc")),
        (None, None, ("symbol", "asc")),
    ],
)
async def test_service_normalizes_and_forwards_sort(sort_by, sort_dir, expected):
    """検証済み sort が Repository へ転送され、envelope が維持される。"""
    repository = SimpleNamespace(run_page=AsyncMock(return_value=([], 0)))
    service = ScreeningQueryService(repository=repository)
    result = await service.run(
        ScreeningCondition(), limit=100, offset=0, sort_by=sort_by, sort_dir=sort_dir
    )
    kwargs = repository.run_page.await_args.kwargs
    assert (kwargs["sort_by"], kwargs["sort_dir"]) == expected
    assert result.total == 0 and result.next_cursor is None
