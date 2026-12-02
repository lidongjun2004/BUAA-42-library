#include<iostream>
#include<cstdio>
#include<cmath>
#include<cstring>
#include<algorithm>
#define ll long long
#define uint unsigned int
#define ull unsigned long long
#define N 100005
using namespace std;
int n,m,len,x[105],y[105],a,flag[105]; 
int main()
{
    scanf("%d%d",&n,&m);
    for(int i=1;i<=n;i++)
    {
    	scanf("%d",&len);
		memset(flag,0,sizeof(flag));
    	for(int j=1;j<=len;j++)
    	{
    		scanf("%d",&a);
    		flag[a]=1;
    		y[a]++;
		}
		for(int j=1;j<=m;j++)
		{
			if(flag[j])x[j]++; 
		}
	}
	for(int i=1;i<=m;i++)
	{
		printf("%d %d\n",x[i],y[i]);
	}
    return 0;
}





