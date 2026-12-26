#include "interval.hpp"
#include <tuple>
#include <limits>
#ifdef _WIN32
#define API extern "C" __declspec(dllexport)
#else
#define API extern "C"
#endif
using Key=std::tuple<int,int,int,int>;
using Seg=std::pair<Root,Root>;
using Lines=std::vector<Seg>;
static Key key(I x,int d=-1){return {x[0],x[1],x[2],d};}

struct Search {
    Grid g;
    int method,level,depth;
    std::map<Key,Roots> faces;
    std::map<Key,Lines> cells;
    int solves=0,unresolved=0;
    bool exhaustive=false;
    Roots find(I c,int d,double t) {
        ++solves;
        Face f(g,c,d,t);
        f.guard=method==4;
        if(method==1 || method==3) f.triangulate(level,method==1);
        else interval(f,net(f,t),W::Zero(),W::Ones(),2*level);
        return std::move(f.out);
    }
    const Roots& outer(I c,int d){
        auto [it,added]=faces.try_emplace(key(c,d));
        if(added)it->second=find(c,d,0.);
        return it->second;
    }
    void connect(I cell,V off,double width,int left,Roots r,Lines& lines){
        V o=(cell.cast<double>()+off).cwiseProduct(g.h);
        Roots u;
        for(auto& p:r){
            V t=(p.p-o).cwiseQuotient(g.h);
            if((t.array() < -1e-8).any() || (t.array()>width+1e-8).any())continue;
            bool seen=false;
            for(auto& q:u) if((p.p-q.p).norm()<1e-7){seen=true;break;}
            if(!seen)u.push_back(p);
        }
        if(u.size()==2){
            if(u[0].swirl && u[1].swirl)lines.emplace_back(u[0],u[1]);
        }else if(u.size()>2){
            if(!left){++unresolved;return;}
            for(int i=0;i<3;i++){
                auto m=find(cell,i,off[i]+width*.5);
                u.insert(u.end(),m.begin(),m.end());
            }
            for(int i=0;i<8;i++){
                V corner((i>>2)&1,(i>>1)&1,i&1);
                connect(cell,off+corner*(width*.5),width*.5,left-1,u,lines);
            }
        }
    }
    const Lines& segments(I c){
        auto [it,added]=cells.try_emplace(key(c));
        if(added){
            Roots all;
            for(int d=0;d<3;d++)for(int side=0;side<=1;side++){
                auto& r=outer(c+side*I::Unit(d),d);
                all.insert(all.end(),r.begin(),r.end());
            }
            connect(c,V::Zero(),1.,depth,all,it->second);
        }
        return it->second;
    }
    void section(V q,V n,double radius,double* dst){
        V half=.5*g.h;
        double reach=n.cwiseAbs().dot(half)+1e-12;
        I lo=((q.array()-radius)/g.h.array()).floor().cast<int>().matrix().cwiseMax(0);
        I hi=((q.array()+radius)/g.h.array()).floor().cast<int>().matrix().cwiseMin(g.shape-I::Constant(2));
        std::vector<std::pair<double,I>> candidates;
        for(int i=lo[0];i<=hi[0];i++)for(int j=lo[1];j<=hi[1];j++)for(int k=lo[2];k<=hi[2];k++){
            V delta=V(i,j,k).cwiseProduct(g.h)+half-q;
            if(std::abs(n.dot(delta))>reach)continue;
            double d=(delta.cwiseAbs()-half).cwiseMax(0.).squaredNorm();
            if(d<=radius*radius+1e-12)candidates.emplace_back(d,I(i,j,k));
        }
        std::sort(candidates.begin(),candidates.end(),[](auto& a,auto& b){return a.first<b.first;});
        double best=radius*radius;
        for(auto& [bound,c]:candidates){
            // The chord is inside its box. No later candidate can be closer.
            if(!exhaustive && bound>best+1e-12)break;
            for(auto& [a,b]:segments(c)){
                double l=(a.p-q).dot(n),r=(b.p-q).dot(n);
                if(l*r>0. || std::abs(l-r)<=1.e-12)continue;
                V p=a.p+(l/(l-r))*(b.p-a.p);
                double d=(p-q).squaredNorm();
                if(d<=best){
                    best=d;
                    for(int j=0;j<3;j++){
                        dst[j]=p[j];dst[3+j]=a.p[j];dst[7+j]=b.p[j];
                    }
                    dst[6]=a.axis;dst[10]=b.axis;
                }
            }
        }
    }
    void direct(V q,V n,double radius,double* dst){
        V e=n.unitOrthogonal(),f=n.cross(e);
        double best=radius;
        // One central start and concentric octagons in the query plane.
        for(int i=0;i<=8*level;i++){
            double angle=(i-1)*.7853981633974483;
            double r=i?std::min(radius,.4*std::pow(2.,(i-1)/8)):0.;
            V p=q+r*(std::cos(angle)*e+std::sin(angle)*f);
            ++solves;
            bool rot;
            if(correct(g,p,e,f,q,V::Constant(radius),-1,rot) && rot && (p-q).norm()<=best){
                best=(p-q).norm();
                for(int j=0;j<3;j++)dst[j]=p[j];
            }
        }
    }
};
API int query(const double* v,const int* shape,const double* h,const double* q,const double* n,
              int size,int method,int level,int depth,double radius,double* out,double* stats,
              const double* other) noexcept{
    try{
        Grid g{v,Eigen::Map<const I>(shape),Eigen::Map<const V>(h)};
        g.other=other;
        Search s{g,method%10,level,depth};
        s.exhaustive=method>=10;
        for(int i=0;i<size;i++){
            V x=Eigen::Map<const V>(q+3*i),t=Eigen::Map<const V>(n+3*i);
            if(!s.method)s.direct(x,t,radius,out+11*i);
            else s.section(x,t,radius,out+11*i);
        }
        stats[0]=s.solves;stats[1]=double(s.cells.size());stats[2]=s.unresolved;
        return 0;
    }catch(...){return -1;}
}

API int enumerate_roots(const double* v,const int* shape,const double* h,const int* a,int size,
                        int method,int level,double* out,int cap,const double* other) noexcept{
    try{
        Grid g{v,Eigen::Map<const I>(shape),Eigen::Map<const V>(h)};
        g.other=other;
        Search s{g,method,level,0};
        int count=0;
        for(int i=0;i<size;i++){
            I c=Eigen::Map<const I>(a+4*i);
            int axis=a[4*i+3];
            Roots roots;
            if(!method){
                Face f(g,c,axis,0.);
                f.polish(.5,.5);
                for(int k=0;k<level;k++)for(int j=0;j<level;j++)
                    f.polish((k+.5)/level,(j+.5)/level);
                roots=std::move(f.out);
            }else roots=s.find(c,axis,0.);
            for(auto& p:roots){
                if(count>=cap)return -1;
                double* dst=out+4*count++;
                dst[0]=i;
                for(int j=0;j<3;j++)dst[1+j]=p.p[j];
            }
        }
        return count;
    }catch(...){return -2;}
}
