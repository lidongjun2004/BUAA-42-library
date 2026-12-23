#include<iostream>
#include<cstdio>
#include<cmath>
#include<cstring>
#include<algorithm>
#define ll long long
#define uint unsigned int
#define ull unsigned long long
#define max(a,b) ((a)>(b))?(a):(b)
#define min(a,b) ((a)<(b))?(a):(b)
#define N 100005
using namespace std;
int gcd(int x,int y)
{
	if(y==0)return x;
	return gcd(y,x%y);
}
int T,x,y;
int main()
{	
	scanf("%d",&T);
	while(T--)
	{
		scanf("%d%d",&x,&y);
		int ans=0;
		for(int i=x+1;i<y;i++)
			if(ans<gcd(x,i)+gcd(i,y))ans=gcd(x,i)+gcd(i,y);
		printf("%d\n",ans);
	}
    return 0;
}





