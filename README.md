# Vision2Brick

**[在线查看项目演示 ↗](https://ariazhao006.github.io/Vision2Brick/)**

从一张照片、一个三维文件或一份场景扫描数据出发，设计自己的 LEGO 模型。你可以在网页里修改造型、预览拼搭效果，下载积木模型、零件清单和图文说明书。

**目录**　[0 项目背景](#0-项目背景) · [1 功能演示](#1-功能演示) · [2 系统架构](#2-系统架构) · [3 部署与使用](#3-部署与使用) · [4 仓库与代码](#4-仓库与代码)

<p align="center">
  <img src="docs/assets/vision2brick-cover.png" width="600" alt="Vision2Brick 项目封面：华南理工大学广州国际校区图书馆与 LEGO 人仔合影">
</p>

**第一次使用？** [六步新手教程](#31-新手教程)带你在普通电脑上生成一栋积木住宅。想先看成品，可以直接下载[示例模型](docs/examples/README.md)。

## 0 项目背景

如果想把每天路过的校园钟塔拼成一件毕业纪念品，从一张照片到桌上的模型，还得解决几个问题。塔楼的比例怎么定？用哪些积木表现拱门和屋顶？需要准备多少零件，又该从哪里开始拼？

<p align="center">
  <img src="docs/assets/demo/clocktower.jpg" width="740" alt="从校园钟塔照片到三维造型，再到积木纪念品的创作示意">
</p>

Vision2Brick 把三维建模、积木设计和实际拼搭连在一起。你可以先检查生成的三维外形，修改想保留的细节，再把设计转换成标准积木，按照零件清单和分步图完成拼搭。

## 1 功能演示

[网页与助手](#11-网页工作台与阶段助手) · [单张图片](#12-单张图片生成积木模型) · [网格与点云](#13-三维网格与点云) · [场景提取](#14-从三维场景中选取物体) · [校园建筑](#15-参数化建筑) · [模型编辑](#16-用自然语言编辑三维模型) · [拼搭说明](#17-零件清单与拼搭说明书) · [AR 与实物](#18-ar-预览与实物拼搭)

### 1.1 网页工作台与阶段助手

首页提供四个创作入口。普通照片选「图片 → 3D → LEGO」，已有网格或点云选「3D 文件 → LEGO」，从扫描环境中提取物体用「场景分割 → LEGO」，设计楼宇则选「参数化建筑」。已有积木模型还可以直接进入「ArUco 预览」。

<p align="center">
  <img src="docs/assets/demo/home.jpg" width="660" alt="Vision2Brick 首页的四个创作入口和 ArUco 预览入口">
</p>

<details>
<summary><strong>查看阶段助手示例 · 对照原图检查小鸡模型</strong></summary>

阶段助手能结合当前步骤的结果回答问题、提出修改并调用相应工具。比如，可以请它对照原图检查小鸡的嘴部。助手会保留原版。你可以对比修改前后的模型，再决定采用新版、继续调整或保留原版。

<p align="center">
  <img src="docs/assets/demo/assistant.png" width="340" alt="阶段助手对照原图检查小鸡的积木模型，用户可以查看候选并决定是否采用">
</p>

</details>

### 1.2 单张图片生成积木模型

上传一张小鸡图片，就能得到带颜色的三维模型和对应的 LEGO 设计。下图按从左到右、从上到下的顺序展示完整过程。轮廓对比可以帮助检查外形，六视图则展示了从不同方向看到的颜色和细节。

![小鸡的输入图、无色模型、轮廓对比、六视图、彩色模型与 LEGO 模型](docs/assets/demo/chicken.jpg)

**更多输入示例**　同一功能也支持风格化图片和实物照片。下面两行分别展示狐狸和橘子的原图、三维模型与积木成品。

![狐狸和橘子从输入图片到三维模型和 LEGO 模型的对照](docs/assets/demo/examples.jpg)

### 1.3 三维网格与点云

已有三维文件时，可以直接导入 STL 网格、无色 PLY 点云或彩色 PLY 点云。对于没有颜色的兔子网格和犀牛点云，可以指定积木颜色。导入彩色点云时，系统会为模型表面的不同区域匹配相近的积木颜色。

<p align="center">
  <img src="docs/assets/demo/assets.jpg" width="760" alt="兔子 STL、犀牛无色 PLY 和角色彩色 PLY 的输入、网格与 LEGO 模型">
</p>

[下载 STL、PLY 和积木文件](docs/examples/README.md) · [查看网页内置示例](examples/three_d/README.md)

### 1.4 从三维场景中选取物体

一份扫描里有多个物体时，可以输入文字来选择其中一个。输入 `a toy doll` 后，场景中匹配的玩偶会以绿色高亮。确认选择后，工作台只提取玩偶的彩色点云，并生成它的三维网格和积木模型。

![在场景中检索玩偶、提取点云、生成网格并转换成积木模型](docs/assets/demo/scene.jpg)

在「场景分割 → LEGO」中点击「载入 JackJack 示例」，即可查看已提取的实例和积木预览。[查看场景示例与数据](docs/examples/scenes.md)

### 1.5 参数化建筑

建筑模式可以根据参考照片生成积木楼宇，也能从已有的建筑参数直接搭建。下图将华南理工大学图书馆、双创中心和钟塔的参考图与生成结果上下对照，方便查看立面倾角、屋顶层次和塔身比例。

![图书馆、双创中心、钟塔的参考图与参数化 LEGO 建筑](docs/assets/demo/campus.jpg)

### 1.6 用自然语言编辑三维模型

用一句话就能修改局部造型或整体比例。例如，给狐狸加一顶帽子、移除狐狸的腿、给苹果加一片叶子，或把橘子纵向拉长。确认效果后，可以保存新版本，用它继续生成积木模型。

![四组编辑前后对照：为狐狸加帽子和移除腿、给苹果加叶子、纵向拉伸橘子](docs/assets/demo/edits.jpg)

### 1.7 零件清单与拼搭说明书

小鸡模型共用到 **156 个零件、8 种颜色**。零件清单按型号和颜色列出所需数量，说明书则标出每一步新增零件的位置。下图展示了从两只脚开始，到搭出身体下半部的四个步骤。

![小鸡零件清单节选与第 1、5、11、17 步高清拼搭图](docs/assets/demo/guide.jpg)

### 1.8 AR 预览与实物拼搭

把 ArUco 标记放在桌面上，摄像头画面就能显示虚拟积木。食指指向左、右可以水平旋转模型，指向上、下可以翻转模型，收起食指即可停在当前角度。右图是团队根据生成的设计和说明书实际拼出的小鸡。

![小鸡数字模型、带手势控制的 AR 画面和实物拼搭照片](docs/assets/demo/preview.jpg)

[返回目录](#vision2brick)

## 2 系统架构

![Vision2Brick 中文系统架构图，展示多源输入、三维处理、积木生成、交互与拼搭，以及贯穿各阶段的助手](docs/assets/demo/architecture.png)

系统分为**多源输入、三维处理、积木生成、交互与拼搭**四层。对于照片、三维文件和场景扫描，系统分别通过单图重建、文件导入和目标提取得到三维模型，再将模型转换成积木。建筑照片则由独立的参数化模块处理，根据墙体、门窗和屋顶的尺寸排列零件。两条路径都能导出 LDraw 模型，供后续预览和拼搭使用。阶段助手可以调用各环节的工具，帮助用户检查和修改结果。

<details>
<summary><strong>各层的输入、处理方式与输出文件</strong></summary>

| 层次 | 处理内容 | 主要产物 |
| --- | --- | --- |
| 多源数据输入 | 物体图片、STL/PLY、三维场景、建筑照片 | 前景图、网格、点云或建筑设计参数 |
| 三维模型处理 | 几何生成、纹理生成、点云重建、场景目标提取、朝向与颜色处理 | 彩色 GLB、规范化 PLY |
| LEGO 模型生成 | 网格体素化与积木布局，或建筑结构规则铺排 | LDraw MPD/LDR、零件清单 |
| 交互与拼搭 | 模型预览、候选编辑、说明书、结构分析、AR 和手势控制 | 步骤图、PDF/HTML、分析报告、实时画面 |

单图路线依次完成主体提取、Hunyuan3D-2mini 几何生成、UniTEX 六视图与 LTM 贴图、朝向校正、LEGO 色板映射和 Legolization 构建。建筑路线由视觉 Agent 编写结构参数，再用真实 LDraw 零件搭建。

</details>

## 3 部署与使用

| 你想做什么 | 从这里开始 |
| --- | --- |
| 第一次运行，在电脑上拼一栋住宅 | [六步新手教程](#31-新手教程) |
| 已经克隆了仓库，启动网页或连接服务器 | [启动工作台](#32-先启动网页) |
| 配置模型、零件库、相机或助手 | [按功能选择环境](#33-按功能配置运行环境) |
| 用自己的素材制作模型 | [建筑照片](#34-第一次验证与建筑生成) · [图片、三维文件与场景](#35-图片三维文件和场景的操作顺序) |
| 修改模型或准备实物拼搭 | [编辑、清单与说明书](#36-编辑清单说明书与验证) · [AR 预览与手势](#37-ar-预览与手势) |
| 遇到启动或生成问题 | [常见问题与验证](#38-常见启动问题与验证) |

### 3.1 新手教程

先试 **参数化建筑 → 住宅示例**。它使用仓库自带的建筑参数，在普通 CPU 上就能运行。准备好网页环境和 LDraw 零件库后，就可以预览房屋、旋转检查并下载 `model.mpd`。用自己的照片生成建筑时，再配置视觉 API。

<details>
<summary><strong>下载安装与网页使用指南（新用户点击展开）</strong></summary>

**第一次使用，从下面的六步开始。** 先在自己的电脑上跑通“住宅示例”，获得可下载的积木模型，再选择自己的素材类型。本仓库提供源码，需要先在电脑上安装运行环境、启动本地网页。

#### 第一步：下载项目

1. 点击本页上方绿色 **Code** 按钮，选择 **Download ZIP**。
2. 下载后右键 ZIP，选择“全部解压”。将解压后的文件夹放到固定位置，例如 `C:\Lego\Vision2Brick-main`。
3. 打开这个文件夹，确认里面直接有 `README.md`、`pyproject.toml`、`scripts` 和 `parametric_web`。

以下先按 **Windows PowerShell** 说明。打开开始菜单，搜索并打开“PowerShell”；也可在项目文件夹的资源管理器地址栏输入 `powershell` 后回车。标为 `powershell` 的命令框可整块复制执行；等待命令结束后再执行下一块。文件夹结构、网页地址和 `.env` 内容按其所在步骤查看或填写。

#### 第二步：安装运行环境

先安装 uv，它会负责下载指定 Python 并安装依赖。在 PowerShell 执行官方安装命令。[uv 安装说明](https://docs.astral.sh/uv/getting-started/installation/)

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

安装完成后，**关闭 PowerShell，再重新打开**。检查是否安装成功。

```powershell
uv --version
```

看到版本号后，进入第一步解压的项目文件夹。下面的路径要替换成你自己的实际位置。

```powershell
cd "C:\Lego\Vision2Brick-main"
Test-Path .\pyproject.toml
```

最后一行应输出 `True`。接着执行下面两条命令，建立网页环境并安装依赖。首次执行会下载 Python 和依赖，请保持联网，等待安装完成。

```powershell
uv venv --python 3.11 .venv-ui
uv pip install --python .venv-ui/Scripts/python.exe -r parametric_web/requirements.txt
```

完成后，项目内会出现 `.venv-ui` 文件夹。这个环境可以运行网页和建筑积木生成；其他输入路线所需的额外环境在下文单独说明。

#### 第三步：安装 LDraw 积木零件库

1. 打开 [LDraw 官方下载页](https://library.ldraw.org/updates)。
2. 点击 **Complete LDraw.org Library Zip archive (complete.zip)**，下载完整零件库并解压。
3. 在项目内新建 `LDrawLibrary` 文件夹，将解压后包含 `LDConfig.ldr`、`parts`、`p` 的那一层放进 `LDrawLibrary/ldraw`。

最终文件夹应如下排列。

```text
Vision2Brick-main/
├── README.md
├── .venv-ui/
├── scripts/
├── parametric_web/
└── LDrawLibrary/
    └── ldraw/
        ├── LDConfig.ldr
        ├── parts/
        └── p/
```

回到刚才的 PowerShell，执行检查。

```powershell
Test-Path .\LDrawLibrary\ldraw\LDConfig.ldr
Test-Path .\LDrawLibrary\ldraw\parts
Test-Path .\LDrawLibrary\ldraw\p
```

三行都输出 `True` 后继续。若出现 `False`，检查是否多放了一层 `ldraw/ldraw`，或只下载了增量更新包。

#### 第四步：启动网页

在项目文件夹的 PowerShell 中执行。

```powershell
.\.venv-ui\Scripts\python.exe .\scripts\launchers\pipeline_ui.py --no-browser --port 7865
```

看到 `Pipeline UI: http://127.0.0.1:7865` 后，保持这个终端打开。打开 Chrome 或 Edge，在地址栏输入下面的地址并回车。

```text
http://127.0.0.1:7865/
```

网页首页应有五个入口，“图片 → 3D → LEGO”“3D 文件 → LEGO”“场景分割 → LEGO”“ArUco 预览”和“参数化建筑”。

#### 第五步：先生成一个积木示例

1. 在首页点击 **参数化建筑**。
2. 点击 **住宅示例**，等待页面显示生成完成和积木数量。
3. 在右侧模型上拖动旋转、滚轮缩放，检查房屋外形。
4. 点击 **下载 MPD**，将 `model.mpd` 保存到电脑。MPD 记录每块积木的型号、颜色、位置和方向。
5. 如需在积木设计软件中查看，可在 [BrickLink Studio](https://www.bricklink.com/v3/studio/download.page) 中通过 **File → Open** 打开下载的 MPD。网页本身也可以预览。

这个示例使用项目自带参数，普通 CPU 配合上述环境和零件库即可生成真实积木模型。做到这里，就已经跑通了网页、零件库、模型生成、预览和下载。可再点击“图书馆示例”体验另一种建筑。

#### 第六步：选择自己的素材并生成 LEGO

| 你手上有什么 | 使用哪个网页入口 | 还需要准备什么 |
| --- | --- | --- |
| 一张建筑照片 | **参数化建筑** | 视觉 API 的地址、模型名和密钥；按下面 A 操作 |
| STL、无色 PLY 或彩色 PLY | **3D 文件 → LEGO** | 三维处理环境和 Legolization；按下面 B 安装 |
| 普通物体照片，例如玩具或摆件 | **图片 → 3D → LEGO** | Hunyuan、UniTEX、分割和积木后端的模型环境；按下面 C 配置 |
| 已有 MPD/LDR，想看 AR | **ArUco 预览** | 相机与 AR 环境；按 [AR 操作](#37-ar-预览与手势)配置 |
| 三维场景扫描，想提取其中物体 | **场景分割 → LEGO** | OpenMask3D 服务和场景数据；按 [场景部署](docs/OPENMASK3D.md)配置 |

##### A．用自己的建筑照片

准备一张主体清晰的建筑 JPG、PNG 或 WebP。文件最大 8 MiB，分辨率不超过 2400 万像素。

**1．创建 API 配置文件。** 在项目文件夹的 PowerShell 执行以下命令。首次配置时复制，已经填写过则直接编辑原文件。

```powershell
Copy-Item .\parametric_web\.env.example .\parametric_web\.env
notepad .\parametric_web\.env
```

**2．填写自己的服务信息并保存。** `.env` 是文本配置文件，可以用记事本编辑。下面以现有模板中的百炼兼容接口为例，密钥需要你在相应服务商申请。百炼用户可按官方说明登录账号、进入北京地域的 API Key 页面并创建密钥。[获取百炼 API Key](https://help.aliyun.com/zh/model-studio/get-api-key)

```dotenv
PARAMETRIC_VISION_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
PARAMETRIC_VISION_MODEL=qwen3.8-flash
PARAMETRIC_VISION_API_KEY=替换成你自己的密钥
PARAMETRIC_VISION_TIMEOUT=150
PARAMETRIC_VISION_ENABLE_THINKING=false
```

地址、模型和密钥需要属于同一个兼容服务。提交后照片及模型审校预览会发送到你配置的端点。其他服务的填写方式见 [建筑 API 配置](parametric_web/README.md)。

**3．回到浏览器生成。** 刷新网页，打开“参数化建筑”，点击 **上传图片** 选择照片，再点击 **从照片生成**。

**4．查看并下载。** 等待识图、编写参数、预览审校和搭建完成。核对页面显示的照片文件名及模型外形，点击 **下载 MPD**。也能下载 GLB、参数 JSON 和零件清单 CSV。若显示“预览仍有差异”，先查看审校意见；失败时按页面错误检查 API 配置，或点击“重试这张照片”。

##### B．将 STL / PLY 文件变成 LEGO

此路线在第五步的基础上，另外安装三维处理环境和积木后端。下面命令适用于 Windows PowerShell，均在项目文件夹执行。

**1．安装 Git。** 从 [Git 官方安装页](https://git-scm.com/install/windows)安装，完成后重新打开 PowerShell，进入项目文件夹，执行 `git --version` 确认能显示版本号。

**2．安装三维处理环境。**

```powershell
uv venv --python 3.11 .venv-3d
uv pip install --python .venv-3d/Scripts/python.exe -e .
```

**3．下载并安装锁定版本的积木后端。** 下面会在项目内建立独立的 `legolization` 环境。

```powershell
git clone https://github.com/hbmartin/legolization.git legolization
git -C legolization checkout --detach 18072b316a05565da33b791c865cae1d09db0366
uv sync --project legolization --locked
.\legolization\.venv\Scripts\legolization.exe --help
```

最后一条命令应显示积木后端的帮助和子命令列表。

**4．告诉网页使用哪个三维环境。** 先在原网页服务的终端按 `Ctrl+C` 停止服务，再在项目目录执行以下命令。这些变量作用于当前 PowerShell 窗口。

```powershell
$env:LEGOLIZER_ROOT = (Get-Location).Path
$env:PROCESSING3D_PYTHON = (Resolve-Path .\.venv-3d\Scripts\python.exe).Path
.\.venv-ui\Scripts\python.exe .\scripts\launchers\pipeline_ui.py --no-browser --port 7865
```

需要长期保存这些路径时，可按 [三维环境配置](docs/SETUP_3D_AR.md)写入 `configs/config.local.json`。后端安装遇到依赖或颜色库问题时，按 [Legolization 与零件库安装](docs/SETUP.md#legolization)检查。

**5．在网页操作。**

1. 点击 **3D 文件 → LEGO**，先选择 STL、无色 PLY 或有色 PLY 路径，再点击 **上传文件**。
2. 首次可选择项目内 `docs/examples/assets/bunny.stl`。这是一份随项目提供的 STL 示例。
3. 展开“源文件与重建设置”，核对源单位和上轴。Bunny 示例采用 `1 源单位 = 1000 毫米`、`+Y`；自己的文件应按建模时的单位填写。
4. 点击 **整理 Mesh**，等待处理完成。彩色 PLY 路线还可执行 **生成贴图**。
5. 把 LEGO 宽度先设为 **12 studs**，点击 **转换 LEGO**，等待积木结果。之后可以提高尺寸重新生成。
6. 在右侧预览模型，通过 **下载阶段产物** 下载 MPD；点击 **拼搭指南与稳定性分析** 进入对应工具。说明书另需配置 LeoCAD 和说明书环境。

##### C．将普通物体照片变成 LEGO

这条路线还需要 Hunyuan3D-2mini、UniTEX、Florence/SAM 和独立积木后端，完整生成需要匹配的 GPU 环境。先按系统完成 [Windows 安装](docs/SETUP.md) 或 [Linux GPU 部署](docs/SETUP_LINUX.md)，再回到网页执行以下操作。

1. 点击 **图片 → 3D → LEGO**，再点击 **上传图片** 选择物体照片。
2. 依次点击 **抠图 → 生成无色模型 → 生成六视图 → 贴图**。每次等待该阶段结束，在右侧检查结果后继续。
3. 在 **LEGO 输入模型** 中选择要采用的彩色模型，设置 LEGO 宽度，例如先用 `16` 或 `24` Stud，再点击 **生成 LEGO**。
4. 等待积木模型出现，点击卡片上的下载入口保存 MPD。点击模型名称可打开成品详情、零件统计、说明书或适用的验证工具。
5. 中间结果有偏差时，可加载历史版本或使用已配置的阶段助手修改候选，再确认采用后继续。

#### 下次怎么打开、怎么停止、文件在哪里

- **再次使用**。在项目文件夹打开 PowerShell，执行第四步的启动命令即可。首次安装完成的环境和零件库可以继续使用；STL/PLY 用户还需保留 B 中的环境设置或本机配置。
- **停止服务**。在运行网页服务的 PowerShell 窗口按 `Ctrl+C`。重新启动后再刷新网页。
- **结果文件**。浏览器点击下载时保存到浏览器的下载目录；建筑任务的原始产物位于项目 `.runtime/architecture-jobs/`，图片与三维处理结果通常在 `runs/` 中。
- **端口占用**。将启动命令的 `--port 7865` 改为 `--port 7866`，浏览器对应打开 `http://127.0.0.1:7866/`。
- **找不到 uv**。安装后关闭并重开 PowerShell，先确认 `uv --version` 能显示版本。
- **打不开 localhost**。检查服务终端是否仍运行、浏览器端口是否与启动命令一致。
- **网页有按钮但生成报错**。点击该模式的日志，根据所选路线检查额外环境；第四步建立的 `.venv-ui` 用于网页控制和建筑生成，其他路线使用对应模型环境。

如果由队友在服务器上部署，先索取服务器登录地址。在自己电脑运行下列转发命令并保持终端打开，把账号和服务器地址换成实际值，然后访问 `http://127.0.0.1:17865/`。

```sh
ssh -N -L 17865:127.0.0.1:7865 your-user@your-server
```

<details>
<summary><strong>Linux / macOS 的网页启动步骤</strong></summary>

同样先下载并解压项目，在终端进入项目目录，然后安装 uv、建立环境。

```sh
curl -LsSf https://astral.sh/uv/install.sh | sh
```

重新打开终端，回到项目目录后执行。

```sh
uv venv --python 3.11 .venv-ui
uv pip install --python .venv-ui/bin/python -r parametric_web/requirements.txt
.venv-ui/bin/python scripts/launchers/pipeline_ui.py --no-browser --port 7865
```

按第三步放置 LDraw 库后，即可打开 `http://127.0.0.1:7865/` 使用建筑示例。建筑 API 配置复制命令为 `cp parametric_web/.env.example parametric_web/.env`，可用文本编辑器填写。完整图片生成的 GPU 路线按 [Linux 部署](docs/SETUP_LINUX.md)准备。

</details>

</details>

### 3.2 先启动网页

工作台从克隆的源码目录启动，以读取前端资源和各子系统。首次可建立单独的 Python 3.11 网页环境，安装网页及建筑依赖，先验证界面；各条生成路线再配置相应模型环境。

```sh
git clone https://github.com/Chairandor/Vision2Brick.git
cd Vision2Brick
```

Linux / macOS 的网页控制环境可按以下命令建立。完整 GPU 生成路线使用后面的 Linux 部署配置。

```sh
python3.11 -m venv .venv-ui
.venv-ui/bin/python -m pip install -r parametric_web/requirements.txt
.venv-ui/bin/python scripts/launchers/pipeline_ui.py --no-browser --port 7865
```

Windows PowerShell 使用以下对应命令。

```powershell
py -3.11 -m venv .venv-ui
.\.venv-ui\Scripts\python.exe -m pip install -r parametric_web/requirements.txt
.\.venv-ui\Scripts\python.exe .\scripts\launchers\pipeline_ui.py --no-browser --port 7865
```

保持终端运行，在同一台电脑打开 `http://127.0.0.1:7865/`。首页应能打开“图片 → 3D → LEGO”“3D 文件 → LEGO”“场景分割 → LEGO”“ArUco 预览”“参数化建筑”五个入口。启动界面后，按下表准备要使用的功能。

如果网页服务运行在远端服务器，在自己电脑的终端建立转发，再用本机浏览器访问。

```sh
ssh -N -L 17865:127.0.0.1:7865 your-user@your-server
```

转发终端保持运行，浏览器打开 `http://127.0.0.1:17865/`。建模计算和文件保存在服务器。通过“上传图片/上传文件”选择电脑文件即可；页面中的绝对路径输入框指运行服务的机器上的路径。

### 3.3 按功能配置运行环境

主项目配置使用 `configs/config.local.json` 或环境变量，环境变量优先，项目相对路径以仓库根目录为基准。可参考 `configs/config.example.json` 按需填入真实设置；示例中的主机名、解释器及库路径需要替换。建筑视觉密钥使用独立的 `parametric_web/.env`，说明书使用 `instructions_workbench/config/local.json`。配置常驻控制器后重启网页服务。

| 要启用的能力 | 需要准备什么 | 配置与安装说明 |
| --- | --- | --- |
| 积木网页预览、建筑示例/导出 | 完整 LDraw 库，根目录下应存在 `LDrawLibrary/ldraw/LDConfig.ldr`、`parts/` 和 `p/` | [零件库部署](docs/SETUP.md)；建筑支持 `LDRAW_LIBRARY` 指定其他库路径 |
| 新照片生成建筑 | 支持图片输入和 JSON 输出的视觉 API，在 `parametric_web/.env` 配置 `PARAMETRIC_VISION_BASE_URL`、`PARAMETRIC_VISION_MODEL`、`PARAMETRIC_VISION_API_KEY` | 复制 [建筑配置模板](parametric_web/.env.example)，按[建筑 README](parametric_web/README.md)配置；提交照片和审校预览会发到该端点 |
| 单图三维生成 | Hunyuan3D-2mini、Florence-2、SAM 2 和 UniTEX 的源码/权重及相应 Python 环境，NVIDIA GPU；独立 Legolization 环境 | [Windows 安装](docs/SETUP.md)、[Linux 部署](docs/SETUP_LINUX.md)、[上游版本记录](configs/upstream.lock.json) |
| STL/PLY → LEGO | Python 3.10–3.12 三维环境、Open3D 等处理依赖，以及 Legolization 和 LDraw | 在独立三维环境执行 `python -m pip install -e .`，设置 `LEGOLIZER_ROOT`、`PROCESSING3D_PYTHON`，按需设置 `LEGO_PYTHON` / `LEGO_CLI`；见 [3D 环境](docs/SETUP_3D_AR.md) |
| [场景检索与实例提取](third_party_extensions/OpenMask3D/) | 已准备的场景/实例数据、OpenMask3D 推理环境或已有 Scene Explorer 服务 | `OPENMASK3D_VIEWER_URL` 指向服务地址，其他本地/远端推理设置见 [OpenMask3D 部署](docs/OPENMASK3D.md) |
| 阶段助手与图像编辑 | 对话 API；自动编辑图片另需图像编辑模型服务 | 配置 `ASSISTANT_RELAY_*`，或按百炼模式设置 `DASHSCOPE_API_KEY`；图像模型与会话设置见 [助手配置](docs/ASSISTANT_UI.md) |
| [Prox-E 三维编辑适配源码](third_party_extensions/Prox-E/) | Prox-E / SuperDec、独立模型运行环境和视觉模型凭据 | 设置 `PROXE_ROOT`、`PROXE_ENV_SCRIPT` 等；本机网页跨服务器编辑可配置桥接隧道，见 [三维编辑部署](docs/SERVER_3D_EDITOR.md) |
| 拼搭说明书及结构分析 | 独立 Python 3.12 环境、LeoCAD、LDraw 和说明书依赖；无桌面 Linux 还需虚拟显示 | 从 `instructions_workbench/config/portable.example.json` 建立本机配置，填 `renderer`、`ldraw_dir`、`output_root`，见 [说明书安装](instructions_workbench/README.md)及 [Linux 渲染](docs/SETUP_LINUX.md) |
| AR 与手势 | 相机、独立 AR 环境、LDraw；Gemini 2 还需匹配的 Orbbec SDK | 安装 `aruco_lego/requirements-lock.txt`，设置 `ARUCO_PYTHON` 等，选择正确相机来源；见 [AR 部署](docs/SETUP_3D_AR.md) |

完整 Linux 服务器配置好后，可用 `bash scripts/launchers/pipeline_ui.sh --port 7865`。该脚本默认使用 `.venv-hunyuan`、GPU 1 和离线模型模式；单卡机器通常需设置 `CUDA_VISIBLE_DEVICES=0`，首次运行前先按部署文档下载权重。通过 `UI_PYTHON` 可选择网页解释器。Windows 的 `scripts/launchers/pipeline_ui.bat` 使用 `.venv-hunyuan\Scripts\python.exe`。上述 `.venv-ui` 直接启动方式可用于先检查网页和建筑模式。

### 3.4 第一次验证与建筑生成

1. 配好 LDraw 库，切到“参数化建筑”，点击“住宅示例”或“图书馆示例”。示例从随包 JSON 在本机搭建，可用于验证零件库、预览和导出。
2. 等任务完成后旋转模型，点击“下载 MPD”，用 BrickLink Studio 打开。也可下载 GLB、建筑参数与零件清单。
3. 使用新照片时，先配置建筑视觉 API，再点击“上传图片”，选择 JPG、PNG 或 WebP（最大 8 MiB、2400 万像素），点击“从照片生成”。
4. 等待识图、编参、审校和搭建。核对当前文件名、识图描述及模型外形，下载识图 JSON、比例设计 JSON、最终参数和审校记录。出现“预览仍有差异”时按具体意见检查结果。
5. 换图会清空旧预览；任务失败时可点击“重试这张照片”。重试使用该照片已保存的识图/设计记录并分配新任务编号。

建筑视觉配置可按下面的示例填写。首次配置时复制模板，已有配置直接编辑，密钥保存在本机。

```sh
cp parametric_web/.env.example parametric_web/.env
```

Windows PowerShell 对应 `Copy-Item parametric_web/.env.example parametric_web/.env`。编辑文件中的服务地址、模型和密钥，例如使用与现有模板相同的百炼兼容接口配置。

```dotenv
PARAMETRIC_VISION_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
PARAMETRIC_VISION_MODEL=qwen3.8-flash
PARAMETRIC_VISION_API_KEY=填写你自己的密钥
PARAMETRIC_VISION_TIMEOUT=150
PARAMETRIC_VISION_ENABLE_THINKING=false
```

换用其他服务时同时更换配套地址、模型、密钥，并移除其不支持的选项。保存后刷新建筑页。建筑任务和原图默认保存在 `.runtime/architecture-jobs/<任务编号>/`。已有参数也可通过 `python -m parametric_web.builder --spec 参数.json --out 新输出目录` 重建。

### 3.5 图片、三维文件和场景的操作顺序

**图片 → 3D → LEGO**

1. 上传图片，设置成果主文件夹，或通过“打开成果”载入已有任务。
2. 依次点击“抠图”“生成无色模型”“生成六视图”。每个阶段完成后先在右侧检查结果，再执行下一步；有效透明底图会复用前景。
3. 选择贴图方式，点击“贴图”，检查彩色模型和校正结果。需要修改颜色时，在阶段助手选择输入图或六视图上下文，提交要求，再确认采用候选。
4. 在“LEGO 输入模型”选择原彩色模型或已保存编辑版，设置 Stud 宽度，点击“生成 LEGO”。可参考页面的推荐宽度，按需要选择 Bundle。
5. 查看或下载当前结果，通过模型卡片名称打开 LEGO 详情。需要中止时点击“停止当前任务”，后续从阶段历史或成果主文件夹恢复。

**3D 文件 → LEGO**

1. 选择 STL、无色 PLY 或有色 PLY 路径，上传对应文件。
2. 在“源文件与重建设置”核对“1 源单位 = 毫米”和“源上轴”；点云还可设置 Poisson 深度与密度过滤。
3. 点击“整理 Mesh”；有色 PLY 路径按需执行“生成贴图”。检查处理结果，设置 Stud 宽度、单色或砖色曝光，点击“转换 LEGO”。
4. 用历史版本下拉框加载不同阶段结果；通过“下载阶段产物”保存文件，通过“拼搭指南与稳定性分析”进入详情。

**场景分割 → LEGO**

1. 配好 Scene Explorer 服务，在场景页点击“载入场景探索”，选择场景并用文本检索目标。
2. 在三维预览中确认目标实例，选择其彩色 PLY 接入 LEGO；已有提取结果时也可点击“导入目标彩色 PLY”。
3. 设置目标 Stud 宽度，点击“生成 LEGO”，等待结果，按需查看下载和拼搭指南。实例不正确时返回场景重新选择。

### 3.6 编辑、清单、说明书与验证

- **修改图像**。在右侧阶段助手选择当前输入图或六视图，描述修改要求。生成后对比原版与候选，在卡片中确认采用。六视图只在受保护蒙版内部合入修改。
- **修改三维模型**。打开支持编辑的彩色模型卡片，在 3D 修改助手中描述修改。生成后点击“检查”，确认后“保存修改成果”并命名；回到图片流程选择该版本作为 LEGO 输入。
- **查看零件和下载**。打开 LEGO 详情中的“成品展示”，旋转查看模型和零件统计，按页面入口下载模型或图文零件清单 PDF。建筑任务的 CSV 清单在建筑页下载。
- **生成说明书**。在 LEGO 详情点击“生成说明书”，等待步骤图与本步零件，使用“上一步/下一步”阅读并下载完整 PDF。图文完成后可以查看，后续分析状态会继续更新。
- **验证与修复**。图片流程当前生成、处于待验证状态的排砖，可在详情中点击“验证并修复”，等待后端检查/修复，查看“待验证”“已验证”或“验证未通过”等状态。3D 文件与场景详情的同名按钮尚未接通该控制链，可通过说明书查看最终及逐步静力分析。按各自报告中的通过、风险、超时或异常解释结果。

### 3.7 AR 预览与手势

1. 在运行网页服务、且实际连接相机的电脑上准备 AR 环境。进入“ArUco 预览”，载入示例或选择自包含 LDR/MPD。
2. 选择“Gemini 2 · 彩色流”或“普通摄像头”，设置标记 ID。打印 `aruco_lego/aruco_id0.png` 时使用 `DICT_4X4_50` 的 ID 0，并测量黑色正方形实际边长填入页面，单位厘米。
3. 选择模型自定义显示宽度或真实 LEGO 比例，点击“启动摄像头 AR”，把完整标记放进画面。
4. 启用食指控制后，持续指向左/右控制水平旋转，上/下控制翻转；收指或检测失效时停止。可以调整旋转速度，或点击“恢复模型朝向”。结束时点击“停止当前任务”。

浏览器显示的是服务端相机采集的画面；通过远程网页访问时，相机应连接到运行 AR 任务的机器。标记尺寸和相机内参影响真实比例。

### 3.8 常见启动问题与验证

| 现象 | 用户应检查的项目 |
| --- | --- |
| 浏览器打不开 localhost | 启动终端是否仍运行、地址端口是否一致；服务器部署时先建立 SSH 转发并访问转发端口 |
| 网页打开但生成失败 | 查看当前任务日志，核对该模式的解释器、权重/模型服务、LDraw 和路径；按该模式部署说明逐项配置 |
| 建筑“从照片生成”不可用 | `parametric_web/.env` 是否配置、端点是否支持图片与 JSON、模型和密钥是否配套；刷新页面读取配置状态 |
| MPD 能下载但网页不显示积木 | 完整 LDraw 库是否就位、浏览器是否支持 WebGL，是否缺少模型引用的子模型/零件 |
| 场景探索空白或连接失败 | `OPENMASK3D_VIEWER_URL` 对应服务与必要隧道是否可达，场景数据是否已准备 |
| 相机或手势启动失败 | 相机来源、AR 解释器、Gemini SDK 和 MediaPipe 依赖是否与当前机器匹配 |
| 说明书或 PDF 生成失败 | Python 3.12 说明书环境、LeoCAD、LDraw、输出目录及无桌面 Linux 的显示环境是否配置 |

维护者在仓库根目录运行以下命令检查编排、状态与导出逻辑。完整构建测试需要 LDraw；GPU 模型、相机和实搭另在对应运行环境验收。

```sh
python -m pip install -r requirements/review.txt
python scripts/run_review_tests.py
```

### 3.9 使用限制

单张照片不可见的背面与进深由模型推断，复杂屋顶和细节仍可能偏差。建筑页面会显示最终视觉审校意见。数字模型、尺寸推荐或说明书生成成功均不能代替实体连接与承重检查。

主图片流程和阶段助手各自按单任务执行。六视图的像素保护约束背景、轮廓与布局，主体内部纹理仍需用户检查。AR 预览的真实比例依赖标记尺寸与相机内参，现实深度遮挡另需相应实现。历史试验保存在 `experiments/`，可按其配置进行比较。

[返回目录](#vision2brick)

## 4 仓库与代码

网页入口在 [`scripts/launchers/pipeline_ui.py`](scripts/launchers/pipeline_ui.py)，后台任务由 [`workbench/`](workbench) 调度，三维处理和命令行工具位于 [`src/legolizer/`](src/legolizer)。按需展开下面的说明，查看模块职责、源码路径和配置文件。

<details>
<summary><strong>目录导航与已有项目升级说明</strong></summary>

| 目录 | 职责 |
| --- | --- |
| `workbench/image_generation/`、`workbench/geometry/` | 单图生成、几何检查与颜色处理 |
| `workbench/model_inputs/`、`workbench/lego/` | 多源输入接入与积木构建 |
| `workbench/instructions/`、`workbench/interaction/` | 拼搭产物、结构分析接入与 AR 任务 |
| `workbench/agents/` | 阶段助手、图像与三维编辑 |
| `workbench/pipeline/` | 全流程编排、阶段控制与后台 worker |
| `workbench/web/`、`workbench/common/` | 网页服务、版本状态、配置与历史结果索引 |
| `src/legolizer/` | 三维输入处理、体素化、CLI 和后端接入 |
| `parametric_web/`、`aruco_lego/`、`instructions_workbench/` | 建筑、AR 和说明书子系统 |
| `segmentation_lab/`、`unitex_tools/` | 主体分割及 UniTEX 接入工具 |
| `experiments/` | Paint3D、原生 Hunyuan Paint、旧预处理等历史试验 |
| `tests/workbench/`、`tests/` | 工作台回归与三维处理测试 |
| `scripts/launchers/`、`scripts/downloads/` | 网页、流水线、AR 启动脚本及权重下载工具 |
| `scripts/` | 部署检查、测试和渲染辅助工具 |
| `configs/`、`configs/experiments/` | 主配置模板、上游版本锁和历史实验 YAML |
| `requirements/` | 三维处理与完整回归测试的依赖清单 |
| `web_assets/`、`docs/` | 网页资源、安装、功能和第三方来源说明 |
| `.github/workflows/` | GitHub 自动测试工作流 |

根目录保留项目介绍 `README.md`、标准 Python 打包入口 `pyproject.toml` 及 Git 配置。Python 业务代码按模块组织，启动脚本集中在 `scripts/launchers/`；配置、依赖清单、文档分别存入 `configs/`、`requirements/` 和 `docs/`。模型权重、虚拟环境、LDraw 零件库、用户图片和私人配置由部署环境提供。

已有检出目录升级后，启动命令改用 `scripts/launchers/` 下的对应脚本，依赖安装改用 `requirements/` 下的清单。新部署的主配置写入 `configs/config.local.json`；当该文件缺失时仍会读取原根目录 `config.local.json`，升级可继续使用已有配置。主配置中的项目相对路径仍以仓库根目录为基准。说明书的 `instructions_workbench/config/local.json` 则继续以说明书工程目录为基准。

`scripts/downloads/` 中的历史权重下载工具默认写入仓库的 `models/weights/`，可用 `-WeightsRoot` 指定已有目录。

</details>

<details>
<summary><strong>功能清单与实现方式 · 五个入口和配套能力</strong></summary>

按网页中的用户操作，项目提供 **5 个入口**，以及预览、编辑、版本管理、零件清单、说明书和结构验证等配套能力。下表列出当前代码中的功能；各功能所需环境见[按功能配置运行环境](#33-按功能配置运行环境)。

#### 五个入口

| 网页入口 | 能完成什么 | 如何实现 | 主要输出 |
| --- | --- | --- | --- |
| 图片 → 3D → LEGO | 从单张主体照片分阶段生成彩色三维模型和积木 | Florence-2 + SAM 2 提取主体，Hunyuan3D-2mini 生成无色网格，UniTEX 生成六视图并贴图，校正朝向及映射积木色后调用 Legolization | 前景 PNG、几何/贴图 GLB、LEGO 输入 PLY、MPD |
| 3D 文件 → LEGO | 将 STL、无色 PLY、有色 PLY 转为积木 | STL 整理网格；PLY 估计法线并用 Poisson 重建表面，有色 PLY 传递 RGB 并可烘焙贴图；按源单位、上轴和 Stud 宽度体素化与排砖 | Mesh、彩色/贴图模型、阶段记录、MPD |
| 场景分割 → LEGO | 从三维扫描场景中检索并提取一个目标，再转换积木 | OpenMask3D 生成实例，CLIP 文本特征排序，Scene Explorer 高亮所选实例，提取对应彩色 PLY 后接入三维转换 | 目标预览、实例 PLY、MPD；也支持导入已有目标彩色 PLY |
| ArUco 预览 | 在摄像头画面中放置积木模型，并用手势旋转 | 读取 LDR/MPD 的真实零件几何，OpenCV ArUco + solvePnP 求姿态，PyRender 叠加；MediaPipe 识别食指方向 | 网页模型预览、实时 AR 视频、朝向/比例控制 |
| 参数化建筑 | 从建筑参考图生成可调整的积木建筑 | 视觉 API 分析照片并编写 JSON，程序编译比例设计、搭建墙体/门窗/屋顶，用照片与候选渲染比对后导出 | MPD、GLB、BOM CSV、识图/设计/最终参数与审校 JSON |

图片与三维输入的可下载素材见[公开示例](docs/examples/README.md)，场景检索过程见[场景示例](docs/examples/scenes.md)。

仓库自带 Bunny、Tiko、Rhino 和 JackJack 的 [64 studs 网页示例](examples/three_d/README.md)。下载源码并启动网页后即可在 3D 文件页选择载入；场景分割页可直接点击「载入 JackJack 示例」。预览素材随源码提供，首次载入自动生成当前电脑的路径。

#### 配套能力

| 功能 | 用户可执行的操作 | 实现与适用范围 |
| --- | --- | --- |
| 三维与积木预览 | 拖动旋转、滚轮缩放、重置视角、下载模型 | 网页使用随仓库提供的 Three.js；MPD 展开依赖完整 LDraw 库。AR 视频由相机运行环境生成 |
| 分阶段执行与尺寸选择 | 单独执行抠图、几何、六视图、贴图和 LEGO；修改目标 Stud 宽度重新构建 | 图片流程由阶段控制器调度独立 Python 子进程，图片页可调用 Legolization 原生尺寸推荐；不同宽度/模型版本有独立结果 |
| 阶段图像编辑与 LEGO 操作助手 | 通过自然语言修改输入图、六视图颜色，调用受支持的 LEGO 检查、构建、分析、修复、渲染和导出 | Agent 只调当前阶段开放的工具；六视图使用冻结的原始蒙版保护背景与轮廓，候选经确认后采用 |
| 三维模型编辑 | 打开彩色模型的编辑对话、检查候选、保存命名版本、继续编辑 | Prox-E / SuperDec 在独立运行环境处理网格；工作台管理临时会话、检查、保存与下游 LEGO 输入选择 |
| 历史版本与任务管理 | 打开已有成果、加载阶段版本、采用或恢复候选、查看日志、停止支持停止的当前任务 | `ui_current_state.json` 和版本记录保存选择；图片、3D 文件、场景及助手任务各有调度/停止逻辑。建筑失败任务可用原照片记录创建新重试任务 |
| 成品与零件清单 | 打开 LEGO 详情、查看零件类型/颜色/数量，导出图文清单 PDF | 原生 BOM 读取源 MPD；Three.js 渲染零件缩略图，ReportLab 生成 PDF。建筑页直接提供 BOM CSV |
| 拼搭说明书 | 生成步骤、翻页查看本步零件、下载 PDF | 说明书工程保留原 STEP/子组件边界并拆分大步骤，无 STEP 时建立分层顺序，LeoCAD 渲染，输出中文 PDF/HTML |
| 结构验证与修复 | 图片流程中对当前待验证的 LEGO 排砖执行“验证并修复”；查看说明书的最终/逐步分析 | 图片控制器调用 Legolization / HiGHS 验证并尝试修复；3D 文件和场景结果可进入说明书静力分析，其详情页尚未接通同一验证按钮 |

图片、3D 文件和场景页的 LEGO 卡片可进入统一详情页。建筑页当前提供模型预览与文件下载；需要说明书时，可将下载的 MPD 在图片页的“上传 GLB / MPD”入口导入，或使用独立说明书工具。网页打开、数字模型生成、说明书生成和静力分析分别有各自的完成状态。

</details>

<details>
<summary><strong>技术实现与代码组织 · 八个模块</strong></summary>

目录对应以下八个技术模块。工作台的公共编排和网页状态管理集中在 `workbench/`，已有独立子系统按各自职责保留包结构。

### 4.1 单图三维模型生成

透明底输入经过有效性检查后直接复用，普通背景图用 Florence-2 定位主体、SAM 2 生成候选掩膜。Hunyuan3D-2mini 生成无色网格，UniTEX 分阶段生成六视图并完成 LTM 贴图。几何清理和轮廓检查供用户判断重建质量。

代码位于 [workbench/image_generation/](workbench/image_generation)、[segmentation_lab/](segmentation_lab) 和 [unitex_tools/](unitex_tools)。

### 4.2 三维几何处理与颜色映射

利用主要表面方向、候选旋转、底部支撑和输入视角校正模型姿态并落地。纹理采样为顶点色后，映射到 LDraw 调色板，并通过局部颜色连贯处理减轻碎色。

代码位于 [workbench/geometry/](workbench/geometry) 和 [src/legolizer/processing3d/](src/legolizer/processing3d)。

### 4.3 多源三维数据处理

STL 经网格清理后进入积木转换。PLY 点云估计法线并进行表面重建，彩色输入继续传递颜色。三维场景通过 OpenMask3D 实例分割和 CLIP 文本匹配提取目标，再接入单物体处理流程。

工作台接入代码位于 [workbench/model_inputs/](workbench/model_inputs)，几何与点云算法位于 [src/legolizer/processing3d/](src/legolizer/processing3d)，场景推理入口位于 [segmentation_lab/openmask3d_worker.py](segmentation_lab/openmask3d_worker.py)。

### 4.4 三维模型乐高化

将规范化模型按目标 Stud 尺寸体素化，再交给 Legolization 生成积木布局。工作台保存独立尺寸的结果，可调用原生尺寸推荐、渲染和结构分析。普通构建与后续 Bundle 分别执行。

接入代码位于 [workbench/lego/](workbench/lego) 和 [src/legolizer/integrations/](src/legolizer/integrations)，流水线调度位于 [workbench/pipeline/](workbench/pipeline)。

### 4.5 参数化建筑生成

视觉 Agent 从当前照片提取体块、屋顶、门窗、前廊和材质，编写比例设计。代码将相对尺寸转换为积木网格，校验构件边界并铺排标准零件。照片与积木预览可进入视觉审校，最终以同一组零件位姿导出 MPD、GLB 和 BOM。

代码与配置说明位于 [parametric_web/](parametric_web)。

### 4.6 拼搭说明书与结构稳定性分析

说明书保留已有 STEP 和子组件边界，对大步骤拆分，无 STEP 时建立自下而上的初始顺序。LeoCAD 渲染步骤图，程序统计各步零件并导出 PDF/HTML。结构分析调用 Legolization 的刚体平衡模型与 HiGHS，分别记录求解状态和稳定性结果。

网页接入位于 [workbench/instructions/](workbench/instructions)，规划、渲染和分析位于 [instructions_workbench/](instructions_workbench)。其 `vendor/` 保存固定版本的上游源码与许可。

### 4.7 AR 预览与手势交互

OpenCV 检测 ArUco 标记，并结合标记尺寸和相机参数估计姿态。PyRender 将真实积木几何叠加到相机画面。MediaPipe 跟踪手部关键点，经持续时间与帧数确认后按食指方向旋转显示模型，支持 Orbbec Gemini 2 彩色流。

网页任务位于 [workbench/interaction/](workbench/interaction)，相机、LDraw 几何与交互实现位于 [aruco_lego/](aruco_lego)。

### 4.8 多阶段创作 Agent

根据阶段提供上下文和可用工具，检查模型请求的参数后调度图像编辑或 LEGO 操作。输入图和六视图候选保存到独立分支，六视图编辑使用原始蒙版保护布局与边缘。Prox-E 接入管理三维编辑会话及候选。

代码位于 [workbench/agents/](workbench/agents)，版本与像素保护位于 [workbench/web/](workbench/web)。

</details>

<details>
<summary><strong>网页与后台如何衔接 · 服务、任务与源码入口</strong></summary>

### 4.9 网页与后台如何衔接

`scripts/launchers/pipeline_ui.py` 加载工作台服务，Python `ThreadingHTTPServer` 提供网页、JSON 接口和受限产物下载。原工作台由 `Handler` 分发请求，`Controller` 管理当前任务；前端轮询状态，展示中间产物并发起下一阶段。生成任务交给相应模型环境的子进程，网页服务负责参数、日志、结果和版本管理。

建筑功能通过 `parametric_web.server.mount()` 挂到同一工作台，使用 `/api/architecture/` 接口和独立任务目录。浏览器上传图片后，后台执行视觉分析、设计编译、预览审校与模型导出，再向页面发布该任务的下载链接。场景探索则由代理接口连接已配置的 OpenMask3D 服务。

| 代码位置 | 在实现中的职责 |
| --- | --- |
| [scripts/launchers/pipeline_ui.py](scripts/launchers/pipeline_ui.py) → [workbench/web/pipeline_ui.py](workbench/web/pipeline_ui.py) | 启动服务、`Handler` 路由、`Controller` 任务状态、图片模式界面 |
| [workbench/pipeline/stage_console.py](workbench/pipeline/stage_console.py) / [stage_console_worker.py](workbench/pipeline/stage_console_worker.py) | 确定本次选中的阶段输入，执行单阶段操作并记录产物 |
| [workbench/pipeline/pipeline_2d_to_lego.py](workbench/pipeline/pipeline_2d_to_lego.py) | Hunyuan、UniTEX、校正和 LEGO 的跨环境命令编排 |
| [workbench/model_inputs/ui_3d_jobs.py](workbench/model_inputs/ui_3d_jobs.py) / [src/legolizer/processing3d/file_pipeline.py](src/legolizer/processing3d/file_pipeline.py) | STL/PLY 的网页任务与实际转换管线 |
| [workbench/model_inputs/ui_openmask.py](workbench/model_inputs/ui_openmask.py) / [ui_scene_explorer.py](workbench/model_inputs/ui_scene_explorer.py) | 场景实例推理、文本排序、探索服务代理和目标下载 |
| [parametric_web/vision.py](parametric_web/vision.py) / [photo_plan.py](parametric_web/photo_plan.py) / [builder.py](parametric_web/builder.py) | 照片到设计参数、设计到积木网格、统一导出 MPD/GLB/BOM |
| [workbench/agents/](workbench/agents) / [workbench/web/ui_revisions.py](workbench/web/ui_revisions.py) | 自然语言工具路由、Prox-E 会话、修改候选及版本采用 |
| [workbench/instructions/](workbench/instructions) / [instructions_workbench/src/lego_workbench/](instructions_workbench/src/lego_workbench) | BOM 与 PDF 接口、说明书规划/渲染和稳定性分析 |
| [workbench/interaction/ui_aruco.py](workbench/interaction/ui_aruco.py) / [aruco_lego/](aruco_lego) | 相机任务、LDraw 几何、标记跟踪、视频与手势控制 |
| [web_assets/](web_assets) / [parametric_web/frontend/](parametric_web/frontend) | 模式切换、模型查看器、详情页、说明书阅读和建筑上传界面 |

</details>

<details>
<summary><strong>命令行与底层三维工具</strong></summary>

安装三维环境后，核心还提供以下命令行功能。RGB-D、数据集处理与底层体素操作通过 CLI 使用；网页中的五个入口提供前述交互流程。

| 功能 | 命令 | 实现方式 |
| --- | --- | --- |
| 网格采样与点云重建 | `mesh-to-pointcloud`、`pointcloud-to-mesh` | Poisson Disk 表面采样，Poisson 或 Ball Pivoting 表面重建 |
| 几何与体素互转 | `mesh-to-voxel`、`pointcloud-to-voxel`、`voxel-to-mesh` | 网格/点云体素化，Marching Cubes 提取体素表面 |
| RGB-D 重建 | `rgbd-to-pointcloud`、`rgbd-to-mesh` | 根据图像、深度、内外参反投影，使用 TSDF 融合或点云与 Poisson 重建 |
| 数据集准备 | `download-redwood`、`prepare-ycb-rgbd` | 获取 Redwood 样例，或注册 YCB HDF5 深度并生成重建清单 |
| 通用乐高化 | `legoize`、`legalize` | 网格或已有 `occupancy.npz` 经后端生成布局、BOM 和审计产物 |
| 本地查看 | `preview`、`ui` | Open3D 查看 STL/PLY/NPZ，或启动工作台 |

命令定义位于 [src/legolizer/cli.py](src/legolizer/cli.py)。用三维环境的解释器执行 `python -m legolizer --help` 查看命令总表，执行 `python -m legolizer pointcloud-to-mesh --help` 等查看输入、单位和参数。网页 STL/PLY 流程另使用 `python -m legolizer.processing3d.file_pipeline` 模块入口。

</details>

<details>
<summary><strong>项目来源、参考资料与第三方许可</strong></summary>

本项目负责多源输入处理、工作台编排、模型与候选管理，以及建筑、AR、说明书和 Agent 接入。代码版本与作者记录可在仓库提交历史中查看。说明书工程的来源、第三方快照和字体许可保存在项目中。[来源与许可说明](docs/THIRD_PARTY.md)

- [Hunyuan3D-2](https://github.com/Tencent-Hunyuan/Hunyuan3D-2) 与 [Hunyuan3D-2mini](https://huggingface.co/tencent/Hunyuan3D-2mini)
- [UniTEX](https://github.com/YixunLiang/UniTEX) 与 [FLUX.1-dev](https://huggingface.co/black-forest-labs/FLUX.1-dev)
- [Legolization](https://github.com/hbmartin/legolization) 与 [LDraw](https://www.ldraw.org/)
- [SAM 2](https://github.com/facebookresearch/sam2) 与 [Florence-2-large-ft](https://huggingface.co/microsoft/Florence-2-large-ft)

项目英文全称为 *Vision2Brick: A 3D Vision-Based System for Digital Modeling and LEGO Creation*。[飞书项目报告](https://my.feishu.cn/wiki/ZGaAwc5seiEvPzkVI6kcAaGXnkc)介绍了项目背景、系统架构、功能示例和八个技术模块。

</details>

[返回目录](#vision2brick)
