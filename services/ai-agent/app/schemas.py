"""请求体模型（FastAPI 校验失败会被全局异常处理器转成 400 + 40001）。"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field, model_validator


class DiagnoseRequest(BaseModel):
    """``POST /api/v1/ai/diagnose`` 请求体。

    - ``submission_id``：必填，正整数。
    - ``user_question``：可选，允许缺省或 ``null``，统一归一化成 ``""``。
    - ``stream``：可选，默认 ``true``（流式 SSE）。
    """

    submission_id: int = Field(..., gt=0, description="提交记录 ID")
    user_question: Optional[str] = Field(default=None, description="用户附加提问，可为空")
    stream: bool = Field(default=True, description="是否返回 SSE 流")

    @model_validator(mode="after")
    def _normalize(self) -> "DiagnoseRequest":
        # 契约：user_question 允许缺省或 null，统一转成空字符串
        self.user_question = (self.user_question or "").strip()
        return self
