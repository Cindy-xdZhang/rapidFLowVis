#pragma once
#include "cubic.hpp"

// Independent construction directly on a face. Never form a degree-six
// acceleration volume. V, normal derivative and the two elevated tangential
// derivatives have bicubic control nets. a=Jv has bidegree (6,6).
using Patch=std::array<std::array<V,10>,10>;
struct Weights {
    double a[4][4],b[4][7];
    Weights(){
        const double c3[]={1,3,3,1},c6[]={1,6,15,20,15,6,1},c9[]={1,9,36,84,126,126,84,36,9,1};
        for(int i=0;i<=3;i++){
            for(int j=0;j<=3;j++)a[i][j]=c3[i]*c3[j]/c6[i+j];
            for(int j=0;j<=6;j++)b[i][j]=c3[i]*c6[j]/c9[i+j];
        }
    }
};
static const Weights weight;

inline void convert(V& x,V& y,V& z,V& w){
    V a=y+(z-x)/6.,b=z+(y-w)/6.;
    x=y;w=z;y=a;z=b;
}
using Cubic=std::array<std::array<V,4>,4>;
inline void controls(Cubic& p){
    for(int i=0;i<4;i++)convert(p[i][0],p[i][1],p[i][2],p[i][3]);
    for(int j=0;j<4;j++)convert(p[0][j],p[1][j],p[2][j],p[3][j]);
}
inline Patch net(const Face& f,double t){
    Cubic v,n;
    Grid second{f.g.other,f.g.shape,f.g.h};
    Basis z(t,f.g.h[f.axis]);
    for(int i=0;i<4;i++)for(int j=0;j<4;j++){
        v[i][j].setZero();n[i][j].setZero();
        I q=f.c;
        q[f.a]+=i-1;q[f.b]+=j-1;
        for(int k=0;k<4;k++){
            q[f.axis]=f.c[f.axis]+k-1;
            V p=f.g.node(q);
            v[i][j]+=p*z.b[k];
            if(f.g.other)n[i][j]+=second.node(q)*z.b[k];
            else n[i][j]+=p*z.d[k];
        }
    }
    controls(v);controls(n);
    V a[7][7];
    for(auto& row:a)for(auto& p:row)p.setZero();
    for(int i=0;i<4;i++)for(int j=0;j<4;j++){
        M J;
        J.col(f.axis)=n[i][j];
        J.col(f.a)=((3-i)*(v[std::min(3,i+1)][j]-v[i][j])
                        +i*(v[i][j]-v[std::max(0,i-1)][j]))/f.g.h[f.a];
        J.col(f.b)=((3-j)*(v[i][std::min(3,j+1)]-v[i][j])
                        +j*(v[i][j]-v[i][std::max(0,j-1)]))/f.g.h[f.b];
        for(int k=0;k<4;k++)for(int l=0;l<4;l++){
            // For independent fields elevate W from degree 3 to 6 via W*1.
            V entry=f.g.other?n[i][j]:V(J*v[k][l]);
            a[i+k][j+l]+=(weight.a[i][k]*weight.a[j][l])*entry;
        }
    }
    Patch p;
    for(auto& row:p)for(auto& x:row)x.setZero();
    for(int i=0;i<4;i++)for(int j=0;j<4;j++)
        for(int k=0;k<7;k++)for(int l=0;l<7;l++)
            p[i+k][j+l]+=(weight.b[i][k]*weight.b[j][l])*v[i][j].cross(a[k][l]);
    return p;
}
inline bool possible(const Patch& p,double& tol){
    V lo=p[0][0],hi=lo;
    for(auto& row:p)for(auto& v:row){
        lo=lo.cwiseMin(v);hi=hi.cwiseMax(v);
    }
    if(tol<0.)tol=2.e-14*std::max(lo.norm(),hi.norm());
    return (lo.array()<=tol).all() && (hi.array()>=-tol).all() && (hi-lo).squaredNorm()>0;
}
// A dyadic search, with tensor-product exclusion bounds. No projection or
// inverse clipping. At the leaves the exact (unsubdivided) field is solved.
inline void interval(Face& face,const Patch& p,W origin,W extent,int steps,double tol=-1.){
    if(!possible(p,tol))return;
    if(!steps){
        W m=origin+.5*extent;
        bool solved=face.polish(m.x(),m.y());
        if(!face.guard || solved || extent.x()<=1./128)return;
        steps=2;
    }
    bool u=steps%2==0;
    Patch l,r;
    for(int i=0;i<10;i++){
        std::array<V,10> a;
        for(int j=0;j<10;j++)a[j]=u?p[j][i]:p[i][j];
        for(int k=0;k<10;k++){
            (u?l[k][i]:l[i][k])=a[0];
            (u?r[9-k][i]:r[i][9-k])=a[9-k];
            for(int j=0;j<9-k;j++)a[j]=.5*(a[j]+a[j+1]);
        }
    }
    extent[u?0:1]*=.5;
    interval(face,l,origin,extent,steps-1,tol);
    origin[u?0:1]+=extent[u?0:1];
    interval(face,r,origin,extent,steps-1,tol);
}
