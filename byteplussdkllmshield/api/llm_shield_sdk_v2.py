from pydantic import BaseModel, field_validator, Field
from typing import Dict, List, Optional, Any, Union
from datetime import datetime, date
from uuid import UUID
import requests
from requests.adapters import HTTPAdapter
import json
import os

from ..models.llm_shield_sign import request_sign, Version, SetServiceDev, GetServiceCode

LLM_STREAM_SEND_BASE_WINDOW_V2 = 10
LLM_STREAM_SEND_EXPONENT_V2 = 2

OPTION_REWRITE_URL = "RewriteUrl"


# 定义内容类型常量
class ContentTypeV2:
    TEXT = 1
    AUDIO = 2
    IMAGE = 3
    VIDEO = 4
    FILE  = 5

# 定义决策类型常量
class DecisionTypeV2:
    PASS = 1
    BLOCK = 2
    MARK = 3
    REPLACE = 4
    OPTIMIZE = 5


# 定义用户操作常量
class UserAction:
    PASS = 1
    BLOCK = 2
    MARK = 3
    REPLACE = 4


# 定义匹配来源常量
class MatchSource:
    UNKNOWN = 0
    GLOBAL_CONTENTLIB = 1
    ADMIN_CONTENTLIB = 2
    USER_CONTENTLIB = 3


# 定义扩展字段Key常量
class ExtensionsKey:
    USER_ID = "user_id"
    RUN_ID = "run_id"
    SESSION_ID = "session_id"
    CONTEXT_ID = "context_id"
    HOOK_NAME = "hook_name"


# 定义消息结构体
class MultiPart(BaseModel):
    content: str = Field("", alias="Content")
    content_type: int = Field(ContentTypeV2.TEXT, alias="ContentType")

    class Config:
        populate_by_name = True


# 定义函数调用结构体
class FunctionCall(BaseModel):
    name: str = Field("", alias="Name")
    arguments: str = Field("", alias="Arguments")

    class Config:
        populate_by_name = True


# 定义工具调用结构体
class ToolCall(BaseModel):
    id: str = Field("", alias="ID")
    type: str = Field("", alias="Type")
    function: Optional[FunctionCall] = Field(None, alias="Function")

    class Config:
        populate_by_name = True


# 定义消息结构体
class MessageV2(BaseModel):
    role: str = Field("", alias="Role")
    content: str = Field("", alias="Content")
    content_type: int = Field(ContentTypeV2.TEXT, alias="ContentType")
    multi_part: Optional[List[MultiPart]] = Field(None, alias="MultiPart")
    tool_call_id: Optional[str] = Field(None, alias="ToolCallID")
    tool_call: Optional[List[ToolCall]] = Field(None, alias="ToolCall")

    class Config:
        populate_by_name = True

# 定义审核请求结构体
class ModerateV2Request(BaseModel):
    message: MessageV2 = Field(None, alias="Message")
    msg_id: str = Field("", alias="MsgID")
    use_stream: int = Field(0, alias="UseStream")
    scene: str = Field("", alias="Scene")
    history: List[MessageV2] = Field([], alias="History")
    extensions: Dict[str, str] = Field(default_factory=dict, alias="Extensions")
    call_generate_on_optimize: Optional[bool] = Field(None, alias="CallGenerateOnOptimize")

    class Config:
        populate_by_name = True

    # 深拷贝构造方法：通过 Pydantic 序列化/反序列化实现
    def __init__(self, other=None, **data):
        # 如果传入了其他 ModerateV2Request 实例，则进行深拷贝
        if other is not None and isinstance(other, ModerateV2Request):
            # 1. 将其他实例序列化为字典（包含嵌套对象）
            other_dict = other.model_dump(by_alias=True)  # 使用 alias 键名
            # 2. 用序列化后的字典初始化当前实例（实现深拷贝）
            super().__init__(**other_dict)
        else:
            # 正常初始化逻辑
            super().__init__(**data)


# 定义风险匹配结构体
class RiskMatchV2(BaseModel):
    word: str = Field("", alias="Word")
    action: Optional[int] = Field(None, alias="Action")
    source: Optional[int] = Field(None, alias="Source")
    rule_id: Optional[Any] = Field(None, alias="RuleID")
    position: Optional["PositionInfo"] = Field(None, alias="Position")

    class Config:
        populate_by_name = True


class ImagePositionInfo(BaseModel):
    x_start: str = Field("", alias="xStart")
    y_start: str = Field("", alias="yStart")
    x_end: str = Field("", alias="xEnd")
    y_end: str = Field("", alias="yEnd")

    class Config:
        populate_by_name = True


class PositionInfo(BaseModel):
    image_position: Optional[ImagePositionInfo] = Field(None, alias="ImagePosition")

    class Config:
        populate_by_name = True


# 定义放行匹配结构体
class PermitMatchV2(BaseModel):
    word: str = Field("", alias="Word")
    action: Optional[int] = Field(None, alias="Action")
    source: Optional[int] = Field(None, alias="Source")
    rule_id: Optional[Any] = Field(None, alias="RuleID")

    class Config:
        populate_by_name = True


# 定义风险结构体
class RiskV2(BaseModel):
    category: str = Field("", alias="Category")
    label: str = Field("", alias="Label")
    prob: Optional[float] = Field(None, alias="Prob")
    matches: List[RiskMatchV2] = Field([], alias="Matches")
    source_infos: List["SourceInfoV2"] = Field([], alias="SourceInfos")

    @field_validator('matches', mode="before")
    def convert_risk_matches_none_to_list(cls, value):
        return [] if value is None else value

    @field_validator('source_infos', mode="before")
    def convert_source_infos_none_to_list(cls, value):
        return [] if value is None else value

    class Config:
        populate_by_name = True


class SourceInfoV2(BaseModel):
    source: str = Field("", alias="Source")
    source_detail: Dict[str, str] = Field(default_factory=dict, alias="SourceDetail")

    class Config:
        populate_by_name = True


# 定义风险信息结构体 - 添加 None 转换
class RiskInfoV2(BaseModel):
    risks: List[RiskV2] = Field([], alias="Risks")

    @field_validator('risks', mode="before")
    def convert_none_to_list(cls, value):
        return [] if value is None else value

    class Config:
        populate_by_name = True


# 定义放行结构体
class PermitV2(BaseModel):
    category: str = Field("", alias="Category")
    label: str = Field("", alias="Label")
    prob: Optional[float] = Field(None, alias="Prob")
    matches: List[PermitMatchV2] = Field([], alias="Matches")

    @field_validator('matches', mode="before")
    def convert_permit_matches_none_to_list(cls, value):
        return [] if value is None else value

    class Config:
        populate_by_name = True


# 定义放行信息结构体 - 添加 None 转换
class PermitInfoV2(BaseModel):
    permits: List[PermitV2] = Field([], alias="Permits")

    @field_validator('permits', mode="before")
    def convert_none_to_list(cls, value):
        return [] if value is None else value

    class Config:
        populate_by_name = True


# 定义拦截详情结构体
class BlockDetailV2(BaseModel):
    class Config:
        extra = "forbid"


# 定义替换详情结构体
class ReplaceDetailV2(BaseModel):
    replacement: Optional[MessageV2] = Field(None, alias="Replacement")

    class Config:
        populate_by_name = True


# 定义决策详情结构体
class DecisionDetailV2(BaseModel):
    block_detail: Optional[BlockDetailV2] = Field(None, alias="BlockDetail")
    replace_detail: Optional[ReplaceDetailV2] = Field(None, alias="ReplaceDetail")

    class Config:
        populate_by_name = True


# 定义决策结构体
class DecisionV2(BaseModel):
    decision_type: int = Field(0, alias="DecisionType")
    decision_detail: DecisionDetailV2 = Field(default_factory=DecisionDetailV2, alias="DecisionDetail")
    decision_strategy_id: Optional[str] = Field(None, alias="DecisionStrategyID")
    hit_strategy_ids: List[str] = Field([], alias="HitStrategyIDs")

    @field_validator('hit_strategy_ids', mode="before")
    def convert_hit_strategies_none_to_list(cls, value):
        return [] if value is None else value

    class Config:
        populate_by_name = True


# 定义审核结果结构体
class ModerateV2Result(BaseModel):
    msg_id: str = Field("", alias="MsgID")
    risk_info: RiskInfoV2 = Field(default_factory=RiskInfoV2, alias="RiskInfo")
    decision: DecisionV2 = Field(default_factory=DecisionV2, alias="Decision")
    permit_info: PermitInfoV2 = Field(default_factory=PermitInfoV2, alias="PermitInfo")
    content_info: str = Field("", alias="ContentInfo")
    degraded: bool = Field(False, alias="Degraded")
    degrade_reason: str = Field("", alias="DegradeReason")

    class Config:
        populate_by_name = True


# 定义错误信息结构体
class ErrorInfo(BaseModel):
    code: str = Field("", alias="Code")
    codeN: Union[int, str] = Field("", alias="CodeN")
    message: str = Field("", alias="Message")

    class Config:
        populate_by_name = True


# 定义响应元数据结构体
class ResponseMetadata(BaseModel):
    error: Union[ErrorInfo, None] = Field(default_factory=ErrorInfo, alias="Error")
    requestId: str = Field(..., alias="RequestId")  # 添加requestId字段，映射自RequestId
    service: Union[str, None] = Field(None, alias="Service")
    action: Union[str, None] = Field(None, alias="Action")
    version: Union[str, None] = Field(None, alias="Version")
    region: Union[str, None] = Field(None, alias="Region")

    class Config:
        populate_by_name = True
        validate_by_name = True


# 定义审核响应结构体
class ModerateV2Response(BaseModel):
    response_metadata: ResponseMetadata = Field(default_factory=ResponseMetadata, alias="ResponseMetadata")
    result: Union[ModerateV2Result, None] = Field(default_factory=ModerateV2Result, alias="Result")

    class Config:
        populate_by_name = True


class ModerateV2StreamSession:
    """流式会话结构体，用于积累流式请求、存储未发送长度和默认响应体"""

    def __init__(self):
        # 用于积累流式的请求（初始为 None，对应 Go 中的指针）
        self.request: Optional[ModerateV2Request] = None
        # 未发送的长度（对应 Go 中的 StreamSendLen）
        self.stream_send_len: int = 0
        self.enable_advanced_mode: bool = False
        self.send_window_bytes: int = 0
        self.cache_window_bytes: int = 0
        self.debug: bool = False
        self.CurrentSendWindow = LLM_STREAM_SEND_BASE_WINDOW_V2
        # 存储默认响应体（初始为 None，对应 Go 中的指针）
        self.default_body: Optional[ModerateV2Response] = None
        self.last_content_info: str = ""
        self.last_replacement_content: str = ""
        self.pending_content_tail: str = ""
        self.pending_replacement_tail: str = ""

    def is_advanced_mode_enabled(self) -> bool:
        return self.enable_advanced_mode

    def use_fixed_send_window(self) -> bool:
        return self.is_advanced_mode_enabled()

    def use_incremental_return(self) -> bool:
        return self.is_advanced_mode_enabled()

    def use_response_cache(self) -> bool:
        return self.is_advanced_mode_enabled() and self.cache_window_bytes > 0

    def use_nil_on_not_send(self) -> bool:
        return self.is_advanced_mode_enabled()

    def is_need_send(self) -> bool:
        if self.request is None:
            return False
        if self.use_fixed_send_window():
            send_window = self.send_window_bytes if self.send_window_bytes > 0 else LLM_STREAM_SEND_BASE_WINDOW_V2
            return self.stream_send_len >= send_window or not self.request.msg_id or self.request.use_stream == 2
        if self.CurrentSendWindow <= 0:
            self.CurrentSendWindow = LLM_STREAM_SEND_BASE_WINDOW_V2
        return self.stream_send_len >= self.CurrentSendWindow or not self.request.msg_id or self.request.use_stream == 2


def _get_message_content_len(message: Optional[MessageV2]) -> int:
    if message is None or not message.content:
        return 0
    return len(message.content)


def _get_moderate_replacement_message(response: Optional[ModerateV2Response]) -> Optional[MessageV2]:
    if (
        response is None
        or response.result is None
        or response.result.decision is None
        or response.result.decision.decision_detail is None
        or response.result.decision.decision_detail.replace_detail is None
    ):
        return None
    return response.result.decision.decision_detail.replace_detail.replacement


def _incremental_stream_string(previous: str, current: str) -> str:
    previous = previous or ""
    current = current or ""
    if not current:
        return ""
    if not previous:
        return current

    prefix_len = 0
    for left_char, right_char in zip(previous, current):
        if left_char != right_char:
            break
        prefix_len += 1
    return current[prefix_len:]


def _split_moderate_stream_tail(content: str, cache_window_bytes: int) -> (str, str):
    if not content or cache_window_bytes <= 0:
        return content, ""

    idx = len(content)
    held_bytes = 0
    while idx > 0 and held_bytes < cache_window_bytes:
        idx -= 1
        held_bytes += len(content[idx].encode("utf-8"))
    if idx < 0:
        idx = 0
    return content[:idx], content[idx:]


def _apply_moderate_stream_cache_window(previous_tail: str, delta: str, cache_window_bytes: int,
                                        flush_tail: bool) -> (str, str):
    combined = (previous_tail or "") + (delta or "")
    if not combined:
        return "", ""
    if flush_tail or cache_window_bytes <= 0:
        return combined, ""
    return _split_moderate_stream_tail(combined, cache_window_bytes)


def _trim_moderate_stream_response_increment(response: Optional[ModerateV2Response],
                                             session: ModerateV2StreamSession,
                                             cache_window_bytes: int,
                                             flush_tail: bool) -> Optional[ModerateV2Response]:
    if response is None:
        return None

    trimmed = response.model_copy(deep=True)
    content_info = response.result.content_info if response.result and response.result.content_info else ""
    trimmed_content, session.pending_content_tail = _apply_moderate_stream_cache_window(
        session.pending_content_tail,
        _incremental_stream_string(session.last_content_info, content_info),
        cache_window_bytes,
        flush_tail,
    )
    trimmed.result.content_info = trimmed_content
    session.last_content_info = content_info

    replacement = _get_moderate_replacement_message(trimmed)
    full_replacement = _get_moderate_replacement_message(response)
    if replacement is not None and full_replacement is not None:
        replacement_content = full_replacement.content or ""
        trimmed_replacement, session.pending_replacement_tail = _apply_moderate_stream_cache_window(
            session.pending_replacement_tail,
            _incremental_stream_string(session.last_replacement_content, replacement_content),
            cache_window_bytes,
            flush_tail,
        )
        replacement.content = trimmed_replacement
        session.last_replacement_content = replacement_content

    return trimmed


def _empty_incremental_moderate_stream_response(base: Optional[ModerateV2Response]) -> Optional[ModerateV2Response]:
    if base is None:
        return None
    empty = base.model_copy(deep=True)
    if empty.result is not None:
        empty.result.content_info = ""
    replacement = _get_moderate_replacement_message(empty)
    if replacement is not None:
        replacement.content = ""
    return empty


def _marshal_moderate_stream_debug_message(message: Optional[MessageV2]) -> str:
    if message is None:
        return "null"
    payload = {
        "role": message.role,
        "content": message.content,
        "content_type": message.content_type,
    }
    if message.multi_part:
        payload["multi_part"] = [part.model_dump(by_alias=True) for part in message.multi_part]
    return json.dumps(payload, ensure_ascii=False)


def _debug_log_moderate_stream_message(enabled: bool, stage: str, message: Optional[MessageV2]) -> None:
    if enabled:
        print(f"[llmshield][stream debug] {stage} content={_marshal_moderate_stream_debug_message(message)}")


def _debug_log_moderate_stream_result(enabled: bool, stage: str,
                                      response: Optional[ModerateV2Response]) -> None:
    if not enabled:
        return
    content_info = ""
    if response is not None and response.result is not None and response.result.content_info:
        content_info = response.result.content_info
    replacement = _get_moderate_replacement_message(response)
    replacement_content = replacement.content if replacement is not None and replacement.content else ""
    print(f"[llmshield][stream debug] {stage} content_info={content_info!r} replacement={replacement_content!r}")


class GenerateStreamV2Request(BaseModel):
    """生成流V2版本的请求模型"""
    msg_id: str = Field(..., alias="MsgID", description="消息ID，表示请求的唯一标识")

    class Config:
        populate_by_name = True
        json_schema_extra = {
            "validate": {"required": True}  # 对应Go中的validate:"required"
        }


class GenerateStreamV2Response(BaseModel):
    def __init__(self, reader=None):
        self.Reader = reader


class GenerateSummarizeV2(BaseModel):
    """生成过程的总结信息模型"""
    token_cost: int = Field(0, alias="TokenCost", description="消耗的token数量")
    time_cost_ms: int = Field(0, alias="TimeCostMS", description="消耗的时长（毫秒）")

    class Config:
        populate_by_name = True


class GenerateStreamResult(BaseModel):
    """生成流V2版本的结果模型"""
    message: Optional[MessageV2] = Field(None, alias="Message", description="优化内容，isFinished为true时为空")
    is_finished: bool = Field(False, alias="IsFinished", description="标识是否结束")

    # summarize: Optional[GenerateSummarizeV2] = Field(None, alias="Summarize", description="总结信息，isFinished为true时有值")

    class Config:
        populate_by_name = True


class GenerateStreamV2ResponseData(BaseModel):
    """生成流V2版本的响应数据模型"""
    response_metadata: ResponseMetadata = Field(..., alias="ResponseMetadata", description="响应元数据")
    result: GenerateStreamResult = Field(..., alias="Result", description="生成流结果")

    class Config:
        populate_by_name = True


# 自定义带默认超时的Session子类
class SessionTimeout(requests.Session):
    def __init__(self, default_timeout=None, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # 保存默认超时时间
        self.default_timeout = default_timeout
    
    def request(self, method, url, **kwargs):
        # 核心逻辑：如果没手动传timeout，就用默认值
        if "timeout" not in kwargs and self.default_timeout is not None:
            # 流式请求避免 read timeout 打断连接：只设置 connect timeout
            if kwargs.get("stream") and isinstance(self.default_timeout, (int, float)):
                kwargs["timeout"] = (self.default_timeout, None)
            else:
                kwargs["timeout"] = self.default_timeout
        # 调用父类的request方法，保持原有逻辑不变
        return super().request(method, url, **kwargs)


# 定义客户端类
class ClientV2:
    def __init__(self, url: str, ak: str, sk: str, region: str, timeout: float,
                 options: Optional[Dict[str, Any]] = None):
        self.url = url
        self.rewrite_url = options.get(OPTION_REWRITE_URL) if options else None
        self.ak = ak
        self.sk = sk
        self.region = region
        self.http_client = SessionTimeout(default_timeout=timeout)
        self.http_client.timeout = timeout

    def SetProxy(self, proxy: dict):
        if proxy:
            self.http_client.proxies = proxy
        else:
            self.http_client.proxies.clear()

    def SetConnMax(self, connMax):
        if connMax > 0:
            adapter = HTTPAdapter(
                pool_connections=connMax,  # 全局连接池数量：最多维护多少个 Host 的连接池
                pool_maxsize=connMax,   # 单 Host 最大连接数：控制并发的核心（= 目标并发数）
                pool_block=False  # 连接池满时是否阻塞：False=非阻塞（超时抛异常），True=阻塞等待
            )
            # 将适配器挂载到 Session：所有 HTTP/HTTPS 请求都使用该连接池
            self.http_client.mount("http://", adapter)
            self.http_client.mount("https://", adapter)

    def Moderate(self, request: Optional[ModerateV2Request] = None) -> ModerateV2Response:
        path = "/v2/moderate"
        action = "Moderate"

        if request is None:
            request = ModerateV2Request()

        request_body = request.model_dump_json(by_alias=True).encode("utf-8")

        header = {
        }

        sign_header = request_sign(
            header, self.ak, self.sk, self.region, self.url, path, action, request_body, self.rewrite_url
        )

        try:
            resp = self.http_client.post(
                url=self.url + path + "?Action=" + action + "&Version=" + Version,
                data=request_body,
                headers=sign_header
            )

            response = ModerateV2Response.model_validate(resp.json())
            return response

        except requests.RequestException as e:
            raise Exception(f"请求失败: {e}")
        except Exception as e:
            raise Exception(f"处理响应失败: {e}")

    def ModerateStream(
            self, request: ModerateV2Request, session: ModerateV2StreamSession
    ) -> Optional[ModerateV2Response]:
        """
        处理流式审核请求
        :param request: 当前流式请求片段（ModerateV2Request 类型）
        :param session: 流式会话对象（ModerateV2StreamSession 类型）
        :return: 审核响应（ModerateV2Response 类型）
        """
        # 1. 校验参数合法性
        path = "/v2/moderate"
        action = "Moderate"
        if request is None:
            request = ModerateV2Request()  # 初始化空请求

        # 本接口仅支持流式调用（use_stream 不能为 0，且 session 不能为空）
        if request.use_stream == 0 or session is None:
            raise ValueError("use_stream cannot be 0, and session cannot be None")

        _debug_log_moderate_stream_message(session.debug, "current_increment", request.message)

        # 2. 初始化或追加会话请求（深拷贝确保隔离）
        if session.request is None:
            # 首次请求：深拷贝初始请求到 session
            session.request = ModerateV2Request(request)
        else:
            # 后续请求：追加当前请求内容到 session 积累的请求中
            # 示例：追加 message.content（根据实际业务调整）
            if request.message and request.message.content:
                if session.request.message is None:
                    session.request.message = MessageV2()
                session.request.message.content += request.message.content
            session.request.use_stream = request.use_stream
            if request.call_generate_on_optimize is not None:
                session.request.call_generate_on_optimize = request.call_generate_on_optimize
        session.stream_send_len += _get_message_content_len(request.message)

        if session.use_fixed_send_window() and session.send_window_bytes <= 0:
            session.send_window_bytes = LLM_STREAM_SEND_BASE_WINDOW_V2

        if not session.is_need_send():
            _debug_log_moderate_stream_result(session.debug, "returned_incremental", None)
            if session.use_nil_on_not_send():
                return None
            if session.use_incremental_return():
                return _empty_incremental_moderate_stream_response(session.default_body)
            return session.default_body

        session.stream_send_len = 0
        if not session.use_fixed_send_window() and session.CurrentSendWindow > 0:
            session.CurrentSendWindow = session.CurrentSendWindow * LLM_STREAM_SEND_EXPONENT_V2

        _debug_log_moderate_stream_message(session.debug, "actual_submit", session.request.message)

        # 3. 序列化请求（使用 Pydantic 的 model_dump 方法）
        try:
            request_body = session.request.model_dump_json(by_alias=True).encode("utf-8")
            # request_str = session.request.model_dump_json(by_alias=True)
        except Exception as e:
            raise IOError(f"Failed to serialize request: {str(e)}")
        headers = {
            # "Content-Type": "application/json",
        }
        sign_header = request_sign(
            headers, self.ak, self.sk, self.region, self.url, path, action, request_body, self.rewrite_url
        )
        try:
            response = self.http_client.post(
                url=self.url + path + "?Action=" + action + "&Version=" + Version,
                data=request_body,
                headers=sign_header
            )
        except requests.exceptions.RequestException as e:
            raise IOError(f"HTTP request failed: {str(e)}")

        # 5. 解析响应
        try:
            response_data = json.loads(response.text)
            moderate_response = ModerateV2Response(**response_data)
        except Exception as e:
            raise IOError(f"Failed to parse response: {str(e)}")

        _debug_log_moderate_stream_result(session.debug, "current_response", moderate_response)
        if session.request.msg_id in (None, "") and moderate_response.result is not None:
            session.request.msg_id = moderate_response.result.msg_id
        if session.use_incremental_return():
            cache_window_bytes = session.cache_window_bytes if session.use_response_cache() else 0
            moderate_response = _trim_moderate_stream_response_increment(
                moderate_response,
                session,
                cache_window_bytes,
                request.use_stream == 2,
            )
        _debug_log_moderate_stream_result(session.debug, "returned_incremental", moderate_response)
        session.default_body = moderate_response
        session.stream_send_len = 0

        return moderate_response

    def GenerateV2Stream(self, request):
        path = "/v2/generate"
        action = "Generate"
        if request is None:
            request = GenerateStreamV2Request()

        # 将请求结构体序列化为 JSON
        requestBody = request.model_dump_json(by_alias=True).encode("utf-8")

        headers = {
            # "Content-Type": "application/json",
        }
        try:
            sign_header = request_sign(
                headers, self.ak, self.sk, self.region, self.url, path, action, requestBody, self.rewrite_url
            )
            # 发送 HTTP 请求
            resp = self.http_client.post(url=self.url + path + "?Action=" + action + "&Version=" + Version,
                                         data=requestBody, headers=sign_header, stream=True)
            if resp.status_code != 200:
                raise Exception("bad response code: %d" % resp.status_code)

            for line in resp.iter_lines():
                if line:
                    line = line.decode('utf-8')
                    if line.lstrip().startswith('data:'):
                        sse_data = line[line.index(':') + 1:].strip()
                        yield sse_data
        except Exception as e:
            return None, Exception("failed to send request: %s" % str(e))


# 自定义 JSON 编码器
class CustomJSONEncoder(json.JSONEncoder):
    def default(self, obj):
        # 处理datetime类型（如2023-10-01T12:00:00）
        if isinstance(obj, datetime):
            return obj.isoformat()
        # 处理date类型（如2023-10-01）
        elif isinstance(obj, date):
            return obj.isoformat()
        # 处理UUID类型
        elif isinstance(obj, UUID):
            return str(obj)
        # 处理其他未知的自定义类型（返回类型信息便于调试）
        elif hasattr(obj, '__dict__'):
            return obj.__dict__  # 返回对象的属性字典
        # 调用默认处理（会抛出TypeError）
        return super().default(obj)


RiskMatchV2.model_rebuild()
RiskV2.model_rebuild()
