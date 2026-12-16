# Vision2Brick 场景检索扩展

团队实现者为 kyx。本目录收录相对 [OpenMask3D 3bc3fc5](https://github.com/OpenMask3D/openmask3d/tree/3bc3fc52693b25668d0e91d55a2ea714544a4749) 新增和修改的文件，包括上游代码，保留 [MIT 许可证](LICENSE)。

- custom_scenes/ 负责场景准备、批处理、验证及实例导出。部分纹理工具用于实验。
- openmask3d/ 包含单场景特征提取修改与 SAM 缓存。query_text.py 提供文本检索。
- web_demo/ 提供场景选择、CLIP 查询、实例高亮和下载。主工作台通过 HTTP 访问该服务。

## 安装到新的上游副本

在 Vision2Brick 根目录用 Bash 执行，目标目录应尚不存在。

```bash
OM="$HOME/v2b-runtime/OpenMask3D"
git clone https://github.com/OpenMask3D/openmask3d.git "$OM"
git -C "$OM" checkout 3bc3fc52693b25668d0e91d55a2ea714544a4749
cp -R third_party_extensions/OpenMask3D/{custom_scenes,openmask3d,web_demo,tests,*.sh,query_text.py} "$OM/"
cd "$OM"
```

按上游 README 安装模型环境和权重，另需 Flask、Plotly、requests。发布副本默认使用当前环境的 python，可用 OPENMASK3D_PYTHON 指定解释器。可选纹理工具使用 LD_LIBRARY_PATH 查找动态库。

原始场景、预计算结果和权重需另备。OPENMASK3D_SOURCE 指定原始重建目录，默认使用上游目录下的 demo_data。按 custom_scenes/prepare.py 的 SCENES 调整相对路径，并核对 web_demo/catalog.py 的场景清单。先准备掩码及特征，再启动查询服务。默认设备为 cuda:1，需按实际 GPU 调整。

```bash
bash run_web_demo.sh --device cuda:0
```

在启动主工作台的终端设置同机地址 `export OPENMASK3D_VIEWER_URL=http://127.0.0.1:8765`。异机连接见[场景部署](../../docs/OPENMASK3D.md)。

在扩展目录安装 pytest、Flask、Plotly、NumPy 后可用 `python -m pytest -q tests/test_web_demo.py` 运行模拟接口测试。
