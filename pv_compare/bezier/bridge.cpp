// Batch adapter only. All polynomial operations and root solvers are upstream.
#include <iostream>
#include <chrono>
#include <optional>
#include <pvBezier/bezier_cross_quad.hpp>
#include <pvBezier/bezier_surface_root_finding.hpp>
#include <pvBezier/catmull_rom_interpolant.hpp>
#include <pvBezier/bezier_acceleration.hpp>

using V = Eigen::Vector3d;
using UV = Eigen::Vector2d;
using Clock = std::chrono::steady_clock;
template<int D> using Vol = BezierVolume<D,D,D,V>;
template<int D> using Surf = BezierSurface<D,D,V>;
struct Batch {
    const double *grid, *acc, *spacing;
    const int *shape, *cells;
    int count, solver, capacity;
    double *out, *stats;
    double eps, range;

    template<int D>
    void load(Vol<D>& v, const double* g, const int* xyz) const {
        CatmullRomInterpolant::Cells<V> nodes;
        constexpr int n = D + 1, pad = (D-1)/2;
        for(int i=0;i<n;++i) for(int j=0;j<n;++j) for(int k=0;k<n;++k){
            size_t x=xyz[0]+i-pad, y=xyz[1]+j-pad, z=xyz[2]+k-pad;
            Eigen::Map<const V> p(g+3*((x*shape[1]+y)*shape[2]+z));
            if constexpr(D==3) nodes[i][j][k]=p;
            else v.getControlPoints()[i][j][k]=p;
        }
        if constexpr(D==3) CatmullRomInterpolant::convert(nodes,v.getControlPoints());
    }

    template<int D>
    static Vol<D> partial(Vol<D>& v, int axis, double h) {
        auto d=v.generatePartialTensorProduct(PartialUVW(axis==0,axis==1,axis==2));
        for(auto& m:d.getControlPoints()) for(auto& row:m) for(auto& p:row) p/=h;
        return d;
    }

    template<int D>
    static void face(const Vol<D>& v, int axis, Surf<D>& s){
        if(axis==0) v.getBoundarySurfaceUMin(s);
        if(axis==1) v.getBoundarySurfaceVMin(s);
        if(axis==2) v.getBoundarySurfaceWMin(s);
    }

    template<int D,int A>
    int run() const {
        const auto t0=Clock::now();
        BezierAcceleration<Vol<D>> acceleration;
        BezierCrossQuad<Surf<D>,Surf<A>> cross;
        BezierSurfaceRootFinding<Surf<D+A>> rf(eps,range,1e-3,300,1e-3,1024);
        std::vector<UV> roots;
        int found=0, tested=0, candidates=0, degenerate=0;
        double solve_ms=0;
        for(int i=0;i<count;++i) {
            const int *cell=cells+4*i;
            Vol<D> v;
            Vol<A> a;
            load<D>(v,grid,cell);
            if constexpr(A==2*D){
                a=acceleration.compute(v,partial<D>(v,0,spacing[0]),
                    partial<D>(v,1,spacing[1]),partial<D>(v,2,spacing[2]));
            } else load<A>(a,acc,cell);
            for(int axis=0;axis<3;++axis){
                if(!(cell[3] & (1<<axis))) continue;
                ++tested;
                Surf<D> s;
                Surf<A> w;
                face<D>(v,axis,s);
                face<A>(a,axis,w);
                auto f=cross.compute(s,w);
                f.recomputeBoundingBox();
                auto& box=f.getBoundingBox();
                if(!box.contains(V::Zero())) continue;
                // An identically zero patch has no isolated root.
                if(box.min().isZero(0) && box.max().isZero(0)) {++degenerate;continue;}
                ++candidates;
                roots.clear();
                const auto start=Clock::now();
                switch(solver){
                    case 0: rf.template clippingSolver<ProjectionBased>(f,roots);break;
                    case 1: rf.template clippingSolver<ComponentWise>(f,roots);break;
                    case 2: rf.bisectionSolver(f,roots);break;
                    case 3: rf.newtonSolver(f,roots);break;
                    case 4: rf.template hybridClippingSolver<ProjectionBased>(f,roots);break;
                    default: return -2;
                }
                solve_ms+=std::chrono::duration<double,std::milli>(Clock::now()-start).count();
                for(const UV& uv:roots){
                    if(found==capacity) return -1;
                    // Invert upstream surface orientation, including reversed z on U/V.
                    V p=axis==0 ? V(0,uv[1],1-uv[0]) :
                        (axis==1 ? V(uv[0],0,1-uv[1]) : V(uv[0],uv[1],0));
                    double* row=out+6*found++;
                    row[0]=i; row[1]=axis;
                    for(int j=0;j<3;++j) row[2+j]=(cell[j]+p[j])*spacing[j];
                    row[5]=f.sample(uv).norm();
                }
            }
        }
        stats[0]=std::chrono::duration<double,std::milli>(Clock::now()-t0).count();
        stats[1]=solve_ms; stats[2]=tested; stats[3]=candidates; stats[4]=degenerate;
        return found;
    }
};

#ifdef _WIN32
#define EXPORT extern "C" __declspec(dllexport)
#else
#define EXPORT extern "C"
#endif
EXPORT int extract(int interp,int solver,int n,int capacity,const int *shape,const int *cells,
                   const double *spacing,const double *velocity,const double *acc,
                   double *out,double *stats,double eps,double range) noexcept {
    try {
        Batch b{velocity,acc,spacing,shape,cells,n,solver,capacity,out,stats,eps,range};
        if(interp==0) return b.run<1,1>();
        if(interp==1) return b.run<3,3>();
        if(interp==2) return b.run<3,6>();
    } catch(...) {return -3;}
    return -2;
}

// Interior planes for the connectivity adapter. Restrict the original tensor
// product exactly along an axis, without resampling a finer velocity lattice.
template<int D>
Surf<D> slice(const Vol<D>& v, int axis, double t) {
    Surf<D> s;
    auto& p=s.getControlPoints();
    const auto& cp=v.getControlPoints();
    for(int k=0;k<=D;++k) {
        double b=BernsteinBasis::sample(t,k,D);
        for(int i=0;i<=D;++i) for(int j=0;j<=D;++j) {
            const V& q=axis==0 ? cp[k][i][j] : (axis==1 ? cp[i][k][j] : cp[i][j][k]);
            if(k==0) p[i][j]=b*q;
            else p[i][j]+=b*q;
        }
    }
    return s;
}

EXPORT int interior(int n,int capacity,const int *shape,const int *cells,
                    const double *h,const double *grid, const double *cuts,
                    double *out,double *stats) noexcept {
    try {
        auto start=Clock::now();
        Batch b{grid,nullptr,h,shape,cells,n,0,capacity,out,stats,1e-10,1e-10};
        BezierAcceleration<Vol<3>> acceleration;
        BezierCrossQuad<Surf<3>,Surf<6>> cross;
        BezierSurfaceRootFinding<Surf<9>> rf(1e-10,1e-10,1e-3,300,1e-3,1024);
        std::vector<UV> roots;
        int found=0;
        for(int i=0;i<n;++i) {
            const int *cell=cells+4*i;
            Vol<3> v;
            b.load<3>(v,grid,cell);
            auto a=acceleration.compute(v,b.partial<3>(v,0,h[0]),
                                      b.partial<3>(v,1,h[1]),b.partial<3>(v,2,h[2]));
            for(int axis=0;axis<3;++axis) {
                const double t=cuts[3*i+axis];
                auto f=cross.compute(slice<3>(v,axis,t),slice<6>(a,axis,t));
                f.recomputeBoundingBox();
                const auto& box=f.getBoundingBox();
                if(!box.contains(V::Zero()) || (box.min().isZero(0) && box.max().isZero(0))) continue;
                roots.clear();
                rf.clippingSolver<ProjectionBased>(f,roots);
                for(const UV& uv:roots){
                    if(found==capacity) return -1;
                    V p=axis==0 ? V(t,uv[0],uv[1]) :
                        (axis==1 ? V(uv[0],t,uv[1]) : V(uv[0],uv[1],t));
                    double* row=out+6*found++;
                    row[0]=i; row[1]=axis;
                    for(int j=0;j<3;++j) row[2+j]=(cell[j]+p[j])*h[j];
                    row[5]=f.sample(uv).norm();
                }
            }
        }
        stats[0]=std::chrono::duration<double,std::milli>(Clock::now()-start).count();
        return found;
    } catch(...) {return -3;}
}
