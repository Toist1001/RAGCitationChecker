# RAG Citation Checker

对已有的 RAG 答案做引用质检。粘贴问题、答案和检索片段，逐条查看断言、原文、错引、冲突与修改建议。所有检索仅在本次请求给出的 `contexts` 内进行。工具不生成新答案，不修改原始文档。

**仅供研究使用，不能替代人工审核。** “支持”只表示在给定片段中找到了依据。来源本身可能有误、相互冲突或已经过时。模型意见和置信度均需结合上下文判断。

![综合样例的引用质检页面](docs/workbench.png)

## 作品集与产品手册

- [邓龙泽 · AI 全栈开发作品集（PDF）](docs/portfolio/ai-full-stack-portfolio.pdf)
- [跨境智库 · 产品宣传册高清版（PDF）](docs/portfolio/cross-border-knowledge-base-brochure.pdf)

## 快速启动

### Docker Compose

在仓库根目录执行以下命令。基础镜像仅安装轻量依赖，启动无需密钥和模型权重。

```bash
docker compose up --build
```

打开 [质检页面](http://127.0.0.1:8000/) 或 [API 文档](http://127.0.0.1:8000/docs)。停止服务用 `docker compose down`。默认只绑定本机。首次构建需要联网安装依赖。

### 本地开发

建议使用 Python 3.12 和 Node.js 22。在项目根目录创建虚拟环境。

```bash
python -m venv .venv
```

Windows PowerShell 运行 `.\.venv\Scripts\Activate.ps1`，macOS 或 Linux 运行 `source .venv/bin/activate`。然后执行以下命令。

```bash
python -m pip install -r requirements-dev.txt
cd frontend
npm ci --ignore-scripts
cd ..
python -m uvicorn app.main:app --reload
```

Vue 3 由 FastAPI 同源提供，质检页不需要 CDN 或单独的前端进程。只使用 API 时可跳过 npm 步骤。API 文档使用 FastAPI 默认的 Swagger UI。

## 试一次质检

页面在本地模式下自动运行内置综合样例。选择其他示例或粘贴自己的 JSON 后，点击“开始质检”或按 Ctrl + Enter。展开断言查看证据和建议，点击“证据与人工复核”可分别记录人工标签和理由。复核记录按 `report_id` 与原始报告关联，**刷新或重新质检会清除页面中的复核记录**。需要留存时分别下载报告和复核记录。

```json
{
  "question": "首期覆盖多少座城市？",
  "answer": "首期覆盖20座城市。[doc-1]",
  "contexts": [
    {"id": "doc-1", "title": "试点公告", "text": "首期覆盖12座城市。"}
  ]
}
```

这个例子会标出 `20` 与 `12` 的冲突。通过命令行提交 [综合输入](examples/mixed.json) 可得到类似 [完整输出](examples/report.json) 的结果。每次请求的报告 ID 不同。

```bash
curl -sS http://127.0.0.1:8000/api/check -H "Content-Type: application/json" --data-binary @examples/mixed.json
```

PowerShell 可使用 `curl.exe`。接口不接受 API Key、模型地址或其他后端配置字段。

| 接口 | 用途 |
| --- | --- |
| `POST /api/check` | 校验输入并返回结构化质检报告，非法输入返回 422 |
| `GET /api/examples` | 加载综合示例和五类单项示例 |
| `GET /health` | 查看服务状态、判断模式和外部 LLM 开关，不检查模型可用性 |
| `GET /openapi.json` | 获取 OpenAPI 定义 |

**接口契约**见 [输入 Schema](schemas/input.schema.json)、[输出 Schema](schemas/output.schema.json) 和 [辅助判断 Schema](schemas/judge.schema.json)。均为 JSON Schema Draft 2020-12。修改 Pydantic 类型后执行 `python -m scripts.export_schemas`。运行时另行检查来源 ID 唯一性、断言数量和引用数量。

- `question`、`answer` 分别最多 2,000、12,000 个字符。拆分后允许 1 至 60 条断言。
- `contexts` 接受 1 至 100 条片段，每条原文最多 4,000 个字符。必填 `id` 和 `text`，`title` 可选。ID 为 1 至 64 个英文字母、数字、下划线、点、冒号或连字符。
- 引用可写为 `[doc-1]`、`[1, 2]` 或 `[a][b]`，ID 区分大小写。每条断言的来源数不超过 `TOP_K`。无引用也可质检，真实存在的支持证据不会自动记作原答案已引用。
- 原始报告包含每条断言的 `verdict`、`confidence`、`findings`、`suggestion` 和 `needs_review`。证据保留逐字引文、来源 ID、检索分数、`decided_by` 和逐模型 `assessments`。当没有依据时 `best_evidence_id` 为 null，候选引文只供排查。

## 判定流程

纯 Python 按固定顺序传递请求内状态，无需 LangChain、数据库和向量库。

1. **拆分断言**。按句末标点、列表与部分并列结构拆分，尝试继承主语和句末引用。问题保留在报告中，并在启用 LLM 时提供给辅助判断。
2. **寻找证据**。默认计算字符二元和三元 TF-IDF 稀疏向量余弦相似度，同时使用含中文单字、双字的 BM25。两路各取前 10，合并显式来源，选取各片段最相近的原句。本地重排综合原句匹配度、向量分和归一化 BM25，权重分别为 65%、20%、15%。可切换到稠密向量和交叉编码器。最终保留 2 或 3 条，片段不足时按实际数量返回。显式引用优先占位，以便查出错引。
3. **逐条判断**。规则检查数字、日期、角色后的人名、部分专名、否定、条件和绝对化用词。原文直接匹配和明确的同属性冲突优先。无规则阻断时，高置信度 NLI 可以补充语义支持或矛盾。观察到不同来源同时支持和否定时，保守地列为矛盾，附加 `conflict` 供人工核对。其他情况按完整支持、部分支持、无依据的顺序选取结论。
4. **校验和复核**。向量、重排分、NLI 和 LLM 输出在进入业务逻辑前经 JSON Schema 及相应的维度、分数或证据 ID 检查。模型不可用或输出不合法时，报告通过 `warnings` 标明降级。LLM 只产生辅助意见。它不能覆盖标签、提高结论置信度或修改引文，分歧会触发复核。[系统 Prompt](app/prompts/judge.txt) 在运行时附上判断 Schema。
5. **汇总**。引用覆盖率是至少有一个实际标注来源完整支持的断言数除以总断言数。支持率是最终标签为 `supported` 的断言占比。综合样例共 5 条，2 条完整支持，其中 1 条引错来源，因而支持率为 40%，引用覆盖率为 20%。

| 标签 | 含义 |
| --- | --- |
| `supported` | 给定证据直接支持完整断言，仍可能存在错引 |
| `partially_supported` | 部分内容有依据，条件、范围或语气等未获完整支持 |
| `unsupported` | 候选原文不足以证明断言 |
| `contradicted` | 同一事实出现直接冲突，或不同来源结论相反 |

## 配置模型

无需配置即可运行。要修改设置，将 [环境变量模板](.env.example) 复制为根目录的 `.env` 并重启。Docker Compose 修改 `INSTALL_ML` 后需重新构建。

| JUDGE_MODE | 行为 |
| --- | --- |
| `auto` | 默认。检测到 transformers 和 torch 时优先尝试本地 NLI，否则仅运行规则 |
| `rules` | 只用规则判断，适合离线基线 |
| `nli` | 显式启用本地 NLI 和规则 |
| `llm` | 规则判定，额外请求 LLM 辅助意见 |
| `hybrid` | NLI、规则和 LLM 辅助意见 |

### 本地语义模型

本机运行 `python -m pip install -r requirements-ml.txt` 或在 Docker 的 `.env` 设置 `INSTALL_ML=true`。以下为可选配置示例，可将模型名替换为本地目录。首次使用远程模型名需要下载权重。请自行核对模型许可证、存储空间和内存需求。留空的检索或重排模型使用本地轻量实现。

```dotenv
JUDGE_MODE=nli
NLI_MODEL=MoritzLaurer/mDeBERTa-v3-base-mnli-xnli
NLI_THRESHOLD=0.8
EMBEDDING_MODEL=BAAI/bge-small-zh-v1.5
RERANKER_MODEL=BAAI/bge-reranker-base
TOP_K=3
```

NLI 以原文为前提，断言为假设。需要显式提供 entailment、neutral、contradiction 三类标签的模型。工具拒绝猜测 LABEL_0 等编号的语义。部分支持由本地逻辑识别。规则分数是启发式估计，模型分数未做领域校准，均不能解释为事实正确的概率。

### OpenAI 兼容服务

只在后端设置 `OPENAI_API_KEY`、`OPENAI_BASE_URL`、`LLM_MODEL`、`LLM_TIMEOUT`，然后切换到 `llm` 或 `hybrid`。基础地址默认带 `/v1`，后端追加 `/chat/completions`。服务须接受 JSON 对象响应模式。每条断言至多发起一次调用，同一请求内首次失败后跳过后续 LLM 调用。

**禁止提交 .env、密钥和真实业务报告。** 不要将密钥写入前端或粘贴框。启用 LLM 会向所配置的服务发送问题、断言和候选引文，可能产生费用，请先确认数据授权。基础版不持久化请求或报告。服务没有鉴权和限流，请勿直接暴露在公网。

## 测试与评测

```bash
python -m pytest -q
ruff check app tests scripts
ruff format --check app tests scripts
python -m scripts.evaluate
```

pytest 使用固定规则模式和模拟模型响应，覆盖结构校验、错引、数值冲突、模型降级与 LLM 权限边界。可选页面测试需要 Chrome 和可被 Node 解析的 Playwright。在本地规则模式启动服务后运行 `node scripts/smoke.cjs`，可用 `CHECK_URL` 指定地址。

[五类标注样本](examples/cases.json) 覆盖正常、改数字、绝对化、错误引用、完全编造。每个样例的 `gold` 按断言顺序提供标签和全部正确来源。评测脚本使用当前后端配置，若启用了 LLM 也会调用外部服务。断言数量对不上会报错，分母为零返回 null。

| 指标 | 计算口径 | 五例规则基线 |
| --- | --- | ---: |
| Claim Accuracy | 预测标签等于人工标签的断言占比 | 100% |
| Citation Precision | 正确的显式引用对数 / 所有显式引用对数 | 25% |
| Citation Recall | 正确的显式引用对数 / 人工标注的正确引用对数 | 50% |
| Hallucination Rate | 判为无依据或矛盾的断言占比 | 40% |
| Contradiction Detection Rate | 正确识别的矛盾数 / 人工标注的矛盾数 | 100% |

引用以“断言、来源 ID”配对并按断言去重。Precision、Recall 衡量输入答案的标注质量，Hallucination Rate 衡量检测出的风险比例。手写示例特意包含错误，只用于回归验证，不能据此推断泛化能力。

[GitHub Actions 模板](docs/ci.yml) 包含测试、格式检查和容器启动验证。当前默认未启用。要启用，请使用具有工作流写入权限的账号将它移至 `.github/workflows/ci.yml` 并提交。

## 目录

```text
.
├── app/
│   ├── __init__.py
│   ├── claim_extractor.py
│   ├── config.py
│   ├── evidence_matcher.py
│   ├── inference.py
│   ├── judge.py
│   ├── main.py
│   ├── models.py
│   ├── pipeline.py
│   ├── prompts/judge.txt
│   └── rules.py
├── docs/
│   ├── ci.yml
│   └── workbench.png
├── examples/
│   ├── cases.json
│   ├── mixed.json
│   └── report.json
├── frontend/
│   ├── index.html
│   ├── package.json
│   ├── package-lock.json
│   └── static/
│       ├── app.js
│       ├── favicon.svg
│       └── style.css
├── schemas/
│   ├── input.schema.json
│   ├── judge.schema.json
│   └── output.schema.json
├── scripts/
│   ├── evaluate.py
│   ├── export_schemas.py
│   └── smoke.cjs
├── tests/
│   ├── test_checker.py
│   └── test_models.py
├── .dockerignore
├── .env.example
├── .gitignore
├── compose.yaml
├── Dockerfile
├── LICENSE
├── pyproject.toml
├── README.md
├── requirements.txt
├── requirements-dev.txt
├── requirements-ml.txt
└── ROADMAP.md
```

## 已知限制与计划

规则对中文短事实最有效。复杂并列、代词、同名实体、跨句证据、日期等价写法、单位换算和反问可能导致误判。同一片段只选一条最相关的句子，长文本也可能被模型截断。错误来源占满候选名额时，可能漏掉未标注的正确来源。模型失败会降级，需要查看报告中的 warnings 和实际评估记录。后续工作见 [Roadmap](ROADMAP.md)。

项目代码按 [MIT 许可证](LICENSE) 发布。模型权重和第三方依赖遵守各自的许可条款。
