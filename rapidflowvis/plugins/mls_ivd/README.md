# MLS · IVD 自适应参考系

这个 RapidFlowVis 插件在非定常三维等距网格上求每个位置的局部刚体参考系速度 $u$ 和瞬时相对速度 $v-u$。工作台默认仍使用 GGT17。MLS 可以独立于标注包和 GGT17 插件运行。

## 依据和实现范围

[Locally Adapted Reference Frame Fields using Moving Least Squares](https://vccvisualization.org/research/mlsobservers/) 和 [作者的二维公开代码](https://github.com/juareyra/locally-adapted-optimal-frames-2D) 给出沿引导场路径确定局部权重的思路。二维版本利用 FTLE。这里参照 [三维论文的作者说明](https://vc.tf.fau.de/publications/ReyRamirez26CGF/) 采用 IVD 引导、蒙特卡洛估计系统矩阵和按可视化区域求解。

本插件独立实现三维版本。三维原版程序和基准输出未参与验证。下面的离散邻域、步长、归一化、对称抽样、正则强度及预览级别属于本实现的选择。论文中基于 LIC 的显示实验不在本插件中。矢量箭头、PV 截面和局部核线追踪按需计算网格点。积分复用完整快照。

## 使用

从项目根目录运行以下命令可试用内置平移涡。

```powershell
python -B start_rapidflowvis.py --demo --open --plugin mls-ivd
```

1. 选择「平移涡 · 非定常示例场」的中间帧。原始速度至少应包含两个物理时刻，三个空间维度均不少于三个点。
2. 点击「检查域中心」，或在播种平面、核线、等值面上放置种子，再点击「检查最近种子」。显示的坐标是最近的网格点。检查会单独求解该点，比较当前抽样与完整邻域的结果。
3. 点击「设为活动场」登记并使用当前参数。可直接在「数据来源 → 向量场」选择各套参数的 $u$ 或 $v-u$。箭头、积分和 PV 可以跟随活动场或固定使用某一配置。点击「用 v−u 积分」还会将积分设为跟随。
4. 点击「求解本帧」生成整帧缓存。首次积分或直接请求导出也能按需启动求解。「停止等待」会停止前端轮询，已启动的单帧任务会在后台完成。两种导出均为 NumPy float32 数组，形状为 `[nz,ny,nx,3]`，分量按 X、Y、Z 排列。

## 邻域与权重

从当前帧原始速度计算 $g=\|\nabla\times v-\langle\nabla\times v\rangle\|_2$。空间平均使用三维梯形积分。引导场独立于 IVD 等值面阈值、显示开关和标注。它衡量瞬时涡量偏差，物理粒子轨迹之间的相似性没有被直接测量。

以中心格点 $p$ 为中心，在三个方向各取正负 $r$ 个格点，跳过域外点。对每个候选点 $x$，沿 $p$ 到 $x$ 的直线以最小网格间距的四分之一为步长，三线性插值 IVD，最后一段使用实际余长。定义

$$
D(p,x)=\sum_j \sqrt{\Delta s_j^2 + (a\,\Delta g_j)^2},
\qquad w(p,x)=\exp(-\lambda_w D(p,x)^2).
$$

两端 IVD 相近但中间跨过涡量脊时，累计距离仍会增大。搜索立方体给出上限，实际支持范围随位置和方向连续变化。面板用完整邻域权重报告有效点数 $N_{\rm eff}=(\sum w)^2/\sum w^2$、权重至少为 0.5 的点数及均方根物理半径 $\sqrt{\sum w\|x-p\|^2/\sum w}$。有效点数描述权重集中程度，可以是小数。少于 4 个实际样本时，三分量观测不足以独立约束 12 个参数。面板也会对不足 4 个等效点的情况提示权重过于集中，这个经验指标不能代替矩阵秩检验。

| 参数 | 默认值 | 含义 |
|---|---:|---|
| 最大半径 | 3 | 取值 1–15。内部点最多有 $(2r+1)^3$ 个候选点 |
| 每点采样上限 | 完整邻域 | `samples=0` 枚举所有候选点。也可选 33、65、129、257、513 或 1025 |
| 权重衰减 | 1 | 增大时衰减更快。设为 0 时邻域等权 |
| IVD 增益 | 1 | 设为 0 时只按空间距离加权 |
| 归一化 | 开 | 便于在不同单位和网格尺度之间切换 |
| 正则项 | 0.001 | 作用于全部 12 个参数。0 使用无正则最小范数解 |
| 随机种子 | 17 | 决定邻域偏移的抽样顺序，与播种位置无关 |

开启归一化时，令 $L=r\min(h_x,h_y,h_z)$，用本帧 IVD 的 P95 减去 P5 估计幅度 $S$。分位数以固定步幅从扁平网格抽样估计。跨度为零时回退到全域极差。常数引导场只使用空间距离。输入增益乘 $L/S$ 得到 $a$，输入衰减除以 $L^2$ 得到 $\lambda_w$。关闭归一化时，两项直接采用输入值。正则项作用在物理坐标下的参数，平移坐标原点或改变单位可能改变正则化的影响。

## 求解与采样

令 $J=\nabla v$，$[x]_\times b=x\times b$。局部待求参数为 $q=(\omega,c,\dot\omega,\dot c)$。每个样本贡献三个分量的残差，对加权平方和求极小值。

$$
A(x)=\left[ [v]_\times-J[x]_\times,\ J,\ [x]_\times,\ -I \right],
\qquad
\left(\sum_x w A^\mathsf{T} A+\lambda_T I\right)q
=-\sum_x w A^\mathsf{T}\partial_t v.
$$

在中心点取 $u(p)=\omega\times p+c$。对每个中心独立求解，处于不同邻域的参考系参数可以不同。速度雅可比矩阵用物理间距中心差分，边界使用单侧差分。时间轴按原始快照取相邻时刻，首尾使用单侧差分，内部支持非等距三点差分。迹线插值的是各帧瞬时场，未额外构造随动坐标变换。

抽样模式固定中心点，其余偏移按正负成对、无放回的随机顺序选取，同一半径和随机种子的更大预算延续原序列。设候选立方体共 $N$ 个位置，实际选取 $m$ 个位置，非中心贡献乘 $(N-1)/(m-1)$，域外贡献为零。该修正针对系统矩阵和右端项。抽样得到的速度解仍可能偏离完整解，尤其在边界和权重集中的区域。建议检查最近种子的 $\|u_{\rm sample}-u_{\rm full}\|$，再选定整帧采样量。

未缓存的箭头切片只求插值所需的网格节点。根据目标上限按 33、129、513 和最终预算渐进更新。中间值只用于显示。快照存在时直接插值最终场。读取速度及计算 IVD 仍需要当前帧和时间差分所需的原始快照。整帧计算量随网格点数、采样数量及路径长度增加，较大邻域优先尝试抽样。

## 编译、配置与测试

自动模式优先使用 C++20、Eigen 和 OpenMP。未编译原生库时使用 NumPy 和 SciPy。大数据推荐原生库。设置 `EIGEN_DIR` 为包含 `Eigen/Dense` 的目录。以下以仓库内的 `third_party/eigen` 为例，构建前请停止正在使用目标库的服务。

```powershell
$env:EIGEN_DIR = (Resolve-Path "third_party/eigen").Path
cmake -S rapidflowvis/plugins/mls_ivd -B tmp/mls_ivd/build -DCMAKE_BUILD_TYPE=Release
cmake --build tmp/mls_ivd/build --config Release
python -B -m unittest test_mls_ivd
```

Windows 也可以在设置上述环境变量后运行 `rapidflowvis\plugins\mls_ivd\build.cmd`。默认输出为 `tmp/mls_ivd/mls_ivd.dll` 或 `tmp/mls_ivd/libmls_ivd.so`。可在 [配置文件](../../../rapidflowvis.example.toml) 设置 `mls_engine` 为 `auto`、`native` 或 `numpy`，也可指定 `mls_library`、`compute_threads` 和 `observer_cache`。相对路径按 TOML 文件目录解析。

整帧缓存位于 `observer_cache/mls-ivd`。缓存键包含原始文件信息、时间差分、原始网格、全部参数、引擎和实现版本。写入相对速度和校验元数据后才发布。导出 $u$ 时由原始速度减去缓存的相对场。更换原始文件后请重启服务，释放旧的内存映射。插件不覆盖原始文件、GGT17 场或标注。

其他插件可以通过下列方式请求同一速度场。完整快照尚未生成时会抛出 `Pending`，HTTP 层返回 202 和进度信息。

```python
observer = {"id": "mls-ivd", "options": {"radius": 3, "samples": 0}}
field, i = host.flow.velocity(key, "relative", observer=observer)
values = field.sample_sparse(i, points_xyz)
```

[测试集](../../../test_mls_ivd.py) 覆盖解析平移和旋转、非等距时间、退化解、跨脊权重、物理空间距离、两种引擎、稀疏采样与整帧插值、参数隔离、迹线和导出。
