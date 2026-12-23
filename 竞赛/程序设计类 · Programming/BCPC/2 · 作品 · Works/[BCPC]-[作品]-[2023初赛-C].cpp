#include<iostream>
#include<cmath>
#include<cstring>
#include<cstdlib>
#include<algorithm>
#define ll long long
#define uint unsigned int
#define ull unsigned long long
#define N 100005
using namespace std;
int gcd(int a,int b)
{
   if(b==0)return a;
   return gcd(b,a%b);
}
int n,sum,flag;
char s[N];
ll c,cv,cvb,cvbb;
int main()
{
   scanf("%d",&n);
   scanf("%s",s);
   for(int i=0;i<n;i++)
   {
   	  if(s[i]=='c')
   	  {
   	  	 c++;
	  }
	  if(s[i]=='v')
   	  {
		 cv+=c;
	  }
	  if(s[i]=='b')
   	  {
		 cvbb+=cvb;
		 cvb+=cv;
	  }
   }
   cout<<cvbb;
   return 0;
}

