# 部署与复现

当前经过端到端使用的部署形态是 **Windows 本机 + Linux UniTEX GPU 服务器**。原实验机的 Hunyuan 环境继承了另一个 Conda 环境，因此不应直接拷贝虚拟环境。本仓库记录源码和关键依赖版本，但还没有在全新电脑上验证完整安装过程。下面是配置步骤，首次部署可能需要按显卡驱动与 CUDA 调整依赖。

## 1. 获取项目与上游源码

本机准备 Git、Windows OpenSSH（`ssh` / `scp`）、Python 3.11 和 uv。可把项目克隆到任意目录：

```powershell
git clone https://github.com/Chairandor/Vision2Brick.git
cd Vision2Brick
python scripts/fetch_upstreams.py
```

脚本根据 `configs/upstream.lock.json` 获取 Hunyuan、Legolization 与 SAM 2。默认不获取本机 UniTEX，因为实际推理在 Linux；需要查看源码时加 `--include-unitex`。已有目录只检查版本，不自动覆盖。

## 2. 配置本机环境

不同组件使用独立环境，防止 Transformers、NumPy 或 PyTorch 版本相互冲突。默认目录如下：

| 环境 | 默认路径 | 用途 |
| --- | --- | --- |
| Hunyuan / UI | `.venv-hunyuan` | UI、几何生成、清理、检查 |
| Legolization | `legolization/.venv` | 颜色转换、校正、尺寸推荐与积木构建 |
| Florence-2 | `segmentation_lab/florence_env` | 实底图主体框检测 |
| SAM 2 | `segmentation_lab/sam2_env` | 掩膜生成 |
| 拼搭说明书（可选） | `instructions_workbench/.venv` | Python 3.12，原生步骤规划、LeoCAD 渲染和中文说明书 |

### Hunyuan 与 UI

```powershell
uv venv --python 3.11 .venv-hunyuan
```

先在此环境安装与显卡驱动匹配的 CUDA 版 `torch` 和 `torchvision`。当前实验机的安装包元数据记录为 `torch 2.14.0+cu130` / `torchvision 0.29.0+cu130`；它们是环境记录，并非所有机器必须使用的版本。

再安装 Hunyuan 上游依赖以及本项目的几何检查依赖：

```powershell
uv pip install --python .venv-hunyuan/Scripts/python.exe -r Hunyuan3D-2/requirements.txt
uv pip install --python .venv-hunyuan/Scripts/python.exe "diffusers==0.33.1" "transformers==4.42.3" scipy Pillow opencv-python-headless numba
.\.venv-hunyuan\Scripts\python.exe -c "import torch; print(torch.__version__, torch.cuda.is_available())"
```

当前 runner 只做 shape-only 推理，不调用 Hunyuan 原生 Paint。首次生成会下载 `tencent/Hunyuan3D-2mini` 的 `hunyuan3d-dit-v2-mini/config.yaml` 和 `model.fp16.safetensors` 到项目 `weights/hf_hunyuan` 缓存。此步骤需要可访问 Hugging Face。

### Legolization

```powershell
cd legolization
uv sync --locked
cd ..
```

安装其上游定义的依赖；Python 版本由该项目决定。颜色转换和推荐脚本会调用这个环境，而不是 Hunyuan 环境。

#### LDraw 零件库（LEGO MPD 网页预览）

`git clone` 不包含零件库。当前流水线的普通 `legolization build` 使用 Legolization 自带的积木目录生成 MPD，**缺少此处的 LDraw 库不会阻止普通 MPD 构建和下载**；但网页无法渲染 LEGO 卡片。可选 Bundle 的零件分析、渲染或说明书功能可能另有零件库要求。

网页只从项目根目录的以下固定位置读取零件库，不会自动读取 Legolization 的用户级托管目录：

```text
2D_3D_Lego/
  LDrawLibrary/
    ldraw/
      LDConfig.ldr
      parts/
      p/
```

准备方法任选其一：

1. 从 [LDraw 官方零件库更新页](https://library.ldraw.org/updates)获取 **Complete LDraw.org Library Zip archive**，解压后把包含 `parts/`、`p/`、`LDConfig.ldr` 的那一层放到上述 `LDrawLibrary/ldraw/`。注意不要多套一层 `ldraw/ldraw/`。此前上游自动下载曾遇到 HTTP 403，此时可用这条路线。
2. 如果 Legolization 的 `parts sync` 能正常完成，也可以复制它下载的库。在项目根目录执行：

   ```powershell
   cd legolization
   uv run legolization parts sync
   $managedLdraw = (& .\.venv\Scripts\python.exe -c 'from legolization.parts_library import library_dir, managed_root; print(library_dir(managed_root()))').Trim()
   cd ..
   if (-not (Test-Path -LiteralPath $managedLdraw -PathType Container)) { throw 'parts sync 未找到可用的零件库' }
   New-Item -ItemType Directory -Force -Path .\LDrawLibrary\ldraw | Out-Null
   Copy-Item -Path (Join-Path $managedLdraw '*') -Destination .\LDrawLibrary\ldraw -Recurse -Force
   ```

复制或解压后，在项目根目录检查下面三条命令是否都输出 `True`：

```powershell
Test-Path -LiteralPath .\LDrawLibrary\ldraw\parts -PathType Container
Test-Path -LiteralPath .\LDrawLibrary\ldraw\p -PathType Container
Test-Path -LiteralPath .\LDrawLibrary\ldraw\LDConfig.ldr -PathType Leaf
```

如果 UI 已经打开，放好零件库后刷新页面；已生成的 MPD 下载链接无需重新构建。零件库被 `.gitignore` 排除，不会随代码推送或克隆。

### 可选：说明书、图文清单与 LEGO 详情

LEGO 卡片名称会打开当前网页内的覆盖页。成品展示的总零件统计、彩色零件缩略图和图文清单 PDF 导出使用主 Legolization 环境与本机 LDraw。缩略图由浏览器按真实零件和颜色渲染；图文清单 PDF 需要该环境已安装 `Pillow` 和 `reportlab`，字体使用随附的 `instructions_workbench/assets/fonts/chinese.ttf`（无该字体时尝试 Windows 中文字体）。清单导出不要求先生成完整说明书。

分步说明书还需要 **LeoCAD** 和独立的 Python **3.12** 环境。`instructions_workbench/` 已带运行源码、锁定依赖、Legolization 0.6.0 源码快照和中文字体；不包含虚拟环境、历史成品及个人配置。主流水线仍使用原来的 `legolization/.venv`。

从项目根目录执行：

```powershell
uv venv --python 3.12 --seed instructions_workbench/.venv
cd instructions_workbench
powershell -NoProfile -ExecutionPolicy Bypass -File .\Setup.ps1
Copy-Item config/portable.example.json config/local.json
notepad config/local.json
```

配置中 `renderer` 改为本机安装的 `LeoCAD.exe`，`ldraw_dir` 默认 `../LDrawLibrary/ldraw`，`output_root` 默认 `../runs/lego-instructions`。相对路径以 `instructions_workbench` 为基准，UI 的说明书输出目录必须在项目内。已有 `config/local.json` 请保留，不要用模板覆盖。

如果切换了工作台目录，可以在说明书的 `config/local.json` 中把旧的说明书输出目录加入 `reuse_roots`。打开 LEGO 说明书时，工作台会按模型文件指纹复用旧目录中已完成的说明书，并将 PDF 和步骤图保存到当前工作台的缓存。

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Run.ps1 -Mode check
cd ..
```

在 UI 点击模型卡片名称 →「生成说明书」。已有匹配输入内容的完整结果直接打开，否则自动生成；关闭覆盖页后生成仍会继续。图文完成后进入步骤阅读，静力分析继续运行，累计最多 1800 秒。说明书生成成功与静力通过分别记录，超时或风险结果不撤回已生成图文。源码和独立命令见 [说明书工程说明](../instructions_workbench/README.md)。本机已验证真实小鸡图文产出、逐步阅读和零件清单下载；全新电脑仍需按以上步骤验收自己的环境。

### Florence-2 与 SAM 2

透明底有效图片会跳过分割，因此可以先验证透明底路线，再部署这两套环境。

```powershell
uv venv --python 3.11 segmentation_lab/florence_env
uv venv --python 3.11 segmentation_lab/sam2_env
```

分别安装匹配的 `torch` / `torchvision` 后：

```powershell
uv pip install --python segmentation_lab/florence_env/Scripts/python.exe "transformers==4.42.3" timm einops Pillow huggingface-hub
uv pip install --python segmentation_lab/sam2_env/Scripts/python.exe -e segmentation_lab/sam2_repo
.\segmentation_lab\florence_env\Scripts\python.exe .\segmentation_lab\download_florence.py
```

SAM 2 使用 SAM 2.1 small checkpoint，按上游说明下载 `sam2.1_hiera_small.pt`，放到 `segmentation_lab/sam2_models/`。配置由 SAM 2 repo 提供：`configs/sam2.1/sam2.1_hiera_s.yaml`。当前 Florence loader 使用 `trust_remote_code=True` 加载官方模型代码，Windows 可选 flash-attn 的静态导入问题由外部 runner 处理。

## 3. 准备 Linux UniTEX

可以接入团队已经部署好的服务器，不需要每人重复下载权重。每位队友使用自己的 SSH 密钥，服务器需要接受其公钥。默认 SSH 端口为 22。

流水线要求远端 root 下的结构为：

```text
/data/unitex-work/
  UniTEX/                     上游源码
  envs/unitex/bin/python      配好的 Python 环境
  models/FLUX.1-dev/          FLUX 本地 diffusers 模型目录
  cache/huggingface/          Hugging Face 缓存
  pipeline-runs/             自动创建的任务目录
```

远端 root 可以修改，但内部相对路径目前固定。服务器需 NVIDIA GPU、匹配的 CUDA 工具链及足够内存；当前 runner 使用 NF4 量化与 CPU offload。我们没有给所有 GPU 测定最低显存保证。

先获取源码并固定版本：

```bash
mkdir -p /data/unitex-work
cd /data/unitex-work
git clone https://github.com/YixunLiang/UniTEX.git
git -C UniTEX checkout --detach affa1e29e665670dbdfd13ee4a3a68a45942df47
```

按这个版本的 UniTEX `env.sh` / README 创建环境，将 Python 放到 `envs/unitex/bin/python`。其 nvdiffrast、Kaolin、PyTorch 与 CUDA 必须互相兼容。当前外部 runner 另外使用 `bitsandbytes` 和 `open3d`；Open3D 替换光线查询后端的适配位于 `run_unitex_external.py`，上游源码无需改动。`unitex_tools/remote_*.sh` 是原部署诊断辅助脚本，运行前核对编译器路径和 GPU 架构参数。

### 权重准备

**流水线正式运行强制离线加载**，必须先在服务器下载缓存，避免生成一半才遇到 Hugging Face 网络错误。使用自己的账号接受所需模型许可，认证只保存在服务器本地。

1. 将 `black-forest-labs/FLUX.1-dev` 下载为上述 `models/FLUX.1-dev` 目录。
2. 在 `HF_HOME=/data/unitex-work/cache/huggingface` 下预缓存 `lyxun/UniTEX` 的 `mv_lora_weights.safetensors`、`delight_lora_weights.safetensors`、`ltm_model_weights.bin`。
3. 若 LTM 或渲染依赖会下载额外模型，也要先完成其初始化，确认在离线模式可以加载。

正式推理使用这些环境变量：`HF_HUB_OFFLINE=1`、`TRANSFORMERS_OFFLINE=1`、`DIFFUSERS_OFFLINE=1`、`UNITEX_FLUX_MODEL=<root>/models/FLUX.1-dev`、`UNITEX_RAY_BACKEND=open3d`。不要把个人 Hugging Face token 或缓存上传到本仓库。

## 4. 配置并启动 UI

```powershell
Copy-Item configs/config.example.json configs/config.local.json
```

编辑本地配置：

```json
{
  "UNITEX_HOST": "user@your-gpu-host",
  "UNITEX_SSH_KEY": "C:/Users/YOUR_USER/.ssh/id_ed25519_unitex",
  "UNITEX_REMOTE_ROOT": "/data/unitex-work",
  "UNITEX_GPU": 1
}
```

GPU 编号指远端物理 GPU 编号；只有一张卡时应使用 0。UI 中的选择会覆盖此次任务的编号。环境变量优先于配置文件，CLI 的显式参数再覆盖默认值。`HUNYUAN_PYTHON` 可指定另一个 Hunyuan Python；默认使用项目 `.venv-hunyuan`。旧抠图路线可单独配置 `LEGACY_IMAGE_PYTHON`。

确认 SSH 可用后双击 `scripts/launchers/pipeline_ui.bat`，或：

```powershell
.\.venv-hunyuan\Scripts\python.exe .\scripts\launchers\pipeline_ui.py
```

打开 `http://127.0.0.1:7865/`，保持启动终端开启。UI 当前一个任务运行时拒绝启动另一个任务，避免把已有任务覆盖。

### 可选：配置阶段助手

主流水线可独立运行。右侧阶段助手默认使用 GPT‑5.6 Sol。请在环境变量或本机 `configs/config.local.json` 中设置 `ASSISTANT_RELAY_BASE_URL` 和 `ASSISTANT_RELAY_API_KEY`，然后重启 UI。仅在当前 PowerShell 窗口配置时，可以这样启动：

```powershell
$env:ASSISTANT_RELAY_BASE_URL = Read-Host '输入 GPT API 地址'
$relayKey = Read-Host '输入 GPT API Key' -AsSecureString
$env:ASSISTANT_RELAY_API_KEY = [pscredential]::new('relay', $relayKey).GetNetworkCredential().Password
.\scripts\launchers\pipeline_ui.bat
```

密钥只保存在本机配置或环境变量中。若通过 Windows 用户环境变量界面设置，重新打开终端后再启动 UI。图像编辑和百炼选项见 [阶段助手说明](ASSISTANT_UI.md)。

阶段助手生成的是候选，不会直接覆盖原版。选定输入图片后会从输入阶段建立新分支；选定六视图后会复用无色模型和 UniTEX 缓存建立贴图分支。两者都需在卡片上确认并手动运行下一验收点。LEGO 助手能调用的操作与限制见 [阶段助手说明](ASSISTANT_UI.md)。

## 5. 初次验收建议

先用自己的简单透明底单主体图片，检查输入、无色几何、六视图、最终彩色模型、方位校正，再批准 LEGO。重复运行同一个输出目录时通常复用既有结果。尝试另一个 LEGO 尺寸只改 Stud 输入，无需重新生成几何或贴图。

仓库附有无需 SSH/GPU 的测试，但未声称本次打包已在新电脑验证端到端安装；完整推理仍应由部署者在自己的 GPU 和账号环境中完成一次验收。
