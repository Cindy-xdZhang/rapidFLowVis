# Optional native libraries

The basic demos, LIC, geometry tools, numerical streamlines and Python reference-frame implementations work without compiling the optional libraries. Use a 64-bit compiler, Python and libraries of matching architecture. The C++ implementations use Eigen headers. Set `EIGEN_DIR` to the directory containing `Eigen/Core`.

## Parallel vectors

On Windows, start an x64 Visual Studio developer shell with C++ support and run

```powershell
.\pv_compare\dpv_lab\build.cmd
.\pv_compare\bezier\build.cmd
```

On Linux with Eigen installed, the equivalent from the repository root is

```sh
mkdir -p tmp/dpv_lab
c++ -O3 -std=c++20 -DNDEBUG -fPIC -shared -I/usr/include/eigen3 pv_compare/dpv_lab/search.cpp -o tmp/dpv_lab/libsearch_pair.so
cmake -S pv_compare/bezier -B tmp/build_pvb -DEIGEN_DIR=/usr/include/eigen3 -DCMAKE_BUILD_TYPE=Release
cmake --build tmp/build_pvb --config Release
```

The Bézier CMake project can fetch a pinned Eigen revision if no header directory is supplied. All local build artifacts are ignored by Git. Restart the server after building the libraries.

The Bézier baseline uses the [pvBezier implementation](https://github.com/fau-vc/pvBezier/tree/dcc2870804a6fecf5c57aacbc10c4658e44898ce) bundled in [upstream](../pv_compare/bezier/upstream) with its [original license](../pv_compare/bezier/upstream/LICENSE). The Python wrapper and bridge are outside that directory.

## Reference frames

Build and configuration instructions for [GGT17](../rapidflowvis/plugins/ggt17/README.md) and [MLS–IVD](../rapidflowvis/plugins/mls_ivd/README.md) are maintained with the respective plugins. The LIC and general geometry tools are built into the host application. Their interaction design draws on the optimal-connection desktop visualization tools. No optimal-connection installation is required.
