#include<iostream>
#include<cstdio>
#include<cmath>
#include<cstring>
#include<algorithm>
#define ll long long
#define uint unsigned int
#define ull unsigned long long
#define N 100005
#define max(a,b) ((a)>(b))?(a):(b)
#define min(a,b) ((a)<(b))?(a):(b)
using namespace std;
int x,num,ans;
int main()
{
	scanf("%d",&x);
	for(int y=1;y<=2024;y++)
	{
		if(x*y%2024>num)
		{
			num=x*y%2024;
			ans=y;
		}
	}
	printf("%d",ans);
    return 0;
}





