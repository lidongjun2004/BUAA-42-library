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
int n;
int x[1005],v[1005],ans;
int main()
{
   cin>>n;
   for(int i=1;i<=n;i++)
   {
   	  cin>>x[i]>>v[i];
   }
   for(int i=1;i<=n;i++)
   {
   	  for(int j=i+1;j<=n;j++)
   	  {
   	  	 if(x[i]==x[j])ans++;
   	  	 if(x[i]>x[j]&&v[i]<v[j])ans++;
   	  	 if(x[i]<x[j]&&v[i]>v[j])ans++;
	  }
   }
   cout<<ans<<endl;
   return 0;
}


