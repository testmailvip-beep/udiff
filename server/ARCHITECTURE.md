# UI Diff Tool 系统架构文档

## 一、系统概述

UI Diff Tool 是一个基于 Web 的页面可视化对比工具，支持：
- 页面截图对比
- 定时任务自动对比
- 定时巡检监控页面变化
- 飞书用户认证
- 飞书机器人通知
- 全链路日志追踪

## 二、技术栈

### 后端
- **FastAPI** - Web 框架
- **Playwright** - 浏览器自动化截图
- **OpenCV/Pillow** - 图片处理与对比
- **MySQL** - 数据持久化
- **OSS** - 截图存储
- **aiohttp** - 异步 HTTP 客户端（用于飞书通知）

### 前端
- **原生 HTML/CSS/JS** - 单页面应用
- **飞书 OAuth** - 用户认证

## 三、模块结构

```
udifftool/
├── main.py                 # FastAPI 应用入口，API 路由定义，日志中间件
├── config.py               # 配置管理（飞书配置）
├── database.py             # 数据库操作层
├── models.py               # Pydantic 数据模型
├── token_store.py          # Token 存储逻辑
├── user_store.py          # 用户存储逻辑
├── scheduler.py           # 定时任务调度器
├── diff_engine.py         # 截图与对比引擎
├── feishu_auth.py         # 飞书 OAuth 认证
├── feishu_notify.py       # 飞书机器人通知
├── admin_config.py        # 管理员配置（环境变量 / JSON）
├── oss_store.py           # OSS 上传
├── log.py                 # 日志模块，支持 trace ID 追踪
│
├── static/
│   ├── index.html         # 前端页面
│   ├── js/app.js         # 前端逻辑（统一错误处理）
│   └── css/style.css     # 样式
│
├── init_db.sql            # 数据库建表语句
├── Dockerfile             # Docker 镜像
├── docker-compose.yml     # Docker Compose
└── requirements.txt       # Python 依赖
```

## 四、核心特性

### 4.1 日志系统 (log.py)

日志模块提供结构化日志输出，支持全链路追踪：

- **日志上下文** (`LogContext`)：包含 `trace_id`、`user_id`、扩展字段
- **日志方法**：`CtxInfo`、`CtxWarning`、`CtxError`、`CtxDebug`
- **Trace ID**：
  - 格式：`{timestamp}-{8位随机字符}`
  - 来源：请求头 `X-Trace-Id` 或自动生成
  - 响应头返回 `X-Trace-Id`，方便链路追踪

**日志输出示例**：
```
[2026-03-04 10:30:00] [INFO] [{"trace_id": "1709536200000-a1b2c3d4", "user_id": "ou_xxx"}] 开始对比任务: 测试任务
```

**中间件**：自动为每个请求生成/提取 trace_id，记录请求开始/完成/异常

### 4.2 统一错误处理

**前端**：
- `handleApiError(e, operationName)` - 统一错误处理，显示友好提示
- `parseResponseError(resp, defaultMsg)` - 解析响应错误
- 所有 API 调用使用统一错误处理，显示 toast 提示

**后端**：
- 所有 API 记录请求开始、完成、异常日志
- 异常详细信息输出到日志（trace_id 关联）
- 友好的错误信息返回给前端

### 4.3 软删除机制

- 删除操作不真正删除数据，设置 `is_deleted = 1`
- 列表查询默认过滤已删除数据：`WHERE (is_deleted IS NULL OR is_deleted != 1)`
- 提供恢复接口将 `is_deleted` 改回 `0`

### 4.4 飞书通知

支持两种通知方式：

1. **应用消息方式（推荐）**
   - 通过飞书应用 API 直接发送消息给用户
   - 根据任务的 `user_id` 获取用户的 `open_id`
   - 无需用户额外配置
   - 需要飞书应用配置 `im:message:send_as_bot` 权限

2. **Webhook 方式（兼容）**
   - 通过飞书机器人 Webhook 发送消息
   - 用户需要在任务设置中配置 Webhook 地址
   - 兼容旧的配置方式

通知触发条件：
- 定时任务/巡检执行失败时发送通知
- 相似度低于阈值时发送通知

## 五、数据模型

### 5.1 用户表 (users)
| 字段 | 类型 | 说明 |
|------|------|------|
| id | INT | 主键 |
| open_id | VARCHAR | 飞书 open_id |
| union_id | VARCHAR | 飞书 union_id |
| name | VARCHAR | 用户姓名 |
| avatar_url | VARCHAR | 头像 URL |
| created_at | DECIMAL | 创建时间戳 |

### 5.2 Token 表 (tokens)
| 字段 | 类型 | 说明 |
|------|------|------|
| id | INT | 主键（自增） |
| token_id | VARCHAR | 业务 ID |
| user_id | VARCHAR | 所属用户 |
| name | VARCHAR | 名称 |
| description | VARCHAR | 描述 |
| domain | VARCHAR | 适用域名 |
| headers | LONGTEXT | 自定义 Headers (JSON) |
| cookies | LONGTEXT | Cookies (JSON) |
| local_storage | LONGTEXT | LocalStorage (JSON) |
| is_deleted | TINYINT | 软删除标记 (0/1) |
| created_at | DECIMAL | 创建时间戳 |
| updated_at | DECIMAL | 更新时间戳 |

### 5.3 对比历史表 (compare_history)
| 字段 | 类型 | 说明 |
|------|------|------|
| id | INT | 主键（自增） |
| history_id | VARCHAR | 业务 ID |
| user_id | VARCHAR | 所属用户 |
| task_id | VARCHAR | 任务 ID |
| task_name | VARCHAR | 任务名称 |
| page_a_url | TEXT | 页面 A URL |
| page_b_url | TEXT | 页面 B URL |
| page_a_config | LONGTEXT | 页面 A 配置 (JSON) |
| page_b_config | LONGTEXT | 页面 B 配置 (JSON) |
| viewport_config | LONGTEXT | 视口配置 (JSON) |
| full_page | TINYINT | 是否全页截图 |
| scroll_before_capture | TINYINT | 是否下滑截图 |
| threshold | DECIMAL | 差异阈值 |
| wait_after_load | INT | 加载后等待秒数 |
| similarity | DECIMAL | 相似度 |
| diff_pixel_count | INT | 差异像素数 |
| screenshot_a_url | VARCHAR | 页面 A 截图 OSS URL |
| screenshot_b_url | VARCHAR | 页面 B 截图 OSS URL |
| diff_image_url | VARCHAR | 差异图 OSS URL |
| is_deleted | TINYINT | 软删除标记 (0/1) |
| created_at | DECIMAL | 创建时间戳 |

### 5.4 定时任务表 (scheduled_tasks)
| 字段 | 类型 | 说明 |
|------|------|------|
| id | INT | 主键（自增） |
| task_id | VARCHAR | 业务 ID |
| user_id | VARCHAR | 所属用户 |
| task_name | VARCHAR | 任务名称 |
| page_a | LONGTEXT | 页面 A 配置 (JSON) |
| page_b | LONGTEXT | 页面 B 配置 (JSON) |
| viewport | LONGTEXT | 视口配置 (JSON) |
| full_page | TINYINT | 是否全页截图 |
| scroll_before_capture | TINYINT | 是否下滑截图 |
| threshold | DECIMAL | 差异阈值 |
| interval_minutes | INT | 执行间隔 (分钟) |
| enabled | TINYINT | 是否启用 (0/1) |
| notify_on_failure | TINYINT | 失败时通知 (0/1) |
| notify_on_threshold | TINYINT | 低于阈值通知 (0/1) |
| feishu_webhook | VARCHAR | 飞书 Webhook URL |
| is_deleted | TINYINT | 软删除标记 (0/1) |
| last_run_at | DECIMAL | 上次执行时间 |
| created_at | DECIMAL | 创建时间戳 |
| updated_at | DECIMAL | 更新时间戳 |

### 5.5 定时任务执行记录表 (scheduled_runs)
| 字段 | 类型 | 说明 |
|------|------|------|
| id | INT | 主键（自增） |
| task_id | VARCHAR | 业务 ID |
| user_id | VARCHAR | 所属用户 |
| similarity | DECIMAL | 相似度 |
| diff_pixel_count | INT | 差异像素数 |
| screenshot_a_url | VARCHAR | 截图 A URL |
| screenshot_b_url | VARCHAR | 截图 B URL |
| diff_image_url | VARCHAR | 差异图 URL |
| error | TEXT | 错误信息 |
| created_at | DECIMAL | 执行时间 |

### 5.6 巡检任务表 (inspection_tasks)
| 字段 | 类型 | 说明 |
|------|------|------|
| id | INT | 主键（自增） |
| task_id | VARCHAR | 业务 ID |
| user_id | VARCHAR | 所属用户 |
| task_name | VARCHAR | 任务名称 |
| page | LONGTEXT | 页面配置 (JSON) |
| viewport | LONGTEXT | 视口配置 (JSON) |
| full_page | TINYINT | 是否全页截图 |
| scroll_before_capture | TINYINT | 是否下滑截图 |
| threshold | DECIMAL | 差异阈值 |
| interval_minutes | INT | 执行间隔 |
| last_screenshot | LONGTEXT | 上次截图 (base64) |
| last_screenshot_url | VARCHAR | 上次截图 OSS URL |
| notify_on_failure | TINYINT | 失败时通知 (0/1) |
| notify_on_threshold | TINYINT | 低于阈值通知 (0/1) |
| feishu_webhook | VARCHAR | 飞书 Webhook URL |
| is_deleted | TINYINT | 软删除标记 (0/1) |
| created_at | DECIMAL | 创建时间戳 |
| updated_at | DECIMAL | 更新时间戳 |

### 5.7 巡检执行记录表 (inspection_runs)
| 字段 | 类型 | 说明 |
|------|------|------|
| id | INT | 主键（自增） |
| task_id | VARCHAR | 业务 ID |
| user_id | VARCHAR | 所属用户 |
| is_baseline | TINYINT | 是否基线 |
| similarity | DECIMAL | 相似度 |
| diff_pixel_count | INT | 差异像素数 |
| screenshot_url | VARCHAR | 本次截图 URL |
| diff_image_url | VARCHAR | 差异图 URL |
| error | TEXT | 错误信息 |
| created_at | DECIMAL | 执行时间 |

## 六、API 接口

### 6.1 认证相关
| 方法 | 路径 | 说明 |
|------|------|------|
| GET | /api/auth/status | 获取认证状态 |
| GET | /api/auth/feishu/login | 飞书登录跳转 |
| GET | /api/auth/feishu/callback | 飞书 OAuth 回调 |
| POST | /api/auth/logout | 登出 |

### 6.2 Token 管理
| 方法 | 路径 | 说明 |
|------|------|------|
| GET | /api/tokens | 获取 Token 列表（未删除） |
| GET | /api/tokens/deleted | 获取已删除 Token |
| POST | /api/tokens | 创建 Token |
| GET | /api/tokens/{id} | 获取 Token 详情 |
| PUT | /api/tokens/{id} | 更新 Token |
| DELETE | /api/tokens/{id} | 删除 Token（软删除） |
| POST | /api/tokens/{id}/restore | 恢复 Token |

### 6.3 对比功能
| 方法 | 路径 | 说明 |
|------|------|------|
| POST | /api/compare | 执行对比 |
| POST | /api/quick-compare | 快速对比 |
| POST | /api/auto-login | 自动登录 |

### 6.4 历史记录
| 方法 | 路径 | 说明 |
|------|------|------|
| GET | /api/history | 获取历史列表（未删除） |
| GET | /api/history/deleted | 获取已删除历史 |
| GET | /api/history/{id} | 获取历史详情 |
| DELETE | /api/history/{id} | 删除历史（软删除） |
| POST | /api/history/{id}/restore | 恢复历史 |
| DELETE | /api/history | 清空历史（软删除） |

### 6.5 定时任务
| 方法 | 路径 | 说明 |
|------|------|------|
| GET | /api/scheduled-tasks | 获取任务列表（未删除） |
| GET | /api/scheduled-tasks/deleted | 获取已删除任务 |
| POST | /api/scheduled-tasks | 创建任务 |
| GET | /api/scheduled-tasks/{id} | 获取任务详情 |
| PUT | /api/scheduled-tasks/{id} | 更新任务 |
| DELETE | /api/scheduled-tasks/{id} | 删除任务（软删除） |
| POST | /api/scheduled-tasks/{id}/restore | 恢复任务 |
| PATCH | /api/scheduled-tasks/{id}/toggle | 切换启用状态 |
| POST | /api/scheduled-tasks/{id}/run | 立即执行 |
| GET | /api/scheduled-tasks/{id}/runs | 获取执行记录 |

### 6.6 巡检任务
| 方法 | 路径 | 说明 |
|------|------|------|
| GET | /api/inspections | 获取巡检列表（未删除） |
| GET | /api/inspections/deleted | 获取已删除巡检 |
| POST | /api/inspections | 创建巡检 |
| GET | /api/inspections/{id} | 获取巡检详情 |
| PUT | /api/inspections/{id} | 更新巡检 |
| DELETE | /api/inspections/{id} | 删除巡检（软删除） |
| POST | /api/inspections/{id}/restore | 恢复巡检 |
| PATCH | /api/inspections/{id}/toggle | 切换启用状态 |
| POST | /api/inspections/{id}/run | 立即执行 |
| GET | /api/inspections/{id}/runs | 获取巡检记录 |

### 6.7 设置
| 方法 | 路径 | 说明 |
|------|------|------|
| GET | /api/settings/feishu | 获取飞书配置 |
| POST | /api/settings/feishu | 保存飞书配置 |

## 七、核心流程

### 7.1 截图对比流程

```mermaid
sequenceDiagram
    participant U as 前端
    participant M as FastAPI (main.py)
    participant L as 日志模块 (log.py)
    participant D as 数据库 (database.py)
    participant DE as 对比引擎 (diff_engine.py)
    participant O as OSS存储 (oss_store.py)
    participant F as 飞书通知 (feishu_notify.py)

    U->>M: POST /api/compare
    M->>L: 生成/获取 trace_id
    L-->>M: trace_id
    M->>L: CtxInfo: 请求开始
    M->>DE: run_comparison()
    DE->>DE: 启动 Playwright
    DE->>DE: 截图页面A/B (JPEG格式)
    DE->>DE: OpenCV 图片对比
    DE->>O: 并行上传截图
    O-->>DE: 返回 OSS URL
    DE-->>M: 返回对比结果
    M->>D: add_history() (异常不影响返回)
    D-->>M: 保存成功/失败
    M->>L: CtxInfo: 请求完成
    M-->>U: 返回 CompareResult
```

### 7.2 定时任务执行流程

```mermaid
sequenceDiagram
    participant S as 调度器 (scheduler.py)
    participant M as FastAPI
    participant L as 日志模块
    participant DE as 对比引擎
    participant D as 数据库
    participant O as OSS存储
    participant F as 飞书通知

    loop 定时检查
        S->>S: 检查到期任务
    end

    S->>M: 触发任务执行
    M->>L: CtxInfo: 任务开始
    M->>DE: run_comparison()
    DE-->>M: 返回结果

    alt 执行失败
        M->>F: notify_task_failed()
        F-->>M: 通知完成
    else 低于阈值
        M->>F: notify_below_threshold()
        F-->>M: 通知完成
    end

    M->>D: 保存执行记录
    M->>L: CtxInfo: 任务完成
```

### 7.3 巡检任务执行流程

```mermaid
sequenceDiagram
    participant S as 调度器
    participant M as FastAPI
    participant L as 日志模块
    participant DE as 对比引擎
    participant D as 数据库
    participant O as OSS存储
    participant F as 飞书通知

    loop 定时检查
        S->>S: 检查到期巡检
    end

    S->>M: 触发巡检
    M->>L: CtxInfo: 巡检开始
    M->>DE: 执行巡检截图
    DE-->>M: 返回截图

    alt 首次执行(无基线)
        M->>D: 保存为基线截图
    else 有基线
        M->>DE: 对比基线图
        DE-->>M: 返回差异结果
        M->>O: 上传截图

        alt 低于阈值
            M->>F: notify_below_threshold()
        end
    end

    M->>D: 保存执行记录
    M->>L: CtxInfo: 巡检完成
```

### 7.4 用户认证流程

```mermaid
sequenceDiagram
    participant U as 前端
    participant M as FastAPI
    participant FA as 飞书认证 (feishu_auth.py)
    participant D as 数据库 (user_store.py)
    participant F as 飞书开放平台

    U->>M: GET /api/auth/feishu/login
    M->>FA: redirect to 飞书授权页
    FA->>F: 飞书授权
    F-->>FA: code
    FA->>M: /api/auth/feishu/callback?code=xxx
    FA->>F: 用code换取用户信息
    F-->>FA: open_id, union_id, name
    FA->>D: 创建/更新用户
    D-->>FA: 用户信息
    FA->>M: 设置 session cookie
    M-->>U: 跳转回首页 (已登录)
```

### 7.5 请求处理流程

```mermaid
flowchart TB
    subgraph 前端
        U[用户操作] --> JS[app.js]
        JS --> fetch[fetch API]
        fetch --> Toast[showToast 提示]
    end

    subgraph 后端
        fetch --> MW[LogMiddleware]
        MW --> 生成ID[生成/获取 trace_id]
        生成ID --> 记录日志[CtxInfo: 请求开始]
        记录日志 --> Route[API 路由]
        
        Route --> Handler{业务处理}
        
        Handler -->|成功| ResOK[返回结果]
        Handler -->|异常| ResErr[返回错误]
        
        ResOK --> 记录成功[CtxInfo: 请求完成]
        ResErr --> 记录失败[CtxError: 请求异常]
        
        记录成功 --> 响应头[添加 X-Trace-Id]
        记录失败 --> 响应头
    end

    响应头 --> 前端
```

### 7.6 数据流向图

```mermaid
flowchart LR
    subgraph 输入
        Token[Token配置] --> Compare[对比请求]
        Schedule[定时任务] --> Compare
        Inspection[巡检任务] --> Compare
    end

    subgraph 处理
        Compare --> Playwright[Playwright截图]
        Playwright --> OpenCV[OpenCV对比]
        OpenCV --> OSS[OSS上传]
    end

    subgraph 输出
        OSS --> Result[返回结果]
        OSS --> History[历史记录]
        OSS --> Record[执行记录]
    end

    subgraph 通知
        Compare -->|失败/低阈值| Feishu[飞书通知]
    end
```

### 7.1 截图对比流程
1. 用户提交对比请求
2. 日志记录请求开始（trace_id 追踪）
3. 启动 Playwright 浏览器
4. 访问页面 A 和页面 B
5. 截图（支持 JPEG 格式优化性能）
6. 使用 OpenCV 对比图片
7. 生成差异图
8. 并行上传到 OSS
9. 保存历史记录（如失败不影响对比结果返回）
10. 返回结果，日志记录完成

### 7.2 定时任务执行流程
1. 定时器触发任务
2. 记录执行开始日志
3. 执行对比
4. 判断是否需要通知（失败/低于阈值）
5. 如需要，调用飞书通知
6. 记录执行结果

### 7.3 巡检任务执行流程
1. 定时器触发巡检
2. 记录执行开始日志
3. 截图当前页面
4. 如有历史截图，对比差异
5. 保存本次截图为新的历史
6. 判断是否需要通知
7. 返回结果

## 八、部署配置

### 环境变量
| 变量 | 说明 | 默认值 |
|------|------|--------|
| ENV | 环境 | dev |
| DB_HOST | MySQL 主机 | localhost |
| DB_PORT | MySQL 端口 | 3306 |
| DB_USER | MySQL 用户 | root |
| DB_PASSWORD | MySQL 密码 | - |
| DB_NAME | 数据库名 | udiff |
| OSS_ENDPOINT | OSS endpoint | —（未配置则使用本地存储） |
| OSS_BUCKET | OSS bucket | — |
| OSS_ACCESS_KEY_ID | OSS AK | - |
| OSS_ACCESS_KEY_SECRET | OSS AS | - |
| SESSION_SECRET | 会话密钥 | - |
| FEISHU_APP_ID | 飞书 App ID | - |
| FEISHU_APP_SECRET | 飞书 App Secret | - |
| FEISHU_ALLOWED_TENANT_KEY | 飞书租户 Key | - |
