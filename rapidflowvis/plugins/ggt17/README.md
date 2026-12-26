# GGT17 最优参考系

从 RapidFlowVis 的「导入插件」选择「GGT17 · 最优参考系」，也可以在「数据来源 → 向量场 → ＋ 参考系」中选择 GGT17。插件向工作台注册 `observer` 服务。矢量箭头由[工作台的流场可视化模块](../../../RAPIDFLOWVIS.md#矢量箭头)提供，关闭插件窗口后仍可显示并切换速度场。

## 试用

在仓库根目录运行以下命令，选择「平移涡 · 非定常示例场」的中间帧，点击「求解本帧」。

```powershell
python -B start_rapidflowvis.py --demo --open --plugin ggt17
```

这个示例满足 $v(x,t)=c+f(x-ct)$，其中 $c=(0.5,-0.2,0)$。在域中心核对求出的 $u$，由于空间、时间差分存在截断误差，结果会接近 $c$。选择「补齐本流场」能处理示例中的全部五个时刻。也可直接[打开示例中间帧](http://127.0.0.1:18879/?frame=drift%3A2&plugin=ggt17)。

- **求解本帧** 读取当前物理时刻所需的原始快照。已存在结果时，按钮显示「核对本帧」。取样表显示原始速度、参考系速度和瞬时相对速度，优先取最后一个种子，否则取域中心。
- **补齐本流场** 顺序检查当前流场在工作台登记的全部帧，包括其他数据划分。标注数据包通常只登记稀疏时刻，迹线所需的其他原始时刻会在积分时按需补算。切帧、卸载或停止等待会终止后续请求，当前后台单帧继续写完缓存。后台同一时间处理一帧。
- **设为活动场** 登记当前半径的 u 和 v−u，并更新跟随活动场的图层。「用 v−u 积分」与「用 u 积分」还会切换积分速度。其他半径及固定图层相互独立。
- **导出** 可分别下载整帧 $u$ 或 $v-u$。文件为 NumPy `.npy`，float32，形状为 `[nz, ny, nx, 3]`，最后一维为 X、Y、Z 分量，坐标使用原始网格。文件名包含原始帧号和半径。

## 数学约定

实现采用 Günther 等人在 SIGGRAPH 2017 提出的局部刚性参考系方法，沿用原始 GGT17 Objective 的网格窗口与求解约定。记 $J_v$ 为空间速度雅可比，$[a]_\times b=a\times b$。每个待估点在自己的邻域拟合 $u(x)=\omega\times x+c$，最小化以下残差的平方和。

$$
r=\partial_t v-\partial_t u+J_v u-J_u v
$$

对每个邻域采样点组装 $3\times12$ 的设计矩阵

$$
A=\left[\,[v]_\times-J_v[x]_\times\quad J_v\quad [x]_\times\quad -I\,\right].
$$

代码求 $Aq\approx\partial_t v$，其中 $q=-(\omega,c,\dot\omega,\dot c)$。后六个量是独立导数未知数，解完即丢弃，没有对相邻时刻的 $u$ 施加差分约束。输出 $w=v+q_{0:3}\times x+q_{3:6}$，参考系速度通过 $u=v-w$ 得到。一次求解只需一个局部时间窗口。

- 均匀时间轴的内部帧采用前、中、后三个原始时刻和中心差分。首末帧用两个时刻做一阶单边差分。对非等距内部时刻，用两侧物理时间间隔 $a,b$ 对前后差商分别加权 $b/(a+b), a/(a+b)$。这些边界和非等距处理是工作台对原三帧流程的扩展。稳态场只使用 $v$。
- 默认 `NeighborhoodU=11`，可选 1–32 个网格点。原生核保留参考实现的裁边、下开上闭前缀差分和零速度掩码约定。局部法方程用双精度累加，用 Eigen 全主元 Householder QR 求解。沿 X 方向只保存最多 $2r+1$ 张 YZ 前缀平面，每格存 78 个上三角矩阵元素和 12 个右端元素。
- $w$ 表示原坐标网格上逐帧独立分析的瞬时相对速度。迹线功能可对这些快照做时空插值，未沿参考系轨迹构造坐标变换、回采样与旋转推前。解释为完整随动参考系中的轨迹需要另外实现这些步骤。

## 配置与构建

默认 `ggt17_engine = "auto"`。优先使用本插件编译的原生库。只有已配置受信任的旧 FMT 库及 SHA-256 时，均匀内部帧才可回退到该库。没有原生库时，使用 NumPy 的同一组局部方程和对称伪逆，适合小场、演示和验证。秩亏或病态邻域可能得到不同解。要求与历史数据逐值对应时，请核对标注清单的 SHA-256。

可选值为 `native`、`numpy` 或 `frozen`。旧库只支持均匀内部帧，其他时刻使用 NumPy。旧库需要 `observer_library` 与 `observer_sha256`，整场前缀表可能占大量内存。新原生库使用 `compute_threads`，不依赖 FMT 或标注包。使用自定义构建目录时，可设置 `ggt17_library`。TOML 内的相对路径以配置文件所在目录为基准。

原生构建需要 Eigen 头文件和支持 C++20 的编译器。已在 Windows x64、MSVC、Eigen 5 和 OpenMP 下与原版核对。将 `EIGEN_DIR` 指向包含 `Eigen/Dense` 的目录。若服务正在使用待替换的 DLL，先停止该服务。

```powershell
$env:EIGEN_DIR = (Resolve-Path "third_party/eigen").Path
cmake -S rapidflowvis/plugins/ggt17 -B tmp/ggt17/build -DCMAKE_BUILD_TYPE=Release
cmake --build tmp/ggt17/build --config Release
python -B -m unittest test_ggt17
```

也可在 Visual Studio 开发者命令行设置上述环境变量后执行 `rapidflowvis\plugins\ggt17\build.cmd`。构建输出默认为项目的 `tmp/ggt17/ggt17.dll` 或 `tmp/ggt17/libggt17.so`。插件源码不内嵌 Eigen、外部 DLL 或私有速度数据。

## 缓存与 API

默认半径先检查匹配网格和物理时刻的归档、历史缓存，使用标注清单的 SHA-256 校验。缺失或校验失败后，按原始文件路径、大小、修改时间、快照时刻、网格、半径、差分方式和求解器版本区分派生缓存，存放在 `observer_cache/ggt17`。默认 `observer_cache` 是草稿目录下的 `observed`。请将缓存与原始数据和标注包分开。更换原始数据后重启服务，以释放原来的内存映射。

每帧仅保存相对场和 `generation.json`，$u$ 按需重建。一个 $640\times240\times80$ 场的相对速度约为 141 MiB。新结果若与历史清单不一致，面板会提示仅供派生分析。原始网格不同的帧也会标明分辨率差异。求解不会覆盖归档、原始速度或编辑标注。

Python 插件使用 `host.flow.velocity(key, 'relative', observer_radius=11)` 或 `host.flow.velocity(key, 'observer', observer_radius=11)`，返回 (field, 原始帧号)。首次请求快照可能抛出 `Pending`，HTTP 层对应 202 并返回进度。浏览器通过 `ctx.call` 自动重试。面板操作包括 `status`、`run`、`prepare`、`retry` 和 `export`，共用当前工作台的 `key` 和 `observerRadius`。
