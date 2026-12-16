# Vision2Brick 三维编辑扩展

本目录保留在 [Prox-E](https://github.com/etaisella/Prox-E/tree/1c65d604acd138063b77b3fdadf2f42fdc4af9ec) 上修改和新增的文件，包含上游实现，沿用 [MIT 许可证](LICENSE)。完整运行还需要上游其余源码、子模块、GPU 环境、权重和外部 API。

- scripts/plan_edit.py 根据模型视图和用户指令生成编辑计划。
- inference.py、prox_e/ 与提示模板适配编辑约束、模型调用和重建流程。
- scripts/compose_addition.py 与 prox_e/part_texture.py 负责部件合成和纹理处理。scripts/preserve_appearance.py 用于颜色校准。另附删除部件工具 compose_removal.py，具体调用以工作台和 inference.py 为准。

## 在新目录安装覆盖文件

从 Vision2Brick 仓库根目录执行。请先将工作区改为自己的路径，使用全新副本以免覆盖已有修改。

```bash
export V2B_WORKSPACE="$HOME/v2b-runtime"
export PROXE_ROOT="$V2B_WORKSPACE/third_party/Prox-E"
git clone https://github.com/etaisella/Prox-E.git "$PROXE_ROOT"
git -C "$PROXE_ROOT" checkout 1c65d604acd138063b77b3fdadf2f42fdc4af9ec
git -C "$PROXE_ROOT" submodule update --init --recursive
cp -R third_party_extensions/Prox-E/{inference.py,prox_e,scripts} "$PROXE_ROOT/"
```

按上游 README 安装环境并下载权重。scripts/proxe_env.sh 是 Linux A800 部署模板，按本机修改 CUDA、编译器、显卡架构、Python 环境、Blender、模型目录及 NumPy 兼容路径。启动工作台时保留上述环境变量。

在仓库外创建私有 shell 文件，通过 PROXE_RELAY_CONFIG 指定其绝对路径。文件内用 export 设置 OPENAI_BASE_URL、OPENAI_API_KEY、PROXE_PARSE_MODEL、PROXE_STRUCTURE_MODEL、PROXE_APPEARANCE_MODEL 和 PROXE_APPEARANCE_API_KEY。使用服务商实际支持的模型，结构模型需支持多图，外观模型需支持图片编辑。勿提交凭据。

工作台从 [proxe_integration.py](../../workbench/agents/proxe_integration.py) 调度脚本，部署说明见[三维编辑部署](../../docs/SERVER_3D_EDITOR.md)。
