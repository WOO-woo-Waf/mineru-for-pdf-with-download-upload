# MinerU 异步解析服务接口文档

本文档面向调用方与回调接收方，覆盖接口参数、后台流程、回调规范、调用示例、错误码、参数解析和校验规则。

## 1. 服务概览

- 协议：HTTP/HTTPS
- 数据格式：请求与响应均为 JSON（`Content-Type: application/json`）
- 处理模式：异步任务
- 主接口：
	- `POST /v1/process`：提交解析任务
	- `GET /v1/jobs/{job_id}`：查询任务状态
	- `GET /healthz`：健康检查

任务生命周期：`queued -> running -> succeeded | failed`

## 2. 参数说明

### 2.1 提交任务接口

- 路径：`POST /v1/process`
- 请求体：`ProcessRequest`

| 参数名 | 必传 | 类型 | 取值范围/格式 | 默认值 | 作用与意义 |
|---|---|---|---|---|---|
| `file_url` | 是 | `string` | 必须以 `http://` 或 `https://` 开头；应指向可访问 PDF 文件 | 无 | 指定待解析 PDF 的下载地址 |
| `callback_url` | 是 | `string` | 必须以 `http://` 或 `https://` 开头；需可被本服务反向访问 | 无 | 指定任务完成后的回调接收地址 |
| `request_id` | 否 | `string \| null` | 建议为业务唯一 ID（如订单号/流水号） | `null` | 业务侧追踪、幂等处理与日志关联 |
| `method` | 否 | `string` | 建议：`auto` / `txt` / `ocr` | `auto` | MinerU 解析策略选择 |
| `lang` | 否 | `string \| null` | OCR 语言编码（如 `ch`、`en`） | `null`（运行时回落到ch） | 指定 OCR 识别语言 |
| `dump_middle_json` | 否 | `boolean` | `true` / `false` | `true` | 是否导出 middle json 产物 |
| `dump_model_output` | 否 | `boolean` | `true` / `false` | `true` | 是否导出 model output 产物 |
| `dump_orig_pdf` | 否 | `boolean` | `true` / `false` | `true` | 是否导出原始 PDF 产物 |
| `dump_content_list` | 否 | `boolean` | `true` / `false` | `true` | 是否导出 content list 产物 |

说明：
- 当前代码层对 `method` 未做强枚举校验，会原样透传给 MinerU；若传入非法值，可能在解析阶段失败。
- 当 `lang` 为空时，运行时会使用 `MINERU_DEFAULT_LANG`，未配置时默认为 `ch`。
- 上述产物控制参数全部可省略；省略时默认导出全部产物，随后将解析目录中的全部文件统一打包上传。

### 2.2 提交任务响应参数

`POST /v1/process` 成功响应示例：

```json
{
	"job_id": "83499519-980e-499d-b299-aba3a43cca81",
	"status": "queued"
}
```

| 参数名 | 类型 | 说明 |
|---|---|---|
| `job_id` | `string` | 服务端生成的任务唯一 ID（UUID） |
| `status` | `string` | 初始状态固定为 `queued` |

### 2.3 任务查询接口

- 路径：`GET /v1/jobs/{job_id}`

路径参数：

| 参数名 | 必传 | 类型 | 取值范围/格式 | 作用 |
|---|---|---|---|---|
| `job_id` | 是 | `string` | 提交任务返回的 UUID | 查询对应任务状态与结果 |

成功响应结构（`JobStatus`）：

| 参数名 | 类型 | 说明 |
|---|---|---|
| `job_id` | `string` | 任务 ID |
| `status` | `string` | `queued/running/succeeded/failed` |
| `created_at` | `string` | 创建时间，ISO 8601（UTC） |
| `updated_at` | `string` | 更新时间，ISO 8601（UTC） |
| `file_url` | `string` | 原始 PDF 地址 |
| `callback_url` | `string` | 回调地址 |
| `request_id` | `string \| null` | 业务请求标识 |
| `error` | `string \| null` | 失败原因（失败时有值） |
| `result` | `object \| null` | 成功/失败结果详情（通常与回调体一致） |

### 2.4 健康检查接口

- 路径：`GET /healthz`

响应示例：

```json
{
	"status": "ok",
	"time": "2026-03-12T02:33:10.123456+00:00"
}
```

## 3. 服务流程说明

### 3.1 后台处理逻辑流程图

```mermaid
flowchart TD
		A[调用方 POST /v1/process] --> B{参数基础校验}
		B -- 不通过 --> B1[返回 400]
		B -- 通过 --> C[创建 job: queued]
		C --> D[后台任务启动: running]
		D --> E[下载 PDF]
		E --> F[MinerU 解析为 Markdown]
		F --> G[Markdown 转 TXT 并写回解析目录]
		G --> H[将原始解析产物和 TXT 打包为 ZIP 后上传]
		H --> I[更新 job: succeeded]
		I --> J[回调 callback_url(成功载荷)]

		E -.异常.-> K[更新 job: failed]
		F -.异常.-> K
		G -.异常.-> K
		H -.异常.-> K
		K --> L[回调 callback_url(失败载荷)]
```

### 3.2 各环节处理逻辑说明

1. 入参校验
- 校验 `file_url` 与 `callback_url` 必须是 `http/https`。
- 若不满足，接口直接返回 400，不会创建后台任务。

2. 任务入队
- 生成 `job_id`（UUID），初始化状态为 `queued`。
- 通过 FastAPI `BackgroundTasks` 异步执行，不阻塞提交请求。

3. 文件下载
- 下载 `file_url` 到工作目录（默认 `/work/jobs/{job_id}/download`）。
- 若 HTTP 非 200 或文件为空，任务失败。

4. 文档解析
- 调用 MinerU `do_parse` 解析 PDF，输出 Markdown。
- 在解析产物中选择体积最大的 md/markdown 文件作为最终结果。

5. 文本转换
- 将 Markdown 转换为纯文本 TXT：去代码块、链接格式、列表标记、HTML 标签并做实体反转义。

6. OSS 上传
- 将整个解析目录（包含原始解析产物和新增 TXT）打成一个 ZIP 上传，返回：
	- 可下载签名链接：`zip_url`
	- 对象标识：`zip_oss_uri`
- ZIP 内保留解析产物相对路径；解压后可直接拿到原始产物和新增 TXT

7. 回调通知
- 成功与失败都会回调。
- 回调失败会按重试配置重试，最终失败会记录日志。

## 4. 回调接口规范

### 4.1 回调地址配置说明

调用方在 `POST /v1/process` 的 `callback_url` 传入回调地址，建议如下：

- 推荐 `https://your-domain.com/callback/mineru`
- 必须可被服务所在机器访问
- 接收方法固定为 `POST`
- 接收端应返回 `2xx` 表示已成功接收

重试与超时相关环境变量：

| 变量名 | 默认值 | 说明 |
|---|---|---|
| `CALLBACK_RETRIES` | `3` | 回调最大尝试次数 |
| `CALLBACK_TIMEOUT_SECONDS` | `10` | 单次回调 HTTP 超时时间（秒） |

### 4.2 回调数据格式

- 回调协议：HTTP POST
- 载荷格式：JSON
- 编码：UTF-8

说明：当前实现不支持 XML 回调。

### 4.3 回调参数说明

成功回调示例：

```json
{
	"job_id": "83499519-980e-499d-b299-aba3a43cca81",
	"request_id": "biz-20260312-001",
	"status": "succeeded",
	"zip_url": "https://xxx.oss-cn-xxx.aliyuncs.com/...signed...",
	"zip_storage_uri": "oss://your-bucket/tenant/0/2026-03//demo_xxx.zip",
	"zip_oss_uri": "oss://your-bucket/tenant/0/2026-03//demo_xxx.zip",
	"finished_at": "2026-03-12T03:00:00+00:00"
}
```

失败回调示例：

```json
{
	"job_id": "83499519-980e-499d-b299-aba3a43cca81",
	"request_id": "biz-20260312-001",
	"status": "failed",
	"error": "下载失败: HTTP 403",
	"finished_at": "2026-03-12T03:00:00+00:00"
}
```

回调字段定义：

| 字段 | 类型 | 出现场景 | 说明 |
|---|---|---|---|
| `job_id` | `string` | 全部 | 任务唯一标识 |
| `request_id` | `string \| null` | 全部 | 调用方透传业务标识 |
| `status` | `string` | 全部 | `succeeded` 或 `failed` |
| `zip_url` | `string` | 成功 | 结果 ZIP 文件签名下载 URL |
| `zip_storage_uri` | `string` | 成功 | ZIP 对象 URI |
| `zip_oss_uri` | `string` | 成功 | 兼容旧命名的 ZIP 对象 URI |
| `error` | `string` | 失败 | 失败原因文本 |
| `finished_at` | `string` | 全部 | 完成时间，ISO 8601（UTC） |

### 4.5 中文文件名与签名 URL 兼容性说明（重点）

在部分 OSS 场景下，如果对象 key 包含中文，`zip_url` 可能出现“验签错误/指纹验证错误”（典型是 URL 编码形态与签名时不一致）。

原因：
- OSS 验签对请求 path 是“字节级一致”校验，不是“语义一致”校验。
- 签名时使用的 CanonicalResource 与下载时实际请求到 OSS 的 path 只要有细微差异（例如 `%2F`、中文编码、双重编码、`//` 归一化差异），就会触发 `SignatureDoesNotMatch`。
- 因此，看起来是同一个对象路径，若编码形态不同，仍可能验签失败。

已验证的现象：
- `zip_url` 的 path 可能是编码形态（例如包含 `%2F`、中文百分号编码）。
- 同一对象的直链（`zip_oss_uri` 对应 path）是普通 path 形态（`/tenant/0/.../中文文件名.zip`）。
- 直接使用 `zip_url` 可能失败，但将“直链 path + zip_url 查询串（签名参数）”组合后可成功下载。

示例（简化说明）：
1. 对象真实 key：`tenant/0/2026-03//诉讼材料_abc.zip`
2. 回调返回的 `zip_url`（示意）：
	- `https://bucket.oss-cn-beijing.aliyuncs.com/tenant%2F0%2F2026-03%2F%2F%E8%AF%89%E8%AE%BC%E6%9D%90%E6%96%99_abc.zip?OSSAccessKeyId=...&Expires=...&Signature=...`
3. 对应稳定对象路径（示意）：
	- `/tenant/0/2026-03//诉讼材料_abc.zip`
4. 直接请求第 2 条 URL 可能失败；将第 3 条 path 与第 2 条 query 重新组合后可成功。

推荐应急处理（下载侧）：
1. 取 `zip_url` 中的查询参数：`OSSAccessKeyId`、`Expires`、`Signature` 等。
2. 取对象直链 path（例如 `zip_oss_uri` 对应的 path）。
3. 使用 `对象直链基础地址 + path + 原签名查询串` 重新拼接下载 URL。

重组示意：
- 原签名 URL：`https://bucket.oss-cn-beijing.aliyuncs.com/<可能编码不一致的path>`
- 重组后 URL：`https://bucket.oss-cn-beijing.aliyuncs.com/<稳定对象path>`

说明：该方式用于兼容特定编码差异场景，建议作为兜底策略。


### 4.4 回调示例代码

Python FastAPI 接收端：

```python
from fastapi import FastAPI, Request

app = FastAPI()

@app.post("/callback/mineru")
async def mineru_callback(request: Request):
		payload = await request.json()

		job_id = payload.get("job_id")
		status = payload.get("status")

		# 1) 幂等处理：job_id 去重
		# 2) 业务分流：成功处理下载链接，失败记录告警
		if status == "succeeded":
				zip_url = payload.get("zip_url")
				# TODO: 下载 ZIP、解压并转存
				_ = zip_url
		else:
				error = payload.get("error")
				# TODO: 记录错误并触发补偿
				_ = error

		return {"ok": True}
```

## 5. 使用说明

### 5.1 接口调用示例

curl 提交任务：

```bash
curl -X POST "http://<host>:<server port>/v1/process" \
	-H "Content-Type: application/json" \
	-d '{
		"file_url": "https://example.com/demo.pdf",
		"callback_url": "https://your-domain.com/callback/mineru",
		"request_id": "biz-20260312-001",
		"method": "auto",
		"lang": "ch",
		"dump_middle_json": true,
		"dump_model_output": true,
		"dump_orig_pdf": true,
		"dump_content_list": true
	}'
```

curl 查询任务：

```bash
curl "http://<host>:<server port>/v1/jobs/<job_id>"
```

Python 调用示例：

```python
import requests

base = "http://<host>:<server port>"
payload = {
		"file_url": "https://example.com/demo.pdf",
		"callback_url": "https://your-domain.com/callback/mineru",
		"request_id": "biz-20260312-001",
		"method": "auto",
		"lang": "ch",
		"dump_middle_json": true,
		"dump_model_output": true,
		"dump_orig_pdf": true,
		"dump_content_list": true,
}

r = requests.post(f"{base}/v1/process", json=payload, timeout=20)
print(r.status_code, r.json())
```

ZIP 解压示例：

```bash
python3 scripts/extract_result_zip.py \
  --zip-url "https://example.com/result.zip" \
  --output-dir ./result_unpacked
```

### 5.2 常见问题解答（FAQ）

Q1：为什么返回 `queued`，但长时间没有结果？
- 任务为异步执行，需等待回调或轮询查询。
- 请检查 PDF 是否可下载、模型是否就绪、OSS 与回调地址网络是否可达。

Q2：为什么没有收到回调？
- 回调地址不可达、接口未监听、返回非 2xx 都会导致重试。
- 可结合服务日志确认回调重试与失败原因。

Q3：`method` 该如何选？
- 普通文档可先用 `auto`。
- 文字层较好可尝试 `txt`。
- 扫描件或图片型 PDF 可尝试 `ocr`。

Q4：为什么 `zip_url` 报验签错误，但改成对象 path 再带上签名参数就能下载？
- 见 4.5 节“中文文件名与签名 URL 兼容性说明（重点）”。
- 关键点是 OSS 对 path 做字节级验签，编码形态不一致会导致签名不匹配。
- 临时处理是“稳定对象 path + 原签名 query 重组”，长期应统一 ASCII key 并避免双斜杠路径。

### 5.3 错误码说明

| 场景 | HTTP 状态码 | 错误信息示例 | 说明 |
|---|---|---|---|
| `file_url` 非 http/https | `400` | `file_url 必须是 http/https URL` | 入参校验失败 |
| `callback_url` 非 http/https | `400` | `callback_url 必须是 http/https URL` | 入参校验失败 |
| 查询不存在任务 | `404` | `job not found` | `job_id` 无效或已丢失 |
| 下载源文件失败 | 回调中 `failed` | `下载失败: HTTP xxx` | 任务执行失败，体现在回调/任务结果 |
| 解析无产物 | 回调中 `failed` | `解析完成但未找到 md 文件` | 任务执行失败 |
| OSS 配置缺失 | 回调中 `failed` | `OSS 配置不完整...` | 上传阶段失败 |
| 回调目标异常 | 服务端日志错误 | `回调失败: ...` | 回调重试后仍失败 |

说明：异步阶段的失败不会通过 `POST /v1/process` 直接返回 5xx，而是通过任务状态与回调体现。

## 6. 参数解析说明

### 6.1 参数解析规则

1. `file_url`
- 从 URL path 推导文件名（URL 解码后取 basename）。
- 若无法提取有效文件名，回退为 `input.pdf`。

2. `callback_url`
- 仅做协议前缀校验（`http/https`）。
- 实际可达性在回调发送时验证。

3. `request_id`
- 原样透传，写入任务状态及回调。

4. `method`
- 未显式校验枚举值，原样传入 MinerU。

5. `lang`
- 请求中传值优先。
- 为空时使用 `MINERU_DEFAULT_LANG`。
- 若环境变量未配置，默认 `ch`。

### 6.2 回调接收端建议校验（调用方实现）

- 校验 `job_id`、`status` 是否存在。
- 校验状态值仅接受 `succeeded/failed`。
- 对 `job_id` 做幂等（重复回调不重复处理）。
- 成功场景校验 `zip_url` 非空。
- 失败场景校验 `error` 非空并记录。

## 7. 对接建议

- 建议启用 HTTPS 回调地址。
- 建议回调接口快速应答 200，再异步处理业务逻辑。
- 建议设置业务超时与重试补偿（回调兜底可用 `GET /v1/jobs/{job_id}` 轮询）。
- 建议为 `request_id` 使用业务唯一键，便于审计和排障。

## 8. 调用示例

curl --location --request POST 'http://mineru.delivery.maas.com.cn/v1/process' \
--header 'Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.eyJ0ZW5hbnRfaWQiOjAsInRva2VuX3R5cGUiOiJhY2Nlc3MiLCJzdWIiOiJ6bSIsImlhdCI6MTc3MjUyMjk3MiwiZXhwIjoxNzcyNTIzMjcyfQ.UwKMS-8gRpFw0WxQT25lOZmBlvffE44AJGmDUhQZMBk' \
--header 'Content-Type: application/json' \
--data-raw '{
    "file_url":"https://fujian-public.oss-cn-beijing.aliyuncs.com/tenant/0/2026-03/null/结果通知书-1cafc172-b5c6-4d49-80dd-1fa2526f5d64.pdf",
    "callback_url":"https://bz-ai-server-dev.maas.com.cn/fjreportapi/api/case-report/detail",
    "request_id":"11223344"
}'
 
  

curl --location --request get 'http://mineru.delivery.maas.com.cn/healthz' \
--header 'Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.eyJ0ZW5hbnRfaWQiOjAsInRva2VuX3R5cGUiOiJhY2Nlc3MiLCJzdWIiOiJ6bSIsImlhdCI6MTc3MjUyMjk3MiwiZXhwIjoxNzcyNTIzMjcyfQ.UwKMS-8gRpFw0WxQT25lOZmBlvffE44AJGmDUhQZMBk' \
--header 'Content-Type: application/json' \
--data-raw '{
    "file_url":"https://fujian-public.oss-cn-beijing.aliyuncs.com/tenant/0/2026-03/null/结果通知书-1cafc172-b5c6-4d49-80dd-1fa2526f5d64.pdf",
    "callback_url":"https://bz-ai-server-dev.maas.com.cn/fjreportapi/api/case-report/detail",
    "request_id":"11223344"
}'

curl --location --request POST 'http://mineru.delivery.maas.com.cn/v1/process' \
--header 'Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.eyJ0ZW5hbnRfaWQiOjAsInRva2VuX3R5cGUiOiJhY2Nlc3MiLCJzdWIiOiJ6bSIsImlhdCI6MTc3MjUyMjk3MiwiZXhwIjoxNzcyNTIzMjcyfQ.UwKMS-8gRpFw0WxQT25lOZmBlvffE44AJGmDUhQZMBk' \
--header 'Content-Type: application/json' \
--data-raw '{
    "file_url":"https://fujian-public.oss-cn-beijing.aliyuncs.com/tenant/0/2026-03/null/结果通知书-1cafc172-b5c6-4d49-80dd-1fa2526f5d64.pdf",
    "callback_url":"https://bz-ai-server-dev.maas.com.cn/fjreportapi/api/case-report/detail",
    "request_id":"11223344"
}'
