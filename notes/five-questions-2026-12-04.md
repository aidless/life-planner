# 五问审计 — life-planner（2026-12-04）

审计者：fq-a15（子代理）。基线 HEAD `37ea70865685`（ci: pr-checks 去掉假绿…）。
机器层预报告 `.agent-memory/five-questions/life-planner.md`（AUTO 级）只用于选点，本文所有结论重新实测。

环境：`~/.cache/life-planner-venv/bin/python`（系统 python 为 PEP-668，装不进依赖；Makefile 已固化该解释器）。
资源闸：`python3 scripts/resource-guard.py --check` → exit 0。

## 0. 基线（先测量再动手）

```
$ timeout 180 ~/.cache/life-planner-venv/bin/python -m pytest -q
60 passed, 18 skipped, 16 warnings in 8.60s        # 修复前
64 passed, 18 skipped, 16 warnings in 8.89s        # 修复后（新增 4 条回归）

$ python -m compileall -q backend/app              # exit 0
$ python -m mypy                                   # exit 1，Found 7 errors in 2 files
```

18 个 skip 全是同一原因：`B4 integration requires a live backend on :8001 and the private trust-cap package`
（`backend/tests/test_b4_integration.py:77`、`test_b4_full_coverage.py:164` 等），不是隐藏失败。
规模：`backend/**/*.py` 14,498 行（`app/` 6,340、`tests/` 1,449），前端 ts/tsx 6,532 行。

## 1. 性能提升 100 倍 —— 实测 32.18 ms/请求，瓶颈是 N+1，可达约 2.7 倍，100 倍不成立

基准脚本（临时文件 `/tmp/lp_bench.py`，不落库；20 个习惯 × 每习惯 30 条打卡 = 典型重度账户）：

```
build_dashboard: 32.18 ms/call (n=20), SELECTs/call=45.0
list_habits(20 habits): 23.45 ms/call
空账户对照：build_dashboard SELECTs/call = 25
```

瓶颈依据：`backend/app/modules/dashboard/services.py:73` 调用 `list_habits` →
`backend/app/modules/habits/services.py:46-47` 对**每个**习惯单独执行一次 `_calculate_stats`（`:108`）
`_calculate_stats`（一次 `SELECT HabitCheckin ...`）。所以 SELECT 数 = 25 + 习惯数；
20 个习惯时 `list_habits` 占 dashboard 的 23.45/32.18 = **72.9%**。

可达倍数：把每习惯一次查询改成一条 `GROUP BY habit_id` 聚合后，SELECT 从 45 → 26（-42%），
按实测分项估算 dashboard ≈ 32.18 − 23.45×(19/20) ≈ **9.9 ms，约 3.2 倍**；这是本地 SQLite、
单进程内的上限。100 倍需要把整条链路（12 维聚合 + 鉴权 + 中间件）压到 0.3 ms，与
「每请求至少 25 条 SQL」的结构矛盾，**判定 100 倍目标不可达**。裁决：采纳「批量化 N+1」这一项，
不采纳「100 倍」这个数字。

## 2. 删掉一半代码保留功能 —— 不采纳；真实可删上限约 114 行（1.8%）

前后行数（`wc -l` 实测）：`backend/app` 6,340 行、`backend/tests` 1,449 行、前端 6,532 行，
合计 14,321 行；功能面 = 19 个业务 router + 106 个 API 操作（README 声称，`/openapi.json` 可复算）。

可删清单（静态实测，脚本 `/tmp/deadcode.py`：AST 取顶层无装饰器定义，全仓整词引用 ≤ 定义数）：

```
files=103 top_public_undecorated_defs=224 never_ref=15 span_lines=95
  modules/auth/schemas.py:36-41 TokenResponse
  modules/career/schemas.py:55-61 CareerStats
  modules/family/schemas.py:54-57 FamilyStats
  ...
```

即 15 个从未被引用的 schema/函数，共 95 行。另有一处已存在的重复：
HEAD 版 `backend/app/main.py:23-37` 与 `:126-148` 把同一批 model import 写了两遍（19 行），
工作区已有一份未提交改动把上面那份删掉（`git diff --stat`：main.py −19 行）——**不是我的改动，未纳入本次提交**。

结论：删一半（7,000+ 行）必须删功能或删错误处理，违反题面第 2 条；按「不改行为」口径，
真实可删 ≈ 95 + 19 = **114 行（0.8%）**。裁决：不采纳「删一半」，采纳清理这 114 行（进待办，不在本轮夹带）。

## 3. 边界条件与逻辑漏洞 —— 找到并修复 1 个真 500，另列 2 个未修边界

### 3.1 已修：2 月 29 日生日在平年直接 500（真缺陷，RED→GREEN）

原实现 `backend/app/modules/family/services.py:78`（修复前行号）：

```python
next_bday = bday.replace(year=today.year)
```

平年里对 `02-29` 调用 `.replace(year=2026)` 抛 `ValueError: day is out of range for month`（本机实测）。
影响面两条：`GET /api/family/upcoming`（`backend/app/modules/family/router.py:63-68`）直接 500；
`dashboard.build_dashboard` 的 `except Exception` 把它吞成「家庭 = 0 分」（见 3.2）。
`MemberCreate.birthday` 的正则 `^\d{4}-\d{2}-\d{2}$`（`backend/app/modules/family/schemas.py:10`）允许录入该日期，
所以不是不可达输入；此前无任何测试覆盖生日计算（`grep -rn birthday backend/tests` 无命中）。

修法：新增 `_next_birthday(bday, today)`，平年把 02-29 顺延到 02-28；4 条回归测试
`backend/tests/test_family_birthday_boundary.py`。验证原文：

```
修复前：4 failed（ImportError: _next_birthday）
修复后：4 passed
全套件：64 passed, 18 skipped in 8.89s
```

### 3.2 未修（设计取舍，写进待办）：dashboard 12 个维度全用 `except Exception` 吞异常

`backend/app/modules/dashboard/services.py:53,68,86,99,114,128,143,158,175,190,205,228,251,265`（14 处），每维都是 `try: ... except Exception: append(score=0)`。
后果：数据库/模型故障时接口仍 200，用户看到「待提升 0 分」而不是错误，与本仓 README「诚实状态」的
产品主张冲突。修法应是「区分无数据（0 分）与异常（记 warning + 返回 `partial=true`）」，
涉及响应 schema，成本高于本轮授权，**不修**，已列待办。

### 3.3 未修：限流按 `request.client.host` 取证，在官方 compose 部署下所有用户共用一个桶

`backend/app/main.py:55`：`client_ip = request.client.host`，不读 `X-Forwarded-For`。
而 `frontend/nginx.conf:21` 把 `/api` 反代到 `backend:8000`，`deploy/docker-compose.yml:18` 只暴露 8000。
于是后端看到的客户端 IP 恒为 nginx 容器 IP，5000 次/分钟的桶变成**全站共享**：一个用户刷满，
所有人 429。另：`request_counts`（`main.py:38`）只清理当前 IP 的时间窗，不删除过期键，
直连部署下唯一 IP 会永久留一个空 list（慢泄漏，量级小）。裁决：不在本轮改（涉部署配置与信任边界，
需同时处理 `trusted proxy` 白名单），列待办。

### 3.4 已查无命中（判据）

- `grep -rn "utcnow" backend/app` → 0 命中（`backend/app/modules/auth/services.py:30` 用的是
  `datetime.now(timezone.utc)`，时区正确）。
- 分页参数：全仓仅 `backend/app/modules/psychology/router.py:50` 有 `limit` 约束；
  `GET /api/daily-logs`（`backend/app/modules/daily_tracker/router.py:32-39`）无上限返回该用户全部记录。
  单用户数据量小，未复现性能问题，只作为无界查询记录在案。

## 4. 无限时间重审方案 —— 最贵的决定是「12 个子域各自为政，dashboard 进程内逐个调用 + 宽异常」

如果今天重做：把「聚合读模型」从业务流程里拆出来 —— dashboard 一次查询读一张按用户预聚合的
`user_dimension_snapshot` 表（写入时更新，或按分钟物化），而不是请求时串行调用 12 个 service。
理由：当前最贵的决定不是选 FastAPI 或 SQLite，而是**把跨 12 个模块的聚合放在请求路径上**，
每个模块的失败模式（如 3.1 的 ValueError）都会以「0 分」的形式污染产品输出，且无法区分「没数据」与「坏了」。
迁移成本：新增 1 张快照表 + 写入钩子 + 12 个维度的物化函数，约 1–2 人日；回滚点清晰
（保留现有 `build_dashboard` 作为 fallback，读快照失败时回退）。
与第 1 条交叉：批量化 N+1 是「在旧方案内做对」，快照表是「让旧方案不再被调用」；
若先做快照，N+1 修复只在 fallback 路径上有意义 —— 两者不冲突，但顺序应先快照后批量化，否则批量化会被重写。
裁决：方案成立但**本轮不实施**（超授权范围），进待办。

## 5. 顶级工程师打磨 —— 4 项有判据的差距

1. **类型检查徽章已失真**：README 写 `mypy: 0 errors`（`README.md:16` 徽章），实测
   `python -m mypy` → `Found 7 errors in 2 files`（`backend/app/middleware/trust_bd.py:145,147,155,157,162,167`、
   `backend/app/shared/ai_client.py:123`，exit 1）。CI 里没有 mypy 步骤（`grep -rn mypy .github/workflows` 0 命中），
   徽章无门禁背书。改法：修 7 个类型错或改徽章为实测值；验证：`mypy` exit 0。
2. **lint 无门禁**：pyproject 配了 flake8（`[tool.flake8]`），但 CI 与 pr-checks 都不跑 flake8/ruff
   （`grep -rn "ruff\|flake8" .github/workflows` 0 命中）；本机 ruff 0.16.10 默认规则报 453 条（多是行宽，
   项目未配 ruff）。改法：CI 增加与 pyproject 一致的 flake8 步骤并先清零；验证：CI 红/绿各一次。
3. **测试数口径**：README 徽章 `Tests: 60/60`（`README.md:15`），实际 60 passed + 18 skipped（B4 需私有包与 :8001）。
   数字本身没错，但「60/60」暗示无跳过。改法：徽章改为 `60 passed / 18 skipped`；验证：重跑 `pytest -q`。
4. **重复 import 债务**：见第 2 节，HEAD 中 main.py 有 19 行重复 model import；工作区已有未提交修复。
   改法：确认后纳入一次 hygiene 提交；验证：`grep -c "import User"` 从 2 → 1。

## 待办 / 未做

- [ ] 批量 habits 统计：`_calculate_stats` 改一条 `GROUP BY habit_id` 聚合（预计 dashboard 45→26 SELECT，32.2→~10 ms）。
- [ ] dashboard 12 维 `except Exception` 改为「无数据 0 分 / 异常 partial 标记」，响应 schema 加 `partial` 字段。
- [ ] 限流取真实客户端 IP（trusted proxy 白名单）否则官方 compose 下全站共享 5000/min 桶。
- [ ] `GET /api/daily-logs` 加 `limit/offset`（当前无界）。
- [ ] 修 mypy 7 错或更正 README 徽章；CI 增加 flake8/ruff 门禁。
- [ ] 清理 15 个死 schema（95 行）+ main.py 重复 import（19 行），单独 hygiene commit。
- [ ] 第 4 节的 dashboard 快照表方案（1–2 人日），需单独立项。

**一句话**：先把 dashboard 的 N+1 批量化（3 倍、半天）和「异常吞成 0 分」改成可区分的 partial 响应 —— 前者省时，后者防止产品在故障时撒谎。
