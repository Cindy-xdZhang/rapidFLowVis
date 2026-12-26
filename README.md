# RapidFlowVis

RapidFlowVis is a local, plugin-based workbench for exploring 2D and 3D time-dependent vector fields. A Python server reads the data on your computer. A WebGL 2 viewport renders the current scene.

[中文使用手册](RAPIDFLOWVIS.md) · [Coreline 标注插件](CORELINE.md) · [MIT license](LICENSE)

![Two-dimensional double gyre colored by instantaneous speed](docs/double-gyre.png)

## Run the examples

Use Python 3.11 or newer and a browser with WebGL 2. From the repository root, run

```sh
python -m venv .venv
# Windows PowerShell
.venv\Scripts\Activate.ps1
# On macOS or Linux, use source .venv/bin/activate
python -m pip install -r requirements-rapidflowvis.txt
python start_rapidflowvis.py --demo --open
```

Open the [time-dependent double gyre](http://127.0.0.1:18879/?frame=gyre2d%3A7&layer=lic) or the [3D slicing example](http://127.0.0.1:18879/?frame=drift%3A2&layer=lic) while the demo server is running. The interface currently uses Chinese labels.

* **2D LIC** — Use the time controls to play or step through snapshots. Click the texture to seed streamlines or pathlines. The texture shows a symmetric convolution along instantaneous streamlines. Its streaks give orientation, without a sign of travel.
* **3D LIC** — Choose XY, XZ or YZ under **播种平面**. Drag a rotation ring or a translation arrow. Samples are interpolated at physical positions and projected onto the two local plane axes. Streamlines seeded there still integrate in the full 3D field.
* **Geometry** — Click **几何对象** to add primitives or import OBJ, STL or triangle JSON. Select, group, rename and transform objects. Save a workspace with Ctrl+S or export JSON for larger scenes.
* **Vector fields** — Compare original, observer and relative velocities. The 3D GGT17 and MLS–IVD solvers are plugins. Field selections can follow the active field or stay pinned to a specific result.
* **Coreline annotation** — The optional annotation plugin needs an external FMT installation and a compatible dataset. The built-in examples and the general visual tools run independently.

## Open local data

For a temporary 2D NetCDF file, click **导入二维 NetCDF**. To read larger files directly, copy [rapidflowvis.example.toml](rapidflowvis.example.toml) to `rapidflowvis.local.toml` and set the desired tables. Paths are relative to the configuration file.

```toml
[flows2d]
wake = "data/wake.nc"

[raw_files]
volume = "data/volume.nc"
```

Only include entries for files you have. Run `python start_rapidflowvis.py --open` to serve the configured workspace on [localhost](http://127.0.0.1:18878/). The 2D reader accepts rectilinear, uniformly spaced x and y coordinates, an increasing t or time axis and two velocity components u, v sharing the three dimensions in any order. The 3D reader supports uniform-grid NetCDF u, v, w volumes and Amira file series. A standalone server is needed for the Python data and plugin APIs.

## Development

```sh
python -m unittest discover -p "test_*.py"
node test_coreline_geometry.cjs
node test_scene.cjs
node test_vector_fields.cjs
```

Use a recent Node.js for the JavaScript tests. Native solver tests are optional. See [build notes](docs/native.md), the [example plugin](examples/plugins/velocity_probe) and the [plugin API](RAPIDFLOWVIS.md). Install only trusted plugins. Local plugins execute with the server user's permissions.

## Attribution

RapidFlowVis is distributed under the [MIT license](LICENSE). The [pvBezier reference code](pv_compare/bezier/upstream) is provided under its [original MIT license](pv_compare/bezier/upstream/LICENSE), copyright 2026 Nico Daßler and Tobias Günther. See [third-party notes](docs/native.md) for provenance. No flow datasets, local configuration, annotation drafts or compiled solver libraries are bundled.
