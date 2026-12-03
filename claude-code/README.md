# claude code 使用整理

## 1 安装
| 环境 | 方式   | 依赖 | 命令                                          |
|------|------|----|---------------------------------------------|
| mac | npm  | 需要 Node.js 18+ | npm install -g @anthropic-ai/claude-code    |
| mac | 直接安装 |  | "curl -fsSL https://claude.ai/install.sh|bash" |
验证安装：claude --version
## 2 自定义模型

## 3 Claude 模式介绍

## 4 安装skill

## 5 安装插件

### 5.1 ECC everything-claude-code 使用介绍
---

### 一、Agents（专业子代理，63 个）

#### 核心高频（日常必用）

| Agent | 一句话总结 |
|-------|-----------|
| `planner` | 复杂功能/重构的实施规划专家，自动拆解任务与依赖 |
| `architect` | 系统架构设计专家，负责可扩展性与技术决策 |
| `code-architect` | 分析现有代码模式，输出含文件/接口/数据流的实现蓝图 |
| `code-reviewer` | 代码质量/安全/可维护性审查，**每次写/改代码后必用** |
| `security-reviewer` | 安全漏洞检测（OWASP Top 10、注入、SSRF、密钥泄漏等） |
| `tdd-guide` | TDD 专家，强制先写测试、80%+ 覆盖率 |
| `build-error-resolver` | 构建/类型错误快速修复，最小改动优先 |
| `performance-optimizer` | 性能瓶颈定位与优化（内存泄漏、渲染、算法） |
| `refactor-cleaner` | 死代码清理与合并，自动识别未使用依赖 |
| `doc-updater` | 文档与 codemap 更新，生成 README 和指南 |

#### Java/Python 专属

| Agent | 一句话总结 |
|-------|-----------|
| `java-reviewer` | Spring Boot/Quarkus 代码审查，覆盖分层架构/JPA/安全/并发 |
| `java-build-resolver` | Java/Maven/Gradle 构建错误修复，自动检测框架 |
| `python-reviewer` | Python 代码审查，PEP 8/类型提示/安全/惯用写法 |
| `django-reviewer` | Django 代码审查，ORM 正确性/DRF/迁移安全/安全配置 |
| `django-build-resolver` | Django 构建错误修复（pip/migration/collectstatic 等） |
| `fastapi-reviewer` | FastAPI 审查，异步正确性/依赖注入/Pydantic/OpenAPI 质量 |
| `database-reviewer` | PostgreSQL 专家，查询优化/Schema 设计/安全/性能 |

#### 前端专属

| Agent | 一句话总结 |
|-------|-----------|
| `react-reviewer` | React/JSX 审查，Hook 正确性/渲染性能/服务端组件边界 |
| `react-build-resolver` | React 构建失败诊断修复（Vite/webpack/Next.js 等） |
| `typescript-reviewer` | TypeScript/JS 审查，类型安全/异步/安全/惯用模式 |
| `a11y-architect` | WCAG 2.2 无障碍合规，设计系统与 UI 组件审查 |
| `flutter-reviewer` | Flutter/Dart 审查，Widget 最佳实践/状态管理/性能 |

#### 其他语言专属

| Agent | 一句话总结 |
|-------|-----------|
| `go-reviewer` | Go 惯用模式/并发/错误处理审查 |
| `go-build-resolver` | Go 构建错误修复 |
| `kotlin-reviewer` | Kotlin/Android/KMP 审查，协程安全/Compose 最佳实践 |
| `kotlin-build-resolver` | Kotlin/Gradle 构建错误修复 |
| `rust-reviewer` | Rust 审查，所有权/生命周期/unsafe/惯用模式 |
| `rust-build-resolver` | Rust/Cargo 构建错误修复 |
| `cpp-reviewer` | C++ 审查，内存安全/现代 C++ 惯用法/并发 |
| `cpp-build-resolver` | C++/CMake 构建错误修复 |
| `swift-reviewer` | Swift 审查，协议导向/ARC/并发/惯用模式 |
| `swift-build-resolver` | Swift/Xcode 构建错误修复 |
| `csharp-reviewer` | C# 审查，.NET 约定/async/安全/nullable |
| `fsharp-reviewer` | F# 审查，函数式/类型安全/模式匹配 |
| `php-reviewer` | PHP 审查，PSR-12/类型系统/Eloquent/安全 |
| `dart-build-resolver` | Dart/Flutter 构建与分析错误修复 |
| `pytorch-build-resolver` | PyTorch 训练/推理崩溃修复（张量形状/CUDA/梯度） |
| `harmonyos-app-resolver` | HarmonyOS ArkTS/ArkUI 审查与开发专家 |
| `mle-reviewer` | 机器学习工程审查，数据契约/训练可复现/模型服务 |
| `healthcare-reviewer` | 医疗应用审查，临床安全/PHI 合规/数据完整性 |

#### 工作流与编排

| Agent | 一句话总结 |
|-------|-----------|
| `e2e-runner` | E2E 测试专家（Vercel Agent Browser + Playwright），管理测试旅程与 flaky 测试 |
| `loop-operator` | 自主 Agent 循环操作，监控进度并在停滞时安全干预 |
| `gan-planner` | GAN Harness 规划，将一行提示扩展为完整产品规格 |
| `gan-generator` | GAN Harness 实现，根据规格编码并迭代直到质量达标 |
| `gan-evaluator` | GAN Harness 评估，通过 Playwright 测试并评分提供反馈 |
| `pr-test-analyzer` | PR 测试覆盖质量与完整性审查 |

#### 工具与辅助

| Agent | 一句话总结 |
|-------|-----------|
| `code-explorer` | 深度分析代码库，追踪执行路径与依赖关系 |
| `code-simplifier` | 简化代码，保持行为不变，提升清晰度与一致性 |
| `docs-lookup` | 查询库/框架最新文档与代码示例（Context7 MCP） |
| `silent-failure-hunter` | 检查代码中的静默失败、吞错误、坏回退 |
| `comment-analyzer` | 分析代码注释的准确性、完整性与腐烂风险 |
| `conversation-analyzer` | 分析对话记录，发现值得用 hook 阻止的行为 |
| `type-design-analyzer` | 分析类型设计的封装性、不变量表达与可用性 |
| `harness-optimizer` | 优化 Agent harness 配置，提升可靠性/成本/吞吐 |
| `chief-of-staff` | 多渠道消息分类与草拟回复（邮件/Slack/LINE/Messenger） |
| `marketing-agent` | 营销策划与文案，覆盖落地页/邮件/社交/广告 |
| `seo-specialist` | SEO 审计与优化，结构化数据/Core Web Vitals/关键词 |
| `network-architect` | 企业/多站点网络架构设计 |
| `network-config-reviewer` | 路由器/交换机配置安全审查 |
| `network-troubleshooter` | 网络连通性/路由/DNS 诊断 |
| `homelab-architect` | 家庭/小型实验室网络规划设计 |
| `opensource-forker` | 项目开源化第一步：复制文件、剥离密钥 |
| `opensource-sanitizer` | 项目开源化第二步：扫描泄漏密钥/PII/内部引用 |
| `opensource-packager` | 项目开源化第三步：生成 README/LICENSE/CONTRIBUTING 等 |

---

### 二、Rules（规则集，90 个文件，15 个语言域）

#### 通用规则（common/ — 所有项目必装）

| 规则 | 一句话总结 |
|------|-----------|
| `coding-style` | 不可变性、KISS/DRY/YAGNI、文件组织、命名规范、代码气味 |
| `testing` | 80%+ 覆盖率强制、TDD 工作流（红-绿-重构）、AAA 模式 |
| `security` | 硬编码密钥禁止、输入验证、SQL 注入/XSS/CSRF 防护、密钥轮换 |
| `performance` | 模型选择策略（Haiku/Sonnet/Opus）、上下文窗口管理、扩展思考 |
| `patterns` | 骨架项目复用、Repository 模式、API 响应格式规范 |
| `hooks` | PreToolUse/PostToolUse/Stop 钩子体系、权限自动接受 |
| `git-workflow` | Conventional commits、PR 奕作流、分支策略 |
| `code-review` | 代码审查强制触发场景、审查清单、安全审查触发器 |
| `development-workflow` | 研究复用→规划→TDD→审查→提交的完整开发流水线 |
| `agents` | Agent 编排表、并行任务执行、多视角分析 |

#### Java 规则（java/）

| 规则 | 一句话总结 |
|------|-----------|
| `coding-style` | Java 编码风格与约定 |
| `testing` | Java 测试策略与覆盖率 |
| `patterns` | Java 设计模式与架构约定 |
| `hooks` | Java 格式化/lint/类型检查钩子 |
| `security` | Java 安全最佳实践 |

#### Python 规则（python/）

| 规则 | 一句话总结 |
|------|-----------|
| `coding-style` | Python 编码风格（PEP 8、类型提示、惯用写法） |
| `testing` | Python 测试策略（pytest、fixtures、coverage） |
| `patterns` | Python 设计模式与架构约定 |
| `hooks` | Python 格式化/lint/类型检查钩子 |
| `fastapi` | FastAPI 特定规则 |
| `security` | Python 安全最佳实践 |

#### 其他语言规则（结构统一：coding-style / testing / patterns / hooks / security）

| 语言 | 特殊说明 |
|------|---------|
| `typescript` | TypeScript/JavaScript 特定 |
| `react` | React 特定 |
| `angular` | Angular 特定 |
| `kotlin` | Kotlin/Android 特定 |
| `golang` | Go 特定 |
| `rust` | Rust 特定 |
| `swift` | Swift 特定 |
| `csharp` | C#/.NET 特定 |
| `fsharp` | F# 特定 |
| `cpp` | C++ 特定 |
| `dart` | Dart/Flutter 特定 |
| `php` | PHP 特定 |
| `perl` | Perl 特定 |
| `ruby` | Ruby 特定 |
| `arkts` | HarmonyOS ArkTS 特定 |

#### Web 通用规则（web/ — 前端跨框架）

| 规则 | 一句话总结 |
|------|-----------|
| `coding-style` | CSS 变量/动画属性/语义 HTML/命名约定 |
| `testing` | 视觉回归→无障碍→性能→跨浏览器→响应式优先级 |
| `performance` | Core Web Vitals 目标/Bundle 预算/加载策略/图片优化 |
| `patterns` | 复合组件/Render Props/状态管理分类/数据获取策略 |
| `hooks` | 格式化/lint/类型检查/CSS lint 钩子配置 |
| `design-quality` | 反模板政策、设计方向选择、组件质量检查清单 |
| `security` | CSP/XSS 防护/第三方脚本 SRI/HTTPS Headers/CSRF |

---

### 三、Skills（技能，190+ 个）

#### 架构与项目管理（最高优先级）

| Skill | 一句话总结 |
|-------|-----------|
| `orch-add-feature` | 全流程编排新功能：研究→规划→TDD→审查→提交 |
| `orch-fix-defect` | 全流程编排修复 Bug：复现→修复→审查→提交 |
| `orch-change-feature` | 全流程编排变更已有功能：更新测试→修改实现→审查→提交 |
| `orch-refine-code` | 全流程编排行为保持重构：确认绿→重构→保持绿→审查→提交 |
| `orch-build-mvp` | 从设计文档编排构建 MVP：切片→脚手架→TDD→审查→提交 |
| `orch-pipeline` | orch-* 家族的共享引擎（分级流水线、大小分类、人工门禁） |
| `plan-orchestrate` | 将计划文档分解为步骤并映射到 Agent 链 |
| `product-capability` | 将 PRD 意图转化为含约束/不变量/接口的实现就绪能力计划 |
| `intent-driven-development` | 模糊/高风险需求→可验证的验收标准 |
| `architecture-decision-records` | 捕获架构决策为结构化 ADR，维护决策日志 |
| `hexagonal-architecture` | 六边形架构（端口与适配器）的设计、实现与重构 |
| `product-lens` | 验证"为什么"再构建，产品方向压力测试 |

#### Java 生态

| Skill | 一句话总结 |
|-------|-----------|
| `springboot-patterns` | Spring Boot 架构模式、REST API、分层服务、缓存、异步 |
| `springboot-security` | Spring Security 最佳实践，认证/授权/CSRF/限流 |
| `springboot-tdd` | Spring Boot TDD（JUnit 5/Mockito/MockMvc/Testcontainers） |
| `springboot-verification` | Spring Boot 验证循环：构建→静态分析→测试→安全扫描→diff |
| `java-coding-standards` | Java 编码标准（Spring Boot/Quarkus：命名/不可变/Optional/流） |
| `jpa-patterns` | JPA/Hibernate 模式：实体/关系/查询优化/事务/审计/分页 |
| `quarkus-patterns` | Quarkus 3.x 架构模式（Camel/RESTful/CDI/Panache） |
| `quarkus-security` | Quarkus 安全最佳实践（JWT/OIDC/RBAC/CSRF） |
| `quarkus-tdd` | Quarkus TDD（JUnit 5/Mockito/REST Assured/Camel testing） |
| `quarkus-verification` | Quarkus 验证循环：构建→分析→测试→安全→原生编译 |
| `tinystruct-patterns` | tinystruct Java 框架开发指南 |
| `kotlin-patterns` | Kotlin 惯用模式/最佳实践/约定 |
| `kotlin-ktor-patterns` | Ktor 服务端模式（路由/插件/Koin DI/序列化/WebSocket） |
| `kotlin-exposed-patterns` | JetBrains Exposed ORM 模式（DSL/DAO/事务/连接池/Flyway） |
| `kotlin-testing` | Kotlin 测试（Kotest/MockK/协程测试/属性测试） |
| `kotlin-coroutines-flows` | Kotlin 协程与 Flow 模式（结构化并发/StateFlow/错误处理） |
| `compose-multiplatform-patterns` | Compose Multiplatform/Jetpack Compose 模式 |
| `android-clean-architecture` | Android/KMP Clean Architecture 模式 |
| `nestjs-patterns` | NestJS 架构模式（模块/控制器/守卫/拦截器/DTO） |

#### Python 生态

| Skill | 一句话总结 |
|-------|-----------|
| `python-patterns` | Python 惯用写法/PEP 8/类型提示/最佳实践 |
| `python-testing` | Python 测试策略（pytest/TDD/fixures/mocking/参数化） |
| `fastapi-patterns` | FastAPI 最佳实践（Pydantic v2/依赖注入/异步/事务层） |
| `django-patterns` | Django 架构模式（DRF/ORM/缓存/信号/中间件） |
| `django-security` | Django 安全最佳实践（认证/CSRF/SQL 注入/XSS） |
| `django-tdd` | Django TDD（pytest-django/factory_boy/mocking/DRF 测试） |
| `django-verification` | Django 验证循环（迁移/lint/测试/安全扫描/部署就绪） |
| `django-celery` | Django + Celery 异步任务模式（配置/重试/画布/监控） |
| `pytorch-patterns` | PyTorch 深度学习模式（训练管道/模型架构/数据加载） |
| `mle-workflow` | 生产 ML 工程工作流（数据契约/可复现训练/模型服务/监控） |

#### 数据库与数据

| Skill | 一句话总结 |
|-------|-----------|
| `postgres-patterns` | PostgreSQL 查询优化/Schema 设计/索引/安全 |
| `mysql-patterns` | MySQL/MariaDB Schema/查询/索引/事务/复制模式 |
| `redis-patterns` | Redis 数据结构/缓存策略/分布式锁/限流/Pub-Sub |
| `clickhouse-io` | ClickHouse 查询优化/分析/数据工程模式 |
| `database-migrations` | 数据库迁移最佳实践（Schema 变更/回滚/零停机部署） |
| `prisma-patterns` | Prisma ORM 模式（Schema/查询/事务/分页/关键陷阱） |
| `data-throughput-accelerator` | 大数据导入/回填/ETL/仓库加载加速，保持数据正确性 |
| `content-hash-cache-pattern` | SHA-256 内容哈希缓存，路径无关自动失效 |

#### 安全与合规

| Skill | 一句话总结 |
|-------|-----------|
| `security-review` | 认证/用户输入/密钥/API 端点/支付场景的综合安全审查 |
| `security-scan` | 扫描 .claude/ 目录的安全漏洞、注入风险与配置错误 |
| `security-bounty-hunter` | 搜索可利用的赏金级安全漏洞（远程可达优先） |
| `safety-guard` | 生产系统/自主 Agent 的破坏性操作防护 |
| `gateguard` | 事实强制门禁，Edit/Write/Bash 前强制调查，质量 +2.25 分 |
| `hipaa-compliance` | HIPAA 医疗隐私与安全合规入口 |
| `healthcare-phi-compliance` | PHI/PII 合规模式（数据分类/访问控制/审计/加密） |
| `healthcare-cdss-patterns` | 临床决策支持系统开发模式 |
| `healthcare-emr-patterns` | EMR/EHR 开发模式（临床安全/处方/CDS 集成） |
| `healthcare-eval-harness` | 患者安全评估套件，安全失败阻止部署 |
| `llm-trading-agent-security` | 自主交易 Agent 安全模式（注入/限额/断路器/MEV） |
| `defi-amm-security` | Solidity AMM 合约安全检查（重入/CEI/预言机/滑点） |
| `evm-token-decimals` | EVM 链十进制精度不匹配防护 |

#### DevOps 与部署

| Skill | 一句话总结 |
|-------|-----------|
| `docker-patterns` | Docker/Compose 模式（本地开发/安全/网络/卷策略） |
| `kubernetes-patterns` | K8s 工作负载/RBAC/探针/自动伸缩/ConfigMap 模式 |
| `deployment-patterns` | 部署工作流/CI-CD/Docker/健康检查/回滚策略 |
| `production-audit` | 本地证据的生产就绪审计（不发送数据到外部服务） |
| `canary-watch` | 部署后 URL 监控（HTTP/SSE/静态资源/控制台错误/性能回归） |
| `latency-critical-systems` | 延迟敏感系统模式（实时仪表盘/市场数据/流式 Agent） |
| `benchmark` | 性能基线测量/回归检测/技术栈对比 |
| `benchmark-optimization-loop` | 递归优化循环：多次变体→基准测试→选择最佳实现 |
| `flox-environments` | Flox 声明式跨平台开发环境（Nix 基础） |
| `uncloud` | Uncloud 集群管理（部署/Ingress/扩展/日志） |

#### 前端与 Web

| Skill | 一句话总结 |
|-------|-----------|
| `react-patterns` | React 18/19 模式（Hooks/SSR/Suspense/表单/状态管理） |
| `react-performance` | React/Next.js 性能优化 70+ 规则（8 优先级类别） |
| `react-testing` | React 组件测试（RTL/Vitest/MSW/axe 无障碍断言） |
| `nextjs-turbopack` | Next.js 16+ 与 Turbopack 增量打包模式 |
| `vite-patterns` | Vite 构建工具模式（配置/插件/HMR/SSR/库模式） |
| `frontend-patterns` | 前端开发模式（React/Next.js/状态管理/性能/UI） |
| `frontend-design-direction` | ECC 前端设计方向设定 |
| `frontend-a11y` | 前端无障碍模式 |
| `design-system` | 设计系统生成/审计/视觉一致性检查 |
| `accessibility` | WCAG 2.2 Level AA 无障碍设计/实施/审计 |
| `e2e-testing` | Playwright E2E 模式（POM/CI-CD/工件/Flaky 策略） |
| `browser-qa` | 浏览器自动化视觉测试与 UI 交互验证 |
| `error-handling` | 跨语言错误处理模式（类型化错误/断路器/重试） |

#### 测试与质量

| Skill | 一句话总结 |
|-------|-----------|
| `tdd-workflow` | TDD 工作流强制，80%+ 覆盖率（单元/集成/E2E） |
| `coding-standards` | 跨项目编码约定基线（命名/可读性/不可变性） |
| `verification-loop` | Claude Code 会话的综合验证系统 |
| `plankton-code-quality` | 写入时代码质量强制（格式化/lint/Claude 修复钩子） |
| `codehealth-mcp` | CodeScene MCP 实时结构健康评分 |
| `skill-comply` | 可视化 skills/rules/agents 是否被实际遵守（合规率） |
| `continuous-learning-v2` | 基于本能的学习系统，观察会话→创建原子本能→进化为技能 |
| `ai-regression-testing` | AI 辅助开发的回归测试策略（沙箱 API/自动 Bug 检查） |

#### Git 与协作

| Skill | 一句话总结 |
|-------|-----------|
| `git-workflow` | Git 工作流模式（分支策略/提交约定/合并 vs 变基/冲突） |
| `github-ops` | GitHub 运维（Issue 分拣/PR 管理/CI 状态/Release/安全） |
| `jira-integration` | Jira 票据获取/需求分析/状态更新/评论 |
| `project-flow-ops` | GitHub-Linear 执行流协调（Backlog 控制/PR 分拣） |

#### 文档与知识

| Skill | 一句话总结 |
|-------|-----------|
| `documentation-lookup` | Context7 MCP 查询库/框架最新文档 |
| `codebase-onboarding` | 陌生代码库分析→结构化入职指南（架构图/入口/约定） |
| `code-tour` | CodeTour 步骤式代码导览（入职/架构/PR/RCA） |
| `deep-research` | 多源深度研究（firecrawl + exa），带引用与出处 |
| `exa-search` | Exa 神经搜索（Web/代码/公司研究） |
| `search-first` | 先研究后编码工作流（搜索现有工具/库/模式） |
| `knowledge-ops` | 知识库管理/摄取/同步/检索（文件/MCP/向量库/Git） |

#### Agent 与 AI 工程

| Skill | 一句话总结 |
|-------|-----------|
| `agentic-engineering` | Agent 工程师模式（eval-first 执行/分解/成本感知路由） |
| `agentic-os` | Claude Code 上构建持久多 Agent 操作系统 |
| `agent-architecture-audit` | Agent/LLM 应用全栈诊断（12 层 Agent 栈） |
| `agent-eval` | 编码 Agent 对比评估（通过率/成本/时间/一致性） |
| `agent-harness-construction` | AI Agent 动作空间/工具定义/观察格式优化 |
| `agent-introspection-debugging` | Agent 失败的结构化自调试工作流 |
| `agent-payment-x402` | Agent x402 支付执行（预算/限额/非托管钱包） |
| `agent-sort` | 为特定仓库排序 ECC 组件为 DAILY vs LIBRARY 桶 |
| `autonomous-agent-harness` | 将 Claude Code 转为完全自主 Agent 系统 |
| `autonomous-loops` | 自主循环模式（顺序管道→RFC 驱动多 Agent DAG） |
| `continuous-agent-loop` | 带质量门禁/Eval/恢复控制的持续自主循环 |
| `gan-style-harness` | GAN 式生成器-评估器 Agent Harness |
| `santa-method` | 多 Agent 对抗验证，双审查通过后才发布 |
| `ralphinho-rfc-pipeline` | RFC 驱动多 Agent DAG 执行模式（质量门禁/合并队列） |
| `team-agent-orchestration` | 团队级 Agent 编排（工作项/所有权/看板/合并门禁） |
| `team-builder` | 交互式 Agent 选择器，组成与派遣并行团队 |
| `claude-devfleet` | Claude DevFleet 多 Agent 编排（规划/分派/监控/报告） |
| `dmux-workflows` | dmux 多 Agent 工作流（tmux 窗格管理 AI Agent） |
| `cost-aware-llm-pipeline` | LLM API 成本优化（模型路由/预算跟踪/提示缓存） |
| `cost-tracking` | Claude Code token 使用/支出/预算追踪与报告 |
| `context-budget` | 上下文窗口消耗审计与 token 节省建议 |
| `eval-harness` | 评估驱动开发（EDD）正式评估框架 |
| `council` | 四声音委员会，结构化分歧决策 |
| `dynamic-workflow-mode` | Claude 动态工作流模式设计 |

#### API 与后端

| Skill | 一句话总结 |
|-------|-----------|
| `api-design` | REST API 设计模式（命名/状态码/分页/过滤/版本/限流） |
| `api-connector-builder` | 按现有集成模式构建新 API 连接器 |
| `backend-patterns` | 后端架构模式（Node.js/Express/Next.js API） |
| `mcp-server-patterns` | MCP 服务器构建模式（Node/TS SDK/Zod/stdio/HTTP） |
| `x-api` | X/Twitter API 集成（发推/时间线/搜索/分析） |

#### 基础设施与网络

| Skill | 一句话总结 |
|-------|-----------|
| `cisco-ios-patterns` | Cisco IOS/IOS-XE 审查模式 |
| `netmiko-ssh-automation` | Python Netmiko 安全 SSH 网络自动化模式 |
| `network-bgp-diagnostics` | BGP 故障诊断模式 |
| `network-config-validation` | 路由器/交换机配置预部署检查 |
| `network-interface-health` | 网络接口错误/双工/翻动诊断 |
| `homelab-network-setup` | 家庭网络规划（网关/交换机/AP/DHCP/DNS） |
| `homelab-network-readiness` | VLAN/DNS/VPN 变更前就绪检查 |
| `homelab-vlan-segmentation` | 家庭网络 VLAN 分段 |
| `homelab-pihole-dns` | Pi-hole 安装与管理 |
| `homelab-wireguard-vpn` | WireGuard VPN 设置与远程访问 |

#### 内容与营销

| Skill | 一句话总结 |
|-------|-----------|
| `marketing-campaign` | 端到端营销活动规划与执行 |
| `article-writing` | 长文写作（文章/指南/博客/教程/通讯） |
| `brand-voice` | 品牌声音画像与跨内容复用 |
| `content-engine` | 多平台内容创建系统 |
| `social-publisher` | 13 平台社交发布（SocialClaw 驱动） |
| `crosspost` | 多平台内容分发（X/LinkedIn/Threads/Bluesky） |
| `seo` | SEO 审计/优化/结构化数据/Core Web Vitals |
| `frontend-slides` | HTML 演示文稿创建（支持 PPT 转 Web） |
| `remotion-video-creation` | React 视频创建最佳实践（29 条规则） |
| `video-editing` | AI 辅助视频编辑工作流 |
| `manim-video` | Manim 动画解释器构建 |
| `ui-demo` | Playwright 录制打磨的 UI 演示视频 |

#### 商业与金融

| Skill | 一句话总结 |
|-------|-----------|
| `investor-materials` | 融资材料创建（路演 Deck/One-pager/财务模型） |
| `investor-outreach` | 投资者外联草拟（冷邮件/热介绍/跟进） |
| `market-research` | 市场研究/竞争分析/行业情报 |
| `lead-intelligence` | AI 原生线索情报与外联管道 |
| `customer-billing-ops` | 客户账单运维（订阅/退款/流失分拣） |
| `finance-billing-ops` | 收入/定价/退款/团队账单工作流 |
| `data-scraper-agent` | AI 数据采集 Agent（100% 免费运行在 GitHub Actions） |

#### 开源与发布

| Skill | 一句话总结 |
|-------|-----------|
| `opensource-pipeline` | 开源管道：分叉→清洗→打包，3 Agent 链式协作 |
| `repo-scan` | 跨堆栈源代码资产审计（文件分类/第三方检测/HTML 报告） |
| `production-scheduling` | 生产排程模式 |
| `inventory-demand-planning` | 库存与需求规划模式 |

#### 其他语言/框架

| Skill | 一句话总结 |
|-------|-----------|
| `golang-patterns` | Go 惯用模式与约定 |
| `golang-testing` | Go 测试模式（表驱动/子测试/模糊/基准） |
| `rust-patterns` | Rust 惯用模式（所有权/错误处理/特征/并发） |
| `rust-testing` | Rust 测试模式（单元/集成/异步/属性/模拟） |
| `cpp-coding-standards` | C++ 核心准则编码标准 |
| `cpp-testing` | C++ 测试模式（GoogleTest/CTest/覆盖/消毒器） |
| `perl-patterns` | 现代 Perl 5.36+ 惯用法 |
| `perl-testing` | Perl 测试模式（Test2::V0/prove/Devel::Cover） |
| `perl-security` | Perl 安全（污点模式/参数化查询/Web 安全） |
| `laravel-patterns` | Laravel 架构模式（路由/Eloquent/服务层/队列/缓存） |
| `laravel-security` | Laravel 安全最佳实践 |
| `laravel-tdd` | Laravel TDD（PHPUnit/Pest/模型工厂/HTTP 测试） |
| `laravel-verification` | Laravel 验证循环 |
| `laravel-plugin-discovery` | Laravel 包发现与评估 |
| `dotnet-patterns` | C#/.NET 惯用模式 |
| `csharp-testing` | C# 测试模式（xUnit/FluentAssertions/模拟） |
| `fsharp-testing` | F# 测试模式（xUnit/FsUnit/FsCheck/属性测试） |
| `swiftui-patterns` | SwiftUI 架构模式 |
| `swift-concurrency-6-2` | Swift 6.2 并发模式 |
| `swift-protocol-di-testing` | Swift 协议依赖注入测试 |
| `swift-actor-persistence` | Swift Actor 线程安全持久化 |
| `dart-flutter-patterns` | Dart/Flutter 生产模式 |
| `flutter-dart-code-review` | Flutter/Dart 代码审查检查清单 |
| `angular-developer` | Angular 代码生成与架构指导 |
| `nuxt4-patterns` | Nuxt 4 应用模式 |
| `bun-runtime` | Bun 运行时/包管理/打包/测试 |

#### 实用工具

| Skill | 一句话总结 |
|-------|-----------|
| `ecc-guide` | ECC 当前资产导航（agents/skills/commands/hooks/rules） |
| `configure-ecc` | ECC 交互式安装器 |
| `config-gc` | Claude Code 配置垃圾回收（扫描/清理冗余项） |
| `token-budget-advisor` | Token 预算建议 |
| `strategic-compact` | 逻辑间隔手动上下文压缩建议 |
| `inherit-legacy-style` | 遗留项目风格继承（防止 AI 风格漂移） |
| `iterative-retrieval` | 渐进式上下文检索精炼模式 |
| `regex-vs-llm-structured-text` | regex vs LLM 解析结构化文本的决策框架 |
| `parallel-execution-optimizer` | 并行执行优化（并发 Agent/批量工具调用/隔离 worktree） |
| `workspace-surface-audit` | 审计活跃仓库环境并推荐高价值 ECC 组件 |
| `automation-audit-ops` | 自动化资产盘点与重叠审计 |
| `enterprise-agent-ops` | 长生命周期 Agent 工作负载运维 |
| `make-interfaces-feel-better` | 界面打磨细节（间距/字体/边框/阴影/动效/点击区） |
| `windows-desktop-e2e` | Windows 桌面应用 E2E 测试（pywinauto） |
| `nanoclaw-repl` | NanoClaw v2 零依赖 REPL |
| `fal-ai-media` | fal.ai 统一媒体生成（图/视频/音频） |
| `videodb` | 视频理解与处理平台 |
| `nutrient-document-processing` | Nutrient DWS 文档处理（PDF/DOCX/OCR/签名/填充） |
| `visa-doc-translate` | 签证文件翻译为双语 PDF |
| `ios-icon-gen` | iOS 图标生成（SF Symbols/Iconify API） |
| `ui-to-vue` | UI 截图/设计稿批量转 Vue 3 组件 |
| `click-path-audit` | 用户按钮点击全路径状态一致性追踪 |
| `recursive-decision-ledger` | 递归决策账本（多维度搜索/随机优化/证据追踪） |
| `rules-distill` | 扫描 skills 提取跨领域原则蒸馏为 rules |
| `skill-scout` | 创建新 skill 前搜索现有来源 |
| `skill-stocktake` | Claude skills/commands 质量审计 |
| `hermes-imports` | Hermes 工作流转为 ECC skill |
| `blender-motion-state-inspection` | Blender 角色与动画检查 |
| `foundation-models-on-device` | Apple FoundationModels 端侧 LLM 框架 |
| `liquid-glass-design` | iOS 26 Liquid Glass 设计系统 |
| `nodejs-keccak256` | 防止 JS/TS 中 Ethereum Keccak-256 哈希 bug |
| `blueprint` | 蓝图模式 |
| `openclaw-persona-forge` | OpenClaw 龙虾灵魂方案锻造 |
| `google-workspace-ops` | Google Workspace 跨产品操作工作流 |
| `email-ops` | 邮箱分拣/草拟/发送验证工作流 |
| `messages-ops` | 实时消息读取与管理工作流 |
| `unified-notifications-ops` | 统一通知运维（GitHub/Linear/桌面/hooks） |
| `terminal-ops` | 仓库执行工作流（命令运行/CI 调试/精确修复推送） |
| `research-ops` | 基于当前证据的研究工作流 |
| `ecc-tools-cost-audit` | ECC Tools 燃烧与计费审计工作流 |
| `logistics-exception-management` | 物流异常管理模式 |
| `returns-reverse-logistics` | 逆向物流/退货模式 |
| `quality-nonconformance` | 质量不合格模式 |
| `energy-procurement` | 能源采购模式 |
| `carrier-relationship-management` | 承运商关系管理模式 |
| `customs-trade-compliance` | 海关贸易合规模式 |
| `prediction-market-oracle-research` | 预测市场 Oracle 研究 |
| `prediction-market-risk-review` | 预测市场风险审查 |
| `ito-basket-compare` | Itô 预测市场篮子比较 |
| `ito-data-atlas-agent` | Itô 数据 Atlas Agent 设计 |
| `ito-market-intelligence` | Itô 市场情报研究 |
| `ito-trade-planner` | Itô 预测市场交易规划 |
| `social-graph-ranker` | 社交图加权排名（热引入发现/桥接评分） |
| `connections-optimizer` | X/LinkedIn 网络重组与外联 |
| `scientific-db-pubmed-database` | PubMed/NCBI 文献搜索工作流 |
| `scientific-db-uspto-database` | USPTO 专利数据工作流 |
| `scientific-pkg-gget` | gget 基因组数据库查询工作流 |
| `scientific-thinking-literature-review` | 系统文献综述工作流 |
| `scientific-thinking-scholar-evaluation` | 学术作品结构化评价 |
| `recsys-pipeline-architect` | 推荐/排序/Feed 管道设计（六阶段框架） |
| `hookify-rules` | Hookify 规则创建与配置 |
| `prompt-optimizer` | 提示词优化 |
| `plankton-code-quality` | 写入时代码质量强制 |

---

### 四、对你最重要的资产速查

作为 **Java/Python 架构师 & 项目管理者**，日常应优先关注：

| 类别 | 必用项 |
|------|--------|
| **Agent** | `planner` `architect` `code-reviewer` `java-reviewer` `python-reviewer` `security-reviewer` `tdd-guide` `build-error-resolver` |
| **Skill** | `orch-add-feature` `orch-fix-defect` `orch-build-mvp` `springboot-patterns` `springboot-tdd` `django-patterns` `fastapi-patterns` `api-design` `postgres-patterns` `docker-patterns` `kubernetes-patterns` `verification-loop` |
| **Rule** | `common/*` `java/*` `python/*` `web/security` |




