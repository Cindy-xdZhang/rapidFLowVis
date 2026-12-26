#pragma once
#include <Eigen/Dense>
#include <algorithm>
#include <cmath>
#include <vector>
#include <map>
#include <array>
using V=Eigen::Vector3d;
using M=Eigen::Matrix3d;
using I=Eigen::Vector3i;
using W=Eigen::Vector2d;

struct Basis {
    double b[4],d[4],e[4];
    Basis(double x,double h){
        b[0]=-.5*x*(1-x)*(1-x);
        b[1]=1+x*x*(1.5*x-2.5);
        b[2]=x*(.5+x*(2-1.5*x));
        b[3]=.5*x*x*(x-1);
        d[0]=(-.5+2*x-1.5*x*x)/h;
        d[1]=x*(4.5*x-5)/h;
        d[2]=(.5+x*(4-4.5*x))/h;
        d[3]=x*(1.5*x-1)/h;
        e[0]=(2-3*x)/(h*h);
        e[1]=(9*x-5)/(h*h);
        e[2]=(4-9*x)/(h*h);
        e[3]=(3*x-1)/(h*h);
    }
};

struct Jet {
    V v,a;
    M j,da;
    bool rotating() const {
        Eigen::EigenSolver<M> es(j,false);
        return es.info()==Eigen::Success &&
               es.eigenvalues().imag().cwiseAbs().maxCoeff()>1e-7*j.cwiseAbs().maxCoeff();
    }
};

struct Grid {
    const double* g;
    I shape;
    V h;
    const double* other=nullptr;
    V node(I p) const {
        p=p.cwiseMax(0).cwiseMin(shape-I::Ones());
        auto id=(size_t(p[0])*shape[1]+p[1])*shape[2]+p[2];
        return Eigen::Map<const V>(g+3*id);
    }
    V top()const{return h.cwiseProduct((shape-I::Ones()).cast<double>());}
    bool inside(const V& p) const {
        return (p.array()>=0.).all() && (p.array()<=top().array()).all();
    }
    // Separable Catmull-Rom. Evaluate all 6 distinct entries of the
    // spatial Hessian per component, including the physical spacing.
    Jet sample(V p) const {
        V u=p.cwiseQuotient(h);
        I c=u.array().floor().cast<int>().matrix().cwiseMax(0).cwiseMin(shape-I::Constant(2));
        V t=u-c.cast<double>();
        Basis x(t[0],h[0]),y(t[1],h[1]),z(t[2],h[2]);
        Jet r;
        r.v.setZero();r.j.setZero();
        V xx=V::Zero(),xy=xx,xz=xx,yy=xx,yz=xx,zz=xx;
        for(int i=0;i<4;i++){
            V f=V::Zero(),fy=f,fz=f,fyy=f,fyz=f,fzz=f;
            for(int j=0;j<4;j++){
                V a=V::Zero(),b=a,d=a;
                for(int k=0;k<4;k++){
                    V v=node(c+I(i-1,j-1,k-1));
                    a+=v*z.b[k];b+=v*z.d[k];d+=v*z.e[k];
                }
                f+=a*y.b[j];fy+=a*y.d[j];fz+=b*y.b[j];
                fyy+=a*y.e[j];fyz+=b*y.d[j];fzz+=d*y.b[j];
            }
            r.v+=f*x.b[i];
            r.j.col(0)+=f*x.d[i];r.j.col(1)+=fy*x.b[i];r.j.col(2)+=fz*x.b[i];
            xx+=f*x.e[i];xy+=fy*x.d[i];xz+=fz*x.d[i];
            yy+=fyy*x.b[i];yz+=fyz*x.b[i];zz+=fzz*x.b[i];
        }
        r.a=r.j*r.v;
        r.da=r.j*r.j;
        r.da.col(0)+=xx*r.v[0]+xy*r.v[1]+xz*r.v[2];
        r.da.col(1)+=xy*r.v[0]+yy*r.v[1]+yz*r.v[2];
        r.da.col(2)+=xz*r.v[0]+yz*r.v[1]+zz*r.v[2];
        return r;
    }
    Jet eval(V p) const {
        Jet r=sample(p);
        if(other){
            auto s=Grid{other,shape,h}.sample(p);
            r.a=s.v;r.da=s.j;
        }
        return r;
    }
};

struct Root { V p; int axis; bool swirl; };
using Roots=std::vector<Root>;

// Solve a-lambda*v=0 in the 2D chart. Eliminate lambda by projection
// at each iterate. Cramer's rule for the two spatial coordinates only.
bool correct(const Grid& g,V& p,V e,V f,V center,V extent,int axis,bool& swirl,bool guard=false){
    for(int k=0;k<24;k++){
        if(!g.inside(p) || ((p-center).cwiseAbs().array()>extent.array()+1e-8).any()) return false;
        Jet z=g.eval(p);
        // Use the better-scaled collinear vector, even if its partner vanishes.
        if(g.other && z.a.squaredNorm()>z.v.squaredNorm()){
            std::swap(z.a,z.v);
            std::swap(z.da,z.j);
        }
        double vv=z.v.squaredNorm();
        if(!(vv>1e-30))return false;
        M d=z.da-(z.v.dot(z.a)/vv)*z.j;
        V u=d*e,w=d*f;
        double det=u.cross(w).dot(z.v);
        if(!(std::abs(det)>1e-11*std::sqrt(vv)*(u.squaredNorm()+w.squaredNorm())))return false;
        V dx=(w.cross(z.a).dot(z.v)*e+z.a.cross(u).dot(z.v)*f)/det;
        double size=dx.norm();
        if(size<2e-11){
            // J can vanish at a regular zero of Jv on the face.
            // Allow local curvature times the spatial stopping tolerance.
            double tol=1e-8*vv*z.j.norm()+3e-11*std::sqrt(vv)*d.norm();
            if(z.v.cross(z.a).norm()>tol)return false;
            swirl=g.other || z.rotating();
            return true;
        }
        if(axis>=0 && size>1.6*g.h.maxCoeff())return false;
        V next=p+dx/std::max(1.,size);
        if(guard){
            next=next.cwiseMax(center-extent).cwiseMin(center+extent);
            if((next-p).squaredNorm()<1e-28)return false;
        }
        p=next;
    }
    return false;
}

struct Face {
    const Grid& g;
    I c;
    int axis,a,b;
    V lo,du,dv;
    Roots out;
    bool guard=false;
    Face(const Grid& g,I c,int d,double t):g(g),c(c),axis(d),a((d+1)%3),b((d+2)%3){
        lo=c.cast<double>().cwiseProduct(g.h);
        lo[d]=(c[d]+t)*g.h[d];
        du=V::Unit(a)*g.h[a];dv=V::Unit(b)*g.h[b];
    }
    V point(double x,double y)const{return lo+du*x+dv*y;}
    bool polish(double x,double y){
        V p=point(x,y);
        bool rot;
        if(!correct(g,p,V::Unit(a),V::Unit(b),point(.5,.5),.5*(du+dv),axis,rot,guard))return false;
        for(auto& r:out)
            if((p-r.p).cwiseQuotient(g.h).squaredNorm()<1.e-6)return true;
        out.push_back({p,axis,rot});
        return true;
    }
    void triangle(const W& base,W s,W t,V x,V y,V z){
        V u=y-x,v=z-x,n=u.cross(v);
        double area=n.squaredNorm();
        if(!(area>1.e-20*u.squaredNorm()*v.squaredNorm()))return;
        double l=v.cross(x).dot(n)/area,m=x.cross(u).dot(n)/area;
        if(l<-.08 || m<-.08 || l+m>1.08)return;
        W q=base+l*s+m*t;
        polish(std::clamp(q.x(),0.,1.),std::clamp(q.y(),0.,1.));
    }
    void triangulate(int m,bool enhanced){
        V r[9][9],velocity[9][9];
        for(int i=0;i<=m;i++)for(int j=0;j<=m;j++){
            auto z=g.eval(point(double(i)/m,double(j)/m));
            r[i][j]=z.v.cross(z.a);
            velocity[i][j]=z.v;
        }
        W u(1./m,0.),v(0.,1./m);
        for(int i=0;i<m;i++)for(int j=0;j<m;j++){
            auto x=r[i][j],y=r[i+1][j],z=r[i][j+1],w=r[i+1][j+1];
            W q=i*u+j*v;
            // Near a stagnation point v x a is quadratic. The closest
            // point to zero in velocity space can still seed a valid root.
            if(enhanced){
                const V& h=velocity[i][j];
                const V& k=velocity[i+1][j+1];
                triangle(q,u,u+v,h,velocity[i+1][j],k);
                triangle(q,v,u+v,h,velocity[i][j+1],k);
            }
            int pos=(x.cwiseMin(y).cwiseMin(z).cwiseMin(w).array()>0.).count();
            int neg=(x.cwiseMax(y).cwiseMax(z).cwiseMax(w).array()<0.).count();
            if(pos+neg>int(enhanced))continue;
            triangle(q,u,u+v,x,y,w);
            triangle(q,v,u+v,x,z,w);
            if(enhanced && pos+neg==0)polish((i+.5)/m,(j+.5)/m);
        }
    }
};
