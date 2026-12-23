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
int n,m,p,q;
int matrix[1005][1005];
int main()
{
	scanf("%d%d%d%d",&n,&m,&p,&q);
	for(int i=0;i<p;i++)
		for(int j=0;j<q;j++)scanf("%d",&matrix[i][j]);
	for(int i=0;i<p;i++)
	{
		for(int j=0;j<q;j++)printf("%d ",matrix[i][j]);
		printf("\n");
	}
    return 0;
}




