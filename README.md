# 失物雨具拆件配套分流

白榆公交失物中心四人雨具修理点的纯后端工作流。雨具进入期满修理批后，志愿者量取伞骨和扣件。按断骨条数分拣会把可配件修复的伞误拆，候修筐和拆件筐反复搬运，拆出的骨和扣也缺少规格交接。把历史拆件实绩训练得到的概率、兼容件规格及实物复核项发给拆件工位，按待补规格和可用工位数排班。

## 本机启动

```bash
cp .env.example .env
python3 -c 'import pathlib,secrets; p=pathlib.Path(".env"); s=p.read_text(); p.write_text(s.replace("replace-with-a-random-string-of-32-or-more-characters",secrets.token_hex(32))); p.chmod(0o600)'
docker compose up -d --build --wait
curl --fail http://127.0.0.1:18305/healthz
curl --fail http://127.0.0.1:18305/api/workflow
```

直接访问 API 使用端口 19305，通过网关使用 18305，PostgreSQL 映射至 17805。所有对外端口绑定到回环地址。`/openapi.json` 提供请求与响应结构。Redis、PostgreSQL、API、后台作业和 Nginx 网关各自带健康检查。

首次启动会按 `SEED_DEMO=true` 准备 `baiyu-umbrella-intakes-U14.csv` 的合成观测及三种角色。可在容器里执行 `docker compose exec -T backend python -m scripts.seed_demo` 重跑装载。密码 `Local-damaged-2026!` 仅供本地演示。非演示部署应设置独立的 `JWT_SECRET` 和 `POSTGRES_PASSWORD`，禁用 `SEED_DEMO`，并按部署环境配置 TLS。手工清理使用 `docker compose down`。只有明确要清除本地数据时才加 `-v`。

| 用户 | 角色权限 |
|---|---|
| analyst | 导入观测、补传读数、复量、领单、提交计算、浏览并下载已发布产物 |
| reviewer | 审核门槛、记录最终结论、补传读数、复量、领单、读取审计、下载已发布产物 |
| reader | 查看观测、运行摘要、量尺表状态和已发布产物 |

## 按班次交接

1. 分析员在 08:30 从 `POST /api/auth/login` 获得令牌。
2. 值班员通过 `GET /api/umbrella-intakes` 定位 `baiyu-umbrella-intakes-U14.csv`。自有批次通过 `POST /api/umbrella-intakes` 以名称和 JSON 行导入。
3. 通过 `POST /api/runs` 提交 `dataset_id` 及可选 `parameters`。重复请求复用 `Idempotency-Key`。
4. 运行从 `queued` 进入 `running`，最终保存 `succeeded` 或 `failed`。使用 `GET /api/runs/{id}` 获取结果。该结果的 `handoff.review_ids` 列出待复核项。
5. 审核员检查 带交互项的 Logistic 拆件分类 指标 `holdout_donor_auc`。门槛为 ≥ 0.83，低质量输出只能拒绝。
6. 审核员向 `PUT /api/runs/{id}/review` 写入 `approve` 或 `reject` 及说明。
7. 下游从 `GET /api/runs/{id}/release` 取带输入 SHA-256 的发布清单，并从同前缀的 `release.csv` 获取观测级或特征级交付。

登录请求样例

```bash
curl --fail http://127.0.0.1:18305/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"analyst","password":"Local-damaged-2026!"}'
```

后续请求需提供 `Authorization: Bearer <access_token>`。读接口使用 `limit`、`offset` 分页。数据名称在同一工程内唯一，重复上传相同内容返回同一批次 ID。

## 容量约束交接

审批通过后，`GET /api/runs/{id}/release/donor-bench-dispatch?capacity=5` 生成本班次计划。
容量接受 0–500 的整数。容量为 0 时交接项为空，同时保留本批的需求摘要。下游可用返回的输入 SHA-256 定位源批次。

### 拆件工位派单

早班从 `baiyu-umbrella-intakes-U14.csv` 汇入已经进入修理处置阶段的雨具检查记录。伞骨破损与可替换条数、扣件匹配程度和铰链间隙参与拟合。待办行的 `was_donor` 填零，每种历史结果至少十条。

Logistic 模型同时拟合剩余断骨与低扣件匹配程度的交互项。固定随机种子分层留出四分之一的历史行，评估拆件 AUROC 和概率 Brier 分数。只要存在待办行，交付评分由完整历史重新拟合。规格兼容请求和可拆件数只进入派单，避免把近期需求当作雨具本身的可修复性。

审批后 `capacity` 表示拆件台可处理的伞数。工作人员先处理可应付较多兼容请求的拆件候选，接着按模型概率和编号排序。输出同时列出各规格下发数量、潜在可拆部件、递延编号及需重新量取的近阈值雨具。容量为零时派单为空，保留待量取和递延编号。多张量尺表的状态会叠加到派单：有分歧、尚等工位复量的伞进入 `refit_measurement_ids` 与 `awaiting_remeasure_ids`，已领走的伞进入 `claimed_ids` 且不占拆件台。

## 两张量尺表与领单

同一批待办伞常有两张量尺表，同一把伞的读数未必一致。入库读数固定记为 `intake` 表；第二批及以后的读数通过 `POST /api/runs/{id}/supplements` 以 `sheet` 名称补传。所有表的读数都用该作业唯一一次拟合所保存的模型打分（`report.model`），因此每个读数都有各自的拆件概率。

- 各套读数都判 `keep-for-repair` 或都判 `parts-donor`：按该去处照常交接。
- 读数互相分歧，或有读数落在阈值 ±0.12 的近阈值带（`measure-fitting-again`）：该伞进入 `awaiting-remeasure`，等工位复量。
- `POST /api/runs/{id}/rechecks` 记录复量。复量只裁定提交时已入账的读数（响应 `seen` 与各读数评分）；复量后的新补传若与裁定不一致，未领走的伞重新进入 `awaiting-remeasure`。
- `POST /api/runs/{id}/claims` 生成领单。领单只接受 `resolved` 的伞，并在提交时按当时已入账的读数判去处；若补传与领单同时提交，以行锁先后决定，领单不会看到尚未提交的补传。
- 已领走的伞不因后续补传改判，原领单保持原处；新分歧记录在原领单条目的 `follow_ups` 并标为 `traced`。
- 补传支持 `Idempotency-Key`；相同键的相同内容只入账一次，同一张表的同一把伞不会重复计入读数。

回读接口：`GET /api/runs/{id}/sheets`、`GET /api/runs/{id}/umbrellas[/{umbrella_id}]`、`GET /api/runs/{id}/rechecks`、`GET /api/runs/{id}/claims[/{claim_id}]`。领单回读的每个条目在 `scores` 中列出各套读数（`sheet`、`donor_probability`、`recommendation`、`settled`）。分析员与审核员可补传、复量和领单，reader 只读。

```bash
curl --fail http://127.0.0.1:18305/api/runs/<run_id>/supplements \
  -H "Authorization: Bearer <analyst_token>" \
  -H 'Idempotency-Key: sheet-b-01' \
  -H 'Content-Type: application/json' \
  -d '{"sheet":"B","readings":[{"id":"umbrella-155","broken_ribs":5,"matching_spares":1,"latch_fit_pct":40.0,"hinge_slack_mm":3.2}]}'
```

## 观测与算法

每行均需提供批次内唯一的 `id`。范围、参数默认值和错误由 `/api/workflow` 与 API 共同约束。

| 字段 | 输入范围 |
|---|---|
| `frame_family` | 类别字符串 |
| `broken_ribs` | 0–10 |
| `matching_spares` | 0–10 |
| `latch_fit_pct` | 0–100 |
| `hinge_slack_mm` | 0–8 |
| `matched_requests` | 0–20 |
| `salvage_parts` | 0–20 |
| `observed` | 0–1 |
| `was_donor` | 0–1 |

调优字段为 `donor_threshold`。可查阅 `backend/src/domain/algorithm.py` 中的拟合、指标和导出字段。`fixture.py` 固定模拟数据随机种子，作业保存输入哈希及算法参数。演示数据用于验证代码和交接流程，门槛为该模拟团队的验收设置。

## 源码

- `backend/src/domain/` 定义观测、算法、复核门槛、量尺表读数裁定和样本。
- `backend/src/routes/`、`schemas/`、`services/`、`models/` 分别处理 HTTP、数据结构、业务和查询。
- `backend/src/worker.py` 执行后台任务。PostgreSQL 保存队列和领取租约，Redis 加速唤醒并执行请求配额。
- `backend/migrations/` 保存数据库约束。角色、作业状态及审核枚举同时见 `backend/src/enums.py`。

本地开发使用 Python 3.11.2，容器构建时验证补丁版本。安装 `backend/requirements.txt` 并设置 `DATABASE_URL`、`REDIS_URL`、`JWT_SECRET` 后，在 `backend/` 执行 `uvicorn src.app:app` 及 `python -m src.worker`。也可以直接通过 Compose 验证完整工作流。

License: MIT
