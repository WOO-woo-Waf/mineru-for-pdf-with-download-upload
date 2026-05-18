# MinerU 回调集成详细文档

本文面向调用方与回调接收方，说明如何对接已部署的 MinerU 服务。

---

## 1. 调用流程说明

### 1.1 如何发起调用

服务入口：

- 提交任务：`POST http://58.241.42.205:11451/v1/process`
- 查询状态：`GET http://58.241.42.205:11451/v1/jobs/{job_id}`

典型调用链路：

1. 调用方准备 `file_url`（可公网访问 PDF）与 `callback_url`（可被服务反向访问）
2. 调用 `POST /v1/process`
3. 服务返回 `job_id` 与 `queued`
4. 服务异步执行：下载 PDF → 解析 md → 转 txt → 上传 OSS
5. 服务向 `callback_url` 回调结果（成功或失败）
6. 调用方用回调中的 `zip_url` 下载 ZIP，再解压获取全部产物

### 1.2 参数配置要求

请求体字段：

- `file_url`（必填）
  - 必须为 `http://` 或 `https://`
  - URL 对应文件可被服务所在主机访问
- `callback_url`（必填）
  - 必须为 `http://` 或 `https://`
  - 必须可被服务所在主机访问（不是仅本机可访问）
- `request_id`（选填）
  - 业务请求标识，用于幂等和日志追踪
- `method`（选填，默认 `auto`）
  - 可选：`auto` / `txt` / `ocr`
- `lang`（选填，默认 `ch`）

示例（curl）：

```bash
curl -X POST "http://<服务IP>:<端口>/v1/process" \
  -H "Content-Type: application/json" \
  -d '{
    "file_url": "https://example.com/demo.pdf",
    "callback_url": "https://your-domain.com/callback/mineru",
    "request_id": "biz-20260226-001",
    "method": "auto",
    "lang": "ch"
  }'
```

返回示例：

```json
{
  "job_id": "83499519-980e-499d-b299-aba3a43cca81",
  "status": "queued"
}
```

---

## 2. 回调机制详解

### 2.1 回调触发条件

服务在以下两种情况下触发回调：

- 成功：任务完成，OSS 上传成功，生成 `zip_url`
- 失败：任一步骤异常（下载失败、解析失败、上传失败等）

### 2.2 回调数据格式

成功回调：

```json
{
  "job_id": "...",
  "request_id": "biz-20260226-001",
  "status": "succeeded",
  "zip_url": "https://...",
  "zip_storage_uri": "oss://bucket/...",
  "zip_oss_uri": "oss://bucket/...",
  "finished_at": "2026-02-26T12:34:56+00:00"
}
```

失败回调：

```json
{
  "job_id": "...",
  "request_id": "biz-20260226-001",
  "status": "failed",
  "error": "错误信息",
  "finished_at": "2026-02-26T12:34:56+00:00"
}
```

### 2.3 回调地址规范

建议规范：

- 使用固定路径，如 `/callback/mineru`
- 接口方法为 `POST`
- 返回 `2xx` 代表接收成功
- 非 `2xx` 将触发服务端重试（由配置控制）

网络要求：

- 回调地址必须对服务主机可达
- 若跨公网，需放通回调端口（安全组与防火墙）

---

## 3. 解析处理方案

### 3.1 数据解析方法

当前服务使用官方进程内解析链路：

1. 下载 PDF 到任务工作目录
2. 调用 MinerU 官方 `do_parse`，产出 Markdown
3. Markdown 转 TXT（规则化清洗，并写回解析目录）
4. 将原始解析产物和 TXT 打包成 ZIP 后上传
5. 回调 ZIP 下载链接与对象标识

说明：
- ZIP 内保留所有产物的相对路径
- 解压后可直接拿到原始解析产物和新增 TXT
- 仓库内可使用 `scripts/extract_result_zip.py` 作为下载/解压示例

模型策略：

- 单实例常驻（`uvicorn --workers 1`）
- 启动预热 `ModelSingleton`
- 后续任务复用模型，避免重复加载

### 3.2 异常处理机制

服务端异常处理原则：

- 每个任务独立状态机：`queued` → `running` → `succeeded/failed`
- 失败会记录错误并回调失败 payload
- 回调发送失败会按重试策略尝试

建议调用方处理策略：

- 以 `job_id` 作为主键追踪任务
- 回调接口按 `job_id` 做幂等（重复回调不重复处理）
- 对 `status=failed` 记录原始 `error` 并人工/自动重试

---

## 4. 回调地址配置

### 4.1 地址格式要求

推荐：

- `https://<domain>/callback/mineru`
- 或 `http://<公网IP>:<端口>/callback/mineru`（测试环境）

不推荐：

- `localhost` / `127.0.0.1`（除非服务和回调在同一主机）
- 内网地址（跨公网不可达）

### 4.2 安全验证方式

当前实现是“基础 HTTP 回调”，建议在接收端增加以下安全校验：

1. IP 白名单（限制来源）
2. 时间戳 + 签名（HMAC）
3. 一次性 nonce 防重放
4. HTTPS 强制启用

说明：签名头目前不是服务默认字段，如需强制签名，可在服务端扩展回调逻辑。

### 4.3 接收数据处理建议

回调接收后建议执行：

1. 校验基础字段：`job_id`、`status`
2. 校验幂等：按 `job_id` 去重
3. 成功分支：读取 `zip_url` 下载 ZIP，解压后再转存
4. 失败分支：记录 `error` 并触发告警
5. 回调接口应快速返回 200，避免阻塞上游重试

---

## 5. 具体实现示例

### 5.1 调用方（Python）

```python
import requests

service = "http://58.241.42.205:11451"
payload = {
    "file_url": "https://example.com/demo.pdf",
    "callback_url": "https://your-domain.com/callback/mineru",
    "request_id": "biz-20260226-001",
    "method": "auto",
    "lang": "ch",
}

resp = requests.post(f"{service}/v1/process", json=payload, timeout=20)
print(resp.status_code, resp.text)
```

### 5.2 回调接收端（FastAPI）

```python
from fastapi import FastAPI, Request

app = FastAPI()

@app.post("/callback/mineru")
async def callback_mineru(request: Request):
    payload = await request.json()

    job_id = payload.get("job_id")
    status = payload.get("status")

    if status == "succeeded":
        zip_url = payload.get("zip_url")
        # TODO: 下载 ZIP、解压、转存/入库
    else:
        err = payload.get("error")
        # TODO: 告警与重试

    return {"ok": True}
```

### 5.3 查询任务状态（兜底）

```bash
curl "http://58.241.42.205:11451/v1/jobs/<job_id>"
```

---

## 6. 常见问题

### Q1：为什么任务成功但没收到回调？

常见原因：

- 回调地址不可达（端口未放通、DNS/代理问题）
- 回调服务未监听
- 回调接口返回非 2xx，触发重试后仍失败

### Q2：`zip_url` 和 `zip_storage_uri/zip_oss_uri` 有什么区别？

- `zip_url`：可直接下载 ZIP（签名 HTTP 链接）
- `zip_storage_uri` / `zip_oss_uri`：对象标识（给后端 SDK 使用）
