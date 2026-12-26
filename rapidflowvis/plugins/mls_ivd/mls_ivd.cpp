// Locally adapted rigid observers on a 3D velocity lattice. No all-pairs table.
#include <Eigen/Dense>
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <stdexcept>
#include <vector>
#ifdef _WIN32
#define RF_API extern "C" __declspec(dllexport)
#else
#define RF_API extern "C"
#endif

namespace {
using Vec = Eigen::Vector3d;
using Mat = Eigen::Matrix3d;
using Normal = Eigen::Matrix<double,12,12>;
using Coeff = Eigen::Matrix<double,12,1>;
using Index = std::int64_t;

Mat skew(const Vec& a) {
    Mat m;
    m << 0,-a.z(),a.y(), a.z(),0,-a.x(), -a.y(),a.x(),0;
    return m;
}

struct Grid {
    const float *v, *dt, *guide;
    int size[3], stride[3];
    Vec low, spacing;
    Vec read(const float* data, Index i) const {
        return Eigen::Map<const Eigen::Vector3f>(data+3*i).cast<double>();
    }
    Vec xyz(int x,int y,int z) const {
        return low + spacing.cwiseProduct(Vec(x,y,z));
    }
};

// A ray is shared by all centers. Precompute interpolation offsets once.
// Axes with zero displacement must never read one element past a boundary.
struct Sample {
    int base, sx, sy, sz;
    double x, y, z;
    static double mix(double a, double b, double t) {return a+t*(b-a);}
    double eval(const float* origin) const {
        const float* p=origin+base;
        return mix(mix(mix(p[0],p[sx],x),mix(p[sy],p[sy+sx],x),y),
                   mix(mix(p[sz],p[sz+sx],x),mix(p[sz+sy],p[sz+sy+sx],x),y),z);
    }
};

struct Ray {
    int x,y,z,offset;
    double length,tail;
    std::vector<Sample> path;
    Ray(const Grid& g,const int* delta,double h,bool guided):
        x(delta[0]),y(delta[1]),z(delta[2]),offset(0),length(0),tail(0) {
        if(std::abs(x)>=g.size[0]||std::abs(y)>=g.size[1]||std::abs(z)>=g.size[2])return;
        offset=x+y*g.stride[1]+z*g.stride[2];
        length=g.spacing.cwiseProduct(Vec(x,y,z)).norm();
        if(!guided||length==0)return;
        if(!std::isfinite(length)||length/h>100001)throw std::length_error("ray");
        const int count=std::max(1,int(std::ceil(length/h)));
        tail=length-(count-1)*h;
        path.reserve(count-1);
        for(int j=1;j<count;j++){
            const double t=j*h/length;
            int base=0;
            double frac[3];
            for(int k=0;k<3;k++){
                int d=delta[k];
                int a=d==0 ? 0 : std::clamp(int(std::floor(t*d)),std::min(0,d),std::max(0,d)-1);
                frac[k]=t*d-a;
                base+=g.stride[k]*a;
            }
            path.push_back({base,x?1:0,y?g.stride[1]:0,z?g.stride[2]:0,frac[0],frac[1],frac[2]});
        }
    }
    double weight(const float* origin,double h,double gain,double lambda) const {
        if(lambda==0||length==0)return 1.;
        if(gain==0)return std::exp(-lambda*length*length);
        double prev=*origin,dist=0.;
        for(const auto& s:path){
            const double val=s.eval(origin),d=gain*(val-prev);
            dist+=std::sqrt(h*h+d*d);
            prev=val;
        }
        const double d=gain*(origin[offset]-prev);
        dist+=std::sqrt(tail*tail+d*d);
        return std::exp(-lambda*dist*dist);
    }
};

struct System {
    Normal lhs=Normal::Zero();
    Coeff rhs=Coeff::Zero();
    void add(const Grid& g,Index i,int x,int y,int z,double w) {
        const int pos[]={x,y,z};
        Mat J;
        for(int k=0;k<3;k++){
            const int l=pos[k]>0, r=pos[k]<g.size[k]-1;
            J.col(k)=(g.read(g.v,i+r*g.stride[k])-g.read(g.v,i-l*g.stride[k])) /
                     ((l+r)*g.spacing[k]);
        }
        const Mat X=skew(g.xyz(x,y,z));
        Eigen::Matrix<double,12,3> B;
        B.topRows<3>()=(skew(g.read(g.v,i))-J*X).transpose();
        B.middleRows<3>(3)=J.transpose();
        B.middleRows<3>(6)=X.transpose();
        B.bottomRows<3>()=-Mat::Identity();
        // B = A^T. Accumulate sum w A^T A and -sum w A^T dv/dt.
        for(int j=0;j<12;j++)
            lhs.col(j).noalias()+=B.col(0)*(w*B(j,0))+B.col(1)*(w*B(j,1))+B.col(2)*(w*B(j,2));
        rhs.noalias()-=B*(w*g.read(g.dt,i));
    }
    Coeff solve(double ridge) {
        if(ridge>0){
            lhs.diagonal().array()+=ridge;
            Eigen::LLT<Normal> chol(lhs);
            if(chol.info()==Eigen::Success)return chol.solve(rhs);
        }
        // Select the minimum-norm solution when the motion is underdetermined.
        return lhs.completeOrthogonalDecomposition().solve(rhs);
    }
};
}

RF_API int rapid_mls_ivd(const float* velocity,const float* dt,const float* guide,
    int nx,int ny,int nz,const double* bounds,const int* offsets,int rays,int population,
    double gain,double lambda,double ridge,const Index* ids,int count,int threads,
    float* out,void (*progress)(int)) {
    const Index total=Index(nx)*ny*nz;
    if(!velocity||!dt||!guide||!bounds||!offsets||!out||nx<2||ny<2||nz<2||
       total>INT32_MAX||count<=0||rays<2||population<rays||threads<1||
       gain<0||lambda<0||ridge<0||(!ids&&total!=count))return 1;
    Grid g{velocity,dt,guide,{nx,ny,nz},{1,nx,nx*ny}};
    for(int k=0;k<3;k++){
        g.low[k]=bounds[2*k];
        g.spacing[k]=(bounds[2*k+1]-g.low[k])/(g.size[k]-1);
    }
    const double h=g.spacing.minCoeff()*.25;
    if(!(h>0)||!g.spacing.allFinite()||!g.low.allFinite()||
       !std::isfinite(gain)||!std::isfinite(lambda)||!std::isfinite(ridge))return 1;
    try {
        std::vector<Ray> paths;
        paths.reserve(rays);
        for(int j=0;j<rays;j++)paths.emplace_back(g,offsets+3*j,h,gain>0&&lambda>0);
        // Center is exact. Non-central samples are drawn without replacement.
        const double correction=double(population-1)/(rays-1);
        const int block=std::max(512,std::min(65536,4194304/rays));
        for(int first=0;first<count;){
            const int last=first+std::min(count-first,block);
            int failed=0;
            #pragma omp parallel for schedule(static) num_threads(threads) reduction(|:failed)
            for(int k=first;k<last;k++){
                const Index i=ids?ids[k]:k;
                if(i<0||i>=total){failed=1;continue;}
                const int x=int(i%nx),y=int((i/nx)%ny),z=int(i/(nx*ny));
                System sys;
                for(const auto& ray:paths){
                    const int a=x+ray.x,b=y+ray.y,c=z+ray.z;
                    if(a<0||a>=nx||b<0||b>=ny||c<0||c>=nz)continue;
                    const double w=ray.weight(guide+i,h,gain,lambda)*(ray.offset?correction:1.);
                    if(w>0)sys.add(g,i+ray.offset,a,b,c,w);
                }
                const Coeff q=sys.solve(ridge);
                const Vec u=q.head<3>().cross(g.xyz(x,y,z))+q.segment<3>(3);
                Eigen::Map<Eigen::Vector3f> dest(out+Index(3)*k);
                dest=(g.read(velocity,i)-u).cast<float>();
                if(!dest.allFinite())failed=1;
            }
            if(failed)return 2;
            if(progress)progress(last);
            first=last;
        }
    }catch(...){return 3;}
    return 0;
}
