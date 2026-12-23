"""pytest 公共路径配置，保证 `import app.xxx` 在任意工作目录可用。

同时把测试期的 LLM 模式钉死为 mock：.env 里配置了真实 Key 后，
若不覆盖，单元测试会真调 DeepSeek——结果随模型输出漂移，工具序列断言必然失败，
还会产生真实费用。需要跑真实模型的联调时用 TEST_LLM_MODE=deepseek 显式打开。
"""

import os
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# 必须在 import app.config 之前设置：环境变量优先级高于 .env，且 settings 是模块级单例。
os.environ["LLM_MODE"] = os.environ.get("TEST_LLM_MODE", "mock")

