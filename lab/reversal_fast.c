#include <math.h>
/* label on each day t, replayed from the first bar at or after s[t]-lb */
int step(const double*lp,const double*cum,const int*w,int a,int t,double kb,double kn,double gg,int H,int conf,double sh){
 int bull=0,cnt=0;double lo=lp[a],buy=1e9,stop=0;
 for(int j=a+10;j<=t;j++){int b0=w[j]>a?w[j]:a;int k=j-b0<1?1:j-b0;double m=(cum[j]-cum[b0])/k;if(m<1e-4)m=1e-4;double p=lp[j];
  if(j==a+10){lo=p;}
  if(bull){if(p<stop){bull=0;lo=p;buy=p+kb*m;cnt=0;}else if(p-kn*m>stop)stop=p-kn*m;}
  else{if(p<lo)lo=p;if(lo+kb*m<buy)buy=lo+kb*m;cnt=p>=buy?cnt+1:0;
   if(cnt>=conf&&p-lp[b0]>=gg*m*sqrt((double)k)&&fabs(p-lp[j-1])<=sh*m){int ok=1;for(int i=j-1;i>=a&&i>j-H;i--)if(lp[i]>p+1e-12){ok=0;break;}if(ok){bull=1;stop=p-kn*m;}}}}
 return bull;}
void exact(const double*lp,const double*cum,const int*w,const int*a,int n,int t0,const double*g,signed char*out){
 for(int t=t0;t<n;t++)out[t]=t-a[t]<11?0:step(lp,cum,w,a[t],t,g[0],g[1],g[2],(int)g[3],(int)g[4],g[5]);}
