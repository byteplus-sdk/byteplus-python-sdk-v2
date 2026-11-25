# 普通流式高级模式端到端验证

在仓库根目录运行 `python byteplussdkllmshield/tests/test.py`，需安装 SDK 的 Pydantic 2 和 requests 依赖。

脚本使用 BP Test 环境、12 字符分片和固定送检窗口，累计 Replacement.Content 并验证其等于 EOS 完整快照。请求失败、服务降级、EOS 缺少 Replacement、拼接不一致或非空增量不足时以非零状态退出。MultiPart 保留服务端完整快照。
