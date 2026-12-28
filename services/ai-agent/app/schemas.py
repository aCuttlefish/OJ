"""请求体模型（FastAPI 校验失败会被全局异常处理器转成 400 + 40001）。"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator

MAX_HISTORY_INPUT = 10
MAX_HISTORY_KEPT = 6
MAX_TURN_CHARS = 2000


class ChatTurn(BaseModel):
    """多轮追问时的单条历史消息。"""

    role: Literal["user", "assistant"]
    content: str = Field(..., description="消息正文，自动去除首尾空白并截断至 2000 字符")

    @model_validator(mode="after")
    def _clean(self) -> "ChatTurn":
        self.content = (self.content or "").strip()[:MAX_TURN_CHARS]
        return self


class DiagnoseRequest(BaseModel):
    """``POST /api/v1/ai/diagnose`` 请求体。

    - ``submission_id``：必填，正整数。
    - ``user_question``：可选，允许缺省或 ``null``，统一归一化成 ``""``。
    - ``stream``：可选，默认 ``true``（流式 SSE）。
    - ``mode``：``fix``（完整修复，默认）或 ``hint``（苏格拉底启发提示）。
    - ``history``：可选的多轮追问上下文，最多接收 10 条、实际保留最后 6 条非空消息。
    """

    submission_id: int = Field(..., gt=0, description="提交记录 ID")
    user_question: Optional[str] = Field(default=None, description="用户附加提问，可为空")
    stream: bool = Field(default=True, description="是否返回 SSE 流")
    mode: Literal["fix", "hint"] = Field(default="fix", description="诊断模式：fix 或 hint")
    provider: Optional[str] = Field(
        default=None, description="可选模型提供方 ID（如 deepseek / qwen）；留空跟随默认配置"
    )
    history: list[ChatTurn] = Field(
        default_factory=list, max_length=MAX_HISTORY_INPUT, description="多轮追问历史"
    )

    @model_validator(mode="after")
    def _normalize(self) -> "DiagnoseRequest":
        # 契约：user_question 允许缺省或 null，统一转成空字符串
        self.user_question = (self.user_question or "").strip()
        raw_provider = (self.provider or "").strip().lower()
        self.provider = None if (not raw_provider or raw_provider == "auto") else raw_provider
        non_empty = [turn for turn in self.history if turn.content]
        self.history = non_empty[-MAX_HISTORY_KEPT:]
        return self
