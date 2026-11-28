#include<iostream>
#include<cmath>
#include<cstring>
#include<cstdlib>
#include<algorithm>
#define ll long long
#define uint unsigned int
#define ull unsigned long long
#define N 1000005
using namespace std;
int gcd(int a,int b)
{
   if(b==0)return a;
   return gcd(b,a%b);
}
ll a,f[N],g[N],max1=-1e9,ans=-1e9;
int n;
int main()
{
   scanf("%d",&n);
   scanf("%lld",&f[1]);
   if(f[1]<0)g[1]=f[1];
   for(int i=2;i<=n;i++)
   {
   	  scanf("%lld",&a);
   	  f[i]=max(f[i-1]+a,a);
   	  if((f[i-1]+a>=a&&a>=g[i-1]+a)||(f[i-1]+a<=a&&a<=g[i-1]+a))g[i]=a;
   	  else if((f[i-1]+a<=a&&f[i-1]+a>=g[i-1]+a)||(f[i-1]+a>=a&&f[i-1]+a<=g[i-1]+a))g[i]=f[i-1]+a;
   	  else g[i]=g[i-1]+a;
   }
   for(int i=1;i<=n;i++)
   {
   	  if(max1<f[i])max1=f[i];
   }
   for(int i=1;i<=n;i++)
   {
   	  if(ans<f[i]&&f[i]!=max1)ans=f[i];
   	  if(ans<g[i]&&g[i]!=max1)ans=g[i];
   }
   printf("%lld",ans);
   return 0;
}

