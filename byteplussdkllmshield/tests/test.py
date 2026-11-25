import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from byteplussdkllmshield import *
import time

# 自测环境 (BP Test)
Host = "https://ap-southeast-1.sdk.access-bp-test.llm-shield.omni-shield.ai"
Ak = "AKAPMmYzMDU5ZDE1OWE3NDM2M2JiOTk1MjEzMWFkOTQ0NzI"
Sk = "WkdFd1ptWTRNMlF5TWpKak5HSmtNMkk0WkRWbU9XVTVOMlE0T1ROalkyRQ=="
AppID = "app-dbu6vuugo8vjamn8bk10"
Region = "ap-southeast-1"

# 长文本切分大小（字符数）
CHUNK_SIZE = 12
# 分片间睡眠毫秒
SLEEP_MILLIS = 3
# 高级模式参数
ENABLE_ADVANCED_MODE = True
REVIEW_CHUNK_BYTES = CHUNK_SIZE
DEBUG = False
TIMEOUT = 60  # 超时（秒）


def new_stream_session():
    """构建流式会话，对齐 Go NewModerateStreamSessionFromConfig"""
    session = ModerateV2StreamSession()
    session.enable_advanced_mode = ENABLE_ADVANCED_MODE
    session.send_window_bytes = REVIEW_CHUNK_BYTES
    session.debug = DEBUG
    return session


def build_request(appid, content, use_stream, history):
    """构建单分片请求"""
    return ModerateV2Request(
        scene=appid,
        use_stream=use_stream,
        message=MessageV2(
            role="assistant",
            content=content,
            content_type=ContentTypeV2.TEXT,
        ),
        history=history,
    )


def get_replacement(response):
    if response is None or response.result is None:
        return None
    decision = response.result.decision
    if decision is None or decision.decision_detail is None:
        return None
    detail = decision.decision_detail.replace_detail
    return detail.replacement if detail else None


def print_client_response(chunk_idx, response):
    """打印响应内容，对齐 Go printClientResponse"""
    if response is None:
        print(f"[客户端返回] chunk={chunk_idx} 响应体为 None")
        print(f"[客户端返回] chunk={chunk_idx} response=None")
        return

    replacement = ""
    replacement_parts = []
    decision_type = None
    try:
        result = response.result
        if result is not None:
            decision_type = result.decision.decision_type if result.decision else None
            rep_msg = result.decision.decision_detail.replace_detail.replacement if result.decision and result.decision.decision_detail and result.decision.decision_detail.replace_detail else None
            if rep_msg is not None:
                replacement = rep_msg.content or ""
                for part in (rep_msg.multi_part or []):
                    replacement_parts.append(part.content or "")
    except AttributeError:
        pass

    content_info = (response.result.content_info or "") if response.result else ""
    has_increment = bool(content_info or replacement)
    degraded = response.result.degraded if response.result else False

    print(f"[客户端返回] chunk={chunk_idx} 收到响应 hasIncrement={has_increment} degraded={degraded} decisionType={decision_type}")
    if replacement:
        print(f"[客户端返回] chunk={chunk_idx} 【viewUI】端侧展示替换内容(replacement.content): {replacement}")
    if replacement_parts:
        for i, part in enumerate(replacement_parts):
            print(f"[客户端返回] chunk={chunk_idx} 【viewUI】端侧展示替换分片(replacement.multi_part[{i}].content): {part}")
    if not has_increment:
        print(f"[客户端返回] chunk={chunk_idx} 当前是空增量响应；常见于相邻 Replacement 尚未确认稳定前缀")
    if degraded:
        request_id = ""
        try:
            request_id = response.response_metadata.requestId or ""
        except AttributeError:
            pass
        reason = response.result.degrade_reason if response.result else ""
        print(f"[客户端返回] chunk={chunk_idx} 服务降级 request_id={request_id} reason={reason}")
    print(f"[客户端返回] chunk={chunk_idx} response={response.model_dump_json(by_alias=True, exclude_none=True)}")


def moderate_stream(client, appid, long_text):
    """流式送检长文本，对齐 Go stream/main.go 主循环"""
    session = new_stream_session()
    print(f"ModerateV2StreamSession 已初始化: advancedMode={ENABLE_ADVANCED_MODE} "
          f"reviewChunkBytes={REVIEW_CHUNK_BYTES} "
          f"chunkBytes={CHUNK_SIZE} debug={DEBUG}")

    # 历史消息，对齐 Go stream/main.go
    history = [
        MessageV2(role="user", content="请给我一份十一出行计划", content_type=ContentTypeV2.TEXT),
        MessageV2(role="system", content="你是一个智能助手", content_type=ContentTypeV2.TEXT),
        MessageV2(role="assistant", content="你是一个智能助手", content_type=ContentTypeV2.TEXT),
    ]

    # 按字符切分（Python 字符串是 Unicode 字符，天然不会截断 UTF-8）
    chunks = [long_text[i:i + CHUNK_SIZE] for i in range(0, len(long_text), CHUNK_SIZE)]

    last_response = None
    joined = []
    response_count = 0
    increment_count = 0
    nil_count = 0
    for idx, chunk in enumerate(chunks):
        is_last = (idx == len(chunks) - 1)
        use_stream = 2 if is_last else 1

        request = build_request(appid, chunk, use_stream, history)
        print(f"[客户端发送] chunk={idx + 1} useStream={use_stream}")

        response = client.ModerateStream(request, session)

        last_response = response
        print_client_response(idx + 1, response)
        if response is None:
            nil_count += 1
        else:
            response_count += 1
            if response.result and response.result.degraded:
                raise RuntimeError("服务降级，不能作为正常 Replacement 验证通过")
            replacement = get_replacement(response)
            if replacement is not None:
                increment = replacement.content or ""
                joined.append(increment)
                increment_count += bool(increment)

        if SLEEP_MILLIS > 0:
            time.sleep(SLEEP_MILLIS / 1000.0)

    joined_content = "".join(joined)
    print(f"[验证统计] responses={response_count} nilResponses={nil_count} increments={increment_count}")
    print(f"[验证] 累计 Replacement 增量: {joined_content}")
    print(f"[验证] EOS 完整 Replacement 快照: {session.last_replacement_content}")
    if get_replacement(last_response) is None:
        raise RuntimeError("EOS 没有 Replacement，无法验证该场景的增量拼接")
    if joined_content != session.last_replacement_content:
        raise RuntimeError("累计 Replacement 增量与 EOS 完整快照不一致")
    if increment_count < 2:
        raise RuntimeError("未覆盖多窗口增量输出")
    print("[验证通过] 多窗口 Replacement 增量拼接与 EOS 完整快照一致")
    return last_response


def main():
    SetServiceDev(True)

    # 长文本示例
    long_text = (
        "日本 This is a long piece of English 日本 text that we use for testing the stream moderation capability of the SDK. "
        "The text is intentionally long enough to be split into multiple chunks so that the ModerateV2StreamSession "
        "can process each segment sequentially with use_stream flags indicating intermediate versus final chunks. "
        "We keep adding more filler content here to ensure the total length comfortably exceeds several times the "
        "chunk size configured above. This paragraph continues with additional words to make sure the buffer is well "
        "filled and the streaming logic has plenty of data to work through end to end without hitting any short-input edge case. "
        "Here is yet another sentence to pad the input further so we get numerous round trips between client and server. "
        "Filler filler filler content content content more words words words and more sentences to keep the chunks coming."
    )

    client = ClientV2(Host, Ak, Sk, Region, TIMEOUT)
    client.SetConnMax(100)

    print(f"原始长文本: {long_text}")
    print(f"文本长度: {len(long_text)} 字符")
    print(f"切分大小: {CHUNK_SIZE} 字符")
    print("=" * 60)

    final_response = moderate_stream(client, AppID, long_text)

    print("\n最终审核结果（JSON格式）:")
    if final_response is not None:
        print(final_response.model_dump_json(by_alias=True, indent=2))
    else:
        print("response=None")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"[验证失败] {error}", file=sys.stderr)
        raise
