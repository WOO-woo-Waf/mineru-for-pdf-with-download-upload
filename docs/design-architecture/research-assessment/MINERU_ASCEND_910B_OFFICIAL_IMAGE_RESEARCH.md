# MinerU Ascend 910B 官方镜像调研报告

调研日期：2026-05-13

## 结论

MinerU 官方已经提供 Ascend/昇腾部署说明，并在官方仓库提供 `docker/china/npu.Dockerfile`。该方案支持 Ascend 910B 相关生态，官方文档测试平台明确包含 `Ascend 910B2`。

但需要注意：当前看到的是“官方 Dockerfile + 自行构建镜像”方案，不是一个可直接 `docker pull opendatalab/mineru:ascend` 的 MinerU 官方预构建镜像。普通 Docker 部署页仍然基于 NVIDIA CUDA/vLLM 镜像，不能直接用于昇腾卡。

## 官方依据

1. MinerU 首页能力说明已经写明支持 `GPU(CUDA)/NPU(CANN)/MPS` 加速。
   来源：https://opendatalab.github.io/MinerU/

2. MinerU 官方 Ascend 页面给出的测试平台为：
   - OS: CTyunOS 22.06
   - CPU: Kunpeng-920, aarch64
   - NPU: Ascend 910B2
   - Driver: 23.0.3
   - Docker: 20.10.12

   来源：https://opendatalab.github.io/MinerU/zh/usage/acceleration_cards/Ascend/

3. Ascend 页面要求使用官方仓库里的 `docker/china/npu.Dockerfile` 构建镜像：

   ```bash
   wget https://gcore.jsdelivr.net/gh/opendatalab/MinerU@master/docker/china/npu.Dockerfile
   docker build --network=host -t mineru:npu-vllm-latest -f npu.Dockerfile .
   ```

   来源：https://opendatalab.github.io/MinerU/zh/usage/acceleration_cards/Ascend/

4. `npu.Dockerfile` 在官方仓库中存在，默认基础镜像是 Ascend vLLM：

   ```dockerfile
   FROM quay.m.daocloud.io/ascend/vllm-ascend:v0.11.0
   ```

   同文件还保留了 LMDeploy Ascend 基础镜像选项。
   来源：https://github.com/opendatalab/MinerU/blob/master/docker/china/npu.Dockerfile

5. MinerU 普通 Docker 部署说明仍基于 `vllm/vllm-openai`，并要求 NVIDIA CUDA 12.9.1+、`--gpus all`、Volta 及以后架构 GPU。官方 `compose.yaml` 的设备 reservation 也是 `driver: nvidia`。
   来源：
   - https://opendatalab.github.io/MinerU/zh/quick_start/docker_deployment/
   - https://github.com/opendatalab/MinerU/blob/master/docker/compose.yaml

6. MinerU 3.1.7 release 记录包含 `feat: add Ascend NPU support for router multi-card deployment`，对应 PR 将 router 多卡隔离从只设置 `CUDA_VISIBLE_DEVICES` 扩展为在 `MINERU_DEVICE_MODE=npu` 时设置 `ASCEND_RT_VISIBLE_DEVICES`。
   来源：
   - https://github.com/opendatalab/MinerU/releases
   - https://github.com/opendatalab/MinerU/pull/4846

7. vLLM Ascend 官方 FAQ 说明当前支持 Atlas A2 系列，也就是 `Ascend-cann-kernels-910b`，同时支持 A3 和 300I；未支持的是老的 Ascend 910 / 910 Pro B。
   来源：https://docs.vllm.ai/projects/ascend/en/latest/faqs.html

## 对 910B 部署的判断

可以作为后续部署路线继续推进，前提是实际硬件属于 MinerU/vLLM Ascend 文档覆盖的 Atlas A2 / 910B 生态。官方 MinerU 测试平台写的是 Ascend 910B2，因此 910B2 路线可信度较高。

如果采购或机房给出的只是“910B”泛称，需要进一步确认具体整机/板卡型号、CANN kernel、驱动版本和 CPU 架构。官方 `npu.Dockerfile` 注释要求 ARM(AArch64) CPU + Ascend NPU；如果目标机器是 x86 + 910B，需要额外验证基础镜像和 torch-npu/vllm-ascend 组合是否可用。

## 支持范围

MinerU 官方 Ascend 页面说明 Ascend 加速卡可通过 `vllm` 或 `lmdeploy` 加速 VLM 模型推理。官方支持矩阵覆盖：

- CLI: `mineru`
- API: `mineru-api`
- Router: `mineru-router`
- Gradio: `mineru-gradio`
- OpenAI-compatible server: `mineru-openai-server`
- 后端模式：`pipeline`、`<vlm/hybrid>-auto-engine`、`<vlm/hybrid>-http-client`

其中 vLLM 路线覆盖 Atlas A2/A3/300I，LMDeploy 路线主要覆盖 Atlas A2。

## 部署要点

推荐优先验证 vLLM Ascend 路线：

```bash
wget https://gcore.jsdelivr.net/gh/opendatalab/MinerU@master/docker/china/npu.Dockerfile
docker build --network=host -t mineru:npu-vllm-latest -f npu.Dockerfile .
```

启动容器时需要暴露 Ascend 设备和宿主机驱动目录，官方示例包含：

- `--privileged=true`
- `--device=/dev/davinci*`
- `--device=/dev/davinci_manager`
- `--device=/dev/devmm_svm`
- `--device=/dev/hisi_hdc`
- 挂载 `/usr/local/Ascend/driver`
- 设置 `VLLM_WORKER_MULTIPROC_METHOD=spawn`
- 设置 `MINERU_MODEL_SOURCE=local`
- 设置 `MINERU_LMDEPLOY_DEVICE=ascend`

如使用 router 管理多卡，建议同时设置：

```bash
export MINERU_DEVICE_MODE=npu
export ASCEND_RT_VISIBLE_DEVICES=0,1
```

## 风险和注意事项

1. 没有发现 MinerU 官方发布的可直接拉取的 Ascend 预构建 MinerU 镜像；生产环境应基于官方 `npu.Dockerfile` 固化内部镜像。

2. 普通 `docker/compose.yaml` 仍是 NVIDIA 写法，不能直接照搬到 Ascend。需要编写独立的 Ascend compose 或启动脚本。

3. 官方示例平台是 CTyunOS + Kunpeng aarch64 + Ascend 910B2。若目标服务器不是这个组合，先做 PoC。

4. vLLM Ascend 官方支持范围按 Atlas 系列和 CANN kernel 口径描述，不是所有“Ascend 910”都支持。老 Ascend 910 / 910 Pro B 明确未支持。

5. 离线部署要提前准备模型缓存和镜像 tar 包。MinerU 镜像构建阶段会下载模型，内网环境需要改为本地模型源或在可联网环境构建后导入。

## 建议下一步

1. 让硬件/运维确认目标设备完整信息：整机型号、NPU 型号、`npu-smi info` 输出、驱动/CANN/固件版本、CPU 架构。

2. 在 910B 机器上按官方 `npu.Dockerfile` 构建 `mineru:npu-vllm-latest`，用 1-2 个 PDF 跑通 `mineru-api` 和 `mineru-openai-server`。

3. 为当前业务改造后的“文件落盘 -> 调用外部 Docker 服务 -> 获取结果 -> 压缩上传 OSS”流程，优先把 MinerU Ascend 服务作为独立 worker/API 服务接入，而不是把模型依赖重新放回当前服务镜像。
