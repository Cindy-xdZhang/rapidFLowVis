// GGT17 Objective, one 3D time slice. Eigen 5 / precise FP for FMT parity.
// The x scan holds 2r+1 yz planes of the symmetric sufficient statistics.
#include <Eigen/Dense>
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <vector>

#ifdef _WIN32
#define RF_API extern "C" __declspec(dllexport)
#else
#define RF_API extern "C"
#endif

namespace {
using V = Eigen::Vector3f;
using M = Eigen::Matrix3f;
using D = Eigen::MatrixXd;
using Q = Eigen::VectorXd;
using View = Eigen::Map<const V, Eigen::Unaligned>;

M skew(const V& p) {
    M s;
    s << 0,-p.z(),p.y(), p.z(),0,-p.x(), -p.y(),p.x(),0;
    return s;
}

struct Moments {
    double a[90]; // 78 upper triangular entries and 12 RHS entries
    void add(const Moments& b) {
        for (int i=0; i<90; ++i) a[i] += b.a[i];
    }
    void fill(const D& design, const V& vt) {
        const D lhs=design.transpose()*design;
        const Q rhs=design.transpose()*vt.cast<double>();
        int index=0;
        for (int j=0;j<12;++j)
            for (int i=0;i<=j;++i) a[index++]=lhs(i,j);
        for (int i=0;i<12;++i) a[index++]=rhs(i);
    }
};

struct Grid {
    const float* series;
    int nx,ny,nz;
    Eigen::Vector3d low,step,inv;
    // For ordinary interior slices the frozen reference samples at float
    // positions and float time, but derives J and dv/dt from nodal values.
    float fraction, inv_dt;
    int other;
    V position(int x,int y,int z) const {
        return V(float(low[0]+x*step[0]),float(low[1]+y*step[1]),float(low[2]+z*step[2]));
    }
    View node(int x,int y,int z,int t=1) const {
        return View(series+(((size_t(t)*nz+z)*ny+y)*nx+x)*3);
    }
    V velocity(const V& p) const {
        int n[3]={nx,ny,nz}, i[3][2];
        float w[3][2];
        for (int a=0;a<3;++a) {
            const float c=float((p[a]-low[a])*inv[a]);
            i[a][0]=std::clamp(int(std::floor(c)),0,n[a]-1);
            i[a][1]=std::min(n[a]-1,i[a][0]+1);
            w[a][1]=c-i[a][0];
            w[a][0]=1-w[a][1];
        }
        auto read=[&](int t) {
            V v=V::Zero();
            for(int k=0;k<8;++k) {
                int a=k&1,b=(k>>1)&1,c=k>>2;
                v+=(w[0][a]*w[1][b]*w[2][c])*node(i[0][a],i[1][b],i[2][c],t);
            }
            return v;
        };
        if (other==1) return read(1);
        return read(std::min(1,other))*(1.f-fraction)+read(std::max(1,other))*fraction;
    }
    void moments(int x,int y,int z,const V& p,const V& v,Moments& out) const {
        const int n[3]={nx,ny,nz};
        M J;
        for(int a=0;a<3;++a) {
            int l[3]={x,y,z},r[3]={x,y,z};
            l[a]=std::max(l[a]-1,0);
            r[a]=std::min(r[a]+1,n[a]-1);
            J.col(a)=((node(r[0],r[1],r[2])-node(l[0],l[1],l[2]))*float(inv[a]))/float(r[a]-l[a]);
        }
        V vt=node(x,y,z,0);
        if (inv_dt>0) vt=((node(x,y,z,2)-vt)*inv_dt)*.5f;
        // Solve for the *negative* observer parameters. The last 6 columns
        // model independent derivatives, not a second time series of u.
        const M X=skew(p);
        const M F=skew(v)-J*X;
        D A(3,12);
        A << F.cast<double>(), J.cast<double>(), X.cast<double>(), -Eigen::Matrix3d::Identity();
        out.fill(A,vt);
    }
};

void solve(const Grid& g,int radius,int threads,float* dst,void (*progress)(int)) {
    const int nx=g.nx,ny=g.ny,nz=g.nz,rows=ny*nz;
    const int ring=std::min(nx,2*radius+1);
    std::vector<Moments> history(size_t(ring)*rows),line(rows);
    std::vector<uint8_t> valid(rows),mask(size_t(ring)*rows);
    #pragma omp parallel num_threads(threads)
    {
        D lhs(12,12);
        Q rhs(12);
        for(int x=0;x<nx+radius;++x) {
            const size_t offset=size_t(x%ring)*rows;
            Moments* plane=history.data()+offset;
            auto active=mask.data()+offset;
            if(x<nx) {
                // Prefix order and the skip-after-zero convention matter to
                // previously published Task6 snapshots. No packed bool writes.
                #pragma omp for schedule(static)
                for(int z=0;z<nz;++z) {
                    for(int y=0;y<ny;++y) {
                        const int i=z*ny+y;
                        const V p=g.position(x,y,z), v=g.velocity(p);
                        active[i]=!v.isZero();
                        Moments s{};
                        if(active[i]) g.moments(x,y,z,p,v,s);
                        if(valid[i]) s.add(line[i]);
                        line[i]=s; valid[i]=active[i];
                        if(y && active[i-1]) s.add(plane[i-1]);
                        plane[i]=s;
                    }
                }
                #pragma omp for schedule(static)
                for(int y=0;y<ny;++y) {
                    for(int i=ny+y;i<rows;i+=ny)
                        if(active[i-ny]) plane[i].add(plane[i-ny]);
                }
            }
            const int cx=x-radius;
            if(cx<0) continue;
            const Moments* hi=history.data()+size_t(std::min(x,nx-1)%ring)*rows;
            const Moments* lo=history.data()+size_t(std::max(cx-radius,0)%ring)*rows;
            const auto keep=mask.data()+size_t(cx%ring)*rows;
            #pragma omp for schedule(static)
            for(int k=0;k<rows;++k) {
                const int y=k%ny,z=k/ny;
                float* result=dst+3*((size_t(z)*ny+y)*nx+cx);
                if(!keep[k]) {result[0]=result[1]=result[2]=0;continue;}
                const int a=std::max(0,y-radius), b=std::min(ny-1,y+radius);
                const int l=std::max(0,z-radius)*ny, h=std::min(nz-1,z+radius)*ny;
                // Same (lower,upper] SAT window and eight-term order as GGT17.
                Moments s;
                for(int j=0;j<90;++j)
                    s.a[j]=hi[h+b].a[j]-hi[l+b].a[j]-hi[h+a].a[j]-lo[h+b].a[j]
                          +lo[h+a].a[j]+lo[l+b].a[j]+hi[l+a].a[j]-lo[l+a].a[j];
                int index=0;
                for(int j=0;j<12;++j)
                    for(int i=0;i<=j;++i) lhs(i,j)=lhs(j,i)=s.a[index++];
                for(int i=0;i<12;++i) rhs[i]=s.a[index++];
                const Q q=lhs.fullPivHouseholderQr().solve(rhs);
                const V omega=q.head<3>().cast<float>(), t=q.segment<3>(3).cast<float>();
                const V p=g.position(cx,y,z);
                Eigen::Map<V> out(result);
                out=g.velocity(p)+omega.cross(p)+t;
            }
            #pragma omp master
            { if(progress) progress(cx+1); }
        }
    }
}
} // namespace

RF_API int rapid_ggt17(const float* series,int nx,int ny,int nz,const double* bounds,
                        double t0,double dt,int radius,int threads,float* dst,void (*progress)(int)) {
    if(!series||!bounds||!dst||nx<2||ny<2||nz<2||radius<1||threads<1||
       int64_t(ny)*nz>INT32_MAX||dt<0) return 1;
    Grid g{series,nx,ny,nz};
    for(int k=0;k<3;++k) {
        int n=(k==0?nx:k==1?ny:nz)-1;
        double size=bounds[2*k+1]-bounds[2*k];
        if(!(size>0)) return 1;
        g.low[k]=bounds[2*k];g.step[k]=size*(1./n);g.inv[k]=n/size;
    }
    // dt==0 means Python supplied the physical time derivative in slice 0
    // for an endpoint or a nonuniform time grid.
    g.inv_dt=0;g.other=1;g.fraction=0;
    if(dt>0) {
        const double span=(t0+2*dt)-t0;
        if(!(span>0)) return 1;
        g.inv_dt=float(2/span);
        double c=(float(t0+.5*span)-t0)*(2/span);
        if(c>0 && c<2 && c!=1) {
            g.other=c<1?0:2;
            g.fraction=float(c-std::floor(c));
        }
    }
    try {solve(g,radius,threads,dst,progress);}
    catch(...) {return 2;}
    return 0;
}
